"""Multilingual chat messages: display translation of agent texts (category B).

No LLM and no weather API: agents are ``FakeRunner``, the translator is ``FakeTranslator``
(prefixes every text with the target language, or breaks it on purpose), weather data are
SIMULATED. Test numbers refer to the change request "Mehrsprachige Chatnachrichten".
The browser side (re-rendering, badge, cache in the page) is in tests/test_i18n_browser.py.
"""

import asyncio
import json
import logging

import pytest

from app.weather_risk import translation
from app.weather_risk.state import WeatherRiskWorkflowState
from tests.test_i18n import MESSAGES, run
from tests.test_weather_risk_chat_view import STREAM, TEAM, client, decide, outcome, sse  # noqa: F401 (fixture)
from tests.test_weather_risk_team import FAKE_TEXTS


class FakeTranslator:
    """Bundled fake translation. mode: ok | code | number | fail | missing."""

    def __init__(self, mode="ok"):
        self.mode = mode
        self.calls: list[dict] = []

    async def __call__(self, payload, model):
        self.calls.append(payload)
        if self.mode == "fail":
            raise ConnectionError("translator down: secret-key-123")
        items = [{"key": i["key"], "text": f"[{payload['target_language'][:2]}] {i['text']}"} for i in payload["items"]]
        if self.mode == "code":  # the "translation" weakens SEVERE to HIGH
            for item in items:
                if "SEVERE" in item["text"]:
                    item["text"] = item["text"].replace("SEVERE", "HIGH")
                    break
        if self.mode == "number":
            items[0]["text"] += " 42"
        if self.mode == "missing":
            items.pop()
        return translation.TranslationOutput.model_validate({"items": items})


@pytest.fixture
def translator(monkeypatch):
    fake = FakeTranslator()
    monkeypatch.setattr(translation, "run_translator", fake)
    for name in ("CHAT_TRANSLATION_ENABLED", "CHAT_TRANSLATION_MODEL", "CHAT_TRANSLATION_MAX_RETRIES"):
        monkeypatch.delenv(name, raising=False)
    return fake


def waiting_run(client, language="de", scenario="storm_severe"):
    events = sse(client.post(STREAM, json={
        "place": "Bern", "data_source": "simulated", "scenario": scenario, "output_language": language}))
    return outcome(events)


def translate(client, workflow_id, target):
    return client.post(f"{TEAM}/{workflow_id}/translations", json={"target_language": target})


def stored(client, workflow_id) -> WeatherRiskWorkflowState:
    return WeatherRiskWorkflowState.model_validate(client.get(f"{TEAM}/{workflow_id}").json())


# ---- which texts are category B -----------------------------------------------------------------


def test_agent_texts_are_only_agent_free_texts_never_user_input_or_codes():
    state, events, _ = run("storm_severe", "de", place="Bern")
    texts = translation.agent_texts(state, 2)
    assert texts["outcome.summary"] == FAKE_TEXTS["de"][0]
    assert any(key.startswith("step.devils_advocate.") for key in texts)
    assert any(key.startswith("outcome.measures.") for key in texts)
    # no code step (input validation, routing, gates) and no user input
    assert not any(key.startswith(("step.input_validation", "step.risk_router", "step.fetch_weather")) for key in texts)
    assert "Bern" not in texts.values()
    # a code-fallback summary is not an agent text
    state.final_summary_source = "CODE_FALLBACK"
    assert "outcome.summary" not in translation.agent_texts(state, 2)


# ---- 3, 4: bundled once, then from the cache; the original language needs no call -------------------


def test_3_switch_de_to_fr_translates_once_bundled_then_from_cache(client, translator):  # noqa: F811
    result = waiting_run(client)
    response = translate(client, result.workflow_id, "fr")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "TRANSLATED" and body["source_language"] == "de" and not body["cached"]
    assert len(translator.calls) == 1  # ONE call for all agent texts of the workflow
    sent = {item["key"] for item in translator.calls[0]["items"]}
    assert sent == set(body["texts"]) and len(sent) > 10
    assert body["texts"]["outcome.summary"] == "[Fr] " + FAKE_TEXTS["de"][0]
    again = translate(client, result.workflow_id, "fr").json()
    assert again["cached"] and again["texts"] == body["texts"] and len(translator.calls) == 1
    # stored per language: original (de) + translation (fr), en/ja not yet translated
    texts = client.get(f"{TEAM}/{result.workflow_id}/texts").json()
    assert texts["outcome.summary"] == {
        "de": FAKE_TEXTS["de"][0], "en": None, "fr": "[Fr] " + FAKE_TEXTS["de"][0], "ja": None}


def test_4_back_to_the_original_language_needs_no_translation_call(client, translator):  # noqa: F811
    result = waiting_run(client)
    body = translate(client, result.workflow_id, "de").json()
    assert body["status"] == "ORIGINAL" and body["texts"] == {} and translator.calls == []


# ---- 5, 6: rejected or unavailable translations ----------------------------------------------------


@pytest.mark.parametrize("mode,problem", [
    ("code", "CODES_CHANGED"), ("number", "NUMBERS_CHANGED"), ("missing", "KEYS_CHANGED"),
])
def test_5_translation_that_changes_codes_or_numbers_is_rejected(client, translator, mode, problem, caplog):  # noqa: F811
    translator.mode = mode
    result = waiting_run(client)
    with caplog.at_level(logging.INFO):
        body = translate(client, result.workflow_id, "fr").json()
    assert body["status"] == "REJECTED" and body["texts"] == {}  # the browser shows the original
    assert len(translator.calls) == 2  # 1 retry (CHAT_TRANSLATION_MAX_RETRIES=1)
    state = stored(client, result.workflow_id)
    assert state.translations["fr"].status == "REJECTED" and problem in state.translations["fr"].problems
    entry = [a for a in state.audit if a.category == "TRANSLATION"][-1]
    assert "Status=REJECTED" in entry.detail and problem in entry.detail
    assert translate(client, result.workflow_id, "fr").json()["cached"]  # no new call for the same language
    assert len(translator.calls) == 2
    assert FAKE_TEXTS["de"][0] not in caplog.text  # logs carry no free text


def test_5_check_translation_rules():
    original = {"a": "STORM SEVERE: Böen bis 120 km/h, building_impact.", "b": "Unklar."}
    assert translation.check_translation(original, {
        "a": "STORM SEVERE : rafales jusqu'à 120 km/h, building_impact.", "b": "Incertain."}) == []
    assert translation.check_translation(original, {"a": "STORM HIGH: 120 km/h building_impact", "b": "x"}) == [
        "CODES_CHANGED"]
    assert translation.check_translation(original, {"a": "STORM SEVERE: 100 km/h building_impact", "b": "x"}) == [
        "NUMBERS_CHANGED"]
    assert "KEYS_CHANGED" in translation.check_translation(original, {"a": original["a"]})
    assert translation.check_translation({"a": "暴風 SEVERE、１２０ km/h"}, {"a": "Tempête SEVERE, 120 km/h"}) == []


def test_6_translator_unavailable_gives_original_and_no_crash(client, translator, caplog):  # noqa: F811
    translator.mode = "fail"
    result = waiting_run(client)
    response = translate(client, result.workflow_id, "ja")
    assert response.status_code == 200 and response.json()["status"] == "UNAVAILABLE"
    assert "secret-key-123" not in response.text and "secret-key-123" not in caplog.text
    state = stored(client, result.workflow_id)
    assert "ja" not in state.translations  # not cached: a later switch tries again
    assert any(a.category == "TRANSLATION" and "Status=UNAVAILABLE" in a.detail for a in state.audit)
    translator.mode = "ok"
    assert translate(client, result.workflow_id, "ja").json()["status"] == "TRANSLATED"


def test_disabled_translation_makes_no_call(client, translator, monkeypatch):  # noqa: F811
    monkeypatch.setenv("CHAT_TRANSLATION_ENABLED", "false")
    result = waiting_run(client)
    assert translate(client, result.workflow_id, "en").json()["status"] == "DISABLED"
    assert translator.calls == []


def test_translation_settings_from_environment(monkeypatch):
    monkeypatch.setenv("CHAT_TRANSLATION_MODEL", "small-fast-model")
    monkeypatch.setenv("CHAT_TRANSLATION_TIMEOUT_SECONDS", "5")
    monkeypatch.setenv("CHAT_TRANSLATION_MAX_RETRIES", "0")
    settings = translation.load_translation_settings()
    assert (settings.enabled, settings.model, settings.timeout_seconds, settings.max_retries) == (
        True, "small-fast-model", 5.0, 0)
    monkeypatch.setenv("CHAT_TRANSLATION_ENABLED", "maybe")
    with pytest.raises(ValueError):
        translation.load_translation_settings()


def test_translation_timeout_counts_as_unavailable():
    async def slow(payload, model):
        await asyncio.sleep(5)

    service = translation.TranslationService(
        translation.TranslationSettings(model="m", timeout_seconds=0.05, max_retries=0), slow)
    result = asyncio.run(service.translate_agent_result({"a": "Text"}, "de", "fr"))
    assert result.status == "UNAVAILABLE" and result.attempts == 1


# ---- 7, 8, 10: user input, the workflow and the audit trail stay unchanged ------------------------------


def test_7_comment_is_not_translated_and_stores_the_ui_language(client, translator):  # noqa: F811
    result = waiting_run(client)
    translate(client, result.workflow_id, "fr")
    state = stored(client, result.workflow_id)  # translation changed the version
    response = client.post(f"{TEAM}/{result.workflow_id}/approval", json={
        "action": "APPROVE", "expected_version": state.version, "comment": "Lage beobachten.", "ui_language": "fr"})
    assert response.status_code == 200
    decision = response.json()["human_decisions"][0]
    assert decision["comment"] == "Lage beobachten." and decision["ui_language"] == "fr"
    audit = [a for a in response.json()["audit"] if a["action"] == "human_decision"][0]
    assert "Kommentar=Lage beobachten." in audit["detail"] and "ui_language=fr" in audit["detail"]
    finished = client.get(f"{TEAM}/{result.workflow_id}/events").json()[-1]["outcome"]
    assert finished["decisions"][0] == {
        "action": "APPROVE", "time": decision["time"], "comment": "Lage beobachten.", "ui_language": "fr"}
    # the user's place is shown as typed and is never part of a translation
    assert all("Bern" != item["text"] for item in translator.calls[0]["items"])


def test_8_translation_changes_no_code_routing_or_decision(client, translator):  # noqa: F811
    result = waiting_run(client)
    before = client.get(f"{TEAM}/{result.workflow_id}/events").json()
    translate(client, result.workflow_id, "ja")
    after = client.get(f"{TEAM}/{result.workflow_id}/events").json()

    def shape(events):
        return [(e["event"], e.get("step_id"), e.get("status"), json.dumps(e.get("summary")),
                 json.dumps(e.get("message")), e.get("text")) for e in events]

    assert shape(after) == shape(before)  # identical, also the original agent texts
    for key in ("workflow_status", "overall_level", "devils_advocate_verdict", "human_approval_required",
                "summary", "measures", "unknowns"):
        assert after[-1]["outcome"][key] == before[-1]["outcome"][key]
    assert after[-1]["outcome"]["version"] == before[-1]["outcome"]["version"] + 1


def test_8_no_translation_while_the_workflow_runs(client, translator, monkeypatch):  # noqa: F811
    result = waiting_run(client)
    from app.weather_risk import storage

    state = stored(client, result.workflow_id)
    state.workflow_status = "RUNNING"
    state.version += 1
    storage.configured_store().update(state.model_dump(mode="json"), state.version - 1)
    response = translate(client, result.workflow_id, "fr")
    assert response.status_code == 409 and response.json()["detail"]["code"] == "WORKFLOW_RUNNING"
    assert translator.calls == []


def test_10_audit_trail_keeps_originals_and_records_translations(client, translator):  # noqa: F811
    result = waiting_run(client, language="ja")
    translate(client, result.workflow_id, "de")
    state = stored(client, result.workflow_id)
    assert state.request.output_language == "ja"
    assert state.final_summary.summary == FAKE_TEXTS["ja"][0]  # original, unchanged
    assert state.translations["de"].texts["outcome.summary"] == "[De] " + FAKE_TEXTS["ja"][0]
    started = [a for a in state.audit if a.action == "workflow:started"][0]
    assert started.detail.endswith("output_language=ja")
    entry = [a for a in state.audit if a.category == "TRANSLATION"][0]
    assert entry.action == "translation:ja->de" and entry.time
    for part in ("Status=TRANSLATED", "Quelle=ja", "Ziel=de", "Modell=", "Validierung=OK", "Originaltexte unverändert"):
        assert part in entry.detail


# ---- 1: every chat message key exists in all four languages ---------------------------------------------


def test_1_new_chat_message_keys_exist_in_all_languages():
    keys = ["translation.pending", "translation.after_finish", "translation.unavailable", "translation.rejected",
            "translation.show_original", "translation.show_translation", "approval.confirmed",
            "approval.confirmed_comment", "chat.server_error", "errors.WORKFLOW_RUNNING"]
    keys += [f"translation.from.{language}" for language in ("de", "en", "fr", "ja")]
    for language in ("de", "en", "fr", "ja"):
        for key in keys:
            assert key in MESSAGES[language], (language, key)
    assert [MESSAGES[lang]["translation.from.de"] for lang in ("de", "en", "fr", "ja")] == [
        "Übersetzt aus Deutsch", "Translated from German", "Traduit de l'allemand", "ドイツ語から翻訳"]


# ---- LLM chat answers (Welcome / Summarizer agents) -------------------------------------------------------


def test_chat_agents_get_the_response_language_of_the_ui():
    from app.handlers.ws_connection_handler import RESPONSE_LANGUAGE_HINTS, with_language_hint

    assert set(RESPONSE_LANGUAGE_HINTS) == {"de", "en", "fr", "ja"}
    assert with_language_hint("Hello!", "ja").endswith(RESPONSE_LANGUAGE_HINTS["ja"])
    assert with_language_hint("Hello!", "es") == "Hello!" and with_language_hint("Hello!", None) == "Hello!"
    assert with_language_hint("", "de") == ""


def test_chat_answers_are_translated_in_one_bundled_call(client, translator):  # noqa: F811
    items = [
        {"id": "m0", "text": "Hello! I can help with **2** steps of the `README`.", "source_language": "en"},
        {"id": "m1", "text": "Summary: the text has 3 parts.", "source_language": "en"},
        {"id": "m2", "text": "Bonjour !", "source_language": "fr"},
        {"id": "m3", "text": "こんにちは", "source_language": "ja"},
    ]
    response = client.post("/api/v1/chat/translations", json={"target_language": "ja", "items": items})
    assert response.status_code == 200
    results = response.json()["results"]
    assert results["m0"] == {"status": "TRANSLATED", "text": "[Ja] " + items[0]["text"]}
    assert results["m2"]["status"] == "TRANSLATED"
    assert results["m3"] == {"status": "ORIGINAL", "text": None}  # already Japanese: no call
    assert len(translator.calls) == 2  # one bundled call per source language (en, fr)
    assert {i["key"] for i in translator.calls[0]["items"]} == {"m0", "m1"}


def test_chat_answer_translation_is_checked_and_fails_safely(client, translator):  # noqa: F811
    item = {"id": "m0", "text": "There are 3 steps.", "source_language": "en"}
    translator.mode = "number"
    body = client.post("/api/v1/chat/translations", json={"target_language": "de", "items": [item]}).json()
    assert body["results"]["m0"] == {"status": "REJECTED", "text": None}
    translator.mode = "fail"
    response = client.post("/api/v1/chat/translations", json={"target_language": "de", "items": [item]})
    assert response.status_code == 200 and response.json()["results"]["m0"]["status"] == "UNAVAILABLE"
    assert "secret-key-123" not in response.text
    bad = client.post("/api/v1/chat/translations", json={"target_language": "es", "items": [item]})
    assert bad.status_code == 422
    too_many = [dict(item, id=f"m{i}") for i in range(41)]
    assert client.post("/api/v1/chat/translations", json={"target_language": "de", "items": too_many}).status_code == 422
