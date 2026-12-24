import json
from collections.abc import Iterator
from datetime import date

import pytest

from ctut_rag.generation.pipeline import RagPipeline
from ctut_rag.generation.prompts import SYSTEM_PROMPT
from ctut_rag.ingest.models import Chunk
from ctut_rag.llm.base import LLMError, LLMResponse, Message, ToolCall, ToolSpec
from ctut_rag.retrieval.store import RetrievedChunk
from ctut_rag.tools import gpa as gpa_module
from ctut_rag.tools.rules import (
    Band,
    GradingRules,
    ScholarshipRules,
    ScholarshipTier,
)


def _sample_chunk() -> RetrievedChunk:
    return RetrievedChunk(
        chunk=Chunk(
            id="qc-336:0",
            doc_id="qc-336",
            text="Điều 9: Quy đổi thang điểm 4 và xếp loại học lực theo QĐ 336/2025.",
            title="Quy chế đào tạo trình độ đại học 2025",
            article="Điều 9",
            page=10,
            effective=True,
            issued_date=date(2025, 4, 3),
            source_url="https://ctuet.edu.vn/qc-336.pdf",
            cohort_from=2025,
            cohort_to=None,
        ),
        score=0.88,
    )


def _synthetic_rules() -> GradingRules:
    return GradingRules(
        source_doc_id="synthetic-doc",
        article="Điều 9",
        cohort_applicable="Fixture khóa test",
        verified=True,
        bands=[
            Band(min_score=9.5, letter="A+", point4=4.0),
            Band(min_score=8.5, letter="A", point4=3.8),
            Band(min_score=8.0, letter="B+", point4=3.5),
            Band(min_score=7.0, letter="B", point4=3.0),
            Band(min_score=6.5, letter="C+", point4=2.5),
            Band(min_score=5.5, letter="C", point4=2.0),
            Band(min_score=5.0, letter="D+", point4=1.5),
            Band(min_score=4.0, letter="D", point4=1.0),
            Band(min_score=0.0, letter="F", point4=0.0),
        ],
        classification=[
            (3.60, "Xuất sắc"),
            (3.20, "Giỏi"),
            (2.50, "Khá"),
            (2.00, "Trung bình"),
            (1.00, "Yếu"),
            (0.00, "Kém"),
        ],
        excluded_categories=["condition", "gdtc", "gdqp"],
        retake_policy="highest",
        scholarship=ScholarshipRules(
            source_doc_id="synthetic-hb",
            conduct_source_doc_id="synthetic-drl",
            article="Điều 2, Điều 3",
            cohort_applicable="Fixture khóa test",
            verified=True,
            min_semester_credits=12,
            min_course_score10=5.0,
            min_course_point4=1.5,
            tiers=[
                ScholarshipTier(label="Xuất sắc", min_gpa=3.60, min_conduct=90),
                ScholarshipTier(label="Giỏi", min_gpa=3.20, min_conduct=80),
                ScholarshipTier(label="Khá", min_gpa=2.50, min_conduct=65),
            ],
        ),
    )


class _StubRetriever:
    def __init__(self, items: list[RetrievedChunk]) -> None:
        self._items = items

    def retrieve(
        self,
        query: str,
        k: int = 30,
        cohort: int | None = None,
    ) -> list[RetrievedChunk]:
        del query, cohort
        return list(self._items[:k])


class _ScriptedLLM:
    def __init__(self, responses: list[LLMResponse]) -> None:
        self._responses = list(responses)
        self.calls: list[tuple[list[Message], list[ToolSpec] | None]] = []

    @property
    def model_id(self) -> str:
        return "fake/tool-llm"

    def generate(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        self.calls.append((list(messages), list(tools) if tools is not None else None))
        idx = min(len(self.calls) - 1, len(self._responses) - 1)
        return self._responses[idx]

    def stream(self, messages: list[Message]) -> Iterator[str]:
        del messages
        yield ""


def test_pipeline_executes_tool_then_final_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    real_compute_gpa = gpa_module.compute_gpa
    call_count = 0

    def _spy_compute_gpa(
        courses: list[gpa_module.Course],
        rules: GradingRules,
    ) -> gpa_module.GpaResult:
        nonlocal call_count
        call_count += 1
        return real_compute_gpa(courses, rules)

    monkeypatch.setattr("ctut_rag.tools.registry.compute_gpa", _spy_compute_gpa)

    llm = _ScriptedLLM(
        [
            LLMResponse(
                text="",
                tool_calls=[
                    ToolCall(
                        name="compute_gpa",
                        arguments={
                            "courses": [
                                {"name": "Giải tích 1", "credits": 3, "score10": 8.6},
                                {"name": "Nhập môn LT", "credits": 4, "score10": 7.5},
                                {"name": "Triết học", "credits": 3, "score10": 6.8},
                            ]
                        },
                        thought_signature="sig-abc-123",
                    )
                ],
                latency_s=0.05,
                input_tokens=50,
                output_tokens=20,
                model="fake/tool-llm",
            ),
            LLMResponse(
                text="Theo quy chế [1], GPA của bạn là 3.09 (loại Khá, tổng 10 tín chỉ).",
                tool_calls=[],
                latency_s=0.04,
                input_tokens=90,
                output_tokens=25,
                model="fake/tool-llm",
            ),
        ]
    )
    pipeline = RagPipeline(
        retriever=_StubRetriever([_sample_chunk()]),
        llm=llm,
        min_score=0.05,
        rules=_synthetic_rules(),
    )

    answer = pipeline.answer("Tính GPA cho 3 môn 8.6 (3 TC), 7.5 (4 TC), 6.8 (3 TC).")

    assert call_count == 1
    assert answer.refused is False
    assert "3.09" in answer.text
    assert answer.sources[0].cited is True
    assert len(llm.calls) == 2

    first_msgs, first_tools = llm.calls[0]
    assert first_tools is not None and {t.name for t in first_tools} == {
        "compute_gpa",
        "check_scholarship",
    }
    assert [m.role for m in first_msgs] == ["system", "user"]

    second_msgs, _ = llm.calls[1]
    assert [m.role for m in second_msgs] == ["system", "user", "assistant", "tool"]
    assert second_msgs[2].tool_calls[0].thought_signature == "sig-abc-123"
    assert second_msgs[3].name == "compute_gpa"
    tool_payload = json.loads(second_msgs[3].content)
    assert tool_payload["gpa4"] == pytest.approx(3.09)
    assert tool_payload["total_credits"] == 10
    assert tool_payload["classification"] == "Khá"


def test_pipeline_stops_after_three_tool_rounds() -> None:
    tool_resp = LLMResponse(
        text="",
        tool_calls=[
            ToolCall(
                name="check_scholarship",
                arguments={"gpa4": 3.5, "conduct_score": 85, "semester_credits": 15},
            )
        ],
        latency_s=0.01,
        input_tokens=10,
        output_tokens=10,
        model="fake/tool-llm",
    )

    # Case A: 3 consecutive tool calls, then final text when forced with tools=None
    llm_recovers = _ScriptedLLM(
        [
            tool_resp,
            tool_resp,
            tool_resp,
            LLMResponse(
                text="Kết quả xét học bổng: đủ điều kiện loại Giỏi [1].",
                tool_calls=[],
                latency_s=0.01,
                input_tokens=10,
                output_tokens=10,
                model="fake/tool-llm",
            ),
        ]
    )
    pipeline = RagPipeline(
        retriever=_StubRetriever([_sample_chunk()]),
        llm=llm_recovers,
        min_score=0.05,
        rules=_synthetic_rules(),
    )
    ans = pipeline.answer("Kiểm tra học bổng giúp em.")
    assert "Giỏi" in ans.text
    assert len(llm_recovers.calls) == 4
    assert all(tools is not None for _, tools in llm_recovers.calls[:3])
    assert llm_recovers.calls[3][1] is None
    # Before round 4, 3 tool rounds occurred
    assert sum(1 for m in llm_recovers.calls[2][0] if m.role == "tool") == 2
    # Turn 4 (tools=None) flattens tool turns into plain text so Gemini does not reject
    # functionCall/functionResponse parts without active `tools` declarations.
    final_msgs = llm_recovers.calls[3][0]
    assert not any(m.role == "tool" or m.tool_calls for m in final_msgs)
    assert any("check_scholarship" in m.content and "Giỏi" in m.content for m in final_msgs)

    # Case B: Pathological LLM keeps emitting tool calls with empty text forever
    llm_infinite = _ScriptedLLM([tool_resp])
    pipeline_inf = RagPipeline(
        retriever=_StubRetriever([_sample_chunk()]),
        llm=llm_infinite,
        min_score=0.05,
        rules=_synthetic_rules(),
    )
    with pytest.raises(LLMError):
        pipeline_inf.answer("Kiểm tra học bổng.")
    # Stopped after 3 tool rounds + 1 forced text-only turn (never executed a 4th tool round)
    assert len(llm_infinite.calls) == 4
    assert llm_infinite.calls[3][1] is None
    assert not any(m.role == "tool" or m.tool_calls for m in llm_infinite.calls[3][0])


def test_system_prompt_instructs_tool_use_and_clarification() -> None:
    lower = SYSTEM_PROMPT.lower()
    assert "compute_gpa" in lower or "công cụ" in lower
    assert "hỏi lại" in lower
    assert "không" in lower and "đoán" in lower
    assert "gdqp" in lower and "gdtc" in lower
    assert "condition" in lower and "pass_only" in lower and "exempt" in lower
    assert "tách bạch" in lower and "điều" in lower
    assert "conduct_classification" in lower
    assert "gpa_classification" in lower
    assert "ban hành" in lower and "áp dụng" in lower
    assert "một phần" in lower and "chưa được quy định" in lower
    assert "mọi công cụ" in lower
    assert "thứ tự thời gian" in lower and "attempt=1" in lower and "attempt=2" in lower
    assert "breakdown" in lower and "reasons" in lower and "classification" in lower
    assert "không gắn trích dẫn tài liệu [n]" in lower
    assert "tự suy rộng sang đời văn bản" in lower
    assert "không tự suy diễn tên văn bản" in lower
    assert "khác bản chất" in lower and "đồng nghĩa" in lower
    assert "đích danh" in lower and "không bỏ qua" in lower
    assert "gạch đầu dòng" in lower and "tách khỏi phần kết quả tính toán" in lower


def test_pipeline_propagates_tool_call_id_into_tool_message() -> None:
    llm = _ScriptedLLM(
        [
            LLMResponse(
                text="",
                tool_calls=[
                    ToolCall(
                        name="compute_gpa",
                        arguments={
                            "courses": [
                                {"name": "Giải tích 1", "credits": 3, "score10": 8.6},
                            ]
                        },
                        call_id="call_abc",
                    )
                ],
                latency_s=0.02,
                input_tokens=40,
                output_tokens=15,
                model="fake/tool-llm",
            ),
            LLMResponse(
                text="GPA của bạn là 3.80 [1].",
                tool_calls=[],
                latency_s=0.02,
                input_tokens=70,
                output_tokens=12,
                model="fake/tool-llm",
            ),
        ]
    )
    pipeline = RagPipeline(
        retriever=_StubRetriever([_sample_chunk()]),
        llm=llm,
        min_score=0.05,
        rules=_synthetic_rules(),
    )

    answer = pipeline.answer("Tính GPA cho môn Giải tích 1 điểm 8.6 (3 TC).")

    assert "3.80" in answer.text
    assert len(llm.calls) == 2
    second_msgs, _ = llm.calls[1]
    tool_msgs = [m for m in second_msgs if m.role == "tool"]
    assert len(tool_msgs) == 1
    assert tool_msgs[0].tool_call_id == "call_abc"


def test_pipeline_captures_tool_outputs_across_single_multi_exhausted_and_stream() -> None:
    import ctut_rag.generation as gen_pkg
    from ctut_rag.generation.pipeline import ToolExecution

    assert gen_pkg.ToolExecution is ToolExecution

    # 1. Single-round tool call with defensive copy check
    raw_args = {
        "courses": [
            {"name": "Giải tích 1", "credits": 3, "score10": 8.6},
        ]
    }
    single_llm = _ScriptedLLM(
        [
            LLMResponse(
                text="",
                tool_calls=[ToolCall(name="compute_gpa", arguments=raw_args)],
                latency_s=0.01,
                input_tokens=10,
                output_tokens=10,
                model="fake/tool-llm",
            ),
            LLMResponse(
                text="GPA là 3.80 [1].",
                tool_calls=[],
                latency_s=0.01,
                input_tokens=10,
                output_tokens=10,
                model="fake/tool-llm",
            ),
        ]
    )
    pipe_single = RagPipeline(
        retriever=_StubRetriever([_sample_chunk()]),
        llm=single_llm,
        min_score=0.05,
        rules=_synthetic_rules(),
    )
    ans_single = pipe_single.answer("Tính GPA môn Giải tích 1 điểm 8.6 (3 TC).")
    assert len(ans_single.tool_outputs) == 1
    exec0 = ans_single.tool_outputs[0]
    assert isinstance(exec0, ToolExecution)
    assert exec0.name == "compute_gpa"
    assert exec0.arguments == raw_args
    assert exec0.output["gpa4"] == pytest.approx(3.80)
    # Defensive copy: mutating recorded arguments must not mutate original caller dict
    exec0.arguments["extra"] = "mutated"
    assert "extra" not in raw_args

    # 2. Multi-round: round 1 errors, round 2 self-corrects with valid call
    multi_llm = _ScriptedLLM(
        [
            LLMResponse(
                text="",
                tool_calls=[ToolCall(name="check_scholarship", arguments={"gpa4": 9.9})],
                latency_s=0.01,
                input_tokens=10,
                output_tokens=10,
                model="fake/tool-llm",
            ),
            LLMResponse(
                text="",
                tool_calls=[
                    ToolCall(
                        name="check_scholarship",
                        arguments={"gpa4": 3.5, "conduct_score": 85, "semester_credits": 15},
                    )
                ],
                latency_s=0.01,
                input_tokens=10,
                output_tokens=10,
                model="fake/tool-llm",
            ),
            LLMResponse(
                text="Đủ điều kiện học bổng loại Giỏi [1].",
                tool_calls=[],
                latency_s=0.01,
                input_tokens=10,
                output_tokens=10,
                model="fake/tool-llm",
            ),
        ]
    )
    pipe_multi = RagPipeline(
        retriever=_StubRetriever([_sample_chunk()]),
        llm=multi_llm,
        min_score=0.05,
        rules=_synthetic_rules(),
    )
    ans_multi = pipe_multi.answer("Xét học bổng GPA 3.5 ĐRL 85 15 TC.")
    assert len(ans_multi.tool_outputs) == 2
    assert "error" in ans_multi.tool_outputs[0].output
    assert ans_multi.tool_outputs[1].output["tier"] == "Giỏi"

    # 3. Exhausted max_tool_rounds fallback still preserves all recorded tool_outputs
    loop_resp = LLMResponse(
        text="",
        tool_calls=[
            ToolCall(
                name="check_scholarship",
                arguments={"gpa4": 3.5, "conduct_score": 85, "semester_credits": 15},
            )
        ],
        latency_s=0.01,
        input_tokens=10,
        output_tokens=10,
        model="fake/tool-llm",
    )
    exhaust_llm = _ScriptedLLM(
        [
            loop_resp,
            loop_resp,
            loop_resp,
            LLMResponse(
                text="Kết quả cuối: Giỏi [1].",
                tool_calls=[],
                latency_s=0.01,
                input_tokens=10,
                output_tokens=10,
                model="fake/tool-llm",
            ),
        ]
    )
    pipe_exhaust = RagPipeline(
        retriever=_StubRetriever([_sample_chunk()]),
        llm=exhaust_llm,
        min_score=0.05,
        rules=_synthetic_rules(),
    )
    ans_exhaust = pipe_exhaust.answer("Xét học bổng giúp em.")
    assert len(ans_exhaust.tool_outputs) == 3
    assert all(t.output["tier"] == "Giỏi" for t in ans_exhaust.tool_outputs)

    # 4. stream_answer() populates tool_outputs on calc turns and [] on non-tool turns
    stream_llm = _ScriptedLLM(
        [
            LLMResponse(
                text="",
                tool_calls=[
                    ToolCall(
                        name="check_scholarship",
                        arguments={"gpa4": 3.5, "conduct_score": 85, "semester_credits": 15},
                    )
                ],
                latency_s=0.01,
                input_tokens=10,
                output_tokens=10,
                model="fake/tool-llm",
            ),
            LLMResponse(
                text="Đủ điều kiện loại Giỏi [1].",
                tool_calls=[],
                latency_s=0.01,
                input_tokens=10,
                output_tokens=10,
                model="fake/tool-llm",
            ),
        ]
    )
    pipe_stream = RagPipeline(
        retriever=_StubRetriever([_sample_chunk()]),
        llm=stream_llm,
        min_score=0.05,
        rules=_synthetic_rules(),
    )
    events = list(
        pipe_stream.stream_answer("Tính học bổng với GPA 3.5, ĐRL 85, 15 tín chỉ.")
    )
    done_calc = dict(events)["done"]
    assert len(done_calc.tool_outputs) == 1
    assert done_calc.tool_outputs[0].name == "check_scholarship"

    no_tool_llm = _ScriptedLLM(
        [
            LLMResponse(
                text="Quy định tại Điều 9 [1].",
                tool_calls=[],
                latency_s=0.01,
                input_tokens=10,
                output_tokens=10,
                model="fake/tool-llm",
            )
        ]
    )
    pipe_no_tool = RagPipeline(
        retriever=_StubRetriever([_sample_chunk()]),
        llm=no_tool_llm,
        min_score=0.05,
        rules=_synthetic_rules(),
    )
    assert pipe_no_tool.answer("Quy chế quy đổi điểm?").tool_outputs == []


def test_tool_execution_deep_copies_nested_arguments_and_output() -> None:
    nested_courses = [{"name": "Giải tích", "credits": 3, "score10": 8.6}]
    call = ToolCall(name="compute_gpa", arguments={"courses": nested_courses})
    llm = _ScriptedLLM(
        [
            LLMResponse(
                text="",
                tool_calls=[call],
                latency_s=0.01,
                input_tokens=10,
                output_tokens=10,
                model="fake/tool-llm",
            ),
            LLMResponse(
                text="GPA 3.80 [1].",
                tool_calls=[],
                latency_s=0.01,
                input_tokens=10,
                output_tokens=10,
                model="fake/tool-llm",
            ),
        ]
    )
    pipe = RagPipeline(
        retriever=_StubRetriever([_sample_chunk()]),
        llm=llm,
        min_score=0.05,
        rules=_synthetic_rules(),
    )
    ans = pipe.answer("Tính GPA môn Giải tích 3 TC 8.6")
    ans.tool_outputs[0].arguments["courses"][0]["credits"] = 99
    ans.tool_outputs[0].output["breakdown"][0]["letter"] = "Z"
    assert call.arguments["courses"][0]["credits"] == 3
    assert nested_courses[0]["credits"] == 3
