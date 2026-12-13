import logging
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest

from ctut_rag.generation.guardrails import CHITCHAT_REPLY
from ctut_rag.generation.pipeline import RagPipeline
from ctut_rag.generation.rewrite import (
    expand_abbreviations,
    load_abbreviations,
    rewrite_query,
)
from ctut_rag.ingest.manifest import load_manifest
from ctut_rag.ingest.models import Chunk
from ctut_rag.llm.base import LLMError, LLMResponse, Message, ToolSpec
from ctut_rag.retrieval.store import RetrievedChunk


class _FakeLLM:
    def __init__(self, replies: list[str]) -> None:
        self._replies = list(replies)
        self.calls: list[list[Message]] = []
        self.stream_calls: list[list[Message]] = []

    @property
    def model_id(self) -> str:
        return "fake/rewrite-model"

    def generate(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        del tools
        self.calls.append(list(messages))
        text = self._replies.pop(0) if self._replies else ""
        return LLMResponse(
            text=text,
            tool_calls=[],
            latency_s=0.01,
            input_tokens=12,
            output_tokens=8,
            model=self.model_id,
        )

    def stream(self, messages: list[Message]) -> Iterator[str]:
        self.stream_calls.append(list(messages))
        yield self._replies[0] if self._replies else ""


class _RecordingRetriever:
    def __init__(self, results: list[RetrievedChunk]) -> None:
        self._results = results
        self.calls: list[tuple[str, int, int | None]] = []

    def retrieve(
        self,
        query: str,
        k: int = 30,
        cohort: int | None = None,
    ) -> list[RetrievedChunk]:
        self.calls.append((query, k, cohort))
        return list(self._results[:k])


class _RecordingReranker:
    def __init__(self, score: float = 0.90) -> None:
        self._score = score
        self.calls: list[tuple[str, int, int]] = []

    def rerank(
        self,
        query: str,
        candidates: list[RetrievedChunk],
        top_n: int = 5,
    ) -> list[RetrievedChunk]:
        self.calls.append((query, len(candidates), top_n))
        return [RetrievedChunk(chunk=c.chunk, score=self._score) for c in candidates[:top_n]]


def _chunk(chunk_id: str, text: str) -> RetrievedChunk:
    return RetrievedChunk(
        chunk=Chunk(
            id=chunk_id,
            doc_id=chunk_id.split(":", 1)[0],
            text=text,
            title="Quy chế đào tạo CTUT",
            article="Điều 5",
            page=4,
            effective=True,
            issued_date=date(2025, 4, 3),
        ),
        score=0.90,
    )


def test_abbreviation_whole_word_only() -> None:
    mapping = {
        "SV": "sinh viên",
        "ĐKHP": "đăng ký học phần",
        "HBKK": "học bổng khuyến khích học tập",
        "HBKKHT": "học bổng khuyến khích học tập",
    }
    assert expand_abbreviations("SV năm nhất dùng file SVG", mapping) == (
        "sinh viên năm nhất dùng file SVG"
    )
    assert expand_abbreviations("Thủ tục (ĐKHP), của sv ngành CNTT!", mapping) == (
        "Thủ tục (đăng ký học phần), của sinh viên ngành CNTT!"
    )
    # Longer key matched cleanly without partial HBKK corruption
    assert expand_abbreviations("Điều kiện xét HBKKHT và HBKK", mapping) == (
        "Điều kiện xét học bổng khuyến khích học tập và học bổng khuyến khích học tập"
    )
    assert expand_abbreviations("SV năm nhất", {}) == "SV năm nhất"
    # Non-cascading: replacement output must not be re-expanded
    assert expand_abbreviations("A", {"A": "B", "B": "C"}) == "B"
    # Skip expansion when full phrase already exists in text (avoid "(ĐRL)" duplication)
    assert expand_abbreviations(
        "Quy định điểm rèn luyện (ĐRL) học kỳ 1",
        {"ĐRL": "điểm rèn luyện"},
    ) == "Quy định điểm rèn luyện (ĐRL) học kỳ 1"

    # Preserve document codes, hyphenated tokens, and URLs/domains (Important #2)
    code_map = {
        "ĐHKTCN": "Đại học Kỹ thuật - Công nghệ Cần Thơ",
        "DHKTCN": "Đại học Kỹ thuật - Công nghệ Cần Thơ",
        "CTUT": "Trường Đại học Kỹ thuật - Công nghệ Cần Thơ",
        "GDQP-AN": "Giáo dục quốc phòng và an ninh",
        "GDQP": "Giáo dục quốc phòng và an ninh",
        "TC": "tín chỉ",
        "BHYT": "bảo hiểm y tế",
        "ĐRL": "điểm rèn luyện",
    }
    assert expand_abbreviations("Thông báo 614/TB-ĐHKTCN và QĐ 425/QĐ-ĐHKTCN", code_map) == (
        "Thông báo 614/TB-ĐHKTCN và QĐ 425/QĐ-ĐHKTCN"
    )
    assert expand_abbreviations("QD 425/QD-DHKTCN", code_map) == "QD 425/QD-DHKTCN"
    assert expand_abbreviations("GDQP-AN1 X-GDQP-AN TC-01", code_map) == "GDQP-AN1 X-GDQP-AN TC-01"
    assert expand_abbreviations("https://ctut.edu.vn/thong-bao www.ctut.edu.vn", code_map) == (
        "https://ctut.edu.vn/thong-bao www.ctut.edu.vn"
    )
    # Standalone GDQP-AN, slash-separated BHYT, sentence-end CTUT still expand
    assert expand_abbreviations("Học phần GDQP-AN và học phí/BHYT tại CTUT.", code_map) == (
        "Học phần Giáo dục quốc phòng và an ninh và học phí/bảo hiểm y tế "
        "tại Trường Đại học Kỹ thuật - Công nghệ Cần Thơ."
    )
    # En-dash and NFD duplicate-expansion prevention (Minor #2)
    assert expand_abbreviations(
        "Trường Đại học Kỹ thuật – Công nghệ Cần Thơ (CTUT)",
        code_map,
    ) == "Trường Đại học Kỹ thuật – Công nghệ Cần Thơ (CTUT)"
    assert expand_abbreviations(
        "Quy định điê\u0309m rèn luyện (ĐRL)",
        code_map,
    ) == "Quy định điểm rèn luyện (ĐRL)"


def test_load_abbreviations_validates_yaml_and_manifest_sources(tmp_path: Path) -> None:
    import yaml

    repo_root = Path(__file__).resolve().parents[2]
    yaml_path = repo_root / "rules" / "abbreviations.yaml"
    manifest_ids = {doc.doc_id for doc in load_manifest(repo_root / "data" / "manifest.csv")}

    raw = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    assert isinstance(raw, dict) and isinstance(raw.get("abbreviations"), list)
    assert len(raw["abbreviations"]) >= 15

    for entry in raw["abbreviations"]:
        assert isinstance(entry.get("abbr"), str) and entry["abbr"].strip()
        assert isinstance(entry.get("expansion"), str) and entry["expansion"].strip()
        src = entry.get("source_doc_id")
        assert isinstance(src, str) and src.strip()
        assert src == "chưa có trong tài liệu" or src in manifest_ids, (
            f"Unknown source_doc_id {src!r} for {entry['abbr']!r}"
        )

    mapping = load_abbreviations(yaml_path)
    assert mapping["ĐKHP"] == "đăng ký học phần"
    assert mapping["SV"] == "sinh viên"
    assert mapping["ĐRL"] == "điểm rèn luyện"

    # Malformed YAML raises ValueError
    bad_yaml = tmp_path / "bad.yaml"
    bad_yaml.write_text("abbreviations: not-a-list\n", encoding="utf-8")
    with pytest.raises(ValueError, match="abbreviations"):
        load_abbreviations(bad_yaml)


def test_rewrite_skips_llm_without_history() -> None:
    llm = _FakeLLM(replies=["Không được gọi"])
    question = "Điều kiện tốt nghiệp đại học tại CTUT là gì?"

    assert rewrite_query(question, [], llm) == question
    assert (
        rewrite_query(
            question,
            [
                Message(role="system", content="Ignored"),
                Message(role="user", content="   "),
            ],
            llm,
        )
        == question
    )
    assert llm.calls == []


def test_rewrite_uses_history_for_followup() -> None:
    rewritten_reply = (
        '"Nếu sinh viên học lại môn bắt buộc bị điểm F thì tính điểm lần cao nhất hay cuối?"'
    )
    llm = _FakeLLM(replies=[rewritten_reply])
    history = [
        Message(role="user", content="Học phần bị điểm F có được tính là đạt không?"),
        Message(role="assistant", content="Không, điểm F là không đạt và sinh viên phải học lại."),
    ]
    followup = "Nếu em học lại môn bắt buộc bị điểm F đó thì tính điểm lần nào?"

    rewritten = rewrite_query(followup, history, llm)
    assert rewritten == (
        "Nếu sinh viên học lại môn bắt buộc bị điểm F thì tính điểm lần cao nhất hay cuối?"
    )
    assert len(llm.calls) == 1
    sent = llm.calls[0]
    assert sent[0].role == "system"
    full_prompt = "\n".join(m.content for m in sent)
    assert "điểm F" in full_prompt
    assert followup in full_prompt

    # Empty LLM output falls back safely to original question
    empty_llm = _FakeLLM(replies=["   "])
    assert rewrite_query(followup, history, empty_llm) == followup

    # Markdown code fences, multi-line prefixes, quoted prefixes & punctuation-only fallback
    fenced_llm = _FakeLLM(replies=["```text\nĐiều kiện học lại môn điểm F là gì?\n```"])
    assert rewrite_query(followup, history, fenced_llm) == "Điều kiện học lại môn điểm F là gì?"

    empty_fence_llm = _FakeLLM(replies=["```\n```"])
    assert rewrite_query(followup, history, empty_fence_llm) == followup

    triple_quote_llm = _FakeLLM(replies=['"""'])
    assert rewrite_query(followup, history, triple_quote_llm) == followup

    multiline_prefix_llm = _FakeLLM(replies=["Câu hỏi viết lại:\nĐiều kiện học lại điểm F?"])
    assert rewrite_query(followup, history, multiline_prefix_llm) == "Điều kiện học lại điểm F?"

    quoted_prefix_llm = _FakeLLM(replies=['"Câu hỏi viết lại: Học phí CNTT?"'])
    assert rewrite_query(followup, history, quoted_prefix_llm) == "Học phí CNTT?"


def test_pipeline_expands_abbreviations_and_rewrites_followup() -> None:
    retriever = _RecordingRetriever([_chunk("qc-336:0", "Quy định đăng ký học phần và điểm F.")])
    reranker = _RecordingReranker(score=0.91)
    llm = _FakeLLM(
        replies=[
            "Quy định học lại khi bị điểm F trong ĐKHP là gì?",
            "Theo quy chế [1], sinh viên học lại sẽ lấy điểm theo quy định.",
        ]
    )
    pipeline = RagPipeline(
        retriever=retriever,
        llm=llm,
        reranker=reranker,
        min_score=0.05,
        top_k=5,
        abbreviations={"ĐKHP": "đăng ký học phần", "SV": "sinh viên"},
    )
    history = [
        Message(role="user", content="SV bị điểm F có phải học lại không?"),
        Message(role="assistant", content="Có, sinh viên phải học lại học phần đó."),
    ]

    ans = pipeline.answer("Khi ĐKHP học lại môn đó thì tính điểm thế nào?", history=history)
    assert ans.refused is False
    assert len(llm.calls) == 2
    assert retriever.calls[0][0] == "Quy định học lại khi bị điểm F trong đăng ký học phần là gì?"
    assert reranker.calls[0][0] == "Quy định học lại khi bị điểm F trong đăng ký học phần là gì?"

    # When enable_rewrite=False, rewrite LLM is skipped even with history
    retriever2 = _RecordingRetriever([_chunk("qc-336:0", "Đoạn tài liệu.")])
    llm2 = _FakeLLM(replies=["Đáp án trực tiếp [1]."])
    pipeline_no_rw = RagPipeline(
        retriever=retriever2,
        llm=llm2,
        min_score=0.05,
        abbreviations={"ĐKHP": "đăng ký học phần"},
        enable_rewrite=False,
    )
    ans2 = pipeline_no_rw.answer("Thủ tục ĐKHP?", history=history)
    assert ans2.refused is False
    assert len(llm2.calls) == 1
    assert retriever2.calls[0][0] == "Thủ tục đăng ký học phần?"


class _RewriteFailingLLM:
    def __init__(self, error: LLMError, answer_reply: str = "Theo quy chế [1].") -> None:
        self._error = error
        self._answer_reply = answer_reply
        self.generate_calls: list[list[Message]] = []
        self.stream_calls: list[list[Message]] = []
        self._fail_next_rewrite = True

    @property
    def model_id(self) -> str:
        return "fake/rewrite-failing-model"

    def generate(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        del tools
        self.generate_calls.append(list(messages))
        if self._fail_next_rewrite and len(messages) == 2 and "viết lại" in messages[0].content:
            self._fail_next_rewrite = False
            raise self._error
        return LLMResponse(
            text=self._answer_reply,
            tool_calls=[],
            latency_s=0.01,
            input_tokens=10,
            output_tokens=5,
            model=self.model_id,
        )

    def stream(self, messages: list[Message]) -> Iterator[str]:
        self.stream_calls.append(list(messages))
        yield self._answer_reply


def test_pipeline_skips_rewrite_for_chitchat_only_history() -> None:
    abbr = {"ĐKHP": "đăng ký học phần", "SV": "sinh viên"}

    # (a) Single chitchat turn before policy question -> skip rewrite LLM
    retriever1 = _RecordingRetriever([_chunk("qc-336:0", "Thủ tục đăng ký học phần.")])
    llm1 = _FakeLLM(replies=["Hướng dẫn đăng ký học phần [1]."])
    pipeline1 = RagPipeline(
        retriever=retriever1,
        llm=llm1,
        min_score=0.05,
        abbreviations=abbr,
    )
    single_chitchat = [
        Message(role="user", content="Chào bạn"),
        Message(role="assistant", content=CHITCHAT_REPLY),
    ]
    ans1 = pipeline1.answer("Thủ tục ĐKHP?", history=single_chitchat)
    assert ans1.refused is False
    assert len(llm1.calls) == 1
    assert retriever1.calls == [("Thủ tục đăng ký học phần?", 5, None)]

    # (b) Multi-turn chitchat only -> skip rewrite LLM
    retriever2 = _RecordingRetriever([_chunk("qc-336:0", "Thủ tục đăng ký học phần.")])
    llm2 = _FakeLLM(replies=["Hướng dẫn đăng ký học phần [1]."])
    pipeline2 = RagPipeline(
        retriever=retriever2,
        llm=llm2,
        min_score=0.05,
        abbreviations=abbr,
    )
    multi_chitchat = [
        Message(role="user", content="Xin chào"),
        Message(role="assistant", content=CHITCHAT_REPLY),
        Message(role="user", content="Cảm ơn"),
        Message(role="assistant", content=CHITCHAT_REPLY),
    ]
    ans2 = pipeline2.answer("Thủ tục ĐKHP?", history=multi_chitchat)
    assert ans2.refused is False
    assert len(llm2.calls) == 1

    # (c) stream_answer() with chitchat-only history -> no generate() rewrite call
    retriever3 = _RecordingRetriever([_chunk("qc-336:0", "Thủ tục đăng ký học phần.")])
    llm3 = _FakeLLM(replies=["Hướng dẫn đăng ký học phần [1]."])
    pipeline3 = RagPipeline(
        retriever=retriever3,
        llm=llm3,
        min_score=0.05,
        abbreviations=abbr,
    )
    events = list(pipeline3.stream_answer("Thủ tục ĐKHP?", history=single_chitchat))
    assert llm3.calls == []
    assert len(llm3.stream_calls) == 1
    assert retriever3.calls == [("Thủ tục đăng ký học phần?", 5, None)]
    assert events[-1][0] == "done" and events[-1][1].refused is False

    # (d) Mixed history containing an earlier substantive turn STILL triggers rewrite
    retriever4 = _RecordingRetriever([_chunk("qc-336:0", "Quy định học lại môn điểm F.")])
    llm4 = _FakeLLM(
        replies=[
            "Quy định học lại môn bắt buộc bị điểm F?",
            "Sinh viên phải học lại môn bị điểm F [1].",
        ]
    )
    pipeline4 = RagPipeline(
        retriever=retriever4,
        llm=llm4,
        min_score=0.05,
        abbreviations=abbr,
    )
    mixed_history = [
        Message(role="user", content="SV bị điểm F có phải học lại không?"),
        Message(role="assistant", content="Có."),
        Message(role="user", content="Cảm ơn"),
        Message(role="assistant", content=CHITCHAT_REPLY),
    ]
    ans4 = pipeline4.answer("Còn môn đó học lại tính điểm sao?", history=mixed_history)
    assert ans4.refused is False
    assert len(llm4.calls) == 2


def test_pipeline_falls_back_to_expanded_query_when_rewrite_fails(
    caplog: pytest.LogCaptureFixture,
) -> None:
    abbr = {"ĐKHP": "đăng ký học phần", "SV": "sinh viên"}
    substantive_history = [
        Message(role="user", content="SV bị điểm F có phải học lại không?"),
        Message(role="assistant", content="Có."),
    ]
    question = "Khi ĐKHP học lại môn đó thì sao?"
    expected_expanded = "Khi đăng ký học phần học lại môn đó thì sao?"

    # answer() fallback
    retriever_ans = _RecordingRetriever([_chunk("qc-336:0", "Quy định đăng ký học phần.")])
    llm_ans = _RewriteFailingLLM(
        LLMError("Lỗi kết nối: WinError 10054 email=sv@ctuet.edu.vn MSSV 2311005")
    )
    pipeline_ans = RagPipeline(
        retriever=retriever_ans,
        llm=llm_ans,
        min_score=0.05,
        abbreviations=abbr,
    )
    with caplog.at_level(logging.WARNING, logger="ctut_rag.generation.pipeline"):
        ans = pipeline_ans.answer(question, history=substantive_history)

    assert ans.refused is False
    assert retriever_ans.calls == [(expected_expanded, 5, None)]
    assert "WinError 10054" in caplog.text
    assert "sv@ctuet.edu.vn" not in caplog.text
    assert "2311005" not in caplog.text
    assert "Khi ĐKHP" not in caplog.text
    assert "học lại môn đó" not in caplog.text

    # stream_answer() fallback
    caplog.clear()
    retriever_stream = _RecordingRetriever([_chunk("qc-336:0", "Quy định đăng ký học phần.")])
    llm_stream = _RewriteFailingLLM(
        LLMError("Lỗi kết nối: WinError 10054 email=sv@ctuet.edu.vn MSSV 2311005")
    )
    pipeline_stream = RagPipeline(
        retriever=retriever_stream,
        llm=llm_stream,
        min_score=0.05,
        abbreviations=abbr,
    )
    with caplog.at_level(logging.WARNING, logger="ctut_rag.generation.pipeline"):
        events = list(pipeline_stream.stream_answer(question, history=substantive_history))

    assert events[-1][0] == "done" and events[-1][1].refused is False
    assert retriever_stream.calls == [(expected_expanded, 5, None)]
    assert "WinError 10054" in caplog.text
    assert "sv@ctuet.edu.vn" not in caplog.text
    assert "2311005" not in caplog.text
    assert "Khi ĐKHP" not in caplog.text
    assert "học lại môn đó" not in caplog.text
