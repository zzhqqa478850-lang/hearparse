/* HearParse · Live 55/45 Workbench (Conflicts, Questions w/ FLIP, Requirements & Rejected) */
import {
  $, buildLinkMaps, buildOrphanProofMeta, compactAlerts, escapeHtml, formatEntryAnchorLabel,
  formatHistoryShortDate, formatOffsetMmss, hooks, icon, isCompactViewport,
  keyC, keyD, keyQ, keyR, pad2, parseRepoFileRef, reducedMotion,
  seen, showToast, state, ui, writeClipboard,
} from "./store.js";
import { api } from "./api.js";

/* ───────── Compact Companion Tabs ───────── */
export function setCompactTab(tab) {
  if (!["questions", "conflicts", "reqs", "transcript"].includes(tab)) return;
  ui.compactTab = tab;
  if (tab === "questions") compactAlerts.questions = false;
  if (tab === "conflicts") compactAlerts.conflicts = false;
  const view = $("viewLive");
  if (view) view.dataset.ctab = tab;
  renderCompactTabs();
  if (isCompactViewport()) {
    if (tab === "transcript") hooks.openEvidenceDrawer("transcript");
    else if (ui.evidenceOpen) hooks.closeEvidenceDrawer();
  }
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
  if ($("cmpConflictDot")) $("cmpConflictDot").hidden = cLen <= 0;
  const nav = $("compactTabs");
  if (!nav) return;
  nav.querySelectorAll("button[data-ctab]").forEach((btn) => {
    const key = btn.dataset.ctab;
    btn.setAttribute("aria-selected", String(key === ui.compactTab));
    btn.classList.toggle("has-alert-p0", key === "questions" && compactAlerts.questions);
    btn.classList.toggle("has-alert-err", key === "conflicts" && compactAlerts.conflicts);
  });
}

/* ───────── Freshness & Fast→Slow Stage Receipts (Zero Backend Changes) ───────── */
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
  ui.fastStartedAt.clear();
  ui.verifiedReceipts.clear();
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
  ui.freshTimer = setTimeout(() => { ui.freshIds = new Set(); }, 2000);
}

function trackFastSlowStages(analysis) {
  const now = Date.now();
  const trackList = (items, keyFn, fileCountFn) => {
    (items || []).forEach((it) => {
      if (!it) return;
      const k = keyFn(it);
      if (it.confidence_stage === "fast") {
        if (!ui.fastStartedAt.has(k)) ui.fastStartedAt.set(k, now);
      } else if (ui.fastStartedAt.has(k)) {
        const elapsed = Math.max(0.2, (now - ui.fastStartedAt.get(k)) / 1000).toFixed(1);
        const fCnt = fileCountFn(it);
        ui.verifiedReceipts.set(k, fCnt > 0 ? `已核验 ${fCnt} 文件 · ${elapsed}s` : `核验完成 · ${elapsed}s`);
        ui.fastStartedAt.delete(k);
      }
    });
  };
  trackList(analysis.code_conflicts, keyC, (c) => (c.file ? 1 : 0));
  trackList(analysis.open_questions, keyQ, (q) => (q.related_files || []).filter(Boolean).length);
  trackList(analysis.confirmed_requirements, keyR, (r) => (r.related_files || []).filter(Boolean).length);
}

/* ───────── Copy Single Card for Chat ───────── */
export function formatCardForChat(category, item) {
  if (!item) return "";
  if (category === "requirement") {
    const ot = item.owner_type || "unassigned";
    const owner = ot === "me"
      ? (item.owner || (state.my_profile && state.my_profile.display_label) || "我")
      : (ot === "other" ? (item.owner || "其他同事") : "待认领");
    const mod = item.module || "通用";
    const files = (item.related_files || []).filter(Boolean);
    const fTxt = files.length ? `（关联代码：${files.join("、")}）` : "";
    return `【需求确认｜归属：${owner}｜模块：${mod}】${item.content || ""}${fTxt}`;
  }
  if (category === "question") {
    const prio = String(item.priority || "medium").toLowerCase();
    const pLbl = prio === "high" ? "P0" : (prio === "low" ? "补充" : "P1");
    const reason = item.reason ? ` - ${item.reason}` : "";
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
    const reason = item.reason ? ` - 原因：${item.reason}` : "";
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

/* ───────── De-Pillified Metadata Helpers (Zero Pill Soup · Orphan-Proof) ───────── */
function ideBtnTitle() {
  const map = { vscode: "VS Code", cursor: "Cursor", windsurf: "Windsurf", pycharm: "PyCharm", idea: "IntelliJ IDEA", auto: "本地 IDE", custom: "自定义编辑器" };
  const pref = (state.settings && state.settings.preferred_ide) || "vscode";
  return `在 ${map[pref] || "本地 IDE"} 中打开并定位行号`;
}

function codeMetaUnits(files) {
  const list = (files || []).filter(Boolean);
  if (!list.length) return [];
  const ideTitle = escapeHtml(ideBtnTitle());
  return list.map((f) => {
    const parsed = parseRepoFileRef(f);
    const display = parsed.alias ? `[${parsed.alias}]/${parsed.rel}` : (parsed.rel || f);
    return `<button class="meta-link" type="button" data-preview-file="${escapeHtml(f)}" title="在右侧证据抽屉只读预览：${escapeHtml(f)}">${escapeHtml(display)}</button>` +
      `<button class="meta-ide" type="button" data-open-ide="${escapeHtml(f)}" title="${ideTitle}" aria-label="${ideTitle}：${escapeHtml(f)}">IDE</button>`;
  });
}

function compactAnchorUnit(ids, linkedFallback = null) {
  const nums = (Array.isArray(ids) ? ids : [])
    .map((n) => parseInt(String(n).replace(/^#/, ""), 10))
    .filter((n) => Number.isFinite(n) && n > 0);
  if (!nums.length && linkedFallback && linkedFallback.id) {
    const mmss = formatOffsetMmss(linkedFallback.offset_sec);
    const lbl = mmss ? `#${pad2(linkedFallback.id)} · ${mmss}` : `#${pad2(linkedFallback.id)}`;
    return `<button class="meta-link" type="button" data-jump-eid="${escapeHtml(linkedFallback.id)}" title="在右侧抽屉定位原话 ${escapeHtml(lbl)}">${escapeHtml(lbl)}</button>`;
  }
  if (!nums.length) return "";
  const dedup = Array.from(new Set(nums));
  return dedup.map((id) => {
    const lbl = formatEntryAnchorLabel(id) || `#${pad2(id)}`;
    return `<button class="meta-link" type="button" data-jump-eid="${id}" title="在右侧抽屉定位原话 ${escapeHtml(lbl)}">${escapeHtml(lbl)}</button>`;
  }).join(`<span class="meta-dot" aria-hidden="true">/</span>`);
}

function historyMetaUnit(c) {
  const ctype = String((c && c.conflict_type) || "code").toLowerCase();
  const href = c && c.history_ref && typeof c.history_ref === "object" ? c.history_ref : null;
  if (!href || !href.archive_id || (ctype !== "history_decision" && ctype !== "history_rejected")) return "";
  const shortDate = formatHistoryShortDate(href.meeting_date);
  const label = ctype === "history_rejected" ? "否决方案重提" : "推翻往期拍板";
  const txt = shortDate ? `${label} · ${shortDate}` : label;
  return `<button class="meta-link is-hist" type="button" data-open-history-ref="${escapeHtml(href.archive_id)}" title="在右侧抽屉回溯历史会议：${escapeHtml(href.meeting_title || href.archive_id)}">${escapeHtml(txt)} →</button>`;
}

function tailProvenanceHtml(item, key) {
  if (item && item.confidence_stage === "fast") {
    return `<span class="meta-fast">${icon("spin")}<span>快检初判 · 正在深查行号</span></span>`;
  }
  if (key && ui.verifiedReceipts.has(key)) {
    return `<span class="mono">${escapeHtml(ui.verifiedReceipts.get(key))}</span>`;
  }
  if (item && item.edited_by_user) {
    return `<span class="meta-locked">已审定</span>`;
  }
  return `<span>AI</span>`;
}

/* Kept exported for History Drawer & Review Workbench compatibility */
export function chipsHtml(files) {
  const units = codeMetaUnits(files);
  if (!units.length) return "";
  return buildOrphanProofMeta(units);
}

export function entryRefChipsHtml(ids) {
  const u = compactAnchorUnit(ids);
  return u ? `<span class="meta-unit">${u}</span>` : "";
}

/* ───────── Conflicts (Left Column Top · Zero-Conflict 1-Line Collapse) ───────── */
export function syncConflictOverflow() {
  // No-op in v1.4 55/45 split (left column scrolls naturally without truncated height clamps)
}

export function toggleConflictExpand() {
  // No-op in v1.4 55/45 split
}

export function renderConflicts(cs) {
  const sec = $("secConflicts");
  const list = $("conflictsList");
  const meta = $("liveConflictMeta");
  const jCnt = $("jumpCntC");
  const jBtn = $("jumpBtnC");
  const jDot = $("jumpConflictDot");

  const n = cs.length;
  ui.prevConflictCount = n;
  if (sec) sec.classList.toggle("is-zero", n === 0);
  if (meta) meta.textContent = n ? `${n} 项预警` : "无风险";
  if (jCnt) jCnt.textContent = String(n);
  if (jBtn) jBtn.classList.toggle("is-alert", n > 0);
  if (jDot) jDot.className = n > 0 ? "dot-conflict" : "dot-ok";

  if (!list) return;
  if (!n) {
    list.innerHTML = `<div class="conflict-zero-row"><span class="dot-ok"></span><span>当前未发现代码或历史冲突</span></div>`;
    return;
  }

  list.innerHTML = cs.map((c) => {
    const raw = String(c.severity || "warning").toLowerCase();
    const isHigh = raw === "critical" || raw === "error" || raw === "high" || raw === "严重" || raw === "高";
    const ctype = String(c.conflict_type || "code").toLowerCase();
    const isHist = Boolean(c.history_ref && (ctype === "history_decision" || ctype === "history_rejected"));
    const badgeLabel = isHist
      ? "历史冲突"
      : ({ critical: "严重", error: "严重", high: "高风险", warning: "警告", medium: "警告", low: "提示", info: "提示" }[raw] || (c.severity || "风险"));
    const badgeCls = (isHist || isHigh) ? "badge-conflict" : "badge-warn";
    const k = keyC(c);
    const isFast = c.confidence_stage === "fast";

    const units = [
      ...codeMetaUnits(c.file ? [c.file] : []),
      compactAnchorUnit(c.source_entry_ids),
      historyMetaUnit(c),
    ].filter(Boolean);

    return `<article class="doc-row is-conflict ${c.edited_by_user ? "is-human-edited" : ""} ${ui.freshIds.has(k) ? "is-fresh" : ""}" data-item-id="${escapeHtml(c.id || "")}">
      ${isFast ? `<span class="stage-spin" title="快检初判中">${icon("spin")}</span>` : ""}
      <div class="item-body">
        <div class="item-top">
          <div class="item-top-l">
            <span class="badge ${badgeCls}">${escapeHtml(badgeLabel)}</span>
          </div>
          <div class="item-actions">
            <button class="row-act" type="button" data-copy-card="conflict:${escapeHtml(c.id || "")}" title="复制该条冲突预警" aria-label="复制该条冲突预警">${icon("copy")}<span>复制</span></button>
          </div>
        </div>
        <div class="item-title">${escapeHtml(c.title)}</div>
        ${c.detail ? `<p class="item-desc">${escapeHtml(c.detail)}</p>` : ""}
        ${buildOrphanProofMeta(units, tailProvenanceHtml(c, k))}
      </div>
    </article>`;
  }).join("");
}

/* ───────── Open Questions (Left Column · FLIP Glide on Tick) ───────── */
function renderQuestionsWithFlip(qs, qToEntry, useFlip) {
  const container = $("questionsList");
  const openCount = qs.filter((q) => !q.resolved).length;
  const clearedCount = qs.length - openCount;
  ui.prevQCount = openCount;

  if ($("jumpCntQ")) $("jumpCntQ").textContent = String(openCount);
  if ($("liveQMeta")) {
    $("liveQMeta").textContent = clearedCount > 0 ? `${openCount} 待清 · ${clearedCount} 已问清` : `${openCount} 待清`;
  }
  if (!container) return;

  if (!qs.length) {
    container.innerHTML = `<div class="doc-empty">暂无待确认追问。开始收听或输入发言后，听析会结合代码实时列出缺失细节与边界问题。</div>`;
    return;
  }

  const activeBtn = document.activeElement && document.activeElement.closest && document.activeElement.closest("[data-toggle-q]");
  const focusedQid = activeBtn ? activeBtn.dataset.toggleQ : null;
  const oldRects = new Map();
  if (useFlip && !reducedMotion()) {
    container.querySelectorAll(".doc-row[data-qid]").forEach((el) => {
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
    const isFast = q.confidence_stage === "fast";
    const k = keyQ(q);
    const linked = qToEntry.get(q.id);
    const badgeHtml = isRes
      ? ""
      : (prio === "high"
        ? `<span class="badge badge-warn">P0</span>`
        : (prio === "low" ? `<span class="badge badge-neutral">补充</span>` : `<span class="badge badge-neutral">P1</span>`));

    const units = [
      ...codeMetaUnits(q.related_files),
      compactAnchorUnit(q.source_entry_ids, linked),
    ].filter(Boolean);

    const leadControl = isFast
      ? `<span class="stage-spin" title="快检初判中">${icon("spin")}</span>`
      : `<button class="q-tick" type="button" role="checkbox" aria-checked="${isRes ? "true" : "false"}" aria-label="${isRes ? "标记为未确认" : "标记为已问清"}" data-toggle-q="${escapeHtml(q.id)}">${icon("check")}</button>`;

    return `<article class="doc-row ${isRes ? "is-resolved" : ""} ${q.edited_by_user ? "is-human-edited" : ""} ${ui.freshIds.has(k) ? "is-fresh" : ""}" data-qid="${escapeHtml(k)}" data-item-id="${escapeHtml(q.id || "")}">
      ${leadControl}
      <div class="item-body">
        <div class="item-top">
          <div class="item-top-l">
            ${badgeHtml}
            ${isRes ? `<span>已问清</span>` : ""}
          </div>
          <div class="item-actions">
            <button class="row-act" type="button" data-copy-card="question:${escapeHtml(q.id || "")}" title="复制该条追问" aria-label="复制该条追问">${icon("copy")}<span>复制</span></button>
          </div>
        </div>
        <div class="item-title">${escapeHtml(q.question)}</div>
        ${q.reason ? `<p class="item-desc">${escapeHtml(q.reason)}</p>` : ""}
        ${buildOrphanProofMeta(units, tailProvenanceHtml(q, k))}
      </div>
    </article>`;
  }).join("");

  if (oldRects.size > 0 && !reducedMotion()) {
    container.querySelectorAll(".doc-row[data-qid]").forEach((el) => {
      const prevTop = oldRects.get(el.dataset.qid);
      if (prevTop === undefined) return;
      const dy = prevTop - el.getBoundingClientRect().top;
      if (Math.abs(dy) < 1) return;
      el.style.transition = "none";
      el.style.transform = `translateY(${dy}px)`;
      requestAnimationFrame(() => {
        requestAnimationFrame(() => {
          el.style.transition = "transform 300ms var(--ease-out)";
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

/* ───────── Confirmed Requirements (Right Column · Human/AI Ink Contrast) ───────── */
export function renderRequirements(reqs) {
  if ($("jumpCntR")) $("jumpCntR").textContent = String(reqs.length);
  if ($("liveReqMeta")) $("liveReqMeta").textContent = `${reqs.length} 项`;

  const normType = (r) => {
    const t = String(r.owner_type || "unassigned").toLowerCase();
    return (t === "me" || t === "other") ? t : "unassigned";
  };
  const cnt = { all: reqs.length, me: 0, other: 0, unassigned: 0 };
  reqs.forEach((r) => cnt[normType(r)]++);
  if ($("fCntAll")) $("fCntAll").textContent = String(cnt.all);
  if ($("fCntMe")) $("fCntMe").textContent = String(cnt.me);
  if ($("fCntOther")) $("fCntOther").textContent = String(cnt.other);
  if ($("fCntUn")) $("fCntUn").textContent = String(cnt.unassigned);

  const list = $("reqsList");
  if (!list) return;
  if (!reqs.length) {
    list.innerHTML = `<div class="doc-empty">暂无已明确需求。会议中敲定的共识会按负责人自动归类沉淀在此。</div>`;
    return;
  }

  const filtered = ui.reqOwnerFilter === "all" ? reqs : reqs.filter((r) => normType(r) === ui.reqOwnerFilter);
  if (!filtered.length) {
    list.innerHTML = `<div class="doc-empty">当前筛选分类下暂无需求，切换上方标签查看全部。</div>`;
    return;
  }

  const myLbl = (state.my_profile && state.my_profile.display_label) || "我";
  list.innerHTML = filtered.map((r) => {
    const ot = normType(r);
    const idx = reqs.indexOf(r) + 1;
    const ownerTxt = ot === "me"
      ? `归我 · ${String(r.owner || myLbl).replace(/\(我\)$/, "")}`
      : (ot === "other" ? (r.owner || "其他同事") : "待认领");
    const badgeCls = ot === "me" ? "badge-ok" : "badge-neutral";
    const k = keyR(r);
    const units = [
      ...codeMetaUnits(r.related_files),
      compactAnchorUnit(r.source_entry_ids),
    ].filter(Boolean);

    return `<article class="doc-row ${r.edited_by_user ? "is-human-edited" : ""} ${ui.freshIds.has(k) ? "is-fresh" : ""}" data-item-id="${escapeHtml(r.id || "")}">
      <span class="row-idx">${pad2(idx)}</span>
      <div class="item-body">
        <div class="item-top">
          <div class="item-top-l">
            <span class="badge ${badgeCls}">${escapeHtml(ownerTxt)}</span>
            ${r.module ? `<span>${escapeHtml(r.module)}</span>` : ""}
          </div>
          <div class="item-actions">
            <button class="row-act" type="button" data-copy-card="requirement:${escapeHtml(r.id || "")}" title="复制该条需求（适合发飞书/钉钉群）" aria-label="复制该条需求">${icon("copy")}<span>复制</span></button>
          </div>
        </div>
        <div class="item-title">${escapeHtml(r.content)}</div>
        ${r.owner_reason ? `<p class="item-desc">依据：${escapeHtml(r.owner_reason)}</p>` : ""}
        ${buildOrphanProofMeta(units, tailProvenanceHtml(r, k))}
      </div>
    </article>`;
  }).join("");
}

/* ───────── Rejected Proposals (Right Column Bottom · Default Collapsed) ───────── */
export function toggleRejectedSection() {
  ui.rejectedExpanded = !ui.rejectedExpanded;
  const btn = $("btnRejToggle");
  const list = $("rejectedList");
  if (btn) btn.setAttribute("aria-expanded", String(ui.rejectedExpanded));
  if (list) list.hidden = !ui.rejectedExpanded;
}

export function renderRejected(items) {
  const arr = Array.isArray(items) ? items : [];
  const cntEl = $("cntRejected");
  const jCnt = $("jumpCntD");
  const btn = $("btnRejToggle");
  const list = $("rejectedList");
  if (cntEl) cntEl.textContent = String(arr.length);
  if (jCnt) jCnt.textContent = String(arr.length);
  if (btn) btn.setAttribute("aria-expanded", String(ui.rejectedExpanded));
  if (!list) return;
  list.hidden = !ui.rejectedExpanded;

  if (!arr.length) {
    list.innerHTML = `<div class="doc-empty">评审中被否决或放弃的方案会记录在此，避免后续会议重提。</div>`;
    return;
  }
  list.innerHTML = arr.map((d) => {
    const k = keyD(d);
    const units = [compactAnchorUnit(d.source_entry_ids)].filter(Boolean);
    return `<article class="rej-row ${ui.freshIds.has(k) ? "is-fresh" : ""}">
      <div class="rej-row-top">
        <span class="rej-prop">${escapeHtml(d.proposal || "")}</span>
        <button class="row-act" type="button" data-copy-card="rejected:${escapeHtml(d.id || "")}" title="复制该条否决记录" aria-label="复制该条否决记录">${icon("copy")}</button>
      </div>
      ${d.reason ? `<p class="rej-why">原因：${escapeHtml(d.reason)}</p>` : ""}
      ${units.length ? buildOrphanProofMeta(units) : ""}
    </article>`;
  }).join("");
}

/* ───────── Live Header & Master Render ───────── */
function deriveMeetingTitle(summary) {
  const clean = String(summary || "").trim();
  if (clean && !clean.startsWith("等待选择工作区")) {
    const first = clean.split(/[。！？!?\n]/)[0].trim();
    if (first) return first.length > 30 ? first.slice(0, 30) + "…" : first;
  }
  const ws = state.workspace_name || "";
  return ws ? `${ws} · 实时听析` : "实时听析工作台";
}

export function renderAnalysis(opts = {}) {
  const a = state.analysis || {};
  trackFastSlowStages(a);

  const qs = a.open_questions || [];
  const cs = a.code_conflicts || [];
  const reqs = a.confirmed_requirements || [];
  const rejs = a.rejected_decisions || [];

  if ($("liveTitle")) $("liveTitle").textContent = deriveMeetingTitle(a.summary);
  if ($("liveWsMono")) $("liveWsMono").textContent = state.workspace_name || "未选择工作区";
  if ($("summaryText")) $("summaryText").textContent = a.summary || "等待选择工作区并接入 AI 助手，讨论开始后自动提炼会议背景与核心结论…";

  const timeStr = a.updated_at ? String(a.updated_at).replace(/^\d{4}-\d{2}-\d{2}\s+/, "") : "";
  const stageSuffix = a.analysis_stage === "fast" ? "快检中" : "已同步";
  if ($("liveSyncTime")) $("liveSyncTime").textContent = timeStr ? `${timeStr} ${stageSuffix}` : "待同步";

  // Preserve independent column scroll positions on smooth fast -> verified replacement
  const leftCol = $("liveColLeft");
  const rightCol = $("liveColRight");
  const prevL = leftCol ? leftCol.scrollTop : 0;
  const prevR = rightCol ? rightCol.scrollTop : 0;

  const { qToEntry } = buildLinkMaps();
  renderConflicts(cs);
  renderQuestionsWithFlip(qs, qToEntry, !!opts.flip);
  renderRequirements(reqs);
  renderRejected(rejs);

  if (leftCol) leftCol.scrollTop = prevL;
  if (rightCol) rightCol.scrollTop = prevR;

  renderCompactTabs();
  hooks.syncAuditStrip();
  if (opts.syncLinks && (state.transcript || []).length) hooks.renderTranscript(true);
  if ($("prdDrawer") && $("prdDrawer").classList.contains("open")) hooks.renderPrdBody();
  hooks.renderPipeline();
}

export function setReqFilter(f) {
  ui.reqOwnerFilter = f;
  const seg = $("reqSeg");
  if (seg) {
    seg.querySelectorAll("button[data-filter]").forEach((b) => {
      b.setAttribute("aria-pressed", String(b.dataset.filter === f));
    });
  }
  renderRequirements((state.analysis && state.analysis.confirmed_requirements) || []);
}

export async function triggerAnalysis() {
  const connected = !!(state.agent_status && state.agent_status.connected);
  const readyDef = (state.ai_runner && state.ai_runner.ready_default) || {};
  if (!connected && !readyDef.available) {
    showToast("尚未接入 AI 助手，请先连接本机 CLI 或配置 API Key");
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
  const row = btnEl && btnEl.closest(".doc-row");
  const target = (state.analysis && state.analysis.open_questions || []).find((q) => String(q.id) === String(qid));
  if (row && target && !reducedMotion()) {
    const nextRes = !target.resolved;
    row.classList.toggle("is-resolved", nextRes);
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
  // Handled via event delegation in main.js
}
