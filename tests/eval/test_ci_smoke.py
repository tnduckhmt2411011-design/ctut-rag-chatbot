from pathlib import Path

import pytest

from eval.run_eval import main as run_eval_main


def test_ci_eval_smoke_prepare_score_and_verify_offline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scripts.ci_eval_smoke import prepare_mini_eval, verify_mini_eval

    # Guard against any accidental live Ollama/Gemini client instantiation during --stage score.
    def _forbid_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("CI eval smoke must be 100% offline with 100% judge cache hit")

    monkeypatch.setattr("ctut_rag.llm.ollama.OllamaClient.generate", _forbid_network)
    monkeypatch.setattr("ctut_rag.llm.gemini.GeminiClient.generate", _forbid_network)

    paths = prepare_mini_eval(tmp_path)
    assert paths["answers"].is_file()
    assert paths["cache_judge"].is_file()

    report_path = tmp_path / "report_mini.md"
    summary_path = tmp_path / "summary_mini.json"
    rc = run_eval_main(
        [
            "--stage",
            "score",
            "--answers",
            str(paths["answers"]),
            "--judge",
            "ollama",
            "--cache",
            str(paths["cache_judge"]),
            "--out",
            str(report_path),
            "--summary-out",
            str(summary_path),
        ]
    )
    assert rc == 0

    summary = verify_mini_eval(report_path, summary_path)
    assert summary["summary"]["total_items"] == 3
    assert summary["summary"]["judge_errors"] == 0
    assert summary["summary"]["refusal_accuracy"] == pytest.approx(1.0)
    assert summary["summary"]["tool_call_correct"] == pytest.approx(1.0)
    assert summary["summary"]["recall_at_5"] > 0.0
    assert summary["summary"]["faithfulness"] == pytest.approx(1.0)
