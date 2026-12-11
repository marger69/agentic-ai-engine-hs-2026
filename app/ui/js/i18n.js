/**
 * i18n for "Agentic AI Engineering" – a small JSON-based solution (no framework).
 *
 * - Translations: /static/i18n/locales/{de,en,fr,ja}.json (identical, nested keys).
 * - I18n.t("status.SKIPPED"), I18n.t("summary.skipped_routing", { level: "LOW" }).
 *   Parameters that are codes (level, status, verdict …) are translated through their label
 *   mapping (risk.*, status.*, verdict.* …); the codes themselves never change.
 * - Missing key → German fallback (and a console warning during development); a raw key is
 *   never shown.
 * - Static HTML: data-i18n, data-i18n-placeholder, data-i18n-title, data-i18n-aria-label.
 *   Dynamic text: I18n.bind(node, () => text) – re-rendered on every language change, so a
 *   switch needs no reload and keeps the chat history and a running workflow.
 * - Language: stored choice (localStorage), else the browser language if supported, else de.
 * - Formatting: Intl with de-CH / en-GB / fr-CH / ja-JP, times shown in Europe/Zurich.
 *
 * TODO(i18n-review): translations to be checked by native speakers (insurance/weather terms),
 * especially ja (risk.SEVERE "非常に高い", summary.agent_claims "損害件数", approval wording)
 * and fr (status.SKIPPED "Ignoré", path.* "parcours …", approval.* "Validation humaine").
 */
"use strict";

const I18n = (function () {
  const SUPPORTED = ["de", "en", "fr", "ja"];
  const FALLBACK = "de";
  const LOCALES = { de: "de-CH", en: "en-GB", fr: "fr-CH", ja: "ja-JP" };
  // Endonyms: every language is offered in its own name, with a flag as visual cue
  // (de → Germany, en → United Kingdom, fr → France, ja → Japan). The flags are inline SVG:
  // flag emojis are not rendered on Windows.
  const ENDONYMS = { de: "Deutsch", en: "English", fr: "Français", ja: "日本語" };
  // Flags as inline SVG, by ISO country code (also used by the place search).
  const FLAGS = {
    DE: '<svg viewBox="0 0 5 3" preserveAspectRatio="xMidYMid slice"><rect width="5" height="1" fill="#000"/>'
      + '<rect y="1" width="5" height="1" fill="#DD0000"/><rect y="2" width="5" height="1" fill="#FFCE00"/></svg>',
    GB: '<svg viewBox="0 0 60 30" preserveAspectRatio="xMidYMid slice"><clipPath id="flag-uk-t">'
      + '<path d="M30,15 h30 v15 z v15 h-30 z h-30 v-15 z v-15 h30 z"/></clipPath>'
      + '<rect width="60" height="30" fill="#012169"/>'
      + '<path d="M0,0 L60,30 M60,0 L0,30" stroke="#fff" stroke-width="6"/>'
      + '<path d="M0,0 L60,30 M60,0 L0,30" clip-path="url(#flag-uk-t)" stroke="#C8102E" stroke-width="4"/>'
      + '<path d="M30,0 v30 M0,15 h60" stroke="#fff" stroke-width="10"/>'
      + '<path d="M30,0 v30 M0,15 h60" stroke="#C8102E" stroke-width="6"/></svg>',
    FR: '<svg viewBox="0 0 3 2" preserveAspectRatio="xMidYMid slice"><rect width="1" height="2" fill="#002654"/>'
      + '<rect x="1" width="1" height="2" fill="#fff"/><rect x="2" width="1" height="2" fill="#CE1126"/></svg>',
    JP: '<svg viewBox="0 0 3 2" preserveAspectRatio="xMidYMid slice"><rect width="3" height="2" fill="#fff"/>'
      + '<circle cx="1.5" cy="1" r="0.6" fill="#BC002D"/></svg>',
    CH: '<svg viewBox="-8 0 48 32" preserveAspectRatio="xMidYMid slice"><rect x="-8" width="48" height="32" fill="#DA291C"/>'
      + '<path d="M13 6h6v7h7v6h-7v7h-6v-7H6v-6h7z" fill="#fff"/></svg>',
    IT: '<svg viewBox="0 0 3 2" preserveAspectRatio="xMidYMid slice"><rect width="1" height="2" fill="#009246"/>'
      + '<rect x="1" width="1" height="2" fill="#fff"/><rect x="2" width="1" height="2" fill="#CE2B37"/></svg>',
    AT: '<svg viewBox="0 0 9 6" preserveAspectRatio="xMidYMid slice"><rect width="9" height="6" fill="#C8102E"/>'
      + '<rect y="2" width="9" height="2" fill="#fff"/></svg>',
  };
  const LANGUAGE_FLAGS = { de: "DE", en: "GB", fr: "FR", ja: "JP" };

  /** A decorative country flag; unknown countries get their code as a small badge. */
  function countryFlag(code) {
    const span = document.createElement("span");
    span.className = "lang-flag";
    span.setAttribute("aria-hidden", "true");
    span.dataset.country = code;
    if (FLAGS[code]) span.innerHTML = FLAGS[code]; // static, trusted markup from this file
    else {
      span.classList.add("flag-code");
      span.textContent = String(code || "?").slice(0, 2);
    }
    return span;
  }

  /** A decorative flag (aria-hidden: the language name is the accessible text). */
  function flag(lang) {
    const span = countryFlag(LANGUAGE_FLAGS[lang]);
    span.dataset.flag = lang;
    return span;
  }
  const TIME_ZONE = "Europe/Zurich";
  const STORAGE_KEY = "aae.language";
  // Parameters that hold codes, and the label mapping that translates them for display.
  const DOMAINS = {
    level: "risk", relevance: "risk", volume: "risk", confidence: "confidence", category: "errorKind",
    decision: "gate", verdict: "verdict", path: "path", action: "decision", quality: "quality",
    data_status: "dataStatus", status: "workflowStatus", events: "event",
  };
  const DEV = ["localhost", "127.0.0.1", ""].includes(location.hostname);

  let messages = {};
  let language = FALLBACK;
  const bindings = [];
  const listeners = [];

  function lookup(lang, key) {
    let node = messages[lang];
    for (const part of key.split(".")) {
      if (node === undefined || node === null || typeof node !== "object") return undefined;
      node = node[part];
    }
    return typeof node === "string" ? node : undefined;
  }

  function has(key) {
    return lookup(language, key) !== undefined || lookup(FALLBACK, key) !== undefined;
  }

  /** Display label of a code in a domain, e.g. label("risk", "HIGH") → "Hoch"; unknown codes stay as they are. */
  function label(domain, code) {
    const key = domain + "." + code;
    return has(key) ? t(key) : String(code);
  }

  function agentName(name) {
    return t("agent.pattern", { name: name });
  }

  function formatList(items) {
    try {
      return new Intl.ListFormat(LOCALES[language], { style: "long", type: "conjunction" }).format(items);
    } catch (_) {
      return items.join(", ");
    }
  }

  function formatParam(name, value) {
    if (value === null || value === undefined || value === "") return t("common.none");
    if (typeof value === "boolean") return t(value ? "common.yes" : "common.no");
    if (typeof value === "number") return formatNumber(value);
    if (name === "time") return formatDateTime(value); // stored as ISO/UTC, shown per locale
    if (name === "agents" || name === "skipped") {
      return value.length ? formatList(value.map(agentName)) : t("common.none");
    }
    const domain = DOMAINS[name];
    if (Array.isArray(value)) return formatList(value.map((v) => (domain ? label(domain, v) : String(v))));
    if (domain) return String(value).split(", ").map((v) => label(domain, v)).join(", ");
    return String(value);
  }

  /** Translate a key. Missing in the current language → German; missing everywhere → "" (never the raw key). */
  function t(key, params) {
    let text = lookup(language, key);
    if (text === undefined) {
      if (DEV) console.warn("[i18n] missing key '" + key + "' for '" + language + "'");
      text = lookup(FALLBACK, key);
      if (text === undefined) return "";
    }
    if (!params) return text;
    return text.replace(/\{(\w+)\}/g, (match, name) => (name in params ? formatParam(name, params[name]) : match));
  }

  /** Translate a message object from the server: { code, params }. */
  function msg(message) {
    return message && message.code ? t(message.code, message.params || {}) : "";
  }

  // ── formatting ──────────────────────────────────────────────────────

  function formatNumber(value, options) {
    return new Intl.NumberFormat(LOCALES[language], options).format(value);
  }

  function formatDateTime(iso) {
    const date = new Date(iso);
    if (isNaN(date)) return String(iso);
    return new Intl.DateTimeFormat(LOCALES[language], {
      dateStyle: "medium", timeStyle: "medium", timeZone: TIME_ZONE,
    }).format(date) + " (" + TIME_ZONE + ")";
  }

  function formatSeconds(milliseconds) {
    return t("workflow.duration", {
      seconds: formatNumber(milliseconds / 1000, { minimumFractionDigits: 1, maximumFractionDigits: 1 }),
    });
  }

  // ── DOM ─────────────────────────────────────────────────────────────

  /** Keep a node's text in the current language: render(…) is called now and on every switch. */
  function bind(node, render, attribute) {
    const apply = () => {
      const value = render();
      if (attribute) node.setAttribute(attribute, value);
      else node.textContent = value;
    };
    apply();
    // One binding per node and attribute: a newer render replaces the older one.
    for (let i = bindings.length - 1; i >= 0; i--) {
      if (bindings[i].node === node && bindings[i].attribute === attribute) bindings.splice(i, 1);
    }
    const entry = { node, attribute, apply, settled: false };
    bindings.push(entry);
    // After the current task the node has been inserted (or discarded): from then on a
    // detached node is pruned on the next refresh.
    setTimeout(() => { entry.settled = true; }, 0);
    return node;
  }

  function translateStatic(root) {
    (root || document).querySelectorAll("[data-i18n]").forEach((el) => { el.textContent = t(el.dataset.i18n); });
    for (const [attr, data] of [["placeholder", "i18nPlaceholder"], ["title", "i18nTitle"], ["aria-label", "i18nAriaLabel"]]) {
      (root || document).querySelectorAll("[data-i18n-" + attr + "]").forEach((el) => { el.setAttribute(attr, t(el.dataset[data])); });
    }
  }

  function refresh() {
    document.documentElement.lang = language;
    translateStatic();
    for (let i = bindings.length - 1; i >= 0; i--) {
      if (bindings[i].node.isConnected) bindings[i].apply();
      else if (bindings[i].settled) bindings.splice(i, 1);
    }
    listeners.forEach((fn) => fn(language));
  }

  function setLanguage(lang) {
    if (!SUPPORTED.includes(lang)) lang = FALLBACK;
    language = lang;
    try { localStorage.setItem(STORAGE_KEY, lang); } catch (_) { /* storage blocked: choice lasts for this page */ }
    refresh();
  }

  /** Start language: stored choice, else the first supported browser language, else German. */
  function initialLanguage(stored, browserLanguages) {
    if (SUPPORTED.includes(stored)) return stored;
    for (const tag of browserLanguages || []) {
      const primary = String(tag).toLowerCase().split("-")[0];
      if (SUPPORTED.includes(primary)) return primary;
    }
    return FALLBACK;
  }

  // ── language switcher (header, top right): [flag] DE ▾ ──────────────────

  function mountSwitcher(container) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "lang-button";
    button.setAttribute("aria-haspopup", "listbox");
    button.setAttribute("aria-expanded", "false");
    const list = document.createElement("ul");
    list.className = "lang-menu";
    list.setAttribute("role", "listbox");
    list.hidden = true;
    const options = SUPPORTED.map((lang) => {
      const li = document.createElement("li");
      li.setAttribute("role", "option");
      li.setAttribute("lang", lang);
      li.dataset.lang = lang;
      li.tabIndex = -1;
      const name = document.createElement("span");
      name.textContent = ENDONYMS[lang];
      li.append(flag(lang), name);
      list.append(li);
      return li;
    });
    const update = () => {
      const code = document.createElement("span");
      code.textContent = language.toUpperCase() + " ▾";
      button.replaceChildren(flag(language), code);
      button.setAttribute("aria-label", t("language.label") + ": " + ENDONYMS[language]);
      list.setAttribute("aria-label", t("language.label"));
      options.forEach((li) => li.setAttribute("aria-selected", String(li.dataset.lang === language)));
    };
    const close = (focusButton) => {
      list.hidden = true;
      button.setAttribute("aria-expanded", "false");
      if (focusButton) button.focus();
    };
    const open = () => {
      list.hidden = false;
      button.setAttribute("aria-expanded", "true");
      (options.find((li) => li.dataset.lang === language) || options[0]).focus();
    };
    const choose = (li) => { setLanguage(li.dataset.lang); close(true); };
    button.addEventListener("click", () => (list.hidden ? open() : close(false)));
    button.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); open(); }
    });
    list.addEventListener("click", (e) => { const li = e.target.closest("li"); if (li) choose(li); });
    list.addEventListener("keydown", (e) => {
      const index = options.indexOf(document.activeElement);
      if (e.key === "ArrowDown") { e.preventDefault(); options[(index + 1) % options.length].focus(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); options[(index - 1 + options.length) % options.length].focus(); }
      else if (e.key === "Home") { e.preventDefault(); options[0].focus(); }
      else if (e.key === "End") { e.preventDefault(); options[options.length - 1].focus(); }
      else if (e.key === "Enter" || e.key === " ") { e.preventDefault(); if (index >= 0) choose(options[index]); }
      else if (e.key === "Escape" || e.key === "Tab") close(e.key === "Escape");
    });
    document.addEventListener("click", (e) => { if (!container.contains(e.target)) close(false); });
    container.append(button, list);
    listeners.push(update);
    update();
  }

  async function init() {
    const loaded = await Promise.all(SUPPORTED.map(async (lang) => {
      try {
        const response = await fetch("/static/i18n/locales/" + lang + ".json", { cache: "no-cache" });
        return [lang, response.ok ? await response.json() : {}];
      } catch (_) {
        return [lang, {}];
      }
    }));
    messages = Object.fromEntries(loaded);
    let stored = null;
    try { stored = localStorage.getItem(STORAGE_KEY); } catch (_) { /* no storage */ }
    language = initialLanguage(stored, navigator.languages || [navigator.language]);
    const container = document.getElementById("lang-switcher");
    if (container) mountSwitcher(container);
    refresh();
    return language;
  }

  return {
    init, t, has, msg, label, countryFlag, agentName, bind, setLanguage, initialLanguage, formatNumber, formatDateTime,
    formatSeconds, onChange: (fn) => listeners.push(fn),
    get language() { return language; }, SUPPORTED, ENDONYMS, LOCALES,
  };
})();
