from __future__ import annotations

import argparse
import csv
import io
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import httpx

from ctut_rag.config import Settings
from ctut_rag.ingest.models import Chunk
from ctut_rag.llm import GeminiClient, LLMError, Message, OllamaClient
from ctut_rag.retrieval.index_io import load_chunks

DEFAULT_DOC_ID = "qc-quyet-dinh-ve-viec-ban-hanh-quy-che-dao-tao-trin"
CONTEXT_PREFIX = "Ngữ cảnh tài liệu CTUT:"
QUESTION_PREFIX = "Câu hỏi sinh viên:"
SYSTEM_PROMPT = (
    "Bạn là trợ lý hỏi đáp quy chế đào tạo CTUT. Chỉ trả lời dựa trên các đoạn ngữ cảnh được "
    "cung cấp, luôn kèm trích dẫn dạng [n] và nêu rõ tên văn bản/điều khoản. Nếu ngữ cảnh "
    "không đủ thông tin, hãy nói rõ là không đủ cơ sở trả lời."
)


def load_default_question(seed_path: Path = Path("eval/questions_seed.txt")) -> str:
    """Return the first non-empty question from ``eval/questions_seed.txt``."""
    lines = seed_path.read_text(encoding="utf-8").splitlines()
    for line in lines:
        cleaned = line.strip()
        if not cleaned:
            continue
        return re.sub(r"^\d+\s*:\s*", "", cleaned)
    raise ValueError(f"Không tìm thấy câu hỏi nào trong {seed_path}.")


def build_rag_messages(
    question: str,
    chunks: list[Chunk],
    *,
    doc_id: str = DEFAULT_DOC_ID,
    target_words: int = 1500,
) -> tuple[list[Message], int, int]:
    """Assemble a Vietnamese RAG prompt capped near ``target_words`` words."""
    effective = [chunk for chunk in chunks if chunk.effective]
    preferred = [chunk for chunk in effective if chunk.doc_id == doc_id]
    pool = preferred if preferred else effective
    if not pool:
        raise ValueError("Không có chunk hợp lệ nào để tạo prompt benchmark.")

    selected_blocks: list[str] = []
    running_words = (
        len(SYSTEM_PROMPT.split())
        + len(CONTEXT_PREFIX.split())
        + len(QUESTION_PREFIX.split())
        + len(question.split())
    )
    for idx, chunk in enumerate(pool, start=1):
        header = f"[{idx}] {chunk.title}"
        if chunk.article:
            header += f" | {chunk.article}"
        if chunk.page is not None:
            header += f" (tr.{chunk.page})"
        block = f"{header}\n{chunk.text.strip()}"
        block_words = len(block.split())
        if selected_blocks and running_words + block_words > target_words:
            break
        selected_blocks.append(block)
        running_words += block_words
        if running_words >= target_words:
            break

    context_text = "\n\n".join(selected_blocks)
    user_prompt = f"{CONTEXT_PREFIX}\n{context_text}\n\n{QUESTION_PREFIX} {question}"
    messages = [
        Message(role="system", content=SYSTEM_PROMPT),
        Message(role="user", content=user_prompt),
    ]
    total_words = sum(len(msg.content.split()) for msg in messages)
    return messages, len(selected_blocks), total_words


def parse_tasklist_ollama_ram_mb(csv_output: str) -> float:
    """Sum memory usage (MB) of Ollama and ``llama-server`` processes from ``tasklist`` CSV."""
    total_kb = 0
    reader = csv.reader(io.StringIO(csv_output))
    for row in reader:
        if len(row) < 5:
            continue
        image_name = row[0].strip().lower()
        if "ollama" not in image_name and not image_name.startswith("llama-server"):
            continue
        digits = re.sub(r"[^\d]", "", row[4])
        if digits:
            total_kb += int(digits)
    return total_kb / 1024.0


def _sample_ollama_ram_mb() -> float:
    if sys.platform != "win32":
        return 0.0
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            ["tasklist", "/NH", "/FO", "CSV"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            creationflags=flags,
        )
    except (OSError, subprocess.SubprocessError):
        return 0.0
    if proc.returncode != 0:
        return 0.0
    return parse_tasklist_ollama_ram_mb(proc.stdout)


def summarize_ollama_response(
    data: dict[str, Any],
    *,
    wall_latency_s: float,
    peak_ram_mb: float,
) -> dict[str, float | int | str]:
    """Extract load time, prompt eval rate, decode tok/s, and RAM from Ollama JSON."""
    load_s = float(data.get("load_duration") or 0) / 1e9
    prompt_eval_count = int(data.get("prompt_eval_count") or 0)
    prompt_eval_s = float(data.get("prompt_eval_duration") or 0) / 1e9
    eval_count = int(data.get("eval_count") or 0)
    eval_s = float(data.get("eval_duration") or 0) / 1e9
    total_s = float(data.get("total_duration") or 0) / 1e9
    return {
        "model": str(data.get("model") or ""),
        "load_s": load_s,
        "prompt_eval_count": prompt_eval_count,
        "prompt_eval_s": prompt_eval_s,
        "prompt_eval_tok_s": (prompt_eval_count / prompt_eval_s) if prompt_eval_s > 0 else 0.0,
        "eval_count": eval_count,
        "eval_s": eval_s,
        "decode_tok_s": (eval_count / eval_s) if eval_s > 0 else 0.0,
        "total_s": total_s,
        "wall_latency_s": wall_latency_s,
        "peak_ram_mb": peak_ram_mb,
    }


def benchmark_ollama(
    messages: list[Message],
    *,
    base_url: str,
    model: str,
    num_ctx: int,
    num_predict: int,
    keep_alive: str | int,
    chunk_count: int,
    total_words: int,
) -> dict[str, float | int | str]:
    """Run one live Ollama benchmark request while polling Windows RAM usage."""
    idle_ram_mb = _sample_ollama_ram_mb()
    peak_ram_mb = idle_ram_mb
    stop_event = threading.Event()

    def poll_ram() -> None:
        nonlocal peak_ram_mb
        while not stop_event.is_set():
            sample = _sample_ollama_ram_mb()
            if sample > peak_ram_mb:
                peak_ram_mb = sample
            stop_event.wait(0.25)

    payload = {
        "model": model,
        "messages": [{"role": m.role, "content": m.content} for m in messages],
        "stream": False,
        "keep_alive": keep_alive,
        "options": {"num_ctx": num_ctx, "num_predict": num_predict},
    }
    url = f"{base_url.rstrip('/')}/api/chat"
    monitor = threading.Thread(target=poll_ram, daemon=True)
    monitor.start()
    t0 = time.perf_counter()
    try:
        with httpx.Client(timeout=600.0) as client:
            resp = client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
    finally:
        stop_event.set()
        monitor.join(timeout=6.0)
    wall_s = time.perf_counter() - t0
    final_sample = _sample_ollama_ram_mb()
    if final_sample > peak_ram_mb:
        peak_ram_mb = final_sample

    metrics = summarize_ollama_response(data, wall_latency_s=wall_s, peak_ram_mb=peak_ram_mb)
    metrics["idle_ram_mb"] = idle_ram_mb
    metrics["chunks"] = chunk_count
    metrics["words"] = total_words
    return metrics


def run_ollama_client_smoke(base_url: str, model: str, keep_alive: str | int) -> None:
    """Smoke-test ``OllamaClient.generate`` and ``stream`` against the live local server."""
    with OllamaClient(base_url=base_url, model=model, keep_alive=keep_alive) as client:
        gen_resp = client.generate([Message(role="user", content="Trả lời đúng 1 từ: Xin chào.")])
        stream_chunks = list(
            client.stream([Message(role="user", content="Trả lời đúng 1 từ: CTUT.")])
        )
    print(
        f"OllamaClient smoke OK: generate={gen_resp.text!r} "
        f"(tokens={gen_resp.input_tokens}/{gen_resp.output_tokens}), "
        f"stream_chunks={len(stream_chunks)}"
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Benchmark Gemini or local Ollama on ~2k tokens.")
    parser.add_argument("--backend", choices=["ollama", "gemini"], default="ollama")
    parser.add_argument("--model", default=None)
    parser.add_argument("--ollama-url", default=None)
    parser.add_argument("--index-dir", type=Path, default=None)
    parser.add_argument("--seed-path", type=Path, default=Path("eval/questions_seed.txt"))
    parser.add_argument("--doc-id", default=DEFAULT_DOC_ID)
    parser.add_argument("--question", default=None)
    parser.add_argument("--target-words", type=int, default=1500)
    parser.add_argument("--num-ctx", type=int, default=4096)
    parser.add_argument("--num-predict", type=int, default=256)
    parser.add_argument("--keep-alive", default="0")
    parser.add_argument("--skip-smoke", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    settings = Settings()
    index_dir = args.index_dir or settings.index_dir
    question = args.question or load_default_question(args.seed_path)
    chunks = load_chunks(index_dir)
    messages, chunk_count, total_words = build_rag_messages(
        question,
        chunks,
        doc_id=args.doc_id,
        target_words=args.target_words,
    )

    if args.backend == "ollama":
        keep_alive: str | int = 0 if args.keep_alive == "0" else args.keep_alive
        model = args.model or settings.ollama_model
        base_url = args.ollama_url or settings.ollama_url
        try:
            metrics = benchmark_ollama(
                messages,
                base_url=base_url,
                model=model,
                num_ctx=args.num_ctx,
                num_predict=args.num_predict,
                keep_alive=keep_alive,
                chunk_count=chunk_count,
                total_words=total_words,
            )
        except (httpx.HTTPError, ValueError) as exc:
            print(f"Lỗi khi gọi Ollama: {exc}", file=sys.stderr)
            return 1
        print(
            f"[OLLAMA BENCHMARK] model={model} | chunks={metrics['chunks']} | "
            f"words={metrics['words']} | prompt_tokens={metrics['prompt_eval_count']} | "
            f"prompt_tok_s={metrics['prompt_eval_tok_s']:.2f} | "
            f"output_tokens={metrics['eval_count']} | decode_tok_s={metrics['decode_tok_s']:.2f} | "
            f"load_s={metrics['load_s']:.2f}s | total_s={metrics['total_s']:.2f}s | "
            f"wall_s={metrics['wall_latency_s']:.2f}s | "
            f"idle_ram_mb={metrics['idle_ram_mb']:.1f} | peak_ram_mb={metrics['peak_ram_mb']:.1f}"
        )
        if not args.skip_smoke:
            run_ollama_client_smoke(base_url, model, keep_alive)
        return 0

    if not settings.gemini_api_key:
        print(
            "Thiếu GEMINI_API_KEY trong .env hoặc biến môi trường — không thể đo live Gemini.",
            file=sys.stderr,
        )
        return 1

    model = args.model or settings.gemini_model
    try:
        with GeminiClient(api_key=settings.gemini_api_key, model=model) as client:
            resp = client.generate(messages)
    except LLMError as exc:
        print(f"Lỗi khi gọi Gemini API: {exc}", file=sys.stderr)
        return 1

    tok_s = (
        (resp.output_tokens / resp.latency_s)
        if resp.output_tokens is not None and resp.latency_s > 0
        else 0.0
    )
    print(
        f"[GEMINI BENCHMARK] model={client.model_id} | chunks={chunk_count} | "
        f"words={total_words} | input_tokens={resp.input_tokens} | "
        f"output_tokens={resp.output_tokens} | thinking_tokens={resp.thinking_tokens} | "
        f"wall_s={resp.latency_s:.2f}s | e2e_tok_s={tok_s:.2f}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
