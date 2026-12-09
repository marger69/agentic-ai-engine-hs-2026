"""Multilingual UI in a real browser: selector, switching, persistence, browser language, formatting.

Runs the FastAPI app (agents replaced by ``FakeRunner``, SIMULATED weather data – no LLM, no
weather API) in a background thread and drives headless Microsoft Edge / Chrome over the Chrome
DevTools Protocol. Skipped when no such browser is installed. Test numbers refer to the i18n
change request (2, 3, 4, 5, 6, 8, 9, 11).
"""

import json
import os
import shutil
import socket
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

import pytest

from app.weather_risk import team, translation
from tests.test_chat_translation import FakeTranslator
from tests.test_weather_risk_team import FAKE_TEXTS, FakeRunner

websockets_sync = pytest.importorskip("websockets.sync.client")
uvicorn = pytest.importorskip("uvicorn")

LOCALES = Path(__file__).resolve().parents[1] / "app" / "ui" / "i18n" / "locales"
CANDIDATES = [
    os.environ.get("I18N_TEST_BROWSER", ""),
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    shutil.which("msedge") or "", shutil.which("google-chrome") or "", shutil.which("chromium") or "",
]
BROWSER = next((path for path in CANDIDATES if path and Path(path).exists()), None)
pytestmark = pytest.mark.skipif(BROWSER is None, reason="no Edge/Chrome for the browser i18n tests")


def messages(language):
    return json.loads((LOCALES / f"{language}.json").read_text(encoding="utf-8"))


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    patch = pytest.MonkeyPatch()
    patch.setenv("WEATHER_RISK_SQLITE_PATH", str(tmp_path_factory.mktemp("i18n") / "ui.sqlite3"))
    for name in ("K_SERVICE", "WEATHER_RISK_STORE", "WEATHER_PROVIDER", "WEATHER_RISK_DEMO_TOKEN"):
        patch.delenv(name, raising=False)
    runner = FakeRunner()

    async def fake_run_agent(name, payload):
        return await runner(name, payload)

    patch.setattr(team, "run_agent", fake_run_agent)
    translator = FakeTranslator()
    patch.setattr(translation, "run_translator", translator)
    for name in ("CHAT_TRANSLATION_ENABLED", "CHAT_TRANSLATION_MAX_RETRIES"):
        patch.delenv(name, raising=False)
    from app.api.fastapi_app import create_app

    port = free_port()
    instance = uvicorn.Server(uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=instance.run, daemon=True)
    thread.start()
    for _ in range(100):
        if instance.started:
            break
        time.sleep(0.1)
    yield {"url": f"http://127.0.0.1:{port}", "runner": runner, "translator": translator}
    instance.should_exit = True
    thread.join(10)
    patch.undo()


class Browser:
    """A minimal CDP client: one headless browser and one page per test."""

    def __init__(self, profile, languages=None):
        self.port = free_port()
        self.process = subprocess.Popen(
            [BROWSER, "--headless=new", "--disable-gpu", "--no-first-run", f"--remote-debugging-port={self.port}",
             "--window-size=1300,900", f"--user-data-dir={profile}", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        page = None
        for _ in range(100):
            try:
                targets = json.load(urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json", timeout=2))
                page = next(t for t in targets if t["type"] == "page")
                break
            except Exception:
                time.sleep(0.2)
        assert page, "browser did not start"
        self.ws = websockets_sync.connect(page["webSocketDebuggerUrl"], max_size=None)
        self.counter = 0
        self.cdp("Page.enable")
        self.cdp("Runtime.enable")
        if languages:  # browser language as navigator.languages reports it
            self.cdp("Page.addScriptToEvaluateOnNewDocument", source=(
                "Object.defineProperty(navigator, 'languages', { get: () => %s });"
                "Object.defineProperty(navigator, 'language', { get: () => %s });"
            ) % (json.dumps(languages), json.dumps(languages[0])))

    def cdp(self, method, **params):
        self.counter += 1
        self.ws.send(json.dumps({"id": self.counter, "method": method, "params": params}))
        while True:
            message = json.loads(self.ws.recv(timeout=60))
            if message.get("id") == self.counter:
                return message.get("result", {})

    def js(self, expression):
        result = self.cdp("Runtime.evaluate", expression=expression, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in result:
            raise AssertionError(result["exceptionDetails"])
        return result.get("result", {}).get("value")

    def wait(self, expression, timeout=30):
        end = time.time() + timeout
        while time.time() < end:
            if self.js(expression):
                return True
            time.sleep(0.2)
        raise AssertionError(f"timeout waiting for {expression}")

    def open(self, url):
        self.cdp("Page.navigate", url=url)
        self.wait("typeof I18n !== 'undefined' && document.querySelector('.lang-button') !== null"
                  " && document.querySelectorAll('#agent-list li').length > 0")

    def key(self, key, code=None):
        for kind in ("keyDown", "keyUp"):
            self.cdp("Input.dispatchKeyEvent", type=kind, key=key, code=code or key,
                     windowsVirtualKeyCode={"ArrowDown": 40, "ArrowUp": 38, "Enter": 13, "End": 35,
                                            "Home": 36, "Escape": 27}.get(key, 0))

    def close(self):
        try:
            self.ws.close()
        finally:
            self.process.terminate()
            self.process.wait(10)


@pytest.fixture
def browser(tmp_path):
    instances = []

    def make(languages=None, profile="profile"):
        instance = Browser(tmp_path / profile, languages)
        instances.append(instance)
        return instance

    yield make
    for instance in instances:
        instance.close()


def run_place(page, place="Bern", scenario="calm"):
    page.js(f"document.getElementById('wr-source').value = 'simulated';"
            f"document.getElementById('wr-scenario').value = {json.dumps(scenario)}; true")
    page.js(f"document.getElementById('user-input').value = {json.dumps(place)}; sendMessage(); true")
    page.wait("!!document.querySelector('.wr-result, .wr-approval, .wr-note.wr-error')", 60)


def step_name(page, step_id):
    return page.js(f"document.querySelector('.wr-step[data-step=\"{step_id}\"] strong').innerText")


# ---- 2: the selector in the header ---------------------------------------------------------------


def test_2_header_selector_offers_four_endonyms_and_is_keyboard_accessible(server, browser):
    page = browser(["de-CH", "de"])
    page.open(server["url"] + "/")
    assert page.js("document.querySelector('header #lang-switcher .lang-button').innerText").strip() == "DE ▾"
    assert page.js("document.querySelector('.lang-button .lang-flag').dataset.flag") == "de"
    # every entry: flag (decorative, aria-hidden) + endonym
    assert page.js("[...document.querySelectorAll('.lang-menu [role=option] .lang-flag')].map(f => f.dataset.flag)") == [
        "de", "en", "fr", "ja"]
    assert page.js("[...document.querySelectorAll('.lang-flag')].every(f => f.getAttribute('aria-hidden') === 'true'"
                   " && f.querySelector('svg'))")
    assert page.js("[...document.querySelectorAll('.lang-menu [role=option]')].map(o => o.innerText.trim())") == [
        "Deutsch", "English", "Français", "日本語"]
    assert page.js("document.querySelector('.lang-button').getAttribute('aria-label')").startswith(
        messages("de")["language"]["label"])
    assert page.js("document.querySelector('.lang-button').getAttribute('aria-haspopup')") == "listbox"
    # top right: the selector is the rightmost element of the header
    assert page.js("(() => { const h = document.querySelector('header').getBoundingClientRect();"
                   " const s = document.getElementById('lang-switcher').getBoundingClientRect();"
                   " return h.right - s.right < 40 && s.top - h.top < 40; })()")
    # keyboard: focus, ArrowDown opens, End → 日本語, Enter selects
    page.js("document.querySelector('.lang-button').focus(); true")
    page.key("ArrowDown")
    assert page.js("document.querySelector('.lang-button').getAttribute('aria-expanded')") == "true"
    page.key("End")
    assert page.js("document.activeElement.innerText").strip() == "日本語"
    page.key("Enter")
    assert page.js("document.documentElement.lang") == "ja"
    assert page.js("document.querySelector('.lang-menu').hidden") is True
    assert page.js("document.querySelector('.lang-button').innerText").strip() == "JA ▾"
    assert page.js("document.querySelector('.lang-button .lang-flag').dataset.flag") == "ja"


# ---- 3, 4, 6, 8, 9: switching keeps the chat; persistence; output_language -----------------------------


def test_3_4_6_8_9_switch_is_immediate_keeps_chat_and_is_restored(server, browser):
    page = browser(["de-CH"])
    page.open(server["url"] + "/?agent=weather_risk_agent")
    page.wait("document.body.innerText.includes(" + json.dumps(
        messages("de")["agents"]["weather_risk_agent"]["greeting"]) + ")")
    run_place(page, "Bern", "storm_severe")
    calls = server["runner"].payloads
    assert calls and all(p["output_language"] == "de" for p in calls.values())  # 6: sent at workflow start
    de = messages("de")
    assert step_name(page, "weather_analysis") == "Weather Data Analyst KI-Agent"  # 8
    assert step_name(page, "fetch_weather") == de["workflow"]["step"]["fetch_weather"] + " (Code)"
    assert FAKE_TEXTS["de"][0] in page.js("document.querySelector('.wr-approval').innerText")
    count = page.js("document.querySelectorAll('#chat-container .message, #chat-container .wr-run').length")
    approval_text = page.js("document.querySelector('.wr-approval').innerText")

    # 3: switch to English – immediately, without reload, chat and pending approval stay
    page.js("window.__marker = 42; I18n.setLanguage('en'); true")
    assert page.js("window.__marker") == 42  # no reload
    assert page.js("document.querySelectorAll('#chat-container .message, #chat-container .wr-run').length") == count
    assert page.js("document.documentElement.lang") == "en"
    en = messages("en")
    assert step_name(page, "weather_analysis") == "Weather Data Analyst AI Agent"
    assert step_name(page, "devils_advocate") == "Devil's Advocate AI Agent"
    status = page.js("document.querySelector('.wr-step[data-step=\"claims_impact\"] .wr-status-text').innerText")
    assert status == en["status"]["COMPLETED"]
    assert page.js("document.querySelector('.wr-approval .lvl-SEVERE').innerText") == en["risk"]["SEVERE"]  # 9
    assert page.js("document.querySelector('.wr-approval .wr-decide.approve').innerText") == en["approval"]["approve"]
    assert page.js("document.getElementById('send-btn').innerText") == en["chat"]["send"]
    # agent texts of the German run: one bundled display translation, marked with a badge
    page.wait("!!document.querySelector('.wr-approval .wr-tr-badge:not([hidden])')")
    approval_en = page.js("document.querySelector('.wr-approval').innerText")
    assert approval_en != approval_text and "[En] " + FAKE_TEXTS["de"][0] in approval_en

    # 8: French and Japanese patterns
    page.js("I18n.setLanguage('fr'); true")
    assert step_name(page, "weather_analysis") == "Agent IA Weather Data Analyst"
    assert step_name(page, "fetch_weather").endswith("(code)")
    page.js("I18n.setLanguage('ja'); true")
    assert step_name(page, "weather_analysis") == "Weather Data Analyst AIエージェント"
    assert step_name(page, "fetch_weather").endswith("(コード)")
    assert page.js("document.querySelector('.wr-approval .lvl-SEVERE').innerText") == messages("ja")["risk"]["SEVERE"]

    # 6: a new run in the current language sends output_language=ja and shows the Japanese fake text
    server["runner"].payloads.clear()
    page.js("sendPlace('Bern'); true")
    page.wait("document.querySelectorAll('.wr-run').length === 2 && "
              "!!document.querySelectorAll('.wr-run')[1].querySelector('.wr-approval, .wr-result')", 60)
    assert all(p["output_language"] == "ja" for p in server["runner"].payloads.values())
    assert FAKE_TEXTS["ja"][0] in page.js("document.querySelectorAll('.wr-run')[1].innerText")
    assert page.js("document.querySelectorAll('.wr-run')[1].querySelector('.wr-lang-note').hidden") is True
    assert page.js("document.querySelectorAll('.wr-run')[1].querySelectorAll('.wr-tr-badge:not([hidden])').length") == 0
    # approve: the decision is stored with the English code, displayed translated
    page.js("document.querySelectorAll('.wr-run')[1].querySelector('.wr-decide.approve').click(); true")
    page.wait("!!document.querySelectorAll('.wr-run')[1].querySelector('.wr-result')", 30)
    assert messages("ja")["decision"]["APPROVE"] in page.js("document.querySelectorAll('.wr-run')[1].querySelector('.wr-result').innerText")

    # 4: the choice is stored and restored after a reload
    assert page.js("localStorage.getItem('aae.language')") == "ja"
    page.open(server["url"] + "/")
    assert page.js("I18n.language") == "ja" and page.js("document.documentElement.lang") == "ja"
    assert page.js("document.querySelector('.lang-button').innerText").strip() == "JA ▾"
    assert page.js("document.querySelector('.lang-button .lang-flag').dataset.flag") == "ja"


# ---- 5: start language from the browser ------------------------------------------------------------------


@pytest.mark.parametrize("languages,expected", [
    (["ja-JP", "ja"], "ja"), (["fr-CH", "fr"], "fr"), (["en-US"], "en"), (["es-ES", "es"], "de"), (["pt-BR"], "de"),
])
def test_5_start_language_follows_the_browser_or_falls_back_to_german(server, browser, languages, expected):
    page = browser(languages, profile="p-" + languages[0])
    page.open(server["url"] + "/")
    assert page.js("I18n.language") == expected
    assert page.js("document.documentElement.lang") == expected
    assert page.js("document.getElementById('send-btn').innerText") == messages(expected)["chat"]["send"]


def test_missing_key_falls_back_to_german_and_never_shows_the_raw_key(server, browser):
    page = browser(["en"])
    page.open(server["url"] + "/")
    assert page.js("I18n.t('does.not.exist')") == ""
    assert page.js("I18n.t('chat.send')") == messages("en")["chat"]["send"]


# ---- 11: date and number formatting per locale -----------------------------------------------------------


def test_11_dates_and_numbers_are_formatted_per_locale_in_europe_zurich(server, browser):
    page = browser(["de-CH"])
    page.open(server["url"] + "/")
    results = page.js("""(() => {
      const out = {};
      for (const lang of ['de', 'en', 'fr', 'ja']) {
        I18n.setLanguage(lang);
        out[lang] = { number: I18n.formatNumber(1234.5), date: I18n.formatDateTime('2026-01-15T12:00:00Z'),
                      seconds: I18n.formatSeconds(2500) };
      }
      return out;
    })()""")
    assert results["de"]["number"] in ("1'234.5", "1’234.5")  # de-CH apostrophe (ICU version)
    assert results["en"]["number"] == "1,234.5"
    assert results["fr"]["number"].replace("\u202f", " ").replace("\u00a0", " ") == "1 234,5"
    assert results["ja"]["number"] == "1,234.5"
    for language, value in results.items():
        assert "13:00:00" in value["date"] and value["date"].endswith("(Europe/Zurich)"), (language, value)
    assert results["de"]["date"].startswith("15.01.2026")
    assert results["en"]["date"].startswith("15 Jan 2026")
    assert "janv." in results["fr"]["date"]
    assert results["ja"]["date"].startswith("2026/01/15")
    assert results["de"]["seconds"] == "2.5 s" and results["fr"]["seconds"].startswith("2,5")


# ---- chat messages: categories A, B, C (change request "Mehrsprachige Chatnachrichten") -------------------

RAW_KEY = r"(?:^|[^\w.])(?:agent_role|summary|approval|workflow|message|errors|status|translation|reasoning|source|risk|agents?|chat|wr|result)\.[a-z_]+"


def visible_badges(page, scope="#chat-container"):
    return page.js(f"document.querySelectorAll('{scope} .wr-tr-badge:not([hidden])').length")


def test_chat_2_3_4_7_9_11_all_messages_follow_the_language(server, browser):
    translator = server["translator"]
    translator.mode = "ok"
    page = browser(["de-CH"], profile="chat-a")
    page.open(server["url"] + "/?agent=weather_risk_agent")
    page.wait("document.querySelectorAll('#chat-container .message').length >= 1")
    run_place(page, "Bern", "storm_severe")
    calls = len(translator.calls)
    fr, de = messages("fr"), messages("de")
    summary = "document.querySelector('.wr-approval [data-tkey=\"outcome.summary\"] .wr-tr-text').innerText"
    assert page.js(summary) == FAKE_TEXTS["de"][0] and visible_badges(page) == 0

    # 2: system messages (A) are re-rendered in the same moment – no network, no LLM
    switched = page.js("""(() => { I18n.setLanguage('fr'); return {
        status: document.querySelector('.wr-step[data-step="claims_impact"] .wr-status-text').innerText,
        greeting: [...document.querySelectorAll('#chat-container .message.agent .content')][0].innerText,
        title: document.querySelector('.wr-approval h3').innerText,
        you: document.querySelector('#chat-container .message.user .author').innerText }; })()""")
    assert switched == {
        "status": fr["status"]["COMPLETED"], "greeting": fr["agents"]["weather_risk_agent"]["greeting"],
        "title": fr["approval"]["title"], "you": fr["chat"]["you"]}
    # 3: agent texts (B): ONE bundled translation call, then badge "Traduit de l'allemand"
    page.wait("!!document.querySelector('.wr-tr-badge:not([hidden])')")
    assert len(translator.calls) == calls + 1
    assert page.js(summary) == "[Fr] " + FAKE_TEXTS["de"][0]
    assert page.js("document.querySelector('.wr-tr-badge:not([hidden])').innerText") == fr["translation"]["from"]["de"]
    # 9: badges only on agent texts, never on code steps or system messages
    assert visible_badges(page) > 5
    assert page.js("[...document.querySelectorAll('.wr-tr-badge:not([hidden])')].every(b => b.closest('.wr-agent-text'))")
    assert page.js("document.querySelectorAll('.wr-step[data-type=\"CODE\"] .wr-tr-badge, .wr-step[data-type=\"ML\"] .wr-tr-badge').length") == 0
    assert page.js("document.querySelectorAll('.message .wr-tr-badge').length") == 0
    # the original is one click away
    page.js("document.querySelector('.wr-approval [data-tkey=\"outcome.summary\"] .wr-tr-badge').click(); true")
    assert page.js(summary) == FAKE_TEXTS["de"][0]
    page.js("document.querySelector('.wr-approval [data-tkey=\"outcome.summary\"] .wr-tr-badge').click(); true")
    assert page.js(summary) == "[Fr] " + FAKE_TEXTS["de"][0]

    # 4: back to German → originals, no badge, no call; fr again → from the page cache
    page.js("I18n.setLanguage('de'); true")
    assert page.js(summary) == FAKE_TEXTS["de"][0] and visible_badges(page) == 0
    page.js("I18n.setLanguage('fr'); true")
    assert page.js(summary) == "[Fr] " + FAKE_TEXTS["de"][0]
    assert len(translator.calls) == calls + 1

    # 7: user input stays as typed
    assert page.js("document.querySelector('#chat-container .message.user .content').innerText") == "Bern"
    # 11: no raw i18n key anywhere in the chat
    import re

    text = page.js("document.getElementById('chat-container').innerText")
    assert not re.search(RAW_KEY, text), re.search(RAW_KEY, text)

    # decision in French: the cached translation raised the version – approving still works;
    # confirmation (A) with date per locale, comment (C) exactly as typed
    page.js("document.querySelector('.wr-approval textarea').value = 'Lage beobachten.'; "
            "document.querySelector('.wr-decide.approve').click(); true")
    page.wait("!!document.querySelector('.wr-result')")
    confirmation = page.js("document.querySelector('.wr-note.wr-ok q').closest('.wr-note').innerText")
    assert "Lage beobachten." in confirmation and fr["decision"]["APPROVE"] in confirmation
    assert "(Europe/Zurich)" in confirmation
    workflow_id = page.js("document.querySelector('.wr-run').getAttribute('aria-label').split(' ')[1]")
    state = json.load(urllib.request.urlopen(f"{server['url']}/api/v1/weather-risk/team/{workflow_id}"))
    assert state["human_decisions"][0]["comment"] == "Lage beobachten."
    assert state["human_decisions"][0]["ui_language"] == "fr"
    assert state["translations"]["fr"]["status"] == "TRANSLATED"
    assert state["final_summary"]["summary"] == FAKE_TEXTS["de"][0]  # original stays authoritative
    page.wait("document.querySelector('.wr-result [data-tkey=\"outcome.summary\"] .wr-tr-text').innerText.startsWith('[Fr]')")
    page.js("I18n.setLanguage('ja'); true")
    confirmation_ja = page.js("document.querySelector('.wr-note.wr-ok q').closest('.wr-note').innerText")
    assert messages("ja")["decision"]["APPROVE"] in confirmation_ja and "Lage beobachten." in confirmation_ja
    page.wait("document.querySelector('.wr-result [data-tkey=\"outcome.summary\"] .wr-tr-text').innerText.startsWith('[Ja]')")
    assert len(translator.calls) == calls + 2  # one call per new language

    # reload of the stored workflow in French: translation from the server cache, no call
    page.js("I18n.setLanguage('fr'); true")
    page.open(server["url"] + f"/?agent=weather_risk_agent&workflow_id={workflow_id}")
    page.wait("!!document.querySelector('.wr-result .wr-tr-badge:not([hidden])')")
    assert len(translator.calls) == calls + 2


def test_chat_6_translator_unavailable_shows_original_and_a_hint(server, browser):
    translator = server["translator"]
    translator.mode = "fail"
    try:
        page = browser(["de-CH"], profile="chat-b")
        page.open(server["url"] + "/?agent=weather_risk_agent")
        run_place(page, "Bern", "storm_severe")
        page.js("I18n.setLanguage('ja'); true")
        page.wait("!document.querySelector('.wr-lang-note').hidden && "
                  "!document.querySelector('.wr-lang-note').classList.contains('pending')")
        ja = messages("ja")
        hint = page.js("document.querySelector('.wr-lang-note').innerText")
        assert ja["translation"]["unavailable"].split("（")[0] in hint and ja["language"]["name"]["de"] in hint
        assert page.js("!document.querySelector('.wr-relang').hidden")
        assert visible_badges(page) == 0
        assert FAKE_TEXTS["de"][0] in page.js("document.querySelector('.wr-approval').innerText")
        # a later switch tries again; now the translator works
        translator.mode = "ok"
        page.js("I18n.setLanguage('de'); I18n.setLanguage('ja'); true")
        page.wait("!!document.querySelector('.wr-tr-badge:not([hidden])')")
        assert page.js("document.querySelector('.wr-lang-note').hidden") is True
    finally:
        translator.mode = "ok"


def test_chat_8_switch_during_a_running_workflow(server, browser):
    translator = server["translator"]
    translator.mode = "ok"
    runner = server["runner"]
    runner.delay = 0.4
    try:
        page = browser(["de-CH"], profile="chat-c")
        page.open(server["url"] + "/?agent=weather_risk_agent")
        page.wait("document.querySelectorAll('#chat-container .message.agent').length >= 1")
        page.js("document.getElementById('wr-source').value = 'simulated';"
                "document.getElementById('wr-scenario').value = 'storm_severe';"
                "document.getElementById('user-input').value = 'Bern'; sendMessage(); true")
        page.wait("!!document.querySelector('.wr-step.s-RUNNING')")
        calls = len(translator.calls)
        page.js("I18n.setLanguage('en'); true")
        en = messages("en")
        # the run goes on; meanwhile: "will be translated once the workflow has finished"
        assert page.js("!document.querySelector('.wr-lang-note').hidden")
        assert en["translation"]["after_finish"].split("{")[0] in page.js("document.querySelector('.wr-lang-note').innerText")
        page.wait("!!document.querySelector('.wr-approval')", 60)
        # new step updates arrived in English, the result (codes, routing) is unchanged
        assert page.js("document.querySelector('.wr-step[data-step=\"quality_gate\"] .wr-status-text').innerText") == en["status"]["COMPLETED"]
        assert page.js("document.querySelector('.wr-approval .lvl-SEVERE').innerText") == en["risk"]["SEVERE"]
        assert page.js("!!document.querySelector('.wr-step[data-step=\"insurance_impact\"].s-COMPLETED')")
        page.wait("!!document.querySelector('.wr-tr-badge:not([hidden])')")
        assert len(translator.calls) == calls + 1  # once, after the run had finished
    finally:
        runner.delay = 0.0


def test_chat_llm_answers_follow_the_language(server, browser):
    """Welcome / Summarizer answers: requests carry ui_language; the history is translated on a switch."""
    translator = server["translator"]
    translator.mode = "ok"
    page = browser(["en-GB"], profile="chat-d")
    page.open(server["url"] + "/")
    page.wait("ws && ws.readyState === 1")
    # every request carries the UI language (the server adds the response-language hint)
    sent = page.js("""(() => { const original = ws.send; let out = null; ws.send = (s) => { out = s; };
        sendChatPayload({ action: 'message', message: 'Hi' }); ws.send = original; return JSON.parse(out); })()""")
    assert sent == {"action": "message", "message": "Hi", "ui_language": "en"}
    # an English answer of the Welcome Agent arrives (fake stream events)
    answer = "Hello! I can help with **2** steps of the README."
    page.js("handleServerMessage({ type: 'partial', author: 'greeting_agent', content: 'Hello!' });"
            f"handleServerMessage({{ type: 'final', author: 'greeting_agent', content: {json.dumps(answer)} }});"
            "handleServerMessage({ type: 'done' }); true")
    content = "document.querySelector('[data-chat-text=\"m0\"] .content').innerText"
    assert page.js(content) == "Hello! I can help with 2 steps of the README."
    calls = len(translator.calls)
    page.js("I18n.setLanguage('ja'); true")
    page.wait("document.querySelector('[data-chat-text=\"m0\"] .content').innerText.startsWith('[Ja]')")
    assert len(translator.calls) == calls + 1
    badge = "document.querySelector('[data-chat-text=\"m0\"] .chat-tr-badge')"
    assert page.js(badge + ".innerText") == messages("ja")["translation"]["from"]["en"]
    assert page.js("document.querySelector('[data-chat-text=\"m0\"] .content strong').innerText") == "2"  # markdown kept
    page.js(badge + ".click(); true")  # the original is one click away
    assert page.js(content) == "Hello! I can help with 2 steps of the README."
    page.js(badge + ".click(); I18n.setLanguage('en'); true")
    assert page.js(content) == "Hello! I can help with 2 steps of the README." and page.js(badge + ".hidden") is True
    page.js("I18n.setLanguage('ja'); true")
    assert page.js(content).startswith("[Ja]") and len(translator.calls) == calls + 1  # page cache


def test_ai_agent_cards_show_role_profile_and_code_steps_do_not(server, browser):
    page = browser(["de-CH"], profile="roles")
    page.open(server["url"] + "/?agent=weather_risk_agent")
    page.wait("document.querySelectorAll('#chat-container .message').length >= 1")
    run_place(page, "Bern", "storm_severe")
    de, ja = messages("de"), messages("ja")
    # one collapsed profile on each of the 8 AI agent cards, none on code, ML or human steps
    assert page.js("document.querySelectorAll('.wr-step[data-type=\"AI AGENT\"] .wr-role').length") == 8
    assert page.js("[...document.querySelectorAll('.wr-role')].every(d => !d.open)")
    assert page.js("document.querySelectorAll('.wr-step:not([data-type=\"AI AGENT\"]) .wr-role').length") == 0
    page.js("document.querySelectorAll('.wr-role').forEach(d => d.open = true); true")
    profile = "document.querySelector('.wr-step[data-step=\"weather_risk_agent\"] .wr-role')"
    text = page.js(profile + ".innerText")
    agent = de["agent_role"]["agents"]["weather_risk"]
    for expected in (de["agent_role"]["title"], agent["role"], agent["tasks"]["1"], agent["may_not"], agent["responsibility"]):
        assert expected in text
    # fixed texts follow the language at once
    page.js("I18n.setLanguage('ja'); true")
    assert ja["agent_role"]["agents"]["weather_risk"]["role"] in page.js(profile + ".innerText")
    import re

    full = page.js("document.getElementById('chat-container').innerText")
    assert not re.search(RAW_KEY, full), re.search(RAW_KEY, full)
