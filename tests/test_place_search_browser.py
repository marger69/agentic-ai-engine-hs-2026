"""Place search in the chat input, in a real browser (headless Edge/Chrome over CDP).

The app runs with fake agents, a fake geocoder and SIMULATED weather data; skipped without a
browser. Covers: debounce, CH first with flags, keyboard and mouse, chip insertion, recent
places, "no place found", geocoder errors, accessibility attributes and the hand-over of the
chosen place with its coordinates to the workflow.
"""

import json
import time
import urllib.request

import pytest

from app.api.v1 import places_router
from tests.test_i18n_browser import BROWSER, Browser, messages, server  # noqa: F401 (fixture)
from tests.test_place_search import FakeGeocoder

pytestmark = pytest.mark.skipif(BROWSER is None, reason="no Edge/Chrome for the browser tests")


class SlowGeocoder(FakeGeocoder):
    async def __call__(self, query):
        import asyncio

        await asyncio.sleep(0.2)
        return await super().__call__(query)


@pytest.fixture
def geocoder():
    patch = pytest.MonkeyPatch()
    fake = SlowGeocoder()
    patch.setattr(places_router, "search_open_meteo", fake)
    places_router._CACHE.clear()
    yield fake
    patch.undo()


@pytest.fixture
def page(server, tmp_path):  # noqa: F811
    instance = Browser(tmp_path / "profile", ["de-CH"])
    instance.open(server["url"] + "/?agent=weather_risk_agent")
    instance.wait("document.querySelectorAll('#chat-container .message.agent').length >= 1")
    yield instance
    instance.close()


def type_text(page, value):
    page.js(f"""(() => {{ const el = document.getElementById('user-input'); el.focus();
        el.value = {json.dumps(value)}; el.setSelectionRange(el.value.length, el.value.length);
        el.dispatchEvent(new Event('input')); }})(); true""")


def popup_state(page):
    return page.js("""(() => { const p = document.querySelector('.place-popup');
        return { open: !p.hidden, options: [...p.querySelectorAll('[role=option]')].map(o => o.innerText.replace(/\\s+/g, ' ').trim()),
                 flags: [...p.querySelectorAll('[role=option] .lang-flag')].map(f => f.dataset.country),
                 status: p.querySelector('.place-status').hidden ? '' : p.querySelector('.place-status').innerText,
                 header: p.querySelector('.place-header').hidden ? '' : p.querySelector('.place-header').innerText }; })()""")


def test_suggestions_keyboard_chip_and_accessibility(page, geocoder):
    de = messages("de")["places"]
    page.js("document.getElementById('wr-source').value = 'real'; true")
    textarea = "document.getElementById('user-input')"
    assert page.js(f"{textarea}.getAttribute('role')") == "combobox"
    assert page.js(f"{textarea}.getAttribute('aria-controls')") == "place-suggestions"
    # debounce: "@Ol" then "@Olt" within 300 ms → one request for "Olt"
    type_text(page, "@Ol")
    type_text(page, "@Olt")
    page.wait("document.querySelectorAll('.place-popup [role=option]').length > 0")
    assert geocoder.calls == ["Olt"]
    state = popup_state(page)
    assert state["open"] and len(state["options"]) == 3 and state["flags"] == ["CH", "CH", "DE"]
    assert state["options"][0] == "Olten SO · Schweiz"
    assert de["outside_ch"] in state["options"][2]
    assert page.js("document.getElementById('place-suggestions').getAttribute('role')") == "listbox"
    assert page.js(f"{textarea}.getAttribute('aria-expanded')") == "true"
    # ↓ ↓ ↑ Enter → chip of the first place
    page.key("ArrowDown")
    assert page.js(f"{textarea}.getAttribute('aria-activedescendant')") == "place-option-0"
    page.key("ArrowDown")
    assert page.js("document.getElementById('place-option-1').getAttribute('aria-selected')") == "true"
    page.key("ArrowUp")
    page.key("Enter")
    assert page.js(f"{textarea}.value") == "[📍 Olten, SO] "
    assert page.js("document.querySelector('.place-popup').hidden") is True
    assert page.js(f"{textarea}.getAttribute('aria-expanded')") == "false"
    assert page.js("document.querySelectorAll('#chat-container .message.user').length") == 0  # Enter did not send
    # Esc closes; Tab also chooses
    type_text(page, "[📍 Olten, SO] @Olt")
    page.wait("document.querySelectorAll('.place-popup [role=option]').length > 0")
    page.key("Escape")
    assert page.js("document.querySelector('.place-popup').hidden") is True
    assert page.js(f"{textarea}.value") == "[📍 Olten, SO] @Olt"
    # only "@": the recently chosen places
    type_text(page, "@")
    state = popup_state(page)
    assert state["header"] == de["recent"] and state["options"][0].startswith("Olten")
    page.key("Escape")
    # no hits → hint instead of an empty list
    type_text(page, "@Xyzq")
    page.wait("document.querySelector('.place-status').innerText === " + json.dumps(de["no_results"]))
    # geocoder error → hint, the chat stays usable
    type_text(page, "@Fehler")
    page.wait("document.querySelector('.place-status').innerText === " + json.dumps(de["unavailable"]))
    assert page.js(f"{textarea}.disabled") is False
    # the list is above the input (not hidden by an on-screen keyboard)
    type_text(page, "@Olt")
    page.wait("document.querySelectorAll('.place-popup [role=option]').length > 0")
    assert page.js("document.querySelector('.place-popup').getBoundingClientRect().bottom"
                   f" <= {textarea}.getBoundingClientRect().top")
    # texts follow the language
    page.js("I18n.setLanguage('ja'); true")
    assert messages("ja")["places"]["outside_ch"] in popup_state(page)["options"][2]


def test_chosen_place_is_sent_with_question_and_coordinates(page, server, geocoder):  # noqa: F811
    page.js("document.getElementById('wr-source').value = 'simulated';"
            "document.getElementById('wr-scenario').value = 'calm'; true")
    type_text(page, "Wie hoch ist das Sturmrisiko morgen in @Be")
    page.wait("document.querySelectorAll('.place-popup [role=option]').length > 0")
    assert geocoder.calls == []  # simulated data: the simulated places, no geocoder
    page.js("document.querySelector('.place-popup [role=option]').click(); true")  # mouse / touch
    assert page.js("document.getElementById('user-input').value") == "Wie hoch ist das Sturmrisiko morgen in [📍 Bern, BE] "
    page.js("const el = document.getElementById('user-input'); el.value = el.value.trim() + '?'; sendMessage(); true")
    page.wait("!!document.querySelector('.wr-result, .wr-approval, .wr-note.wr-error')", 60)
    assert page.js("document.querySelector('#chat-container .message.user .place-chip').innerText") == "📍 Bern, BE"
    workflow_id = page.js("document.querySelector('.wr-run').getAttribute('aria-label').split(' ')[1]")
    state = json.load(urllib.request.urlopen(f"{server['url']}/api/v1/weather-risk/team/{workflow_id}"))
    assert state["request"]["place"] == "Bern"
    assert state["request"]["question"] == "Wie hoch ist das Sturmrisiko morgen in Bern?"
    assert state["request"]["location"] == {
        "name": "Bern", "admin1": "Bern", "country": "CH", "latitude": 46.948, "longitude": 7.447,
        "timezone": "Europe/Zurich"}
    assert state["workflow_status"] == "COMPLETED"
    time.sleep(0)  # keep the page until the assertions above ran
