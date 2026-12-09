"""Multilingual UI (de / en / fr / ja): translation files, codes, output_language, places.

No LLM and no weather API are called: agents are replaced by ``FakeRunner`` (fixed texts in
all four languages) and every run uses SIMULATED weather data. The browser side (selector,
switching, persistence, browser language, formatting) is tested in tests/test_i18n_browser.py.
Test numbers refer to the i18n change request.
"""

import asyncio
import json
import re
import typing
from pathlib import Path

import pytest

from app.weather_risk import chat_events, team
from app.weather_risk.chat_events import STEP_NAMES, replay
from app.weather_risk.simulated import PLACE_ALIASES, SimulatedWeatherProvider, resolve_place
from app.weather_risk.state import RequestInfo
from tests.test_weather_risk_chat_view import STREAM, TEAM, client, outcome, sse  # noqa: F401 (fixture)
from tests.test_weather_risk_team import FAKE_TEXTS, SETTINGS, FakeRunner

ROOT = Path(__file__).resolve().parents[1]
LOCALES = ROOT / "app" / "ui" / "i18n" / "locales"
LANGUAGES = ("de", "en", "fr", "ja")
SCENARIOS = ("calm", "heat_moderate", "heat_high", "winter_storm", "storm_severe")


def load(language):
    return json.loads((LOCALES / f"{language}.json").read_text(encoding="utf-8"))


def flatten(node, prefix=""):
    if isinstance(node, dict):
        result = {}
        for key, value in node.items():
            result.update(flatten(value, f"{prefix}{key}."))
        return result
    return {prefix[:-1]: node}


MESSAGES = {language: flatten(load(language)) for language in LANGUAGES}


def run(scenario, language, place="Bern"):
    """One workflow run in-process; returns (state, events) as the browser would get them."""
    state = team.create_state(
        RequestInfo(place=place, provider="simulated", scenario=scenario, output_language=language), SETTINGS,
    )
    runner = FakeRunner()
    asyncio.run(team.analyze_team(state, SimulatedWeatherProvider(scenario), settings=SETTINGS, runner=runner))
    return state, replay(state, SETTINGS.max_reanalyses), runner


# ---- 1: identical keys in all four files ---------------------------------------------------------


def test_1_all_language_files_have_identical_keys_and_no_empty_values():
    keys = {language: set(messages) for language, messages in MESSAGES.items()}
    for language in LANGUAGES:
        assert keys[language] == keys["de"], (language, keys[language] ^ keys["de"])
        for key, value in MESSAGES[language].items():
            assert isinstance(value, str) and value.strip(), (language, key)
            # placeholders must be the same in every language
            assert set(re.findall(r"\{(\w+)\}", value)) == set(re.findall(r"\{(\w+)\}", MESSAGES["de"][key])), (
                language, key)
    assert len(keys["de"]) > 250


def test_language_names_are_endonyms_in_the_selector_and_translated_in_texts():
    script = (ROOT / "app" / "ui" / "js" / "i18n.js").read_text(encoding="utf-8")
    assert 'ENDONYMS = { de: "Deutsch", en: "English", fr: "Français", ja: "日本語" }' in script
    assert 'LOCALES = { de: "de-CH", en: "en-GB", fr: "fr-CH", ja: "ja-JP" }' in script
    assert 'TIME_ZONE = "Europe/Zurich"' in script
    assert MESSAGES["de"]["language.name.ja"] == "Japanisch" and MESSAGES["ja"]["language.name.de"] == "ドイツ語"


# ---- 8: agent naming per language ------------------------------------------------------------------


def test_8_agent_naming_follows_the_language_pattern_and_names_stay_english():
    assert MESSAGES["de"]["agent.pattern"] == "{name} KI-Agent"
    assert MESSAGES["en"]["agent.pattern"] == "{name} AI Agent"
    assert MESSAGES["fr"]["agent.pattern"] == "Agent IA {name}"
    assert MESSAGES["ja"]["agent.pattern"] == "{name} AIエージェント"
    assert [MESSAGES[lang]["workflow.code_suffix"] for lang in LANGUAGES] == ["(Code)", "(Code)", "(code)", "(コード)"]
    # the server sends only the English base name; no language-specific suffix is stored
    for name in STEP_NAMES.values():
        assert name.isascii() and "KI-Agent" not in name and "Agent IA" not in name


# ---- 9: codes stay English, only the display is mapped --------------------------------------------


def _literal(alias):
    return set(typing.get_args(alias))


@pytest.mark.parametrize("domain,codes", [
    ("status", _literal(chat_events.NodeStatus)),
    ("workflowStatus", _literal(chat_events.WorkflowStatus)),
    ("errorKind", _literal(chat_events.ErrorKind)),
    ("dataStatus", _literal(chat_events.StatementKind)),
    ("risk", {"LOW", "MODERATE", "HIGH", "SEVERE", "UNKNOWN"}),
    ("verdict", {"ACTION_JUSTIFIED", "MONITOR_SITUATION", "MORE_DATA_REQUIRED", "NO_ACTION_REQUIRED"}),
    ("decision", {"APPROVE", "REJECT", "REQUEST_REANALYSIS"}),
])
def test_9_every_code_has_a_display_label_in_every_language(domain, codes):
    for language in LANGUAGES:
        for code in codes:
            assert f"{domain}.{code}" in MESSAGES[language], (language, domain, code)
    # e.g. HIGH → Hoch / High / Élevé / 高, SKIPPED → Übersprungen / Skipped / Ignoré / スキップ
    if domain == "risk":
        assert [MESSAGES[lang]["risk.HIGH"] for lang in LANGUAGES] == ["Hoch", "High", "Élevé", "高"]
    if domain == "status":
        assert [MESSAGES[lang]["status.SKIPPED"] for lang in LANGUAGES] == ["Übersprungen", "Skipped", "Ignoré", "スキップ"]


def test_9_every_message_code_the_server_sends_has_a_translation():
    seen = set()

    def collect(message):
        if message is not None:
            seen.add(message.code)

    for scenario in SCENARIOS:
        state, events, _ = run(scenario, "de")
        for event in events:
            collect(event.summary)
            collect(event.message)
            if event.result:
                collect(event.result.reasoning)
                collect(event.result.data_source)
            if event.error:
                seen.add(event.error.fallback)
            if event.outcome:
                collect(event.outcome.approval)
    for fallback in chat_events.FALLBACKS.values():
        seen.add(fallback)
    seen.add(chat_events.NO_FALLBACK)
    # message codes in the source code (also the ones of rarely used branches)
    source = (ROOT / "app" / "weather_risk" / "chat_events.py").read_text(encoding="utf-8")
    seen |= set(re.findall(r'"((?:summary|reasoning|source|message|approval|fallback)\.[a-z_]+)"', source))
    router = (ROOT / "app" / "api" / "v1" / "weather_risk_router.py").read_text(encoding="utf-8")
    error_codes = {
        code for line in router.splitlines() if "api_error(" in line or "ValueError(" in line
        for code in re.findall(r'"([A-Z][A-Z_]{4,})"', line)
    }
    seen |= {f"errors.{code}" for code in error_codes}
    assert len(error_codes) >= 8, error_codes
    for language in LANGUAGES:
        missing = sorted(code for code in seen if code not in MESSAGES[language])
        assert not missing, (language, missing)


def test_9_audit_trail_and_codes_are_identical_in_every_language():
    reference = None
    for language in LANGUAGES:
        state, events, _ = run("storm_severe", language)
        audit = [(a.category, a.action, re.sub(r"Dauer=\d+ ms", "", a.detail)) for a in state.audit]
        started = audit[0][2]
        assert started.endswith(f"output_language={language}")
        audit[0] = audit[0][:2] + (started.rsplit(";", 1)[0],)
        for _, _, detail in audit:
            assert not re.search(r"[぀-ヿ一-鿿]", detail), detail  # no translated text
        final = events[-1].outcome
        assert final.overall_level == "SEVERE" and final.workflow_status == "WAITING_FOR_HUMAN_APPROVAL"
        assert final.devils_advocate_verdict == "MONITOR_SITUATION" and final.output_language == language
        if reference is None:
            reference = audit
        assert audit == reference, language


# ---- 6: output_language reaches the workflow and the agents ------------------------------------------


@pytest.mark.parametrize("language", LANGUAGES)
def test_6_workflow_receives_output_language_and_agents_answer_in_it(language):
    state, events, runner = run("storm_severe", language)
    assert state.request.output_language == language
    assert runner.payloads and all(p["output_language"] == language for p in runner.payloads.values())
    summary, unknown = FAKE_TEXTS[language]
    final = events[-1].outcome
    assert final.summary == summary and final.summary_source == "AGENT"
    assert unknown in final.unknowns
    assert events[0].output_language == language
    devil = [e for e in events if e.step_id == "devils_advocate" and e.status == "COMPLETED"][-1]
    assert devil.text == summary  # free text in the run's language, codes stay English
    assert devil.summary.params["verdict"] == "MONITOR_SITUATION"


def test_6_prompts_tell_the_agents_to_write_free_text_in_output_language():
    from app.weather_risk import agents

    assert "output_language" in agents._LANGUAGE_RULE
    assert "Antworte auf Deutsch" not in agents._PREAMBLE


def test_6_stream_takes_output_language_and_rejects_unsupported_ones(client):  # noqa: F811
    events = sse(client.post(STREAM, json={
        "place": "Bern", "data_source": "simulated", "scenario": "calm", "output_language": "fr"}))
    assert events[0].output_language == "fr" and outcome(events).output_language == "fr"
    assert all(p["output_language"] == "fr" for p in client.runner.payloads.values())
    bad = client.post(STREAM, json={"place": "Bern", "data_source": "simulated", "output_language": "es"})
    assert bad.status_code == 422
    default = sse(client.post(STREAM, json={"place": "Bern", "data_source": "simulated", "scenario": "calm"}))
    assert default[0].output_language == "de"


def test_6_japanese_and_french_free_texts_pass_the_output_validation():
    from app.weather_risk.outputs import _INVENTED_NUMBERS

    def contains_invented_numbers(text):
        return bool(_INVENTED_NUMBERS.search(text))

    assert not contains_invented_numbers("保険のエクスポージャーは不明です。")
    assert contains_invented_numbers("損害は5000円です。")
    assert contains_invented_numbers("environ 30 pour cent des bâtiments")
    assert contains_invented_numbers("about 40 percent of buildings")


# ---- 7: routing is identical across languages -------------------------------------------------------


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_7_routing_and_statuses_are_identical_in_every_language(scenario):
    def shape(events):
        return [
            (e.event, e.step_id, e.status, e.summary.code if e.summary else None,
             json.dumps(e.message.params, sort_keys=True) if e.message and e.event == "ROUTING_DECISION" else None)
            for e in events
        ]

    reference = shape(run(scenario, "de")[1])
    for language in ("en", "fr", "ja"):
        assert shape(run(scenario, language)[1]) == reference, (scenario, language)


# ---- 10: place names in every language ----------------------------------------------------------------


@pytest.mark.parametrize("place,key", [
    ("Bern", "bern"), ("Berne", "bern"), ("ベルン", "bern"), ("  bern ", "bern"),
    ("Genf", "genf"), ("Geneva", "genf"), ("Genève", "genf"), ("geneve", "genf"), ("ジュネーブ", "genf"),
    ("Zürich", "zurich"), ("Zurich", "zurich"), ("チューリッヒ", "zurich"), ("Davos", "davos"),
    ("Atlantis", None),
])
def test_10_place_variants_are_recognised(place, key):
    assert resolve_place(place) == key


def test_10_aliases_cover_all_four_languages():
    assert {"Genf", "Geneva", "Genève", "ジュネーブ"} <= set(PLACE_ALIASES["genf"])
    assert {"Bern", "Berne", "ベルン"} <= set(PLACE_ALIASES["bern"])


@pytest.mark.parametrize("place", ["Berne", "ベルン", "Geneva", "Genève", "ジュネーブ"])
def test_10_place_variant_starts_the_workflow(client, place):  # noqa: F811
    events = sse(client.post(STREAM, json={"place": place, "data_source": "simulated", "scenario": "calm"}))
    assert events[0].event == "WORKFLOW_STARTED" and outcome(events).workflow_status == "COMPLETED"


def test_10_unknown_place_gives_a_code_and_starts_no_workflow(client, monkeypatch):  # noqa: F811
    created = []
    monkeypatch.setattr(team, "create_state", lambda *args, **kwargs: created.append(args))
    response = client.post(STREAM, json={"place": "Atlantis", "data_source": "simulated", "scenario": "calm"})
    assert response.status_code == 422
    assert response.json()["detail"] == {"code": "LOCATION_NOT_FOUND", "params": {"place": "Atlantis"}}
    assert created == [] and client.runner.calls == []
    for language in LANGUAGES:
        assert "{place}" in MESSAGES[language]["errors.LOCATION_NOT_FOUND"]


def test_backend_errors_are_codes_not_texts(client):  # noqa: F811
    missing = client.get(f"{TEAM}/0f8fad5b-d9cb-469f-a165-70867728950e/events")
    assert missing.status_code == 404 and missing.json()["detail"] == {"code": "WORKFLOW_NOT_FOUND", "params": {}}


# ---- agent profiles (role, tasks, authority, responsibility) in the step cards ------------------


def test_every_ai_agent_has_a_complete_role_profile_in_all_languages():
    from app.weather_risk.state import AGENT_NODES

    for language in LANGUAGES:
        messages = MESSAGES[language]
        for name in ("title", "heading.role", "heading.tasks", "heading.competencies",
                     "heading.responsibility", "may", "may_not", "footer"):
            assert messages.get(f"agent_role.{name}"), (language, name)
        for agent in AGENT_NODES:
            prefix = f"agent_role.agents.{agent}."
            for field in ("role", "tasks.1", "may", "may_not", "responsibility"):
                assert messages.get(prefix + field), (language, agent, field)
    assert set(load("de")["agent_role"]["agents"]) == set(AGENT_NODES)


def test_ui_maps_every_agent_step_to_its_profile():
    from app.weather_risk.state import AGENT_NODES

    script = (ROOT / "app" / "ui" / "js" / "weather_risk_chat.js").read_text(encoding="utf-8")
    block = re.search(r"const STEP_AGENT = \{(.*?)\};", script, re.S).group(1)
    mapping = dict(re.findall(r"(\w+): \"(\w+)\"", block))
    assert mapping == {node: agent for agent, node in AGENT_NODES.items()}
