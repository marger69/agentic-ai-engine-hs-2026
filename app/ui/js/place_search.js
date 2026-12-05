/**
 * Place search in the chat input of the Weather Risk Management agent: "@Olt" → suggestions.
 *
 * - Typing "@" followed by text opens a list of places directly above the input
 *   (from 2 characters, 300 ms debounce; a running request is aborted when typing goes on).
 * - Only "@": the last chosen places (max. 5, localStorage) are suggested.
 * - Max. 6 suggestions: flag, name, region/canton, country; Swiss places first (server).
 * - Mouse/touch and keyboard: ↑/↓ move, Enter/Tab choose, Esc closes.
 * - The choice is inserted as a chip token "[📍 Olten, SO]"; its coordinates are kept here
 *   and sent with the message (extract()).
 * - Accessible: the textarea is a combobox (aria-expanded, aria-controls,
 *   aria-activedescendant), the list a listbox with options; status texts are announced.
 * - Errors of the search are shown as a hint; the chat stays usable.
 * Every value is inserted as text, never as HTML.
 */
"use strict";

const PlaceSearch = (function () {
  const MIN_CHARS = 2;
  const DEBOUNCE_MS = 300;
  const MAX_RECENT = 5;
  const MAX_QUERY = 40;
  const STORAGE_KEY = "aae.recentPlaces";
  const LIST_ID = "place-suggestions";

  let input = null;
  let popup = null;
  let header = null;
  let listbox = null;
  let status = null;
  let enabled = false;
  let items = [];
  let active = -1;
  let trigger = null; // { start, end, query } of the "@…" before the caret
  let timer = null;
  let controller = null;
  let statusKey = null;
  let headerKey = null;
  const chosen = new Map(); // chip token -> location

  // ── helpers ──────────────────────────────────────────────────────────

  function token(place) {
    return "[📍 " + place.label + "]";
  }

  function validPlace(place) {
    return place && typeof place.name === "string" && typeof place.label === "string"
      && /^[A-Z]{2}$/.test(place.country || "")
      && Number.isFinite(place.latitude) && Number.isFinite(place.longitude);
  }

  function recentPlaces() {
    try {
      const stored = JSON.parse(localStorage.getItem(STORAGE_KEY) || "[]");
      return Array.isArray(stored) ? stored.filter(validPlace).slice(0, MAX_RECENT) : [];
    } catch (_) {
      return [];
    }
  }

  function remember(place) {
    const same = (other) => other.label === place.label
      && other.latitude === place.latitude && other.longitude === place.longitude;
    const recent = [place].concat(recentPlaces().filter((other) => !same(other))).slice(0, MAX_RECENT);
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(recent)); } catch (_) { /* storage blocked */ }
  }

  function dataSource() {
    const select = document.getElementById("wr-source");
    const value = select ? select.value : "";
    return value === "real" || value === "simulated" ? value : "default";
  }

  // ── DOM ───────────────────────────────────────────────────────────────

  function build() {
    popup = document.createElement("div");
    popup.className = "place-popup";
    popup.hidden = true;
    header = document.createElement("div");
    header.className = "place-header";
    status = document.createElement("div");
    status.className = "place-status";
    status.setAttribute("role", "status");
    listbox = document.createElement("ul");
    listbox.id = LIST_ID;
    listbox.setAttribute("role", "listbox");
    popup.append(header, listbox, status);
    // keep the focus in the textarea when an option is pressed (mouse and touch)
    popup.addEventListener("mousedown", (e) => e.preventDefault());
    listbox.addEventListener("click", (e) => {
      const option = e.target.closest("[role=option]");
      if (option) choose(Number(option.dataset.index));
    });
    input.closest("#input-area").append(popup);
  }

  function setExpanded(open) {
    popup.hidden = !open;
    input.setAttribute("aria-expanded", String(open));
    if (!open) input.removeAttribute("aria-activedescendant");
  }

  function close() {
    clearTimeout(timer);
    abort();
    items = [];
    active = -1;
    statusKey = headerKey = null;
    if (popup) {
      listbox.replaceChildren();
      setExpanded(false);
    }
  }

  function abort() {
    if (controller) controller.abort();
    controller = null;
  }

  function renderTexts() {
    header.textContent = headerKey ? I18n.t(headerKey) : "";
    header.hidden = !headerKey;
    status.textContent = statusKey ? I18n.t(statusKey) : "";
    status.hidden = !statusKey;
    listbox.setAttribute("aria-label", I18n.t("places.list_label"));
    listbox.querySelectorAll(".place-outside").forEach((node) => { node.textContent = I18n.t("places.outside_ch"); });
  }

  function show(places, headerTextKey, emptyKey) {
    items = places;
    active = -1;
    headerKey = places.length ? headerTextKey : null;
    statusKey = places.length ? null : emptyKey;
    listbox.replaceChildren(...places.map(option));
    renderTexts();
    setExpanded(true);
    input.removeAttribute("aria-activedescendant");
  }

  function showStatus(key) {
    items = [];
    active = -1;
    headerKey = null;
    statusKey = key;
    listbox.replaceChildren();
    renderTexts();
    setExpanded(true);
  }

  function option(place, index) {
    const li = document.createElement("li");
    li.id = "place-option-" + index;
    li.setAttribute("role", "option");
    li.setAttribute("aria-selected", "false");
    li.dataset.index = String(index);
    li.className = "place-option";
    const text = document.createElement("span");
    text.className = "place-text";
    const name = document.createElement("strong");
    name.textContent = place.name;
    const details = document.createElement("span");
    details.className = "place-details";
    details.textContent = [place.admin1_code || place.admin1, place.country_name || place.country]
      .filter(Boolean).join(" · ");
    text.append(name, details);
    if (place.country !== "CH") {
      const outside = document.createElement("span");
      outside.className = "place-outside";
      outside.textContent = I18n.t("places.outside_ch");
      text.append(outside);
    }
    li.append(I18n.countryFlag(place.country), text);
    return li;
  }

  function highlight(index) {
    const options = listbox.querySelectorAll("[role=option]");
    if (!options.length) return;
    active = (index + options.length) % options.length;
    options.forEach((node, i) => node.setAttribute("aria-selected", String(i === active)));
    input.setAttribute("aria-activedescendant", options[active].id);
    options[active].scrollIntoView({ block: "nearest" });
  }

  // ── search ────────────────────────────────────────────────────────────

  /** The "@query" directly before the caret, if any. */
  function findTrigger() {
    const caret = input.selectionStart;
    if (caret !== input.selectionEnd) return null;
    const before = input.value.slice(0, caret);
    const at = before.lastIndexOf("@");
    if (at < 0 || (at > 0 && !/\s/.test(before[at - 1]))) return null;
    const query = before.slice(at + 1);
    if (query.length > MAX_QUERY || /[\n@[\]]/.test(query)) return null;
    return { start: at, end: caret, query: query.trim() };
  }

  function onInput() {
    if (!enabled) return;
    clearTimeout(timer);
    abort(); // typing goes on: a running request is outdated
    trigger = findTrigger();
    if (!trigger) return close();
    if (!trigger.query) {
      const recent = recentPlaces();
      return recent.length ? show(recent, "places.recent", null) : showStatus("places.hint");
    }
    if (trigger.query.length < MIN_CHARS) return showStatus("places.hint");
    const query = trigger.query;
    timer = setTimeout(() => search(query), DEBOUNCE_MS);
  }

  async function search(query) {
    controller = new AbortController();
    const signal = controller.signal;
    if (!items.length) showStatus("places.loading");
    try {
      const url = "/api/v1/places/search?q=" + encodeURIComponent(query) + "&source=" + dataSource();
      const response = await fetch(url, { signal });
      if (!response.ok) throw new Error("HTTP " + response.status);
      const body = await response.json();
      if (signal.aborted || !trigger || trigger.query !== query) return; // outdated answer
      show((body.results || []).filter(validPlace), null, "places.no_results");
    } catch (error) {
      if (error && error.name === "AbortError") return;
      if (trigger && trigger.query === query) showStatus("places.unavailable");
    } finally {
      if (controller && controller.signal === signal) controller = null;
    }
  }

  function choose(index) {
    const place = items[index];
    if (!place || !trigger) return;
    const text = token(place) + " ";
    const value = input.value;
    input.value = value.slice(0, trigger.start) + text + value.slice(trigger.end);
    const caret = trigger.start + text.length;
    input.setSelectionRange(caret, caret);
    chosen.set(token(place), place);
    remember(place);
    close();
    input.focus();
    input.dispatchEvent(new Event("place-chosen"));
  }

  function onKeydown(e) {
    if (!enabled || popup.hidden) return;
    const handled = () => { e.preventDefault(); e.stopImmediatePropagation(); };
    if (e.key === "Escape") { handled(); close(); return; }
    if (!items.length) return;
    if (e.key === "ArrowDown") { handled(); highlight(active + 1); }
    else if (e.key === "ArrowUp") { handled(); highlight(active - 1); }
    else if ((e.key === "Enter" && !e.shiftKey) || e.key === "Tab") {
      handled();
      choose(active >= 0 ? active : 0);
    }
  }

  // ── public ────────────────────────────────────────────────────────────

  /** Turn the search on (Weather Risk agent selected) or off. */
  function setEnabled(value) {
    enabled = !!value;
    close();
    if (!input) return;
    if (enabled) {
      input.setAttribute("role", "combobox");
      input.setAttribute("aria-autocomplete", "list");
      input.setAttribute("aria-controls", LIST_ID);
      input.setAttribute("aria-expanded", "false");
    } else {
      ["role", "aria-autocomplete", "aria-controls", "aria-expanded", "aria-activedescendant"]
        .forEach((name) => input.removeAttribute(name));
    }
  }

  /**
   * The message as it goes to the agent: chip tokens become the place name, and the chosen
   * places (in the order of the text) with their coordinates.
   */
  function extract(text) {
    const locations = [];
    let message = text;
    const found = [];
    for (const [chip, place] of chosen) {
      let index = text.indexOf(chip);
      while (index >= 0) {
        found.push({ index, place });
        index = text.indexOf(chip, index + chip.length);
      }
      message = message.split(chip).join(place.name);
    }
    found.sort((a, b) => a.index - b.index);
    for (const { place } of found) {
      if (!locations.some((other) => other.label === place.label)) {
        locations.push({
          name: place.name, admin1: place.admin1 || null, country: place.country,
          latitude: place.latitude, longitude: place.longitude, timezone: place.timezone || null,
          label: place.label,
        });
      }
    }
    return { message: message.replace(/\s+/g, " ").trim(), locations };
  }

  /** The user's message for the chat bubble: chip tokens as chips, the rest as typed. */
  function render(text) {
    const fragment = document.createElement("span");
    const chips = Array.from(chosen.keys());
    let rest = text;
    while (rest) {
      let next = -1;
      let chip = null;
      for (const candidate of chips) {
        const index = rest.indexOf(candidate);
        if (index >= 0 && (next < 0 || index < next)) { next = index; chip = candidate; }
      }
      if (next < 0) { fragment.append(rest); break; }
      if (next > 0) fragment.append(rest.slice(0, next));
      const span = document.createElement("span");
      span.className = "place-chip";
      span.textContent = chip.slice(1, -1); // without the brackets
      fragment.append(span);
      rest = rest.slice(next + chip.length);
    }
    return fragment;
  }

  function init() {
    input = document.getElementById("user-input");
    if (!input) return;
    build();
    input.addEventListener("input", onInput);
    input.addEventListener("keydown", onKeydown, true); // before the chat's Enter = send
    input.addEventListener("blur", () => setTimeout(() => { if (document.activeElement !== input) close(); }, 150));
    I18n.onChange(() => { if (!popup.hidden) renderTexts(); });
  }

  // The script is loaded after #user-input (end of body); otherwise wait for the DOM.
  if (document.getElementById("user-input")) init();
  else document.addEventListener("DOMContentLoaded", init);

  return { setEnabled, extract, render, close, get open() { return !!popup && !popup.hidden; } };
})();
