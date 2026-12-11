/**
 * Chat application – client-side logic.
 *
 * Manages WebSocket communication, agent selection sidebar,
 * and the chat message stream.
 */

// ── DOM references ──────────────────────────────────────────
const chatContainer = document.getElementById("chat-container");
const userInput     = document.getElementById("user-input");
const sendBtn       = document.getElementById("send-btn");
const typingEl      = document.getElementById("typing");
const statusDot     = document.getElementById("status-dot");
const statusText    = document.getElementById("status-text");
const agentListEl   = document.getElementById("agent-list");
const sidebar       = document.getElementById("sidebar");
const overlay       = document.getElementById("sidebar-overlay");
const fileInput     = document.getElementById("file-input");
const filePreviewBar = document.getElementById("file-preview-bar");
const uploadBtn      = document.getElementById("upload-btn");
const uploadHelp     = document.getElementById("upload-help");
const sessionIdEl    = document.getElementById("session-id");
const newSessionBtn  = document.getElementById("new-session-btn");
const artifactsTabBtn = document.getElementById("artifacts-tab-btn");
const memoryTabBtn    = document.getElementById("memory-tab-btn");
const panelAgents     = document.getElementById("panel-agents");
const panelArtifacts  = document.getElementById("panel-artifacts");
const panelMemory     = document.getElementById("panel-memory");
const panelRag        = document.getElementById("panel-rag");
const ragTabBtn       = document.getElementById("rag-tab-btn");
const knowledgeTabBtn = document.getElementById("knowledge-tab-btn");
const panelKnowledge  = document.getElementById("panel-knowledge");
const knowledgeListEl = document.getElementById("knowledge-list");
const knowledgeFilter = document.getElementById("knowledge-filter");
const artifactListEl  = document.getElementById("artifact-list");
const memoryListEl    = document.getElementById("memory-list");
const ragFileListEl   = document.getElementById("rag-file-list");
const ragGcsInput     = document.getElementById("rag-gcs-input");

// Session of the active agent (from agent_ready); document agents have a private
// session that only this page knows, so the artifact API needs it.
var currentSessionId = null;

function artifactQuery() {
  return "agent_id=" + encodeURIComponent(selectedAgentId) +
    (currentSessionId ? "&session_id=" + encodeURIComponent(currentSessionId) : "");
}

// ── State ───────────────────────────────────────────────────
let ws = null;
let currentAgentBubble = null;
let currentAgentText = "";      // markdown of the answer being streamed
let requestLanguage = "de";     // UI language when the current request was sent
let selectedAgentId = null;
let agents = [];
let requestedAgentId = null;  // /?agent=<id>: selected once the socket is ready
let requestedWorkflowId = null;  // /?agent=weather_risk_agent&workflow_id=<id>: shows a stored workflow
let workflowRunning = false;  // a workflow-mode agent is streaming a run
let pendingFiles = [];  // { name, size, base64, mime }
let fileReadInProgress = false;
let fileReadGeneration = 0;
let isFirstConnect = true;
let reconnectAttempts = 0;
let connectionState = { key: "header.disconnected", params: null };
let pendingAgentSwitch = false;  // true when the user explicitly requested a switch
const MAX_RECONNECT_ATTEMPTS = 10;
const BASE_RECONNECT_DELAY = 1000;  // ms

// ── Sidebar toggle (mobile) ─────────────────────────────────

function toggleSidebar() {
  sidebar.classList.toggle("open");
  overlay.classList.toggle("visible");
}

// ── Agent list ──────────────────────────────────────────────

async function loadAgents() {
  try {
    const resp = await fetch("/api/v1/agents");
    const data = await resp.json();
    agents = data.agents || [];
    const defaultId = data.default || (agents.length ? agents[0].id : null);
    renderAgentList();
    if (defaultId) highlightAgent(defaultId);
    // /?agent=<id> (e.g. a redirect from an old Weather Risk link) selects that agent once the socket is ready.
    var params = new URLSearchParams(location.search);
    var wanted = params.get("agent");
    if (wanted && agents.some(function (a) { return a.id === wanted; })) {
      requestedAgentId = wanted;
      requestedWorkflowId = params.get("workflow_id");
    }
  } catch (e) {
    console.error("Failed to load agents:", e);
  }
}

function renderAgentList() {
  agentListEl.innerHTML = "";
  for (const agent of agents) {
    const li = document.createElement("li");
    li.dataset.agentId = agent.id;
    li.innerHTML =
      '<span class="agent-icon">' + agent.icon + "</span>" +
      '<div class="agent-info">' +
        '<div class="agent-label">' + escapeHtml(agent.label) + " Agent</div>" +
        '<div class="agent-desc"></div>' +
      "</div>";
    I18n.bind(li.querySelector(".agent-desc"), function () {
      return I18n.t("agents." + agent.id + ".description") || agent.description;
    });
    li.onclick = () => selectAgent(agent.id);
    agentListEl.appendChild(li);
  }
}

/** Display name: the registry's "name", else "<label> Agent". */
function agentName(agent) {
  if (agent.chat_mode === "workflow") return I18n.agentName(agent.label);
  return agent.name || agent.label + " Agent";
}

/** Workflow-mode agents (Weather Risk) send the input to the programmatic workflow, not to an LLM. */
function isWorkflowAgent(agentId) {
  var meta = agents.find(function (a) { return a.id === agentId; });
  return !!(meta && meta.chat_mode === "workflow");
}

/** Agents with a fixed greeting in the registry: greet without an LLM call (no cost, no review run). */
function hasFixedGreeting(agentId) {
  var meta = agents.find(function (a) { return a.id === agentId; });
  return !!(meta && (meta.chat_mode === "workflow" || meta.greeting));
}

/** Agents that accept one TXT/MD/PDF upload (registry flag "documents"). */
function acceptsFiles(agentId) {
  var meta = agents.find(function (a) { return a.id === agentId; });
  return !!(meta && meta.accepts_files);
}

function showWorkflowGreeting(agentId) {
  var meta = agents.find(function (a) { return a.id === agentId; });
  appendMessage("agent", function () { return agentName(meta); }, function () {
    return I18n.t("agents." + agentId + ".greeting") || meta.greeting || "";
  }, agentId);
  if (requestedWorkflowId) {
    var id = requestedWorkflowId;
    requestedWorkflowId = null;
    WeatherRiskChat.load(id);
  }
  setInputEnabled(true);
}

function setInputEnabled(enabled) {
  sendBtn.disabled = !enabled;
  userInput.disabled = !enabled;
  if (enabled) userInput.focus();
}

function highlightAgent(agentId) {
  if (selectedAgentId !== agentId) {
    fileReadGeneration++;
    clearPendingFiles();
  }
  selectedAgentId = agentId;
  for (const li of agentListEl.children) {
    li.classList.toggle("active", li.dataset.agentId === agentId);
  }
  // Show file upload only for document agents (Summarizer, Summarizer + Critique)
  uploadBtn.style.display = acceptsFiles(agentId) ? "" : "none";
  uploadHelp.style.display = acceptsFiles(agentId) ? "" : "none";
  // Data source / scenario only for the workflow agent
  var workflow = isWorkflowAgent(agentId);
  document.getElementById("wr-options").hidden = !workflow;
  userInput.dataset.i18nPlaceholder = workflow ? "chat.placeholder_place" : "chat.placeholder";
  userInput.placeholder = I18n.t(userInput.dataset.i18nPlaceholder);
  // "@Olt" → place suggestions, only for the Weather Risk agent
  PlaceSearch.setEnabled(workflow);

  // Show / hide Artifacts tab based on agent capabilities
  var agentMeta = agents.find(function (a) { return a.id === agentId; });
  if (agentMeta && agentMeta.has_artifacts) {
    artifactsTabBtn.style.display = "";
  } else {
    artifactsTabBtn.style.display = "none";
  }

  // Show / hide Memory tab based on agent capabilities
  if (agentMeta && agentMeta.has_memory) {
    memoryTabBtn.style.display = "";
  } else {
    memoryTabBtn.style.display = "none";
  }

  // Show / hide RAG Documents tab based on agent capabilities
  if (agentMeta && agentMeta.has_rag) {
    ragTabBtn.style.display = "";
  } else {
    ragTabBtn.style.display = "none";
  }

  // Show / hide Knowledge (OKF) tab based on agent capabilities
  knowledgeTabBtn.style.display = (agentMeta && agentMeta.has_knowledge) ? "" : "none";

  // Update current-agent badges in Artifacts / Memory / RAG / Knowledge panels
  var badgeHtml = agentMeta
    ? '<span class="badge-icon">' + agentMeta.icon + '</span>' +
      '<span class="badge-label">' + escapeHtml(agentName(agentMeta)) + '</span>'
    : '';
  document.getElementById('artifact-agent-badge').innerHTML = badgeHtml;
  document.getElementById('memory-agent-badge').innerHTML   = badgeHtml;
  document.getElementById('rag-agent-badge').innerHTML      = badgeHtml;
  document.getElementById('knowledge-agent-badge').innerHTML = badgeHtml;

  // If current panel's tab is now hidden, fall back to agents
  var activeTab = document.querySelector(".sidebar-nav-btn.active");
  if (activeTab && activeTab.style.display === "none") {
    switchSidebarTab("agents");
  }
}

// ── Sidebar tab switching ───────────────────────────────────

function switchSidebarTab(tab) {
  var btns = document.querySelectorAll(".sidebar-nav-btn");
  btns.forEach(function (b) { b.classList.toggle("active", b.dataset.tab === tab); });

  panelAgents.style.display    = (tab === "agents")    ? "" : "none";
  panelArtifacts.style.display = (tab === "artifacts") ? "" : "none";
  panelMemory.style.display    = (tab === "memory")    ? "" : "none";
  panelRag.style.display       = (tab === "rag")       ? "" : "none";
  panelKnowledge.style.display = (tab === "knowledge") ? "" : "none";

  if (tab === "artifacts") loadArtifacts();
  if (tab === "memory")    loadMemories();
  if (tab === "rag")       loadRagFiles();
  if (tab === "knowledge") loadKnowledge();
}

// ── Artifact listing ────────────────────────────────────────

async function loadArtifacts() {
  if (!selectedAgentId) return;
  try {
    var resp = await fetch("/api/v1/artifacts?" + artifactQuery());
    var data = await resp.json();
    renderArtifactList(data.artifacts || []);
  } catch (e) {
    console.error("Failed to load artifacts:", e);
    renderArtifactList([]);
  }
}

function renderArtifactList(artifacts) {
  artifactListEl.innerHTML = "";
  if (artifacts.length === 0) {
    artifactListEl.innerHTML = '<p class="artifact-empty" data-i18n="sidebar.artifacts_empty">' + escapeHtml(I18n.t("sidebar.artifacts_empty")) + '</p>';
    return;
  }
  artifacts.forEach(function (name) {
    var item = document.createElement("a");
    item.className = "artifact-item";
    item.href = "/api/v1/artifacts/download?" + artifactQuery() + "&filename=" + encodeURIComponent(name);
    item.download = name.replace(/^user:/, "");
    item.innerHTML =
      '<span class="artifact-icon">' + artifactIcon(name) + '</span>' +
      '<span class="artifact-name" title="' + escapeHtml(name) + '">' + escapeHtml(name) + '</span>' +
      '<span class="artifact-download">⬇</span>';
    artifactListEl.appendChild(item);
  });
}

function artifactIcon(filename) {
  if (filename.endsWith(".pdf")) return "\uD83D\uDCC4";
  if (filename.endsWith(".md"))  return "\uD83D\uDCDD";
  if (filename.endsWith(".txt")) return "\uD83D\uDCC3";
  return "\uD83D\uDCCE";
}

// ── Memory listing ──────────────────────────────────────────────────

async function loadMemories() {
  if (!selectedAgentId) return;
  try {
    var resp = await fetch("/api/v1/memories?agent_id=" + encodeURIComponent(selectedAgentId));
    var data = await resp.json();
    renderMemoryList(data.memories || []);
  } catch (e) {
    console.error("Failed to load memories:", e);
    renderMemoryList([]);
  }
}

function renderMemoryList(memories) {
  memoryListEl.innerHTML = "";
  if (memories.length === 0) {
    memoryListEl.innerHTML = '<p class="memory-empty" data-i18n="sidebar.memory_empty">' + escapeHtml(I18n.t("sidebar.memory_empty")) + '</p>';
    return;
  }
  memories.forEach(function (m) {
    var item = document.createElement("div");
    item.className = "memory-item";
    var timeHtml = m.timestamp ? '<div class="memory-time">' + escapeHtml(formatTimestamp(m.timestamp)) + '</div>' : '';
    item.innerHTML =
      '<span class="memory-icon">\uD83D\uDCA1</span>' +
      '<div class="memory-content">' +
        '<div class="memory-fact">' + escapeHtml(m.text) + '</div>' +
        timeHtml +
      '</div>';
    memoryListEl.appendChild(item);
  });
}

function formatTimestamp(iso) {
  try {
    var d = new Date(iso);
    if (isNaN(d)) return iso;
    return d.toLocaleDateString() + ' ' + d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  } catch (e) {
    return iso;
  }
}

// ── Knowledge base (OKF) ────────────────────────────────────────────
// Read-only view of knowledge/: the team rules the Summarizer reads with okf_search/okf_read.

var knowledgeData = null;       // {bundle, areas} from /api/v1/knowledge, loaded once
var knowledgeOpenId = null;     // concept whose body is expanded
var knowledgeDocs = {};         // doc_id -> /api/v1/knowledge/doc response

async function loadKnowledge() {
  if (knowledgeData) { renderKnowledge(); return; }
  try {
    var resp = await fetch("/api/v1/knowledge");
    knowledgeData = await resp.json();
  } catch (e) {
    console.error("Failed to load knowledge base:", e);
    knowledgeData = null;
  }
  renderKnowledge();
}

function knowledgeMatches(c, needle) {
  if (!needle) return true;
  var hay = [c.title, c.description, c.id, (c.tags || []).join(" ")].join(" ").toLowerCase();
  return needle.split(/\s+/).every(function (w) { return hay.indexOf(w) !== -1; });
}

function renderKnowledge() {
  knowledgeListEl.innerHTML = "";
  var areas = (knowledgeData && knowledgeData.areas) || [];
  var needle = (knowledgeFilter.value || "").trim().toLowerCase();
  var shown = 0;
  areas.forEach(function (area) {
    var concepts = area.concepts.filter(function (c) { return knowledgeMatches(c, needle); });
    if (concepts.length === 0) return;
    var group = document.createElement("div");
    group.className = "knowledge-area";
    group.innerHTML = '<div class="knowledge-area-title">' + escapeHtml(area.title) +
      ' <span class="knowledge-count">' + concepts.length + '</span></div>';
    concepts.forEach(function (c) {
      shown++;
      var item = document.createElement("div");
      item.className = "knowledge-item" + (c.id === knowledgeOpenId ? " open" : "");
      item.innerHTML =
        '<button class="knowledge-head" type="button" title="' + escapeHtml(c.id) + '">' +
          '<span class="knowledge-title">' + escapeHtml(c.title) + '</span>' +
          (c.status ? '<span class="knowledge-status status-' + escapeHtml(c.status) + '">' + escapeHtml(c.status) + '</span>' : '') +
        '</button>' +
        '<div class="knowledge-desc">' + escapeHtml(c.description || "") + '</div>';
      item.querySelector(".knowledge-head").addEventListener("click", function () { toggleKnowledgeDoc(c.id); });
      if (c.id === knowledgeOpenId) item.appendChild(knowledgeBody(c.id));
      group.appendChild(item);
    });
    knowledgeListEl.appendChild(group);
  });
  if (shown === 0) {
    knowledgeListEl.innerHTML = '<p class="knowledge-empty" data-i18n="sidebar.knowledge_empty">' + escapeHtml(I18n.t("sidebar.knowledge_empty")) + '</p>';
  }
}

function knowledgeBody(docId) {
  var box = document.createElement("div");
  box.className = "knowledge-body";
  var doc = knowledgeDocs[docId];
  if (!doc) {
    box.textContent = "…";
    return box;
  }
  // Footnotes ([^id] and "[^id]: text") are not part of marked: show them as [id].
  var body = (doc.body || "").replace(/\[\^([^\]\s]+)\]/g, "<sup>[$1]</sup>");
  // Source lines are wrapped at ~95 chars: no breaks:true here, unlike chat messages.
  box.innerHTML = (typeof marked !== "undefined" && marked.parse) ? marked.parse(body) : escapeHtml(body);
  // Relative links inside the bundle can't be opened as pages: drop their href.
  box.querySelectorAll("a").forEach(function (a) {
    var href = a.getAttribute("href") || "";
    if (!/^https?:/i.test(href)) { a.removeAttribute("href"); a.classList.add("knowledge-internal"); }
    else { a.target = "_blank"; a.rel = "noopener"; }
  });
  if (doc.related && doc.related.length) {
    var rel = document.createElement("div");
    rel.className = "knowledge-related";
    rel.innerHTML = '<span>' + escapeHtml(I18n.t("sidebar.knowledge_related")) + ':</span>';
    doc.related.forEach(function (r) {
      var chip = document.createElement("button");
      chip.type = "button";
      chip.className = "knowledge-chip";
      chip.title = r.link_type;
      chip.textContent = r.title;
      chip.addEventListener("click", function () { knowledgeFilter.value = ""; toggleKnowledgeDoc(r.id, true); });
      rel.appendChild(chip);
    });
    box.appendChild(rel);
  }
  var meta = document.createElement("div");
  meta.className = "knowledge-meta";
  meta.textContent = doc.path + " · " + doc.version;
  box.appendChild(meta);
  return box;
}

async function toggleKnowledgeDoc(docId, forceOpen) {
  knowledgeOpenId = (knowledgeOpenId === docId && !forceOpen) ? null : docId;
  renderKnowledge();
  if (knowledgeOpenId && !knowledgeDocs[docId]) {
    try {
      var resp = await fetch("/api/v1/knowledge/doc?doc_id=" + encodeURIComponent(docId));
      if (resp.ok) knowledgeDocs[docId] = await resp.json();
    } catch (e) {
      console.error("Failed to load knowledge doc:", e);
    }
    renderKnowledge();
  }
  var open = knowledgeListEl.querySelector(".knowledge-item.open");
  if (open) open.scrollIntoView({ block: "nearest" });
}

// ── RAG file management ──────────────────────────────────────────────

// 404 = RAG_ENABLED is off: show how to turn it on instead of an empty list.
// No corpus yet = the first import creates it (listing never does: a corpus costs money).
function setRagNotice(key) {
  var notice = document.getElementById("rag-notice");
  notice.hidden = !key;
  if (key) { notice.dataset.i18n = key; notice.textContent = I18n.t(key); }
  document.getElementById("rag-import-bar").hidden = (key === "sidebar.rag_disabled");
}

async function loadRagFiles() {
  try {
    var resp = await fetch("/api/v1/rag/files");
    if (resp.status === 404) {
      setRagNotice("sidebar.rag_disabled");
      ragFileListEl.innerHTML = "";
      return;
    }
    var data = await resp.json();
    setRagNotice(data.corpus === null ? "sidebar.rag_no_corpus" : null);
    renderRagFileList(data.files || []);
  } catch (e) {
    console.error("Failed to load RAG files:", e);
    setRagNotice(null);
    renderRagFileList([]);
  }
}

function formatBytes(bytes) {
  if (!bytes || bytes === 0) return "0 B";
  var k = 1024;
  var sizes = ["B", "KB", "MB", "GB"];
  var i = Math.floor(Math.log(bytes) / Math.log(k));
  return parseFloat((bytes / Math.pow(k, i)).toFixed(1)) + " " + sizes[i];
}

function renderRagFileList(files) {
  ragFileListEl.innerHTML = "";
  if (files.length === 0) {
    ragFileListEl.innerHTML = '<p class="rag-empty" data-i18n="sidebar.rag_empty">' + escapeHtml(I18n.t("sidebar.rag_empty")) + '</p>';
    return;
  }
  files.forEach(function (f) {
    var item = document.createElement("div");
    item.className = "rag-file-item";
    var meta = [];
    if (f.size_bytes) meta.push(formatBytes(f.size_bytes));
    if (f.create_time) meta.push(I18n.t("sidebar.rag_imported_at", { date: formatTimestamp(f.create_time) }));
    var sizeHtml = meta.length ? '<div class="rag-file-size" title="' + escapeHtml(f.source_uri || "") + '">' + escapeHtml(meta.join(" · ")) + '</div>' : '';
    item.innerHTML =
      '<span class="rag-file-icon">\uD83D\uDCC4</span>' +
      '<div class="rag-file-info">' +
        '<div class="rag-file-name" title="' + escapeHtml(f.display_name || f.name) + '">' + escapeHtml(f.display_name || f.name) + '</div>' +
        sizeHtml +
      '</div>' +
      '<button class="rag-file-delete" title="' + escapeHtml(I18n.t("sidebar.rag_delete_title")) + '" onclick="deleteRagFile(\'' + escapeHtml(f.name) + '\')">&#10005;</button>';
    ragFileListEl.appendChild(item);
  });
}

async function importRagFile() {
  var uri = ragGcsInput.value.trim();
  if (!uri) return;
  try {
    var resp = await fetch("/api/v1/rag/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ gcs_uris: [uri] }),
    });
    var data = await resp.json();
    if (data.status === "ok") {
      ragGcsInput.value = "";
      loadRagFiles();
    } else {
      alert(I18n.t("sidebar.rag_import_failed", { message: data.message || "–" }));
    }
  } catch (e) {
    console.error("Failed to import RAG file:", e);
    alert(I18n.t("sidebar.rag_import_failed", { message: e.message }));
  }
}

async function deleteRagFile(fileName) {
  if (!confirm(I18n.t("sidebar.rag_delete_confirm"))) return;
  try {
    var resp = await fetch("/api/v1/rag/files?file_name=" + encodeURIComponent(fileName), { method: "DELETE" });
    var data = await resp.json();
    if (data.status === "ok") {
      loadRagFiles();
    } else {
      alert(I18n.t("sidebar.rag_delete_failed", { message: data.message || "–" }));
    }
  } catch (e) {
    console.error("Failed to delete RAG file:", e);
  }
}

function selectAgent(agentId) {
  if (agentId === selectedAgentId) return;
  if (!ws || ws.readyState !== WebSocket.OPEN || workflowRunning) return;

  pendingAgentSwitch = true;
  ws.send(JSON.stringify({ action: "select_agent", agent_id: agentId }));
  // Server confirms via agent_ready before we highlight

  sidebar.classList.remove("open");
  overlay.classList.remove("visible");
}

// ── WebSocket connection ────────────────────────────────────

function setConnectionState(key, params) {
  connectionState = { key: key, params: params || null };
  statusText.textContent = I18n.t(key, params || undefined);
}
I18n.onChange(function () { setConnectionState(connectionState.key, connectionState.params); });

function connect() {
  // Guard: don't open a new socket if one is already connecting or open
  if (ws && (ws.readyState === WebSocket.CONNECTING || ws.readyState === WebSocket.OPEN)) {
    return;
  }

  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  ws = new WebSocket(proto + "//" + location.host + "/api/v1/ws/chat");

  ws.onopen = function () {
    reconnectAttempts = 0;
    statusDot.classList.add("connected");
    setConnectionState("header.connected");
    sendBtn.disabled = false;
  };

  ws.onclose = function () {
    statusDot.classList.remove("connected");
    sendBtn.disabled = true;

    if (reconnectAttempts >= MAX_RECONNECT_ATTEMPTS) {
      setConnectionState("header.reload");
      return;
    }

    var delay = Math.min(BASE_RECONNECT_DELAY * Math.pow(2, reconnectAttempts), 30000);
    reconnectAttempts++;
    setConnectionState("header.reconnecting", { seconds: Math.round(delay / 1000) });
    setTimeout(connect, delay);
  };

  ws.onerror = function () {
    ws.close();
  };

  ws.onmessage = function (event) {
    var data = JSON.parse(event.data);
    handleServerMessage(data);
  };
}

// ── Handle messages from server ─────────────────────────────

function handleServerMessage(data) {
  // Agent switched confirmation
  if (data.type === "agent_ready") {
    highlightAgent(data.agent_id);
    if (data.session_id) {
      currentSessionId = data.session_id;
      if (panelArtifacts.style.display !== "none") loadArtifacts();
      var shortId = data.session_id.slice(0, 8);
      I18n.bind(sessionIdEl, function () { return I18n.t("header.session", { id: shortId }); });
      sessionIdEl.title = data.session_id;
    }

    // On first connect, silently prompt the greeting agent for a hello
    if (isFirstConnect) {
      isFirstConnect = false;
      if (requestedAgentId && requestedAgentId !== data.agent_id) {
        var target = requestedAgentId;
        requestedAgentId = null;
        selectAgent(target);
        return;
      }
      if (hasFixedGreeting(data.agent_id)) { showWorkflowGreeting(data.agent_id); return; }
      typingEl.classList.add("visible");
      sendBtn.disabled = true;
      userInput.disabled = true;
      sendChatPayload({ action: "message", message: "Hello!" });
      return;
    }

    // User-initiated agent switch: show notification and prompt intro
    if (pendingAgentSwitch) {
      pendingAgentSwitch = false;
      var agentMeta = agents.find(function (a) { return a.id === data.agent_id; });
      appendMessage("system", function () { return I18n.t("chat.system"); }, function () {
        return I18n.t("agents.switched", { name: agentMeta ? agentName(agentMeta) : data.agent_id });
      });

      // Fixed greeting (workflow agents, Summarizer + Critique): no LLM call
      if (hasFixedGreeting(data.agent_id)) { showWorkflowGreeting(data.agent_id); return; }

      typingEl.classList.add("visible");
      sendBtn.disabled = true;
      userInput.disabled = true;
      sendChatPayload({ action: "message", message: "Hello! Please introduce yourself briefly." });
      return;
    }

    // Silent reconnect: don't show "Switched to" or re-greet
    return;
  }

  if (data.type === "done") {
    typingEl.classList.remove("visible");
    if (currentAgentBubble && currentAgentText) registerChatText(currentAgentBubble, currentAgentText, requestLanguage);
    currentAgentBubble = null;
    currentAgentText = "";
    sendBtn.disabled = false;
    userInput.disabled = false;
    userInput.focus();
    // Refresh artifact list if currently viewing the artifacts panel
    if (panelArtifacts.style.display !== "none") {
      loadArtifacts();
    }
    // Refresh memory list if currently viewing the memory panel
    if (panelMemory.style.display !== "none") {
      loadMemories();
    }
    return;
  }

  if (data.type === "error") {
    // Frame from the language files; the technical detail from the server is shown as sent.
    var detail = data.content;
    appendMessage("error", function () { return I18n.t("chat.system"); }, function () {
      return I18n.t("chat.server_error", { detail: detail });
    });
    typingEl.classList.remove("visible");
    currentAgentBubble = null;
    sendBtn.disabled = false;
    userInput.disabled = false;
    return;
  }

  // partial or final – stream into the agent bubble
  typingEl.classList.remove("visible");

  currentAgentText = data.content || "";
  if (!currentAgentBubble) {
    currentAgentBubble = appendMessage("agent", friendlyAgentName(data.author), data.content, data.author);
  } else {
    var contentNode = currentAgentBubble.querySelector(".content");
    contentNode.innerHTML = renderMarkdown(data.content);
  }

  chatContainer.scrollTop = chatContainer.scrollHeight;
}

// ── LLM chat answers in the UI language (category B) ────────
//
// Every request carries ui_language: the server asks the chat agent to answer in it. After a
// language switch, the answers already in the history are translated for display: all
// missing answers in ONE request (POST /api/v1/chat/translations, one bundled LLM call per
// source language, checked like the workflow agent texts), cached per message and language
// in the page. The original stays one click away; user messages are never translated.

var chatTexts = [];

function sendChatPayload(payload) {
  requestLanguage = I18n.language;
  payload.ui_language = requestLanguage;
  ws.send(JSON.stringify(payload));
}

function registerChatText(el, markdown, language) {
  var body = el.querySelector(".message-body");
  var badge = document.createElement("button");
  badge.type = "button";
  badge.className = "wr-tr-badge chat-tr-badge";
  body.appendChild(badge);
  var entry = {
    id: "m" + chatTexts.length, content: el.querySelector(".content"), badge: badge,
    original: markdown, language: language, translations: {}, pending: {}, showOriginal: false,
  };
  el.dataset.chatText = entry.id;
  badge.addEventListener("click", function () {
    var record = entry.translations[I18n.language];
    if (!record || record.status !== "TRANSLATED") return;
    entry.showOriginal = !entry.showOriginal;
    renderChatText(entry);
  });
  chatTexts.push(entry);
  renderChatText(entry);
  if (I18n.language !== language) requestChatTranslations(I18n.language);
}

function renderChatText(entry) {
  var language = I18n.language;
  var record = language !== entry.language ? entry.translations[language] : null;
  var translated = record && record.status === "TRANSLATED";
  var showTranslation = translated && !entry.showOriginal;
  entry.content.innerHTML = renderMarkdown(showTranslation ? record.text : entry.original);
  entry.content.lang = showTranslation ? language : entry.language;
  var badge = entry.badge;
  badge.hidden = true;
  badge.disabled = false;
  badge.removeAttribute("aria-pressed");
  badge.title = "";
  if (language === entry.language) return;
  if (translated) {
    badge.hidden = false;
    badge.textContent = I18n.t("translation.from." + entry.language);
    badge.title = I18n.t(entry.showOriginal ? "translation.show_translation" : "translation.show_original");
    badge.setAttribute("aria-pressed", String(entry.showOriginal));
  } else if (entry.pending[language]) {
    badge.hidden = false;
    badge.disabled = true;
    badge.textContent = I18n.t("translation.pending_short");
  } else if (record) {
    badge.hidden = false;
    badge.disabled = true;
    badge.textContent = I18n.t("translation.unavailable_short");
  }
}

function requestChatTranslations(language) {
  var missing = chatTexts.filter(function (e) {
    return e.language !== language && !e.translations[language] && !e.pending[language];
  }).slice(0, 40);
  if (!missing.length) return;
  missing.forEach(function (e) { e.pending[language] = true; renderChatText(e); });
  var done = function (results) {
    missing.forEach(function (e) {
      delete e.pending[language];
      var result = results && results[e.id];
      // UNAVAILABLE / DISABLED / errors are not kept: the next switch tries again.
      e.translations[language] = result
        ? { status: result.status, text: result.text, transient: result.status !== "TRANSLATED" && result.status !== "REJECTED" }
        : { status: "UNAVAILABLE", text: null, transient: true };
      renderChatText(e);
    });
  };
  fetch("/api/v1/chat/translations", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      target_language: language,
      items: missing.map(function (e) { return { id: e.id, text: e.original, source_language: e.language }; }),
    }),
  })
    .then(function (r) { return r.ok ? r.json() : null; })
    .then(function (body) { done(body ? body.results : null); })
    .catch(function () { done(null); });
}

I18n.onChange(function (language) {
  chatTexts.forEach(function (e) {
    Object.keys(e.translations).forEach(function (l) {
      if (e.translations[l].transient && l !== language) delete e.translations[l];
    });
  });
  requestChatTranslations(language);
  chatTexts.forEach(renderChatText);
});

// ── Send user message ───────────────────────────────────────

function sendMessage() {
  if (fileReadInProgress) return;
  var text = userInput.value.trim();
  if (isWorkflowAgent(selectedAgentId)) { sendPlace(text); return; }
  var hasFiles = pendingFiles.length > 0;
  if ((!text && !hasFiles) || !ws || ws.readyState !== WebSocket.OPEN) return;

  // Build display text
  var displayText = text;
  if (hasFiles) {
    var names = pendingFiles.map(function (f) { return "\uD83D\uDCCE " + f.name; }).join("\n");
    displayText = hasFiles && text ? names + "\n\n" + text : names;
  }
  appendMessage("user", function () { return I18n.t("chat.you"); }, displayText);

  // Build payload
  var payload = { action: "message", message: text || "" };
  if (hasFiles) {
    payload.files = pendingFiles.map(function (f) {
      return { name: f.name, mime: f.mime, data: f.base64 };
    });
  }
  sendChatPayload(payload);

  userInput.value = "";
  clearPendingFiles();
  sendBtn.disabled = true;
  userInput.disabled = true;
  typingEl.classList.add("visible");
  chatContainer.scrollTop = chatContainer.scrollHeight;
}

/**
 * Weather Risk Management KI-Agent: the typed place starts the existing programmatic
 * workflow. The chat only shows its validated step events (see weather_risk_chat.js).
 *
 * With a place chosen in the place search ("@Olt" → chip "[📍 Olten, SO]"), the first chip's
 * place is analysed, the rest of the text is the question, and the chosen places with their
 * coordinates are sent along ({message, locations}). Without a chip the text is the place.
 */
function sendPlace(text) {
  if (!text || workflowRunning) return;
  var parsed = PlaceSearch.extract(text);
  var place = parsed.locations.length ? parsed.locations[0].name : text;
  var question = parsed.locations.length && parsed.message !== place ? parsed.message : "";
  appendMessage("user", function () { return I18n.t("chat.you"); }, PlaceSearch.render(text));
  if (parsed.locations.length > 1) {
    appendMessage("system", function () { return I18n.t("chat.system"); }, function () {
      return I18n.t("places.first_only", { place: parsed.locations[0].label });
    });
  }
  userInput.value = "";
  PlaceSearch.close();
  WeatherRiskChat.busy(WeatherRiskChat.start(place, { question: question, locations: parsed.locations }));
}

WeatherRiskChat.busy = function (promise) {
  workflowRunning = true;
  setInputEnabled(false);
  return Promise.resolve(promise).finally(function () {
    workflowRunning = false;
    setInputEnabled(true);
  });
};

// ── DOM helpers ─────────────────────────────────────────────

function appendMessage(role, author, text, agentId) {
  // author and text may be functions: they are re-rendered when the language changes.
  var el = document.createElement("div");
  el.className = "message " + role;

  // Look up icon for agent and user messages
  var iconHtml = "";
  if (role === "agent") {
    var lookupId = agentId || selectedAgentId;
    var agentMeta = agents.find(function (a) { return a.id === lookupId; });
    var icon = agentMeta ? agentMeta.icon : "\uD83E\uDD16";
    iconHtml = '<span class="message-icon">' + icon + '</span>';
  } else if (role === "user") {
    iconHtml = '<span class="message-icon">😊</span>';
  }

  el.innerHTML =
    iconHtml +
    '<div class="message-body">' +
      '<div class="author"></div>' +
      '<div class="content"></div>' +
    '</div>';
  var authorNode = el.querySelector(".author");
  var contentNode = el.querySelector(".content");
  if (typeof author === "function") I18n.bind(authorNode, author);
  else authorNode.textContent = author;
  if (typeof text === "function") I18n.bind(contentNode, text);
  else if (text instanceof Node) contentNode.appendChild(text);  // e.g. a user message with place chips
  else if (role === "agent") contentNode.innerHTML = renderMarkdown(text);  // agent messages get markdown
  else contentNode.textContent = text;
  chatContainer.appendChild(el);
  chatContainer.scrollTop = chatContainer.scrollHeight;
  return el;
}

/**
 * Render markdown text to safe HTML via marked.js.
 * Falls back to escaped plain text if marked is unavailable.
 */
function renderMarkdown(text) {
  if (typeof marked !== "undefined" && marked.parse) {
    return marked.parse(text, { breaks: true });
  }
  return escapeHtml(text);
}

function escapeHtml(str) {
  var d = document.createElement("div");
  d.textContent = str;
  return d.innerHTML;
}

/**
 * Map a raw agent author id (e.g. "summarizer_agent") to its
 * friendly label from the loaded agents list. Falls back to "Agent".
 */
function friendlyAgentName(author) {
  if (!author) return "Agent";
  var meta = agents.find(function (a) { return a.id === author; });
  return meta ? agentName(meta) : author.replace(/_/g, " ").replace(/\b\w/g, function (c) { return c.toUpperCase(); });
}

// ── Keyboard shortcut ───────────────────────────────────────

userInput.addEventListener("keydown", function (e) {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    sendMessage();
  }
});
// ── File upload handling ───────────────────────────────────────

fileInput.addEventListener("change", function () {
  var file = fileInput.files[0];
  fileInput.value = "";  // reset so same file can be re-selected
  if (!file) return;
  if (!/\.(txt|md|pdf)$/i.test(file.name)) {
    appendMessage("error", function () { return I18n.t("chat.system"); }, function () { return I18n.t("chat.file_unsupported"); });
    return;
  }
  if (!file.size || file.size > 2 * 1024 * 1024) {
    appendMessage("error", function () { return I18n.t("chat.system"); }, function () { return I18n.t("chat.file_size"); });
    return;
  }
  var reader = new FileReader();
  var generation = ++fileReadGeneration;
  fileReadInProgress = true;
  uploadBtn.disabled = true;
  reader.onload = function () {
    if (!acceptsFiles(selectedAgentId) || generation !== fileReadGeneration) return;
    pendingFiles = [{
      name: file.name,
      size: file.size,
      mime: file.type || "application/octet-stream",
      base64: reader.result.split(",")[1]
    }];
    renderFilePreview();
  };
  reader.onerror = function () {
    appendMessage("error", function () { return I18n.t("chat.system"); }, function () { return I18n.t("chat.file_read_error"); });
  };
  reader.onloadend = function () {
    fileReadInProgress = false;
    uploadBtn.disabled = false;
  };
  reader.readAsDataURL(file);
});

function renderFilePreview() {
  filePreviewBar.innerHTML = "";
  if (pendingFiles.length === 0) {
    filePreviewBar.classList.remove("has-files");
    return;
  }
  filePreviewBar.classList.add("has-files");
  pendingFiles.forEach(function (f, idx) {
    var chip = document.createElement("div");
    chip.className = "file-chip";
    chip.innerHTML =
      '<span class="file-name">' + escapeHtml(f.name) + "</span>" +
      '<span class="file-size">' + formatFileSize(f.size) + "</span>" +
      '<button class="file-remove" title="' + escapeHtml(I18n.t("chat.file_remove")) + '">&times;</button>';
    chip.querySelector(".file-remove").onclick = function () {
      pendingFiles.splice(idx, 1);
      renderFilePreview();
    };
    filePreviewBar.appendChild(chip);
  });
}

function clearPendingFiles() {
  pendingFiles = [];
  renderFilePreview();
}

function formatFileSize(bytes) {
  if (bytes < 1024) return bytes + " B";
  if (bytes < 1048576) return (bytes / 1024).toFixed(1) + " KB";
  return (bytes / 1048576).toFixed(1) + " MB";
}
// ── New session ─────────────────────────────────────────────

var confirmModal  = document.getElementById("confirm-modal");
var modalConfirm  = document.getElementById("modal-confirm");
var modalCancel   = document.getElementById("modal-cancel");

function requestNewSession() {
  if (!ws || ws.readyState !== WebSocket.OPEN) return;
  confirmModal.classList.add("visible");
}

modalCancel.addEventListener("click", function () {
  confirmModal.classList.remove("visible");
});

modalConfirm.addEventListener("click", function () {
  confirmModal.classList.remove("visible");
  ws.send(JSON.stringify({ action: "new_session" }));
  chatContainer.innerHTML = "";
  appendMessage("system", function () { return I18n.t("chat.system"); }, function () { return I18n.t("chat.new_session_started"); });
  if (hasFixedGreeting(selectedAgentId)) showWorkflowGreeting(selectedAgentId);
});

confirmModal.addEventListener("click", function (e) {
  if (e.target === confirmModal) confirmModal.classList.remove("visible");
});

// ── Sidebar resize ──────────────────────────────────────────

(function initSidebarResize() {
  var handle = document.getElementById("sidebar-resize-handle");
  if (!handle) return;

  var dragging = false;

  handle.addEventListener("mousedown", function (e) {
    e.preventDefault();
    dragging = true;
    handle.classList.add("dragging");
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
  });

  document.addEventListener("mousemove", function (e) {
    if (!dragging) return;
    var newWidth = e.clientX;
    if (newWidth < 180) newWidth = 180;
    if (newWidth > 500) newWidth = 500;
    sidebar.style.width = newWidth + "px";
  });

  document.addEventListener("mouseup", function () {
    if (!dragging) return;
    dragging = false;
    handle.classList.remove("dragging");
    document.body.style.cursor = "";
    document.body.style.userSelect = "";
  });
})();

// ── Boot ────────────────────────────────────────────────────

// Connect only once the agent list is known, so ?agent=<id> and workflow agents are recognised.
I18n.init().finally(function () {
  setConnectionState("header.disconnected");
  loadAgents().finally(connect);
});
