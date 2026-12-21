/* HearParse · Centralized State Store, Shared UI Flags & Pure DOM Helpers */

export const state = {
  current_workspace: "",
  workspace_name: "",
  recent_workspaces: [],
  transcript: [],
  analysis: { summary: "", open_questions: [], code_conflicts: [], confirmed_requirements: [], rejected_decisions: [] },
  hotwords: { workspace: "", manual: [], manual_text: "", candidates: [], effective: [] },
  repo_map: null,
  linked_repos: [],
  memory_ledger: null,
  prd_markdown: "",
  audio: { running: false },
  asr: {},
  agent_status: { connected: false, status: "waiting", message: "等待 AI 助手接入" },
  ai_runner: null,
  hotkey: null,
  telemetry: null,
  mcp: null,
  short_command: "",
  full_prompt: "",
};

export function mergeState(patch) {
  if (patch && typeof patch === "object") {
    Object.assign(state, patch);
  }
  return state;
}

export const ui = {
  theme: "light",
  stage: "prep", // "prep" | "live" | "review"
  stageAutoInit: false,
  auditStripOpen: false,
  evidenceOpen: false,
  evidenceTab: "transcript",
  evidenceWidth: 440,
  takeoverWidth: null,
  activeHistoryId: "",
  fastStartedAt: new Map(),
  verifiedReceipts: new Map(),
  reqOwnerFilter: "all",
  prdView: "preview",
  settingsTab: "ws",
  seenPrimed: false,
  freshIds: new Set(),
  freshTimer: 0,
  prevQCount: null,
  prevConflictCount: null,
  rejectedExpanded: false,
  compactTab: "conflicts",
  unseenTx: 0,
  pendingFlipTimer: 0,
  reviewMode: false,
};

export const seen = {
  questions: new Set(),
  conflicts: new Set(),
  requirements: new Set(),
  rejected: new Set(),
};

export const compactAlerts = { questions: false, conflicts: false };
export const winFlags = { desktop: false, maximized: false, on_top: false, compact: false };
export const codePreviewState = {
  rawRef: "",
  path: "",
  start: 1,
  end: 1,
  total: 0,
  text: "",
  reqSeq: 0,
  returnFocus: null,
};

/* Cross-module hooks registered once by main.js to keep module graph strictly acyclic */
export const hooks = {
  renderAll: () => {},
  renderPipeline: () => {},
  renderAgentStatus: () => {},
  renderAppMeta: () => {},
  renderPrdBody: () => {},
  renderMarkdown: (md) => String(md || ""),
  renderTranscript: () => {},
  renderAnalysis: () => {},
  chipsHtml: () => "",
  entryRefChipsHtml: () => "",
  refreshGuide: () => {},
  syncRolePickerUI: () => {},
  syncConflictOverflow: () => {},
  setCompactTab: () => {},
  maybePromptSessionEnd: () => {},
  openAgentModal: () => {},
  openSettingsModal: () => {},
  enterReviewMode: () => {},
  exitReviewMode: () => {},
  onReviewAnalysisUpdated: () => {},
  exitCompactAndUnpin: () => {},
  syncShellStage: () => {},
  applyTheme: () => {},
  invalidateAudioThemeCache: () => {},
  openEvidenceDrawer: () => {},
  closeEvidenceDrawer: () => {},
  syncAuditStrip: () => {},
  loadHistoryDrawer: () => {},
};

export function registerHooks(map) {
  Object.assign(hooks, map);
}

export const $ = (id) => document.getElementById(id);
export const reducedMotion = () =>
  window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
export const pad2 = (n) => String(Math.max(0, n | 0)).padStart(2, "0");
export const icon = (name) => `<svg class="i" aria-hidden="true"><use href="#i-${name}"/></svg>`;

export function escapeHtml(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function parseRepoFileRef(rawRef) {
  const raw = String(rawRef || "").trim();
  const m = raw.match(/^\[([^\[\]\/\\]+)\][\/\\](.+)$/);
  if (m) {
    return { alias: m[1].trim(), rel: m[2].trim(), raw };
  }
  return { alias: "", rel: raw, raw };
}

export function formatOffsetMmss(offsetSec) {
  if (offsetSec === null || offsetSec === undefined || typeof offsetSec === "boolean") return "";
  const sec = Number(offsetSec);
  if (!Number.isFinite(sec) || sec < 0) return "";
  const total = Math.floor(sec);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return `${h}:${pad2(m)}:${pad2(s)}`;
  return `${pad2(m)}:${pad2(s)}`;
}

export function formatEntryAnchorLabel(entryId, offsetSec = undefined) {
  const id = parseInt(String(entryId ?? "").replace(/^#/, ""), 10);
  if (!Number.isFinite(id) || id <= 0) return "";
  let off = offsetSec;
  if (off === undefined) {
    const found = (state.transcript || []).find((e) => e && Number(e.id) === id);
    off = found ? found.offset_sec : null;
  }
  const mmss = formatOffsetMmss(off);
  return mmss ? `#${pad2(id)} · ${mmss}` : `#${pad2(id)}`;
}

export function formatHistoryShortDate(meetingDate) {
  const raw = String(meetingDate || "").trim();
  const m = raw.match(/^\d{4}-(\d{2}-\d{2})/);
  return m ? m[1] : raw;
}

/* Build orphan-proof borderless metadata line: glues trailing provenance (AI / 已审定) to the preceding unit */
export function buildOrphanProofMeta(units, tailHtml = "") {
  const clean = (Array.isArray(units) ? units : []).filter(Boolean);
  const tail = String(tailHtml || "").trim();
  if (!clean.length && !tail) return "";
  if (tail && clean.length) {
    const last = clean[clean.length - 1];
    clean[clean.length - 1] = `<span class="meta-unit">${last}<span class="meta-dot" aria-hidden="true">·</span>${tail}</span>`;
  } else if (tail) {
    clean.push(`<span class="meta-unit">${tail}</span>`);
  }
  return `<div class="meta-line">${clean
    .map((u, i) => (i === 0 ? `<span class="meta-unit">${u}</span>` : `<span class="meta-unit"><span class="meta-dot" aria-hidden="true">·</span>${u}</span>`))
    .join("")}</div>`;
}

export function showToast(msg, tone) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.toggle("err", tone === "err");
  el.classList.add("show");
  clearTimeout(el._timer);
  el._timer = setTimeout(() => el.classList.remove("show"), 2700);
}


export async function writeClipboard(text) {
  try {
    await navigator.clipboard.writeText(text);
  } catch (_) {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
  }
}

export function pctToDb(pct) {
  const v = Math.max(0, Math.min(100, Number(pct) || 0));
  if (v <= 0.5) return "-∞ dB";
  const db = Math.max(-42, 20 * Math.log10(v / 100));
  return `${db.toFixed(1)} dB`;
}

/* ───────── macOS Sliding-Pill Segmented Control Helper ───────── */
export function positionSegThumb(segEl, animate = true) {
  if (!segEl) return;
  const thumb = segEl.querySelector(".seg-thumb");
  const active = segEl.querySelector('button[aria-pressed="true"]');
  if (!thumb || !active) return;
  const w = active.offsetWidth;
  const x = active.offsetLeft;
  if (w === 0) return;
  if (!animate || reducedMotion()) segEl.classList.add("no-anim");
  thumb.style.width = `${w}px`;
  thumb.style.transform = `translateX(${x}px)`;
  if (!animate || reducedMotion()) {
    void thumb.offsetWidth;
    segEl.classList.remove("no-anim");
  }
}

export function initSegmentedControls() {
  const segs = [$("reqSeg"), $("prdSeg"), $("settingsSeg")].filter(Boolean);
  const syncAll = () => segs.forEach((s) => positionSegThumb(s, false));
  if ("ResizeObserver" in window) {
    const ro = new ResizeObserver(syncAll);
    segs.forEach((s) => ro.observe(s));
  } else {
    window.addEventListener("resize", syncAll);
  }
  requestAnimationFrame(syncAll);
}

export function agentLabel() {
  const st = state.agent_status || {};
  return (st.connected && st.agent_name) ? st.agent_name : "AI 助手";
}

/* ───────── Real Transcript ↔ Question Timestamp Linkage ───────── */
export function buildLinkMaps() {
  const qToEntry = new Map();
  const entryToQs = new Map();
  const tx = state.transcript || [];
  const qs = (state.analysis && state.analysis.open_questions) || [];
  if (!tx.length || !qs.length) return { qToEntry, entryToQs };

  const byTs = new Map(tx.map((e) => [String(e.ts || ""), e]));
  const byId = new Map(tx.map((e) => [String(e.id), e]));

  qs.forEach((q) => {
    if (q.resolved) return;
    const hay = `${q.reason || ""} ${q.question || ""}`;
    let matched = null;
    const tsM = hay.match(/\b(\d{2}:\d{2}:\d{2})\b/);
    if (tsM && byTs.has(tsM[1])) matched = byTs.get(tsM[1]);
    if (!matched) {
      const idM = hay.match(/#(\d+)\b/);
      if (idM && byId.has(idM[1])) matched = byId.get(idM[1]);
    }
    if (matched) {
      qToEntry.set(q.id, matched);
      const list = entryToQs.get(matched.id) || [];
      list.push(q.id || "追问");
      entryToQs.set(matched.id, list);
    }
  });
  return { qToEntry, entryToQs };
}

export function isCompactViewport() {
  return document.documentElement.classList.contains("is-compact") ||
    (window.matchMedia && window.matchMedia("(max-width: 480px)").matches);
}

export const keyQ = (q) => q.id || "q:" + q.question;
export const keyC = (c) => c.id || "c:" + c.title;
export const keyR = (r) => r.id || "r:" + r.content;
export const keyD = (d) => d.id || "d:" + d.proposal;


export function isAiReady() {
  const ag = state.agent_status || {};
  const runner = state.ai_runner || {};
  return Boolean(ag.connected || (runner.ready_default && runner.ready_default.available));
}

export function hasSessionContent() {
  if ((state.transcript || []).length > 0) return true;
  const a = state.analysis || {};
  return Boolean(
    (a.open_questions && a.open_questions.length) ||
    (a.code_conflicts && a.code_conflicts.length) ||
    (a.confirmed_requirements && a.confirmed_requirements.length) ||
    (a.rejected_decisions && a.rejected_decisions.length)
  );
}
