/* HearParse · Open Questions (FLIP), Code Conflicts, Confirmed Requirements & Rejected Decisions */
import {
  $, buildLinkMaps, compactAlerts, escapeHtml, formatEntryAnchorLabel,
  formatHistoryShortDate, formatOffsetMmss, hooks, icon,
  keyC, keyD, keyQ, keyR, pad2, parseRepoFileRef, positionSegThumb, reducedMotion,
  seen, showToast, state, ui, writeClipboard,
} from "./store.js";
import { api } from "./api.js";


export function setCompactTab(tab) {
  if (!["questions", "conflicts", "reqs", "transcript"].includes(tab)) return;
  ui.compactTab = tab;
  if (tab === "questions") compactAlerts.questions = false;
  if (tab === "conflicts") compactAlerts.conflicts = false;
  const main = $("mainWorkspace");
  if (main) main.dataset.ctab = tab;
  renderCompactTabs();
  if (tab === "reqs") requestAnimationFrame(() => positionSegThumb($("reqSeg"), false));
  if (tab === "conflicts") requestAnimationFrame(syncConflictOverflow);
}

export function renderCompactTabs() {
  const a = state.analysis || {};
  const openQ = (a.open_questions || []).filter((q) => !q.resolved).length;
  const cLen = (a.code_conflicts || []).length;
  const rLen = (a.confirmed_requirements || []).length;
  const tLen = (state.transcript || []).length;
  if ($("ctCntQ")) $("ctCntQ").textContent = String(openQ);
  if ($("ctCntC")) $("ctCntC").textContent = String(cLen);
  if ($("ctCntR")) $("ctCntR").textContent = String(rLen);
  if ($("ctCntT")) $("ctCntT").textContent = String(tLen);
  const nav = $("compactTabs");
  if (!nav) return;
  nav.querySelectorAll("button[data-ctab]").forEach((btn) => {
    const key = btn.dataset.ctab;
    btn.setAttribute("aria-selected", String(key === ui.compactTab));
    btn.classList.toggle("has-alert-p0", key === "questions" && compactAlerts.questions);
    btn.classList.toggle("has-alert-err", key === "conflicts" && compactAlerts.conflicts);
  });
}


export function primeSeen() {
  const a = state.analysis || {};
  seen.questions = new Set((a.open_questions || []).map(keyQ));
  seen.conflicts = new Set((a.code_conflicts || []).map(keyC));
  seen.requirements = new Set((a.confirmed_requirements || []).map(keyR));
  seen.rejected = new Set((a.rejected_decisions || []).map(keyD));
  ui.prevQCount = (a.open_questions || []).filter((q) => !q.resolved).length;
  ui.prevConflictCount = (a.code_conflicts || []).length;
  ui.rejectedExpanded = false;
  compactAlerts.questions = false;
  compactAlerts.conflicts = false;
  ui.seenPrimed = true;
}

export function markFresh() {
  if (!ui.seenPrimed) { primeSeen(); return; }
  const a = state.analysis || {};
  const scan = (list, key, set, onNew) => list.forEach((x) => {
    const k = key(x);
    if (!set.has(k)) {
      set.add(k);
      ui.freshIds.add(k);
      if (onNew) onNew(x);
    }
  });
  scan(a.open_questions || [], keyQ, seen.questions, (q) => {
    if (!q.resolved && String(q.priority || "").toLowerCase() === "high" && ui.compactTab !== "questions") {
      compactAlerts.questions = true;
    }
  });
  scan(a.code_conflicts || [], keyC, seen.conflicts, (c) => {
    const sev = String(c.severity || "warning").toLowerCase();
    const isHigh = sev === "critical" || sev === "error" || sev === "high" || sev === "严重" || sev === "高";
    if ((isHigh || ui.prevConflictCount === 0) && ui.compactTab !== "conflicts") {
      compactAlerts.conflicts = true;
    }
  });
  scan(a.confirmed_requirements || [], keyR, seen.requirements);
  scan(a.rejected_decisions || [], keyD, seen.rejected);
  clearTimeout(ui.freshTimer);
  ui.freshTimer = setTimeout(() => { ui.freshIds = new Set(); }, 2200);
}

function updateKpiCounter(nextVal) {
  const el = $("cntQuestions");
  el.textContent = pad2(nextVal);
  el.classList.toggle("is-zero", nextVal === 0);
  if (ui.prevQCount !== null && ui.prevQCount !== nextVal && !reducedMotion()) {
    el.classList.remove("roll-up", "roll-down");
    void el.offsetWidth;
    el.classList.add(nextVal > ui.prevQCount ? "roll-up" : "roll-down");
  }
  ui.prevQCount = nextVal;
}

function stageBadgeHtml(item) {
  if (!item || item.confidence_stage !== "fast") return "";
  return `<span class="stage-badge is-fast" title="快检通道初步预警，后台正在深度核验代码行号">快检中…</span>`;
}

export function formatCardForChat(category, item) {
  if (!item) return "";
  if (category === "requirement") {
    const ot = item.owner_type || "unassigned";
    const owner = ot === "me" ? (item.owner || (state.my_profile && state.my_profile.display_label) || "我") : (ot === "other" ? (item.owner || "其他同事") : "待认领");
    const mod = item.module || "通用";
    const files = (item.related_files || []).filter(Boolean);
    const fTxt = files.length ? `（关联代码：${files.join("、")}）` : "";
    return `【需求确认｜归属：${owner}｜模块：${mod}】${item.content || ""}${fTxt}`;
  }
  if (category === "question") {
    const prio = String(item.priority || "medium").toLowerCase();
    const pLbl = prio === "high" ? "P0" : (prio === "low" ? "补充" : "P1");
    const reason = item.reason ? ` — ${item.reason}` : "";
    const files = (item.related_files || []).filter(Boolean);
    const fTxt = files.length ? `（关联代码：${files.join("、")}）` : "";
    return `【待确认｜${pLbl}】${item.question || ""}${reason}${fTxt}`;
  }
  if (category === "conflict") {
    const raw = String(item.severity || "warning").toLowerCase();
    const sLbl = (raw === "error" || raw === "critical" || raw === "high") ? "严重" : (raw === "info" ? "提示" : "风险");
    const ctype = String(item.conflict_type || "code").toLowerCase();
    const href = item.history_ref && typeof item.history_ref === "object" ? item.history_ref : null;
    const tag = ctype === "history_rejected"
      ? `历史否决重提｜${sLbl}`
      : (ctype === "history_decision" ? `推翻往期拍板｜${sLbl}` : `代码风险｜${sLbl}`);
    const detail = item.detail ? `：${item.detail}` : "";
    const fTxt = item.file ? `（${item.file}）` : "";
    const hTxt = href ? `［来源：${href.meeting_date ? `${href.meeting_date} ` : ""}${href.meeting_title || href.archive_id}］` : "";
    return `【${tag}】${item.title || ""}${detail}${fTxt}${hTxt}`;
  }
  if (category === "rejected") {
    const reason = item.reason ? ` — 原因：${item.reason}` : "";
    return `【已否决方案】${item.proposal || ""}${reason}`;
  }
  return "";
}

export async function copyCardForChat(category, itemId) {
  const a = state.analysis || {};
  const listMap = {
    question: a.open_questions || [],
    conflict: a.code_conflicts || [],
    requirement: a.confirmed_requirements || [],
    rejected: a.rejected_decisions || [],
  };
  const arr = listMap[category] || [];
  const item = arr.find((x) => x && String(x.id) === String(itemId));
  if (!item) return;
  const txt = formatCardForChat(category, item);
  if (!txt) return;
  await writeClipboard(txt);
  showToast("已复制该条结论，可直接粘贴至飞书/钉钉群");
}

function ideBtnTitle() {
  const map = { vscode: "VS Code", cursor: "Cursor", windsurf: "Windsurf", pycharm: "PyCharm", idea: "IntelliJ IDEA", auto: "本地 IDE", custom: "自定义编辑器" };
  const pref = (state.settings && state.settings.preferred_ide) || "vscode";
  return `在 ${map[pref] || "本地 IDE"} 中打开并定位行号`;
}

export function chipsHtml(files) {
  const list = (files || []).filter(Boolean);
  if (!list.length) return "";
  const ideTitle = escapeHtml(ideBtnTitle());
  return `<div class="chips">${list.map((f) => {
    const parsed = parseRepoFileRef(f);
    const repoTag = parsed.alias
      ? `<span class="chip-repo-badge" title="关联只读仓库：${escapeHtml(parsed.alias)}">${escapeHtml(parsed.alias)}</span>`
      : "";
    return `<span class="chip-group">` +
      `<button class="chip" type="button" data-preview-file="${escapeHtml(f)}" title="点击只读预览源码：${escapeHtml(f)}">${icon("file")}${repoTag}<span>${escapeHtml(parsed.rel || f)}</span></button>` +
      `<button class="chip-ide-btn" type="button" data-open-ide="${escapeHtml(f)}" title="${ideTitle}" aria-label="${ideTitle}：${escapeHtml(f)}">${icon("ext")}</button>` +
    `</span>`;
  }).join("")}</div>`;
}

export function entryRefChipsHtml(ids) {
  const list = (Array.isArray(ids) ? ids : [])
    .map((n) => parseInt(String(n).replace(/^#/, ""), 10))
    .filter((n) => Number.isFinite(n) && n > 0);
  if (!list.length) return "";
  return list.map((id) => {
    const lbl = formatEntryAnchorLabel(id) || `#${pad2(id)}`;
    return `<button class="src-ref-btn" type="button" data-jump-eid="${id}" title="跳转到原话 ${escapeHtml(lbl)}">${escapeHtml(lbl)}</button>`;
  }).join("");
}

function historyConflictBadgeHtml(c) {
  const ctype = String((c && c.conflict_type) || "code").toLowerCase();
  const href = c && c.history_ref && typeof c.history_ref === "object" ? c.history_ref : null;
  if (!href || (ctype !== "history_decision" && ctype !== "history_rejected")) return "";
  const shortDate = formatHistoryShortDate(href.meeting_date);
  const label = ctype === "history_rejected" ? "否决方案重提" : "推翻往期拍板";
  const cls = ctype === "history_rejected" ? "is-rejected" : "is-decision";
  const txt = shortDate ? `${label} · ${shortDate}` : label;
  return `<span class="hist-badge ${cls}" title="来自历史会议：${escapeHtml(href.meeting_title || href.archive_id)}">${escapeHtml(txt)}</span>`;
}

function historyConflictFooterHtml(c) {
  const ctype = String((c && c.conflict_type) || "code").toLowerCase();
  const href = c && c.history_ref && typeof c.history_ref === "object" ? c.history_ref : null;
  if (!href || !href.archive_id || (ctype !== "history_decision" && ctype !== "history_rejected")) return "";
  const title = href.meeting_title || href.archive_id;
  const datePart = href.meeting_date ? `（${href.meeting_date}）` : "";
  return `<div class="hist-ref-row">` +
    `<button class="hist-ref-btn" type="button" data-open-history-ref="${escapeHtml(href.archive_id)}" title="点击查看该历史归档的完整原结论与否决原因">` +
      `<span>来源会议：${escapeHtml(title)}${escapeHtml(datePart)}</span>` +
      `<span class="hist-ref-act">查看原结论 →</span>` +
    `</button>` +
  `</div>`;
}

function renderQuestionsWithFlip(qs, qToEntry, useFlip) {
  const container = $("questionsList");
  if (!qs.length) {
    container.innerHTML = `<div class="empty-box"><div class="glyph">问</div><h3>暂无待确认追问</h3><p>讨论开始后，AI 会对照当前工作区代码，在这里实时列出边界条件、字段定义与缺失细节。</p></div>`;
    return;
  }

  // Preserve focus & capture BEFORE rects for FLIP
  const activeBtn = document.activeElement && document.activeElement.closest && document.activeElement.closest("[data-toggle-q]");
  const focusedQid = activeBtn ? activeBtn.dataset.toggleQ : null;
  const oldRects = new Map();
  if (useFlip && !reducedMotion()) {
    container.querySelectorAll(".q-card[data-qid]").forEach((el) => {
      oldRects.set(el.dataset.qid, el.getBoundingClientRect().top);
    });
  }

  const order = { high: 0, medium: 1, low: 2 };
  const sorted = qs.map((q, i) => ({ q, i })).sort((x, y) =>
    (Number(!!x.q.resolved) - Number(!!y.q.resolved)) ||
    ((order[(x.q.priority || "medium").toLowerCase()] ?? 1) - (order[(y.q.priority || "medium").toLowerCase()] ?? 1)) ||
    (x.i - y.i)
  );

  container.innerHTML = sorted.map(({ q }) => {
    const prio = (q.priority || "medium").toLowerCase();
    const isRes = !!q.resolved;
    const prioLabel = isRes ? "已问清" : (prio === "high" ? "P0 优先追问" : (prio === "low" ? "补充" : "P1 建议确认"));
    const prioCls = isRes ? "green" : (prio === "high" ? "orange-solid" : (prio === "low" ? "neutral" : "azure"));
    const k = keyQ(q);
    const linked = qToEntry.get(q.id);
    const isFast = q.confidence_stage === "fast";
    return `<article class="q-card prio-${escapeHtml(prio)} ${isRes ? "resolved" : ""} ${isFast ? "is-fast-stage" : ""} ${ui.freshIds.has(k) ? "is-fresh" : ""}" data-qid="${escapeHtml(k)}" data-item-id="${escapeHtml(q.id || "")}">
      <button class="tick" type="button" role="checkbox" aria-checked="${isRes ? "true" : "false"}" aria-label="${isRes ? "标记为未确认" : "标记为已确认"}" data-toggle-q="${escapeHtml(q.id)}">${icon("check")}</button>
      <div class="q-body">
        <div class="q-top">
          <span class="q-meta">
            <span class="pill ${prioCls}">${prioLabel}</span>
            ${q.id ? `<span class="q-id">${escapeHtml(String(q.id).toUpperCase())}</span>` : ""}
          </span>
          <span style="display:inline-flex;align-items:center;gap:6px">
            ${stageBadgeHtml(q)}
            ${linked ? (() => {
              const mmss = formatOffsetMmss(linked.offset_sec);
              const lbl = mmss ? `#${pad2(linked.id)} · ${mmss}` : `关联原话 ${linked.ts}`;
              return `<button class="q-jump" type="button" data-jump-eid="${escapeHtml(linked.id)}" title="跳转到原话 #${pad2(linked.id)}">${escapeHtml(lbl)}</button>`;
            })() : ""}
            <button class="card-copy-btn" type="button" data-copy-card="question:${escapeHtml(q.id || "")}" title="一键复制该条追问" aria-label="复制该条追问">${icon("copy")}</button>
          </span>
        </div>
        <h3 class="q-title">${escapeHtml(q.question)}</h3>
        ${q.reason ? `<p class="q-reason">${escapeHtml(q.reason)}</p>` : ""}
        ${chipsHtml(q.related_files)}
      </div>
    </article>`;
  }).join("");

  // Apply FLIP vertical glide on cards that changed position
  if (oldRects.size > 0 && !reducedMotion()) {
    container.querySelectorAll(".q-card[data-qid]").forEach((el) => {
      const prevTop = oldRects.get(el.dataset.qid);
      if (prevTop === undefined) return;
      const dy = prevTop - el.getBoundingClientRect().top;
      if (Math.abs(dy) < 1) return;
      el.style.transition = "none";
      el.style.transform = `translateY(${dy}px)`;
      requestAnimationFrame(() => {
        requestAnimationFrame(() => {
          el.style.transition = "transform .34s cubic-bezier(.22, 1, .36, 1)";
          el.style.transform = "";
          el.addEventListener("transitionend", () => { el.style.transition = ""; }, { once: true });
        });
      });
    });
  }

  if (focusedQid) {
    const nextBtn = container.querySelector(`[data-toggle-q="${CSS.escape(focusedQid)}"]`);
    if (nextBtn) nextBtn.focus({ preventScroll: true });
  }
}

let conflictsExpanded = false;
export function syncConflictOverflow() {
  const mod = $("modConflict");
  const list = $("conflictsList");
  const btn = $("btnConflictExpand");
  const lbl = $("conflictExpandLabel");
  const fade = $("conflictFade");
  const moreBtn = $("conflictMoreBtn");
  if (!mod || !list || !btn || !fade) return;
  const cards = list.querySelectorAll(".c-card");
  if (!cards.length) {
    conflictsExpanded = false;
    mod.classList.remove("is-expanded");
    btn.hidden = true;
    fade.classList.remove("show");
    return;
  }
  const overflowPx = list.scrollHeight - list.clientHeight;
  const overflows = overflowPx > 28;
  btn.hidden = !overflows && !conflictsExpanded;
  btn.setAttribute("aria-expanded", String(conflictsExpanded));
  lbl.textContent = conflictsExpanded ? "收起" : "展开";

  const atBottom = list.scrollTop + list.clientHeight >= list.scrollHeight - 12;
  const showFade = overflows && !atBottom && !conflictsExpanded && (cards.length > 2 || overflowPx > 56);
  fade.classList.toggle("show", showFade);
  if (showFade && moreBtn) {
    const listBottom = list.getBoundingClientRect().bottom - 14;
    let hiddenCount = 0;
    cards.forEach((el) => {
      const r = el.getBoundingClientRect();
      if (r.top + Math.min(28, r.height * 0.5) > listBottom) hiddenCount++;
    });
    moreBtn.textContent = hiddenCount > 0 ? `还有 ${hiddenCount} 条 · 展开` : "展开全部";
  }
}

let conflictSyncTimer = 0;
export function toggleConflictExpand() {
  const mod = $("modConflict");
  if (!mod || mod.classList.contains("is-empty")) return;
  conflictsExpanded = !conflictsExpanded;
  mod.classList.toggle("is-expanded", conflictsExpanded);
  if (!conflictsExpanded) $("conflictsList").scrollTop = 0;
  syncConflictOverflow();
  clearTimeout(conflictSyncTimer);
  conflictSyncTimer = setTimeout(syncConflictOverflow, 320);
}

export function renderConflicts(cs) {
  const mod = $("modConflict");
  const badge = $("cntConflicts");
  const list = $("conflictsList");
  badge.textContent = cs.length ? `${pad2(cs.length)} 预警` : "00 冲突";
  badge.className = `pill round mono ${cs.length ? "crimson" : "green"}`;
  const roseFromZero = ui.prevConflictCount === 0 && cs.length > 0;
  ui.prevConflictCount = cs.length;
  mod.classList.toggle("is-empty", cs.length === 0);
  if (roseFromZero && !reducedMotion()) {
    mod.classList.remove("is-alert-pop");
    void mod.offsetWidth;
    mod.classList.add("is-alert-pop");
  }

  if (!cs.length) {
    list.innerHTML = `<div class="c-empty">${icon("checkc")}<span>暂未发现与现有代码的冲突或架构风险</span></div>`;
    syncConflictOverflow();
    return;
  }
  list.innerHTML = cs.map((c) => {
    const raw = String(c.severity || "warning").toLowerCase();
    const isHigh = raw === "critical" || raw === "error" || raw === "high" || raw === "严重" || raw === "高";
    const sevLabel = { critical: "严重", error: "严重", high: "高风险", warning: "警告", medium: "警告", low: "提示", info: "提示" }[raw] || (c.severity || "风险");
    const k = keyC(c);
    const isFast = c.confidence_stage === "fast";
    const histBadge = historyConflictBadgeHtml(c);
    const histFoot = historyConflictFooterHtml(c);
    const isHist = Boolean(histBadge);
    return `<article class="c-card ${isHigh ? "" : "sev-warn"} ${isHist ? "is-history-conflict" : ""} ${isFast ? "is-fast-stage" : ""} ${ui.freshIds.has(k) ? "is-fresh" : ""}" data-item-id="${escapeHtml(c.id || "")}">
      <div class="c-top">
        <span class="pill ${isHigh ? "crimson" : "amber"}">${escapeHtml(sevLabel)}</span>
        ${histBadge}
        <h3 class="c-title">${escapeHtml(c.title)}</h3>
        ${stageBadgeHtml(c)}
        <button class="card-copy-btn" type="button" data-copy-card="conflict:${escapeHtml(c.id || "")}" title="一键复制该条冲突预警" aria-label="复制该条冲突预警" style="margin-left:${isFast ? "2px" : "auto"}">${icon("copy")}</button>
      </div>
      ${c.detail ? `<p class="c-detail">${escapeHtml(c.detail)}</p>` : ""}
      ${chipsHtml(c.file ? [c.file] : [])}
      ${histFoot}
    </article>`;
  }).join("");
  requestAnimationFrame(syncConflictOverflow);
}

export function renderRequirements(reqs) {
  const badge = $("cntReqs");
  badge.textContent = `${pad2(reqs.length)} 已定`;
  badge.className = `pill round mono ${reqs.length ? "green" : "neutral"}`;

  const normType = (r) => {
    const t = String(r.owner_type || "unassigned").toLowerCase();
    return (t === "me" || t === "other") ? t : "unassigned";
  };
  const cnt = { all: reqs.length, me: 0, other: 0, unassigned: 0 };
  reqs.forEach((r) => cnt[normType(r)]++);
  $("fCntAll").textContent = cnt.all;
  $("fCntMe").textContent = cnt.me;
  $("fCntOther").textContent = cnt.other;
  $("fCntUn").textContent = cnt.unassigned;

  const list = $("reqsList");
  if (!reqs.length) {
    list.innerHTML = `<div class="empty-box" style="padding:20px 10px"><div class="glyph" style="font-size:30px">定</div><h3>暂无已明确需求</h3><p>双方敲定的需求会归档在此，并在上方按负责人筛选。</p></div>`;
    return;
  }

  const filtered = ui.reqOwnerFilter === "all" ? reqs : reqs.filter((r) => normType(r) === ui.reqOwnerFilter);
  if (!filtered.length) {
    list.innerHTML = `<div class="empty-box" style="padding:20px 10px"><h3>该分类下暂无需求</h3><p>切换上方分段器查看其他需求。</p></div>`;
    return;
  }

  const myLbl = (state.my_profile && state.my_profile.display_label) || "我";
  list.innerHTML = filtered.map((r) => {
    const ot = normType(r);
    const idx = reqs.indexOf(r) + 1;
    const ownerTxt = ot === "me" ? `归我 · ${String(r.owner || myLbl).replace(/\(我\)$/, "")}` : (ot === "other" ? (r.owner || "其他同事") : "待认领");
    const tone = ot === "me" ? "green" : (ot === "other" ? "azure" : "neutral");
    const k = keyR(r);
    const isFast = r.confidence_stage === "fast";
    return `<article class="r-row ${isFast ? "is-fast-stage" : ""} ${ui.freshIds.has(k) ? "is-fresh" : ""}" data-item-id="${escapeHtml(r.id || "")}">
      <span class="r-idx">${pad2(idx)}</span>
      <div class="r-body">
        <div class="r-meta">
          <span class="pill ${tone}">${escapeHtml(ownerTxt)}</span>
          <span class="r-mod">${escapeHtml(r.module || "通用模块")}</span>
          ${stageBadgeHtml(r)}
          <button class="card-copy-btn" type="button" data-copy-card="requirement:${escapeHtml(r.id || "")}" title="一键复制该条需求（适合发飞书/钉钉群）" aria-label="复制该条需求" style="margin-left:${isFast ? "2px" : "auto"}">${icon("copy")}</button>
        </div>
        <p class="r-text">${escapeHtml(r.content)}</p>
        ${r.owner_reason ? `<span class="r-why">依据：${escapeHtml(r.owner_reason)}</span>` : ""}
        ${((r.related_files && r.related_files.length) || (r.source_entry_ids && r.source_entry_ids.length))
          ? `<div class="r-refs">${chipsHtml(r.related_files)}${entryRefChipsHtml(r.source_entry_ids)}</div>`
          : ""}
      </div>
    </article>`;
  }).join("");

  requestAnimationFrame(() => positionSegThumb($("reqSeg"), false));
}

export function toggleRejectedSection() {
  ui.rejectedExpanded = !ui.rejectedExpanded;
  const box = $("rejSection");
  const btn = $("btnRejToggle");
  const list = $("rejectedList");
  if (!box || !btn || !list) return;
  box.classList.toggle("is-open", ui.rejectedExpanded);
  btn.setAttribute("aria-expanded", String(ui.rejectedExpanded));
  list.hidden = !ui.rejectedExpanded;
}

export function renderRejected(items) {
  const arr = Array.isArray(items) ? items : [];
  const box = $("rejSection");
  const badge = $("cntRejected");
  const btn = $("btnRejToggle");
  const list = $("rejectedList");
  if (!box || !badge || !btn || !list) return;
  badge.textContent = String(arr.length);
  badge.className = `pill round mono ${arr.length ? "neutral" : "neutral"}`;
  box.classList.toggle("is-open", ui.rejectedExpanded);
  btn.setAttribute("aria-expanded", String(ui.rejectedExpanded));
  list.hidden = !ui.rejectedExpanded;
  if (!arr.length) {
    list.innerHTML = `<div class="rej-empty">评审中讨论过但最终被否决/放弃的方案会记录在此，避免混入正式需求。</div>`;
    return;
  }
  list.innerHTML = arr.map((d) => {
    const k = keyD(d);
    const refs = entryRefChipsHtml(d.source_entry_ids);
    return `<article class="rej-item ${ui.freshIds.has(k) ? "is-fresh" : ""}">
      <div class="rej-head">
        <span class="rej-tag">已否决</span>
        <span class="rej-prop">${escapeHtml(d.proposal || "")}</span>
        <button class="card-copy-btn" type="button" data-copy-card="rejected:${escapeHtml(d.id || "")}" title="一键复制该条否决记录" aria-label="复制该条否决记录" style="margin-left:auto">${icon("copy")}</button>
      </div>
      ${d.reason ? `<p class="rej-reason">原因：${escapeHtml(d.reason)}</p>` : ""}
      ${refs ? `<div class="r-refs">${refs}</div>` : ""}
    </article>`;
  }).join("");
}

export function renderAnalysis(opts = {}) {
  const a = state.analysis || {};
  const qs = a.open_questions || [];
  const cs = a.code_conflicts || [];
  const reqs = a.confirmed_requirements || [];

  const openQs = qs.filter((q) => !q.resolved);
  const cleared = qs.length - openQs.length;
  const p0 = openQs.filter((q) => String(q.priority || "").toLowerCase() === "high").length;
  const p1 = openQs.filter((q) => {
    const p = String(q.priority || "medium").toLowerCase();
    return p !== "high" && p !== "low";
  }).length;

  updateKpiCounter(openQs.length);
  $("qSubline").textContent = qs.length
    ? `${cleared} 项已问清 · 勾选后平滑沉底重排`
    : "讨论开始后结合代码实时生成";
  $("qPrioPills").innerHTML = `
    <span class="pill round orange">P0 · ${p0}</span>
    <span class="pill round azure-bd">P1 · ${p1}</span>
    <span class="pill round neutral">已清 · ${cleared}</span>`;

  $("summaryText").textContent = a.summary || "等待选择工作区并接入 AI 助手…";
  const timeStr = a.updated_at ? String(a.updated_at).replace(/^\d{4}-\d{2}-\d{2}\s+/, "") : "";
  const stageSuffix = a.analysis_stage === "fast" ? "快检完成 · 核验中" : "已同步";
  $("summaryTime").textContent = timeStr ? `${timeStr} ${stageSuffix}` : "";
  if (opts.flashLede) {
    const w = $("summaryStrip");
    w.classList.remove("flash");
    void w.offsetWidth;
    w.classList.add("flash");
  }

  // Preserve scroll positions for smooth in-place fast -> verified replacement
  const qScrollEl = $("questionsList");
  const cScrollEl = $("conflictsList");
  const rScrollEl = $("reqsList");
  const prevQScroll = qScrollEl ? qScrollEl.scrollTop : 0;
  const prevCScroll = cScrollEl ? cScrollEl.scrollTop : 0;
  const prevRScroll = rScrollEl ? rScrollEl.scrollTop : 0;

  const { qToEntry } = buildLinkMaps();
  renderQuestionsWithFlip(qs, qToEntry, !!opts.flip);
  renderConflicts(cs);
  renderRequirements(reqs);
  renderRejected(a.rejected_decisions || []);

  if (qScrollEl) qScrollEl.scrollTop = prevQScroll;
  if (cScrollEl) cScrollEl.scrollTop = prevCScroll;
  if (rScrollEl) rScrollEl.scrollTop = prevRScroll;
  renderCompactTabs();
  if (opts.syncLinks && (state.transcript || []).length) hooks.renderTranscript(true);
  if ($("prdDrawer").classList.contains("open")) hooks.renderPrdBody();
  hooks.renderPipeline();
}

export function setReqFilter(f) {
  ui.reqOwnerFilter = f;
  $("reqSeg").querySelectorAll("button[data-filter]").forEach((b) => {
    b.setAttribute("aria-pressed", String(b.dataset.filter === f));
  });
  positionSegThumb($("reqSeg"), true);
  renderRequirements((state.analysis && state.analysis.confirmed_requirements) || []);
}


export async function triggerAnalysis() {
  const connected = !!(state.agent_status && state.agent_status.connected);
  const readyDef = (state.ai_runner && state.ai_runner.ready_default) || {};
  if (!connected && !readyDef.available) {
    showToast("尚未接入 AI 助手，请先点击「AI 助手 · 接入」（转写已保存）");
    hooks.openAgentModal();
    return;
  }
  try {
    const res = await api("/api/antigravity/trigger", { method: "POST" });
    if (res.agent_status) {
      state.agent_status = res.agent_status;
      hooks.renderAgentStatus();
    }
    if (res.auto_connected) {
      showToast(`已自动接入 ${res.auto_connected} 并开始分析`);
    }
  } catch (e) {
    showToast(e.message, "err");
  }
}

export async function toggleQuestion(qid, btnEl) {
  // Immediate tactile check pop before FLIP reorder (160ms pause for visual confirmation)
  const card = btnEl && btnEl.closest(".q-card");
  const target = (state.analysis && state.analysis.open_questions || []).find((q) => String(q.id) === String(qid));
  if (card && target && !reducedMotion()) {
    const nextRes = !target.resolved;
    card.classList.toggle("resolved", nextRes);
    btnEl.setAttribute("aria-checked", String(nextRes));
  }
  try {
    const res = await api(`/api/questions/${encodeURIComponent(qid)}/toggle`, { method: "POST" });
    if (res && res.analysis) {
      clearTimeout(ui.pendingFlipTimer);
      ui.pendingFlipTimer = setTimeout(() => {
        state.analysis = res.analysis;
        renderAnalysis({ flip: true, syncLinks: true });
      }, reducedMotion() ? 0 : 140);
    }
  } catch (e) {
    renderAnalysis();
    showToast(e.message, "err");
  }
}

export function initAnalysisListeners() {
  const cList = $("conflictsList");
  if (cList) cList.addEventListener("scroll", syncConflictOverflow, { passive: true });
  const modC = $("modConflict");
  if (modC) {
    modC.addEventListener("transitionend", (e) => {
      if (e.propertyName === "max-height") syncConflictOverflow();
    });
  }
  window.addEventListener("resize", () => requestAnimationFrame(syncConflictOverflow), { passive: true });
}
