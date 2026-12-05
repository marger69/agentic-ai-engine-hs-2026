/**
 * Weather Risk Management KI-Agent – shows the programmatic workflow inside the chat at /.
 *
 * chat.js calls WeatherRiskChat.start(place) when this agent is selected. The module only
 * DISPLAYS validated events from the server (Server-Sent Events from
 * POST /api/v1/weather-risk/team/stream). It contains no workflow logic: order, routing,
 * skipped steps, gates and the human approval gate are decided by the Python workflow code.
 * Every value is inserted as text (textContent), never as HTML.
 */
"use strict";

const WeatherRiskChat = (function () {
  const API = "/api/v1/weather-risk/team";
  const $ = (id) => document.getElementById(id);
  const container = () => $("chat-container");

  // Status always as icon + text, never only colour.
  const STATUS = {
    PENDING: ["○", "WARTEND"], RUNNING: ["◐", "LÄUFT"], COMPLETED: ["✔", "ERLEDIGT"],
    SKIPPED: ["⤼", "ÜBERSPRUNGEN"], FAILED: ["✖", "FEHLER"], WAITING: ["⏸", "FREIGABE NÖTIG"],
  };
  const WORKFLOW_STATUS = {
    RUNNING: "LÄUFT", COMPLETED: "ABGESCHLOSSEN", APPROVED: "ABGESCHLOSSEN (freigegeben)",
    REJECTED: "ABGELEHNT", FAILED: "FEHLER", INSUFFICIENT_DATA: "UNZUREICHENDE DATEN",
    WAITING_FOR_HUMAN_APPROVAL: "FREIGABE NÖTIG", REANALYSIS_REQUESTED: "NEUANALYSE ANGEFORDERT",
  };
  const GROUP_LABELS = {
    analysis: "Parallel: Weather Data Analyst KI-Agent + Severe Weather Risk KI-Agent",
    impact: "Parallel: Insurance Impact, Claims Impact und Prevention & Customer Support KI-Agent",
  };
  const runs = new Map(); // workflow_id -> { box, cards: Map(step_id -> card) }

  // ── small DOM helpers ────────────────────────────────────────────────

  function h(tag, props, ...kids) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props || {})) {
      if (value === null || value === undefined || value === false) continue;
      if (key === "class") node.className = value;
      else node.setAttribute(key, value === true ? "" : value);
    }
    for (const kid of kids.flat()) {
      if (kid !== null && kid !== undefined && kid !== false) node.append(kid instanceof Node ? kid : String(kid));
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

  async function errorText(response) {
    try {
      const body = await response.json();
      if (typeof body.detail === "string") return body.detail;
      if (Array.isArray(body.detail) && body.detail[0] && body.detail[0].msg) return body.detail[0].msg;
    } catch (_) { /* not JSON */ }
    return "HTTP " + response.status;
  }

  // ── streaming (SSE over fetch, because the run is started with POST) ────

  async function stream(url, body) {
    const response = await fetch(url, { method: "POST", headers: headers(), body: body ? JSON.stringify(body) : undefined });
    if (!response.ok || !response.body) throw new Error(await errorText(response));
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
      note("⚠️ " + error.message, "wr-error");
    }
  }

  /** Start a workflow for the place typed into the chat. Resolves when the run has ended. */
  function start(place) {
    const body = { place: place, question: "" };
    const source = $("wr-source") ? $("wr-source").value : "";
    if (source) body.data_source = source;
    if (source === "simulated") body.scenario = $("wr-scenario").value;
    return run(`${API}/stream`, body);
  }

  // ── event handling ─────────────────────────────────────────────────

  function handle(event) {
    if (event.event === "WORKFLOW_STARTED") return startRun(event);
    if (event.event === "STREAM_ERROR") return note("⚠️ " + event.message, "wr-error");
    const current = runs.get(event.workflow_id);
    if (!current) return;
    if (event.event === "STEP_STATUS_CHANGED") return updateCard(current.cards.get(event.step_id), event);
    if (event.event === "ROUTING_DECISION") {
      current.cards.get("risk_router").root.append(h("p", { class: "wr-routing" }, "➜ " + event.message));
      return;
    }
    if (event.event === "WORKFLOW_FINISHED") return finishRun(current, event.outcome);
  }

  function startRun(event) {
    const box = h("section", { class: "wr-run", "aria-label": "Workflow " + event.workflow_id });
    if (event.simulated) box.append(h("div", { class: "wr-sim-banner", role: "note" }, "SIMULATED DATA – keine realen Wetterdaten"));
    box.append(h("p", { class: "wr-run-title" }, "▶ ", event.message));
    const cards = new Map();
    const groups = new Map();
    for (const step of event.steps) {
      const card = makeCard(step);
      cards.set(step.step_id, card);
      if (!step.parallel_group) { box.append(card.root); continue; }
      let group = groups.get(step.parallel_group);
      if (!group) {
        const label = GROUP_LABELS[step.parallel_group] || "Parallel";
        group = h("div", { class: "wr-group", role: "group", "aria-label": label }, h("div", { class: "wr-group-title" }, "⇉ " + label));
        groups.set(step.parallel_group, group);
        box.append(group);
      }
      group.append(card.root);
    }
    add(box);
    runs.set(event.workflow_id, { box, cards });
  }

  function makeCard(step) {
    const status = h("span", { class: "wr-status" });
    const meta = h("span", { class: "wr-meta" });
    const summary = h("p", { class: "wr-summary" });
    const extra = h("div");
    const root = h("article", { class: "wr-step", "data-step": step.step_id },
      h("div", { class: "wr-step-head" }, status, h("strong", {}, step.step_name), meta), summary, extra);
    const card = { root, status, meta, summary, extra };
    setStatus(card, "PENDING");
    return card;
  }

  function setStatus(card, value) {
    const [icon, text] = STATUS[value] || ["?", value];
    card.status.replaceChildren(h("span", { "aria-hidden": "true" }, icon), " ", text);
    card.root.className = "wr-step s-" + value;
  }

  function updateCard(card, event) {
    if (!card) return;
    setStatus(card, event.status);
    const meta = [];
    if (event.duration_ms !== null && event.duration_ms !== undefined) meta.push((event.duration_ms / 1000).toFixed(1) + " s");
    if (event.retries) meta.push("Retries: " + event.retries);
    card.meta.textContent = meta.join(" · ");
    card.summary.textContent = event.summary || "";
    const extra = [];
    if (event.error) {
      extra.push(h("div", { class: "wr-error-box" },
        "Fehler: " + event.error.category + " – " + event.error.message, h("br"),
        "Retries: " + event.error.retries + " · " + event.error.fallback));
    }
    if (event.result) extra.push(details(event.result));
    card.extra.replaceChildren(...extra);
  }

  function details(result) {
    return h("details", { class: "wr-details" },
      h("summary", {}, "Details"),
      h("dl", {},
        h("dt", {}, "Evidence"), h("dd", {}, list(result.evidence)),
        h("dt", {}, "Unknowns"), h("dd", {}, list(result.unknowns)),
        result.confidence ? [h("dt", {}, "Confidence"), h("dd", {}, result.confidence)] : null,
        h("dt", {}, "Kurzbegründung"), h("dd", {}, result.reasoning_summary || "–"),
        h("dt", {}, "Datenquelle"), h("dd", {}, (result.data_source || "–") + " · " + result.data_status)));
  }

  // ── approval card and result ───────────────────────────────────────

  function facts(outcome, withDetails) {
    const row = (label, value) => [h("dt", {}, label), h("dd", {}, value)];
    return [
      h("dl", { class: "wr-facts" },
        row("Risiko", badge(outcome.overall_level, "lvl-" + outcome.overall_level)),
        row("Empfohlene Massnahmen (nicht ausgeführt)", list(outcome.measures)),
        row("Devil's Advocate", outcome.devils_advocate_verdict ? outcome.devils_advocate_verdict.replace(/_/g, " ") : "nicht ausgeführt"),
        row("Confidence / Datenqualität", outcome.confidence + " / " + outcome.data_quality)),
      withDetails ? h("details", { class: "wr-details" }, h("summary", {}, "Weitere Details"),
        h("dl", {},
          row("Versicherungsrelevanz (Hypothesen)", list(outcome.insurance_relevance)),
          row("Claims-Relevanz", outcome.claims_relevance + (outcome.claims_summary ? " – " + outcome.claims_summary : "")),
          row("Governance-Befunde", list(outcome.governance_findings)),
          row("Unknowns", list(outcome.unknowns)))) : null,
    ];
  }

  function finishRun(current, outcome) {
    if (outcome.workflow_status === "WAITING_FOR_HUMAN_APPROVAL") {
      add(approvalCard(outcome), current.box);
      return;
    }
    if (!outcome.human_approval_required && outcome.workflow_status === "COMPLETED") {
      note("✔ " + outcome.approval_reason, "wr-ok", current.box);
    }
    add(resultCard(outcome), current.box);
  }

  function approvalCard(outcome) {
    const comment = h("textarea", { rows: "2", maxlength: "500", id: "wr-comment-" + outcome.workflow_id,
      placeholder: "Keine Personendaten." });
    const feedback = h("p", { class: "wr-muted", role: "status" });
    const buttons = [
      ["APPROVE", "Freigeben", "approve"],
      ["REJECT", "Ablehnen", "reject"],
      ["REQUEST_REANALYSIS", "Neu analysieren", "reanalyze"],
    ].map(([action, label, cls]) => h("button", { type: "button", class: "wr-decide " + cls, "data-action": action }, label));
    if (!outcome.reanalysis_allowed) {
      buttons[2].disabled = true;
      buttons[2].title = "Maximale Anzahl Neuanalysen erreicht";
    }
    const card = h("article", { class: "wr-approval", "aria-label": "Human-Freigabe" },
      h("h3", {}, "⏸ Human-Freigabe – FREIGABE NÖTIG"),
      h("p", { class: "wr-muted" }, outcome.approval_reason),
      h("h4", {}, "Zusammenfassung (Weather Orchestrator KI-Agent" + (outcome.summary_source === "CODE_FALLBACK" ? ", Code-Fallback" : "") + ")"),
      h("p", {}, outcome.summary),
      facts(outcome, true),
      h("p", { class: "wr-hint" }, "Hinweis: " + outcome.note),
      h("div", { class: "wr-decisions" }, buttons),
      h("label", { for: comment.id }, "Kommentar (optional)"), comment,
      h("p", { class: "wr-muted" }, `Neuanalysen: ${outcome.reanalysis_round} von max. ${outcome.max_reanalyses}`),
      feedback);
    for (const button of buttons) {
      button.addEventListener("click", () => decide(outcome, button.dataset.action, comment, buttons, feedback));
    }
    return card;
  }

  async function decide(outcome, action, comment, buttons, feedback) {
    buttons.forEach((b) => { b.disabled = true; }); // decided once: the buttons stay disabled
    comment.disabled = true;
    feedback.textContent = "Entscheidung wird gespeichert …";
    try {
      const response = await fetch(`${API}/${encodeURIComponent(outcome.workflow_id)}/approval`, {
        method: "POST", headers: headers(),
        body: JSON.stringify({ action, expected_version: outcome.version, comment: comment.value }),
      });
      if (!response.ok) throw new Error(await errorText(response));
    } catch (error) {
      feedback.textContent = "Nicht gespeichert: " + error.message;
      buttons.forEach((b, i) => { b.disabled = i === 2 && !outcome.reanalysis_allowed; });
      comment.disabled = false;
      return;
    }
    feedback.textContent = "Entscheidung, Zeitpunkt" + (comment.value.trim() ? " und Kommentar" : "") + " im Audit Trail gespeichert.";
    const current = runs.get(outcome.workflow_id);
    await refresh(outcome.workflow_id);
    if (action === "APPROVE") {
      note("✔ Freigegeben – Status ABGESCHLOSSEN. Es wird nichts automatisch ausgeführt oder versendet.", "wr-ok", current.box);
    } else if (action === "REJECT") {
      note("✖ Abgelehnt – kontrollierter Abschluss. Es werden keine Massnahmen umgesetzt.", "", current.box);
    } else {
      note("↻ Neu analysieren – ein neuer Durchlauf startet.", "", current.box);
      await api.busy(run(`${API}/${encodeURIComponent(outcome.workflow_id)}/reanalysis/stream`));
    }
  }

  /** Reload the stored workflow's events (derived from its state) after a decision. */
  async function refresh(workflowId) {
    const current = runs.get(workflowId);
    try {
      const response = await fetch(`${API}/${encodeURIComponent(workflowId)}/events`, { headers: headers() });
      if (!response.ok) throw new Error(await errorText(response));
      for (const event of await response.json()) {
        if (event.event === "STEP_STATUS_CHANGED" && event.step_id === "human_gate") updateCard(current.cards.get("human_gate"), event);
        if (event.event === "WORKFLOW_FINISHED" && ["APPROVED", "REJECTED"].includes(event.outcome.workflow_status)) {
          add(resultCard(event.outcome), current.box);
        }
      }
    } catch (error) {
      note("⚠️ Status konnte nicht neu geladen werden: " + error.message, "wr-error");
    }
  }

  function resultCard(outcome) {
    const status = outcome.workflow_status;
    const ok = status === "COMPLETED" || status === "APPROVED";
    return h("article", { class: "wr-result " + (ok ? "ok" : "bad"), "aria-label": "Ergebnis" },
      h("h3", {}, "🏁 Ergebnis – ", badge(WORKFLOW_STATUS[status] || status, "wf-" + status)),
      outcome.simulated ? h("p", {}, badge("SIMULATED DATA – keine realen Wetterdaten", "sim")) : null,
      h("p", {}, outcome.summary),
      status === "REJECTED" ? h("p", {}, "Keine Massnahmen – die Vorschläge wurden abgelehnt.") : null,
      ok ? facts(outcome, true) : null,
      outcome.errors.length ? [h("h4", {}, "Fehler"), list(outcome.errors)] : null,
      outcome.decisions.length ? [h("h4", {}, "Audit Trail: menschliche Entscheidung"),
        list(outcome.decisions.map((d) => `${d.time}: ${d.action}${d.comment ? " – " + d.comment : ""}`))] : null,
      h("p", { class: "wr-hint" }, outcome.note));
  }

  /** Show a stored workflow, e.g. from an old link /weather-risk?id=… */
  async function load(workflowId) {
    try {
      const response = await fetch(`${API}/${encodeURIComponent(workflowId)}/events`, { headers: headers() });
      if (!response.ok) throw new Error(await errorText(response));
      (await response.json()).forEach(handle);
    } catch (error) {
      note("⚠️ Workflow konnte nicht geladen werden: " + error.message, "wr-error");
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
