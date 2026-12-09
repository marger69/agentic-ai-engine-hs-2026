/**
 * Weather Risk Management AI agent – shows the programmatic workflow inside the chat at /.
 *
 * chat.js calls WeatherRiskChat.start(place) when this agent is selected. The module only
 * DISPLAYS validated events from the server (Server-Sent Events from
 * POST /api/v1/weather-risk/team/stream). It contains no workflow logic: order, routing,
 * skipped steps, gates and the human approval gate are decided by the Python workflow code.
 *
 * Chat messages, by category:
 *  A – system and flow messages: the server sends codes (status, level, verdict …) and message
 *      codes ({code, params}); they are rendered from the language files on every language
 *      change (I18n.bind) – immediately, without reload and without any LLM call.
 *  B – agent texts (summary, measures, evidence …): written in the run's output_language. In
 *      another UI language the module asks the server ONCE per workflow and language for a
 *      validated display translation (POST …/translations, one bundled LLM call, cached on the
 *      server and here). Until it arrives the original is shown ("Wird übersetzt …"); translated
 *      texts carry a badge "Übersetzt aus …" and the original is one click away.
 *  C – user input (place, comment): shown exactly as typed, never translated.
 * Every value is inserted as text, never as HTML.
 */
"use strict";

const WeatherRiskChat = (function () {
  const API = "/api/v1/weather-risk/team";
  const $ = (id) => document.getElementById(id);
  const container = () => $("chat-container");
  const t = (key, params) => I18n.t(key, params);
  const label = (domain, code) => I18n.label(domain, code);

  // Status always as icon + text, never only colour.
  const STATUS_ICON = { PENDING: "○", RUNNING: "◐", COMPLETED: "✔", SKIPPED: "⤼", FAILED: "✖", WAITING: "⏸" };
  // workflow_id -> { id, box, cards, language, place, finished, version,
  //                  texts: Map(key -> [entry]), translations: Map(lang -> {status, texts}), pending: Set }
  const runs = new Map();

  // ── small DOM helpers ────────────────────────────────────────────────
  // A function child or attribute value is a translation: it is bound to the current language.

  function h(tag, props, ...kids) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props || {})) {
      if (value === null || value === undefined || value === false) continue;
      if (key === "class") node.className = value;
      else if (typeof value === "function") I18n.bind(node, value, key);
      else node.setAttribute(key, value === true ? "" : value);
    }
    for (const kid of kids.flat()) {
      if (kid === null || kid === undefined || kid === false) continue;
      if (typeof kid === "function") node.append(I18n.bind(document.createElement("span"), kid));
      else node.append(kid instanceof Node ? kid : String(kid));
    }
    return node;
  }
  const badge = (text, cls) => h("span", { class: "wr-badge " + (cls || "") }, text);
  const list = (items) => (items && items.length ? h("ul", {}, items.map((item) => h("li", {}, item))) : "–");

  function add(node, parent) {
    (parent || container()).append(node);
    container().scrollTop = container().scrollHeight;
    return node;
  }
  function note(text, cls, parent) {
    return add(h("div", { class: "wr-note " + (cls || "") }, text), parent);
  }

  function headers() {
    const result = { "Content-Type": "application/json" };
    const token = $("wr-token") ? $("wr-token").value : "";
    if (token) result["X-Weather-Risk-Token"] = token;
    return result;
  }

  // ── errors: the server sends codes, the browser translates them ────────

  class ApiError extends Error {
    constructor(code, params) {
      super(code);
      this.code = code;
      this.params = params || {};
    }
    render() {
      return t("errors." + this.code, this.params);
    }
  }

  async function apiError(response) {
    try {
      const body = await response.json();
      const detail = body.detail;
      if (detail && typeof detail === "object" && !Array.isArray(detail) && detail.code) {
        if (I18n.has("errors." + detail.code)) return new ApiError(detail.code, detail.params);
      }
      if (Array.isArray(detail)) {
        // Request validation (422): a validator message may carry one of our codes.
        for (const item of detail) {
          const match = String(item.msg || "").match(/[A-Z][A-Z_]{3,}/);
          if (match && I18n.has("errors." + match[0])) return new ApiError(match[0]);
        }
        return new ApiError("INVALID_REQUEST");
      }
    } catch (_) { /* not JSON */ }
    return new ApiError("HTTP", { status: String(response.status) });
  }

  function errorRender(error) {
    if (error instanceof ApiError) return () => error.render();
    return () => t("errors.NETWORK");
  }

  // ── streaming (SSE over fetch, because the run is started with POST) ────

  async function stream(url, body) {
    const response = await fetch(url, { method: "POST", headers: headers(), body: body ? JSON.stringify(body) : undefined });
    if (!response.ok || !response.body) throw await apiError(response);
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let index;
      while ((index = buffer.indexOf("\n\n")) >= 0) {
        const chunk = buffer.slice(0, index);
        buffer = buffer.slice(index + 2);
        const data = chunk.split("\n").filter((line) => line.startsWith("data: ")).map((line) => line.slice(6)).join("\n");
        if (data) handle(JSON.parse(data));
      }
    }
  }

  async function run(url, body) {
    try {
      await stream(url, body);
    } catch (error) {
      const render = errorRender(error);
      note(() => "⚠️ " + render(), "wr-error");
    }
  }

  /**
   * Start a workflow for the place typed into the chat. Resolves when the run has ended.
   * extra: { question, locations } from the place search (chips with coordinates).
   */
  function start(place, extra) {
    // output_language: agent free texts of this run are written in the current UI language.
    const body = { place: place, question: (extra && extra.question) || "", output_language: I18n.language };
    if (extra && extra.locations && extra.locations.length) {
      body.locations = extra.locations.slice(0, 5).map((l) => ({
        name: l.name, admin1: l.admin1 || null, country: l.country,
        latitude: l.latitude, longitude: l.longitude, timezone: l.timezone || null,
      }));
    }
    const source = $("wr-source") ? $("wr-source").value : "";
    if (source) body.data_source = source;
    if (source === "simulated") body.scenario = $("wr-scenario").value;
    return run(`${API}/stream`, body);
  }

  // ── display names ──────────────────────────────────────────────────

  /** AI agents: per-language pattern around the English name; code/ML steps: "(Code)". */
  function stepLabel(step) {
    if (step.step_type === "AI AGENT") {
      const name = I18n.agentName(step.step_name);
      return step.step_id === "orchestrator_summary" ? name + " " + t("workflow.summary_suffix") : name;
    }
    if (step.step_type === "HUMAN") return t("workflow.step.human_gate");
    const key = "workflow.step." + step.step_id;
    return (I18n.has(key) ? t(key) : step.step_name) + " " + t("workflow.code_suffix");
  }

  function groupLabel(group, steps) {
    const names = steps.filter((s) => s.parallel_group === group).map((s) => s.step_name);
    if (names.length === 2) return t("workflow.parallel_analysis", { a: I18n.agentName(names[0]), b: I18n.agentName(names[1]) });
    if (names.length) return t("workflow.parallel_impact", { agents: names });
    return t("workflow.parallel");
  }

  // ── event handling ─────────────────────────────────────────────────

  function handle(event) {
    if (event.event === "WORKFLOW_STARTED") return startRun(event);
    if (event.event === "STREAM_ERROR") return note(() => "⚠️ " + I18n.msg(event.message), "wr-error");
    const current = runs.get(event.workflow_id);
    if (!current) return;
    if (event.event === "STEP_STATUS_CHANGED") return updateCard(current.cards.get(event.step_id), event);
    if (event.event === "ROUTING_DECISION") {
      current.cards.get("risk_router").root.append(h("p", { class: "wr-routing" }, () => "➜ " + I18n.msg(event.message)));
      return;
    }
    if (event.event === "WORKFLOW_FINISHED") return finishRun(current, event.outcome);
  }

  function startRun(event) {
    const language = event.output_language || "de";
    const place = event.message && event.message.params ? event.message.params.place : null;
    const box = h("section", { class: "wr-run", "aria-label": () => "Workflow " + event.workflow_id });
    const cards = new Map();
    const run = {
      id: event.workflow_id, box, cards, language, place, finished: false, version: 0,
      texts: new Map(), translations: new Map(), pending: new Set(),
    };
    runs.set(event.workflow_id, run);
    if (event.simulated) box.append(h("div", { class: "wr-sim-banner", role: "note" }, () => t("workflow.simulated_banner")));
    box.append(h("p", { class: "wr-run-title" }, "▶ ", () => I18n.msg(event.message)));
    box.append(translationStatus(run));
    const groups = new Map();
    for (const step of event.steps) {
      const card = makeCard(step);
      cards.set(step.step_id, card);
      if (!step.parallel_group) { box.append(card.root); continue; }
      let group = groups.get(step.parallel_group);
      if (!group) {
        const render = () => groupLabel(step.parallel_group, event.steps);
        group = h("div", { class: "wr-group", role: "group", "aria-label": render },
          h("div", { class: "wr-group-title" }, () => "⇉ " + render()));
        groups.set(step.parallel_group, group);
        box.append(group);
      }
      group.append(card.root);
    }
    add(box);
    applyRun(run);
  }

  // ── agent texts (category B): original, cached translation, badge ─────

  /** Status line of a run: translating / translated after the run / not available. */
  function translationStatus(run) {
    const text = h("span", { class: "wr-tr-status-text" });
    const button = run.place
      ? h("button", { type: "button", class: "wr-relang" })
      : null;
    if (button) {
      button.addEventListener("click", () => {
        // sendPlace (chat.js) shows the place as a user message and refuses while a run streams.
        if (typeof sendPlace === "function") sendPlace(run.place);
        else api.busy(start(run.place));
      });
    }
    run.status = { node: h("div", { class: "wr-lang-note", role: "status" }, text, button ? " " : null, button), text, button };
    return run.status.node;
  }

  function renderStatus(run) {
    const language = I18n.language;
    let key = null;
    let offerReanalysis = false;
    if (language !== run.language && (!run.finished || run.texts.size)) {
      const record = run.translations.get(language);
      if (!run.finished) key = "translation.after_finish";
      else if (run.pending.has(language)) key = "translation.pending";
      else if (record && record.status === "REJECTED") { key = "translation.rejected"; offerReanalysis = true; }
      else if (record && (record.status === "UNAVAILABLE" || record.status === "DISABLED")) {
        key = "translation.unavailable";
        offerReanalysis = true;
      }
    }
    const { node, text, button } = run.status;
    node.hidden = !key;
    node.classList.toggle("pending", key === "translation.pending");
    text.textContent = key ? "ⓘ " + t(key, { language: t("language.name." + run.language) }) : "";
    if (button) {
      button.hidden = !offerReanalysis;
      button.textContent = t("workflow.reanalyze_in_language");
    }
  }

  /** The translated texts of the run in the current UI language, or null (→ original). */
  function translationFor(run) {
    if (I18n.language === run.language) return null;
    const record = run.translations.get(I18n.language);
    return record && record.status === "TRANSLATED" ? record.texts : null;
  }

  function renderText(run, key, entry) {
    const texts = translationFor(run);
    const translated = texts ? texts[key] : undefined;
    const showTranslation = translated !== undefined && !entry.showOriginal;
    entry.text.textContent = showTranslation ? translated : entry.original;
    entry.text.lang = showTranslation ? I18n.language : run.language;
    entry.badge.hidden = translated === undefined;
    entry.badge.textContent = t("translation.from." + run.language);
    entry.badge.title = t(entry.showOriginal ? "translation.show_translation" : "translation.show_original");
    entry.badge.setAttribute("aria-pressed", String(entry.showOriginal));
  }

  /**
   * An agent free text (category B) with a stable key – the same key the server uses in
   * translation.agent_texts. Without a key (code steps) the text is shown as it is.
   */
  function agentText(run, key, original, tag) {
    if (!run || !key) return h(tag || "span", { lang: run ? run.language : null }, original);
    const text = h("span", { class: "wr-tr-text" });
    const badge = h("button", { type: "button", class: "wr-tr-badge" });
    const node = h(tag || "span", { class: "wr-agent-text", "data-tkey": key }, text, badge);
    const entry = { text, badge, original, showOriginal: false };
    badge.addEventListener("click", () => {
      entry.showOriginal = !entry.showOriginal;
      renderText(run, key, entry);
    });
    if (!run.texts.has(key)) run.texts.set(key, []);
    run.texts.get(key).push(entry);
    renderText(run, key, entry);
    return node;
  }

  function agentList(run, prefix, items) {
    if (!items || !items.length) return "–";
    return h("ul", {}, items.map((item, index) => h("li", {}, prefix ? agentText(run, prefix + "." + index, item) : item)));
  }

  /** Show originals or translations for the current language; ask the server once if needed. */
  function applyRun(run) {
    const language = I18n.language;
    if (language !== run.language && run.finished && run.texts.size
        && !run.translations.has(language) && !run.pending.has(language)) {
      requestTranslation(run, language);
    }
    for (const [key, entries] of run.texts) entries.forEach((entry) => renderText(run, key, entry));
    renderStatus(run);
  }

  async function requestTranslation(run, language) {
    run.pending.add(language);
    renderStatus(run);
    let record;
    try {
      const response = await fetch(`${API}/${encodeURIComponent(run.id)}/translations`, {
        method: "POST", headers: headers(), body: JSON.stringify({ target_language: language }),
      });
      if (!response.ok) throw await apiError(response);
      const body = await response.json();
      run.version = Math.max(run.version, body.version); // the cache entry is saved with the workflow
      // UNAVAILABLE / DISABLED are not cached: the next switch to this language tries again.
      record = { status: body.status, texts: body.texts || {}, transient: ["UNAVAILABLE", "DISABLED"].includes(body.status) };
    } catch (_) {
      record = { status: "UNAVAILABLE", texts: {}, transient: true };
    }
    run.pending.delete(language);
    run.translations.set(language, record);
    applyRun(run);
  }

  I18n.onChange((language) => {
    for (const run of runs.values()) {
      for (const [other, record] of run.translations) {
        if (record.transient && other !== language) run.translations.delete(other);
      }
      applyRun(run);
    }
  });

  function makeCard(step) {
    const status = h("span", { class: "wr-status" });
    const meta = h("span", { class: "wr-meta" });
    const summary = h("p", { class: "wr-summary" });
    const extra = h("div");
    const root = h("article", { class: "wr-step", "data-step": step.step_id, "data-type": step.step_type },
      h("div", { class: "wr-step-head" }, status, h("strong", {}, () => stepLabel(step)), meta), summary, extra,
      roleProfile(step));
    const card = { root, status, meta, summary, extra, step };
    setStatus(card, "PENDING");
    return card;
  }

  // Step id of an AI agent → its key in agent_role.agents (mirrors state.AGENT_NODES).
  const STEP_AGENT = {
    weather_analysis: "weather_data", weather_risk_agent: "weather_risk", insurance_impact: "insurance",
    claims_impact: "claims", prevention: "prevention", governance_review: "governance",
    devils_advocate: "devils_advocate", orchestrator_summary: "orchestrator",
  };

  /**
   * Fixed profile of an AI agent (category A, i18n): role, tasks, authority (may / may not)
   * and responsibility. Shown collapsed on every AI agent card, also when the agent is
   * skipped. Code and ML steps get none.
   */
  function roleProfile(step) {
    const agent = step.step_type === "AI AGENT" ? STEP_AGENT[step.step_id] : null;
    if (!agent) return null;
    const key = (name) => `agent_role.agents.${agent}.${name}`;
    const tasks = [];
    for (let i = 1; I18n.has(key("tasks." + i)); i++) tasks.push(h("li", {}, () => t(key("tasks." + i))));
    return h("details", { class: "wr-details wr-role", "data-agent": agent },
      h("summary", {}, () => t("agent_role.title")),
      h("dl", {},
        h("dt", {}, () => t("agent_role.heading.role")), h("dd", {}, () => t(key("role"))),
        h("dt", {}, () => t("agent_role.heading.tasks")), h("dd", {}, h("ul", {}, tasks)),
        h("dt", {}, () => t("agent_role.heading.competencies")),
        h("dd", {},
          h("div", {}, h("span", { class: "wr-role-may" }, () => t("agent_role.may")), " ", () => t(key("may"))),
          h("div", {}, h("span", { class: "wr-role-may-not" }, () => t("agent_role.may_not")), " ", () => t(key("may_not")))),
        h("dt", {}, () => t("agent_role.heading.responsibility")), h("dd", {}, () => t(key("responsibility")))),
      h("p", { class: "wr-role-footer" }, () => t("agent_role.footer")));
  }

  function setStatus(card, value) {
    card.status.replaceChildren(h("span", { "aria-hidden": "true" }, STATUS_ICON[value] || "?"), " ",
      h("span", { class: "wr-status-text" }, () => label("status", value)));
    card.root.className = "wr-step s-" + value;
  }

  function updateCard(card, event) {
    if (!card) return;
    const run = runs.get(event.workflow_id);
    // Only a completed AI agent step holds agent texts (category B); code steps stay as they are.
    const keyPrefix = card.step.step_type === "AI AGENT" && event.status === "COMPLETED" ? "step." + event.step_id : null;
    setStatus(card, event.status);
    I18n.bind(card.meta, () => {
      const meta = [];
      if (event.duration_ms !== null && event.duration_ms !== undefined) meta.push(I18n.formatSeconds(event.duration_ms));
      if (event.retries) meta.push(t("workflow.retries", { count: event.retries }));
      return meta.join(" · ");
    });
    card.summary.replaceChildren(
      event.summary ? h("span", {}, () => I18n.msg(event.summary)) : "",
      event.text && event.summary ? " – " : "",
      event.text ? agentText(run, keyPrefix && keyPrefix + ".text", event.text) : "");
    const extra = [];
    if (event.error) {
      extra.push(h("div", { class: "wr-error-box" },
        () => t("workflow.error", { category: event.error.category }), h("br"),
        () => t("workflow.retries", { count: event.error.retries }) + " · " + t(event.error.fallback)));
    }
    if (event.result) extra.push(details(event.result, run, keyPrefix));
    card.extra.replaceChildren(...extra);
  }

  function details(result, run, keyPrefix) {
    const keyed = (name) => (keyPrefix ? keyPrefix + "." + name : null);
    return h("details", { class: "wr-details" },
      h("summary", {}, () => t("workflow.details")),
      h("dl", {},
        h("dt", {}, () => t("workflow.evidence")), h("dd", {}, agentList(run, keyed("evidence"), result.evidence)),
        h("dt", {}, () => t("workflow.unknowns")), h("dd", {}, agentList(run, keyed("unknowns"), result.unknowns)),
        result.confidence ? [h("dt", {}, () => t("workflow.confidence")), h("dd", {}, () => label("confidence", result.confidence))] : null,
        h("dt", {}, () => t("workflow.reasoning")),
        h("dd", {}, result.reasoning ? () => I18n.msg(result.reasoning)
          : (result.reasoning_text ? agentText(run, keyed("reasoning_text"), result.reasoning_text) : "–")),
        h("dt", {}, () => t("workflow.data_source")),
        h("dd", {}, () => (result.data_source ? I18n.msg(result.data_source) : "–") + " · " + label("dataStatus", result.data_status))));
  }

  // ── approval card and result ───────────────────────────────────────

  function facts(outcome, withDetails, run) {
    const row = (title, value) => [h("dt", {}, title), h("dd", {}, value)];
    return [
      h("dl", { class: "wr-facts" },
        row(() => t("approval.risk"), badge(() => label("risk", outcome.overall_level), "lvl-" + outcome.overall_level)),
        row(() => t("approval.measures"), agentList(run, "outcome.measures", outcome.measures)),
        row(() => t("approval.devils_advocate"),
          () => (outcome.devils_advocate_verdict ? label("verdict", outcome.devils_advocate_verdict) : t("approval.not_run"))),
        row(() => t("approval.confidence_quality"),
          () => label("confidence", outcome.confidence) + " / " + label("quality", outcome.data_quality))),
      withDetails ? h("details", { class: "wr-details" }, h("summary", {}, () => t("approval.more")),
        h("dl", {},
          row(() => t("approval.insurance"), agentList(run, "outcome.insurance_relevance", outcome.insurance_relevance)),
          row(() => t("approval.claims"), [() => label("risk", outcome.claims_relevance),
            outcome.claims_summary ? [" – ", agentText(run, "outcome.claims_summary", outcome.claims_summary)] : null]),
          row(() => t("approval.governance"), agentList(run, "outcome.governance_findings", outcome.governance_findings)),
          row(() => t("workflow.unknowns"), agentList(run, "outcome.unknowns", outcome.unknowns)))) : null,
    ];
  }

  function summaryText(outcome, run) {
    if (!outcome.summary) return h("p", {}, () => t("result.no_summary"));
    // A code-fallback summary is not an agent text: it is not translated.
    const key = outcome.summary_source === "AGENT" ? "outcome.summary" : null;
    return agentText(run, key, outcome.summary, "p");
  }

  function finishRun(current, outcome) {
    current.finished = true;
    current.version = Math.max(current.version, outcome.version);
    if (outcome.workflow_status === "WAITING_FOR_HUMAN_APPROVAL") {
      add(approvalCard(outcome, current), current.box);
    } else {
      if (!outcome.human_approval_required && outcome.workflow_status === "COMPLETED") {
        note(() => "✔ " + I18n.msg(outcome.approval), "wr-ok", current.box);
      }
      add(resultCard(outcome, current), current.box);
    }
    applyRun(current); // agent texts in another language: ask for the translation now
  }

  function approvalCard(outcome, run) {
    const comment = h("textarea", { rows: "2", maxlength: "500", id: "wr-comment-" + outcome.workflow_id,
      placeholder: () => t("approval.comment_placeholder") });
    const feedback = h("p", { class: "wr-muted", role: "status" });
    const buttons = [
      ["APPROVE", "approval.approve", "approve"],
      ["REJECT", "approval.reject", "reject"],
      ["REQUEST_REANALYSIS", "approval.reanalyze", "reanalyze"],
    ].map(([action, key, cls]) => h("button", { type: "button", class: "wr-decide " + cls, "data-action": action }, () => t(key)));
    if (!outcome.reanalysis_allowed) {
      buttons[2].disabled = true;
      I18n.bind(buttons[2], () => t("approval.limit_reached"), "title");
    }
    const card = h("article", { class: "wr-approval", "aria-label": () => t("workflow.step.human_gate") },
      h("h3", {}, () => t("approval.title")),
      h("p", { class: "wr-muted" }, () => I18n.msg(outcome.approval)),
      h("h4", {}, () => t(outcome.summary_source === "CODE_FALLBACK" ? "approval.summary_title_fallback" : "approval.summary_title")),
      summaryText(outcome, run),
      facts(outcome, true, run),
      h("p", { class: "wr-hint" }, () => t("approval.hint", { note: t("approval.note") })),
      h("div", { class: "wr-decisions" }, buttons),
      h("label", { for: comment.id }, () => t("approval.comment")), comment,
      h("p", { class: "wr-muted" }, () => t("approval.rounds", { round: outcome.reanalysis_round, max: outcome.max_reanalyses })),
      feedback);
    for (const button of buttons) {
      button.addEventListener("click", () => decide(outcome, button.dataset.action, comment, buttons, feedback));
    }
    return card;
  }

  async function decide(outcome, action, comment, buttons, feedback) {
    buttons.forEach((b) => { b.disabled = true; }); // decided once: the buttons stay disabled
    comment.disabled = true;
    I18n.bind(feedback, () => t("approval.saving"));
    try {
      const response = await fetch(`${API}/${encodeURIComponent(outcome.workflow_id)}/approval`, {
        method: "POST", headers: headers(),
        // A cached translation is saved with the workflow and raises its version: use the latest.
        body: JSON.stringify({
          action, expected_version: Math.max(outcome.version, runs.get(outcome.workflow_id).version),
          comment: comment.value, ui_language: I18n.language,
        }),
      });
      if (!response.ok) throw await apiError(response);
    } catch (error) {
      const render = errorRender(error);
      I18n.bind(feedback, () => t("approval.not_saved", { message: render() }));
      buttons.forEach((b, i) => { b.disabled = i === 2 && !outcome.reanalysis_allowed; });
      comment.disabled = false;
      return;
    }
    const withComment = comment.value.trim() !== "";
    I18n.bind(feedback, () => t(withComment ? "approval.saved_comment" : "approval.saved"));
    const current = runs.get(outcome.workflow_id);
    const finished = await refresh(outcome.workflow_id);
    const decision = finished && finished.decisions.length ? finished.decisions[finished.decisions.length - 1] : null;
    if (decision) {
      // Category A frame from the language files; the comment (category C) exactly as typed.
      add(h("div", { class: "wr-note wr-ok" },
        () => "✔ " + t("approval.confirmed", { action: decision.action, time: decision.time }),
        decision.comment ? [" ", () => t("approval.confirmed_comment"), " ", h("q", { class: "wr-user-text" }, decision.comment)] : null),
      current.box);
    }
    if (action === "APPROVE") {
      note(() => t("approval.approved_message"), "wr-ok", current.box);
    } else if (action === "REJECT") {
      note(() => t("approval.rejected_message"), "", current.box);
    } else {
      note(() => t("approval.reanalysis_message"), "", current.box);
      await api.busy(run(`${API}/${encodeURIComponent(outcome.workflow_id)}/reanalysis/stream`));
    }
  }

  /** Reload the stored workflow's events (derived from its state) after a decision. */
  async function refresh(workflowId) {
    const current = runs.get(workflowId);
    let finished = null;
    try {
      const response = await fetch(`${API}/${encodeURIComponent(workflowId)}/events`, { headers: headers() });
      if (!response.ok) throw await apiError(response);
      for (const event of await response.json()) {
        if (event.event === "STEP_STATUS_CHANGED" && event.step_id === "human_gate") updateCard(current.cards.get("human_gate"), event);
        if (event.event === "WORKFLOW_FINISHED") {
          finished = event.outcome;
          current.version = Math.max(current.version, finished.version);
          if (["APPROVED", "REJECTED"].includes(finished.workflow_status)) add(resultCard(finished, current), current.box);
        }
      }
    } catch (error) {
      const render = errorRender(error);
      note(() => "⚠️ " + t("errors.REFRESH_FAILED", { message: render() }), "wr-error");
    }
    return finished;
  }

  function resultCard(outcome, run) {
    const status = outcome.workflow_status;
    const ok = status === "COMPLETED" || status === "APPROVED";
    return h("article", { class: "wr-result " + (ok ? "ok" : "bad"), "aria-label": () => t("result.title") },
      h("h3", {}, () => t("result.title") + " – ", badge(() => label("workflowStatus", status), "wf-" + status)),
      outcome.simulated ? h("p", {}, badge(() => t("workflow.simulated_banner"), "sim")) : null,
      summaryText(outcome, run),
      status === "REJECTED" ? h("p", {}, () => t("result.rejected")) : null,
      ok ? facts(outcome, true, run) : null,
      outcome.errors.length ? [h("h4", {}, () => t("result.errors")),
        h("ul", {}, outcome.errors.map((code) => h("li", {}, () => label("errorKind", code))))] : null,
      outcome.decisions.length ? [h("h4", {}, () => t("result.audit")),
        h("ul", {}, outcome.decisions.map((d) => h("li", {},
          () => I18n.formatDateTime(d.time) + ": " + label("decision", d.action),
          d.comment ? [" – ", h("q", { class: "wr-user-text" }, d.comment)] : null)))] : null,
      h("p", { class: "wr-hint" }, () => t("approval.hint", { note: t("approval.note") })));
  }

  /** Show a stored workflow, e.g. from an old link /weather-risk?id=… */
  async function load(workflowId) {
    try {
      const response = await fetch(`${API}/${encodeURIComponent(workflowId)}/events`, { headers: headers() });
      if (!response.ok) throw await apiError(response);
      (await response.json()).forEach(handle);
    } catch (error) {
      const render = errorRender(error);
      note(() => "⚠️ " + t("errors.LOAD_FAILED", { message: render() }), "wr-error");
    }
  }

  // The data-source select shows the scenario only for simulated data.
  document.addEventListener("change", (event) => {
    if (event.target && event.target.id === "wr-source") $("wr-scenario-field").hidden = event.target.value !== "simulated";
  });

  // busy(promise) is set by chat.js so that the chat input is locked while a run streams.
  const api = { start, load, busy: (promise) => promise };
  return api;
})();
