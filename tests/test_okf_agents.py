"""OKF in the agents: summarizer chat agent and the "Summarizer + Critique" workflow (fake LLMs).

The workflow tests use a scripted fake model that calls okf_search and okf_read like Gemini
would; the tools run for real against knowledge/. The critique agent is the in-process A2A
server of test_summary_review_agent.
"""

import asyncio
from typing import Any, AsyncGenerator

from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types

from app.agent_repo.summary_review_agent import workflow as review
from app.agent_repo.summary_review_agent.prompt import REVIEW_SUMMARIZER_INSTRUCTION
from tests.test_summary_review_agent import FakeLlm, evaluation, run_review

PROTOCOL = "Protokoll Projektsitzung 3. Dezember: Go-Live wird auf den 15. März verschoben."


class ScriptedLlm(FakeLlm):
    """Plays a script: ("tool", args) emits a function call, a string emits the final text."""

    script: list[Any] = []

    async def generate_content_async(self, llm_request: LlmRequest, stream: bool = False) -> AsyncGenerator[LlmResponse, None]:
        self.requests.append(llm_request)
        step = self.script.pop(0)
        if isinstance(step, tuple):
            part = types.Part(function_call=types.FunctionCall(name=step[0], args=step[1]))
        else:
            part = types.Part(text=step)
        yield LlmResponse(content=types.Content(role="model", parts=[part]))

    def function_responses(self, index: int) -> dict[str, dict]:
        return {
            part.function_response.name: part.function_response.response
            for content in self.requests[index].contents
            for part in content.parts or []
            if part.function_response
        }


def scripted(*steps: Any) -> ScriptedLlm:
    return ScriptedLlm(answers=["unused"], requests=[], script=list(steps))


def test_round_one_reads_the_guideline_and_revisions_get_it_without_tools():
    summarizer = scripted(
        ("okf_search", {"query": "Meeting-Protokoll", "doc_type": "Guideline"}),
        ("okf_read", {"doc_id": "guidelines/meeting-minutes"}),
        "- Go-Live am 15. März.",
        "- Go-Live auf den 15. März verschoben.",
    )
    critiques = [evaluation(6, 8, "revise", "Say that it was postponed."), evaluation(8, 9, "accept")]
    result = asyncio.run(run_review(PROTOCOL, [], critiques, summarizer=summarizer))
    state = result["state"]

    # Round 1: search -> read -> text, each tool result goes back to the model.
    assert len(summarizer.requests) == 4
    search = summarizer.function_responses(1)["okf_search"]
    assert search["status"] == "ok" and search["results"][0]["doc_id"] == "guidelines/meeting-minutes"
    read = summarizer.function_responses(2)["okf_read"]
    assert read["status"] == "ok" and read["source"]["doc_id"] == "guidelines/meeting-minutes"

    # record keeps what was read; round 2 gets it in the request and is told not to call tools.
    assert [g["doc_id"] for g in state["review_guidelines"]] == ["guidelines/meeting-minutes"]
    assert state["review_guidelines"][0]["content"] == read["content"]
    revision = summarizer.texts(3)
    assert '<GUIDELINE doc_id="guidelines/meeting-minutes">' in revision
    assert "do not call any tool" in revision

    # The critique agent sees original and summary only, never the guideline or its ID.
    for index in range(len(result["critic"].requests)):
        assert "guidelines/" not in result["critic"].texts(index)
        assert "Wissensbasis" not in result["critic"].texts(index)

    # The chat answer names the guideline in the evaluation block, not in the summary.
    summary, evaluation_block = result["answer"].split("\n---\n")
    assert "guidelines/" not in summary
    assert "Wissensbasis: guidelines/meeting-minutes (2026-12-06 draft)" in evaluation_block


def test_without_a_matching_guideline_revisions_are_told_none_applies():
    summarizer = scripted("Go-Live verschoben.", "Go-Live auf den 15. März verschoben.")
    critiques = [evaluation(6, 8, "revise"), evaluation(8, 9, "accept")]
    result = asyncio.run(run_review(PROTOCOL, [], critiques, summarizer=summarizer))

    assert result["state"]["review_guidelines"] == []
    assert "No team guideline applies" in summarizer.texts(1)
    assert "Wissensbasis" not in result["answer"]


def test_failed_reads_are_not_recorded_as_guidelines():
    summarizer = scripted(("okf_read", {"doc_id": "guidelines/does-not-exist"}), "Go-Live verschoben.")
    result = asyncio.run(run_review(PROTOCOL, [], [evaluation(8, 9, "accept")], summarizer=summarizer))

    assert summarizer.function_responses(1)["okf_read"]["status"] == "error"
    assert result["state"]["review_guidelines"] == []


def test_knowledge_line_is_localized_and_shown_when_not_evaluated():
    guidelines = [{"doc_id": "guidelines/scientific-paper", "version": "2026-12-06 draft"}]
    best = {"round": 1, "summary": "S", "evaluation": None}

    assert review.render_answer(best, [], "not_evaluated", "de", guidelines).endswith(
        "Wissensbasis: guidelines/scientific-paper (2026-12-06 draft)"
    )
    for language, label in {"en": "Knowledge base", "fr": "Base de connaissances", "ja": "ナレッジベース"}.items():
        assert f"{label}: guidelines/scientific-paper" in review.render_answer(best, [], "not_evaluated", language, guidelines)
    assert "Wissensbasis" not in review.render_answer(best, [], "not_evaluated", "de", [])


def test_review_summarizer_instruction_explains_the_knowledge_tools():
    assert "okf_search" in REVIEW_SUMMARIZER_INSTRUCTION and "okf_read" in REVIEW_SUMMARIZER_INSTRUCTION
    assert "Never mention the guideline" in REVIEW_SUMMARIZER_INSTRUCTION
    assert "{" not in REVIEW_SUMMARIZER_INSTRUCTION  # ADK state placeholders


def test_chat_summarizer_has_the_full_toolset_and_the_okf_section():
    from app.agent_repo.summaryzer_agent.agent import summaryzer_agent
    from app.agent_repo.summaryzer_agent.prompt import KNOWLEDGE_EXTENSION, SUMMARYZER_INSTRUCTION

    names = [tool.name for tool in asyncio.run(summaryzer_agent.canonical_tools())]
    assert {"okf_overview", "okf_search", "okf_read", "okf_related"} <= set(names)
    assert "# Wissensbasis (OKF)" in SUMMARYZER_INSTRUCTION
    assert "{" not in KNOWLEDGE_EXTENSION and "}" not in KNOWLEDGE_EXTENSION
    assert "Wissensbasis: " in KNOWLEDGE_EXTENSION  # citation line with doc_ids
