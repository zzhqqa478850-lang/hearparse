/* HearParse · Post-Meeting Interactive PRD Review Workbench (v1.4 Craft Hairline + Live PRD) */
import {
  $, buildOrphanProofMeta, escapeHtml, formatEntryAnchorLabel, formatHistoryShortDate,
  hasSessionContent, hooks, icon, pad2, parseRepoFileRef, showToast, state, ui, winFlags, writeClipboard,
} from "./store.js";
import { api } from "./api.js";

let rwTab = "all"; // "all" | "conflicts" | "reqs" | "questions" | "rejected"
let rwPrdView = "preview"; // "preview" | "source"
let activeEditKey = ""; // e.g. "requirement:r1", "question:q2", "conflict:c1", "rejected:d1"
let activeOwnerPopId = ""; // requirement id whose inline owner popover is open
let activeConvertState = null; // { qid: string, target: "requirement" | "rejected" }
let summaryEditing = false;
let armedDeleteKey = "";
let armedDeleteTimer = 0;
let linkedReviewKey = "";

function clearDeleteArm() {
  armedDeleteKey = "";
  clearTimeout(armedDeleteTimer);
}

function getKnownOwnerNames() {
  const names = new Set();
  const reqs = (state.analysis && state.analysis.confirmed_requirements) || [];
  reqs.forEach((r) => {
    if (r && r.owner_type === "other" && r.owner && r.owner !== "其他同事" && r.owner !== "待认领") {
      names.add(String(r.owner).trim());
    }
  });
  return Array.from(names);
}

export function isReviewMode() {
  return Boolean(ui.reviewMode);
}

function syncReviewToggleButton() {
  const btn = $("btnReviewMode");
  const lbl = $("btnReviewModeLabel");
  if (!btn) return;
  const on = isReviewMode();
  btn.classList.toggle("is-active", on);
  btn.setAttribute("aria-pressed", String(on));
  if (lbl) lbl.textContent = on ? "返回听析" : "审定台";
}

export function enterReviewMode() {
  if (!state.current_workspace) {
    showToast("请先选择一个项目工作区", "err");
    hooks.openSettingsModal("ws");
    return;
  }
  if (winFlags.compact || winFlags.on_top) {
    hooks.exitCompactAndUnpin();
  }
  ui.reviewMode = true;
  ui.stage = "review";
  const appEl = document.querySelector(".app");
  if (appEl) appEl.classList.add("is-review");
  const wb = $("reviewWorkbench");
  if (wb) wb.hidden = false;
  syncReviewToggleButton();
  hooks.syncShellStage();
  renderReviewWorkbench();
}

export function exitReviewMode() {
  ui.reviewMode = false;
  if (ui.stage === "review") {
    ui.stage = (state.audio && state.audio.running) || hasSessionContent() ? "live" : "prep";
  }
  activeEditKey = "";
  activeOwnerPopId = "";
  activeConvertState = null;
  summaryEditing = false;
  linkedReviewKey = "";
  clearDeleteArm();
  const appEl = document.querySelector(".app");
  if (appEl) appEl.classList.remove("is-review");
  const wb = $("reviewWorkbench");
  if (wb) wb.hidden = true;
  syncReviewToggleButton();
  hooks.syncShellStage();
  hooks.renderAnalysis({ flip: false, syncLinks: false });
}

export function toggleReviewMode() {
  if (isReviewMode()) exitReviewMode();
  else enterReviewMode();
}

/* ───────── Copy as AI Dev Context (v1.3 Full Parity) ───────── */
export function buildAiDevContextPrompt() {
  const a = state.analysis || {};
  const ws = state.current_workspace || "";
  const wsName = state.workspace_name || ws || "当前项目";
  const linked = (Array.isArray(state.linked_repos) ? state.linked_repos : []).filter((r) => r && r.enabled);
  const reqs = Array.isArray(a.confirmed_requirements) ? a.confirmed_requirements : [];
  const qs = (Array.isArray(a.open_questions) ? a.open_questions : []).filter((q) => q && !q.converted_to && !q.resolved);
  const cs = Array.isArray(a.code_conflicts) ? a.code_conflicts : [];
  const rej = Array.isArray(a.rejected_decisions) ? a.rejected_decisions : [];

  const formatSrcIds = (ids) => {
    const arr = (Array.isArray(ids) ? ids : [])
      .map((id) => formatEntryAnchorLabel(id))
      .filter(Boolean);
    return arr.length ? `（原话 ${arr.join("、")}）` : "";
  };

  const lines = [
    `# 研发需求上下文（来自听析 HearParse · ${wsName}）`,
    "",
    `- **主工作区**：\`${ws || "未指定"}\``,
  ];
  if (linked.length) {
    lines.push("- **关联只读仓库**（引用路径带 `[alias]/` 前缀）：");
    linked.forEach((r) => lines.push(`  - \`[${r.alias}]\` -> \`${r.path}\``));
  }
  lines.push("", "## 1. 会议背景与当前摘要", "", (a.summary || "暂无摘要。").trim());

  lines.push("", "## 2. 已拍板需求（请优先据此设计并实现）", "");
  if (reqs.length) {
    const myLbl = (state.my_profile && state.my_profile.display_label) || "我";
    reqs.forEach((r, idx) => {
      const ot = r.owner_type || "unassigned";
      const owner = ot === "me" ? `归我(${r.owner || myLbl})` : (ot === "other" ? (r.owner || "其他同事") : "待认领");
      const files = (r.related_files || []).filter(Boolean);
      const fPart = files.length ? ` | 代码：${files.map((f) => `\`${f}\``).join(" ")}` : "";
      const refPart = formatSrcIds(r.source_entry_ids);
      lines.push(`${idx + 1}. **[${owner} · ${r.module || "通用"}]** ${r.content || ""}${refPart}${fPart}`);
    });
  } else {
    lines.push("- 暂未记录已拍板需求。");
  }

  lines.push("", "## 3. 已知代码冲突与历史决策风险（实现前务必规避）", "");
  if (cs.length) {
    cs.forEach((c, idx) => {
      const ctype = String(c.conflict_type || "code").toLowerCase();
      const href = c.history_ref && typeof c.history_ref === "object" ? c.history_ref : null;
      const hTag = (ctype === "history_rejected" || ctype === "history_decision") && href
        ? ` [${ctype === "history_rejected" ? "否决方案重提" : "推翻往期拍板"} · ${href.meeting_date || ""} ${href.meeting_title || href.archive_id}]`
        : "";
      const fPart = c.file ? ` (\`${c.file}\`)` : "";
      lines.push(`${idx + 1}. **${c.title || ""}**${hTag}${fPart}：${c.detail || ""}`);
    });
  } else {
    lines.push("- 暂未发现明显代码或历史冲突。");
  }

  lines.push("", "## 4. 已否决方案（请勿采用或重新引入）", "");
  if (rej.length) {
    rej.forEach((d, idx) => {
      const reason = d.reason ? ` - 否决原因：${d.reason}` : "";
      lines.push(`${idx + 1}. **${d.proposal || ""}**${reason}${formatSrcIds(d.source_entry_ids)}`);
    });
  } else {
    lines.push("- 暂无已否决方案。");
  }

  if (qs.length) {
    lines.push("", "## 5. 尚未问清的待确认点（编码前需留意或先确认）", "");
    qs.forEach((q, idx) => {
      const files = (q.related_files || []).filter(Boolean);
      const fPart = files.length ? ` ${files.map((f) => `\`${f}\``).join(" ")}` : "";
      const rPart = q.reason ? ` - ${q.reason}` : "";
      lines.push(`${idx + 1}. ${q.question || ""}${rPart}${fPart}`);
    });
  }

  lines.push(
    "",
    "---",
    "请严格依据以上已拍板需求、源码路径/行号与已否决约束，先给出改动清单与边界检查，再开始编写代码。"
  );
  return lines.join("\n");
}

export async function copyAiDevContext() {
  const txt = buildAiDevContextPrompt();
  await writeClipboard(txt);
  showToast("已复制完整 AI 研发上下文，可直接粘贴到任意 AI 聊天窗口或编辑器");
}

/* ───────── Right Pane: Notion/Craft-Grade Live PRD Preview & Sync Feedback ───────── */
function pulsePrdSync(label = "已同步") {
  const note = $("prdSyncNote");
  const txt = $("prdSyncTxt");
  if (txt) txt.textContent = label;
  if (!note) return;
  note.classList.remove("is-pulse");
  void note.offsetWidth;
  note.classList.add("is-pulse");
}

function flashMatchingPrdLine(needle) {
  const body = $("rwPrdBody");
  if (!body || !needle || rwPrdView !== "preview") return;
  const snippet = String(needle).trim().slice(0, 14);
  if (!snippet) return;
  const targets = body.querySelectorAll("li, p, h3, h4");
  for (const el of targets) {
    if ((el.textContent || "").includes(snippet)) {
      el.scrollIntoView({ behavior: "smooth", block: "center" });
      el.classList.remove("is-flash");
      void el.offsetWidth;
      el.classList.add("is-flash");
      break;
    }
  }
}

export function renderReviewPrd(highlightNeedle = "") {
  const body = $("rwPrdBody");
  if (!body) return;
  const md = state.prd_markdown || "";
  const name = state.workspace_name || "workspace";
  const updated = state.analysis && state.analysis.updated_at
    ? String(state.analysis.updated_at).replace(/^\d{4}-\d{2}-\d{2}\s+/, "")
    : "";
  if (!md.trim()) {
    body.innerHTML = `<div class="doc-empty" style="margin-top:12vh;text-align:center">暂无需求文档草稿。审定台内的修改会实时同步并渲染到此处，确认后可一键导出到 docs/ 目录。</div>`;
    return;
  }
  const meta = `<div class="prd-meta"><span>${escapeHtml(name)} / docs / PRD_draft.md</span>${updated ? `<span class="meta-dot">·</span><span>实时同步 ${escapeHtml(updated)}</span>` : ""}</div>`;
  body.innerHTML = rwPrdView === "source"
    ? `${meta}<pre class="prd-src">${escapeHtml(md)}</pre>`
    : `<article class="doc prd-doc">${meta}${hooks.renderMarkdown(md)}</article>`;
  if (highlightNeedle) {
    requestAnimationFrame(() => flashMatchingPrdLine(highlightNeedle));
  }
}

/* ───────── Summary Block ───────── */
function renderReviewSummary() {
  const txtEl = $("rwSummaryText");
  const edEl = $("rwSummaryEditor");
  const btn = $("btnRwEditSummary");
  if (!txtEl) return;
  const summary = (state.analysis && state.analysis.summary) || "暂无会议摘要，可点击「编辑摘要」手动补充。";
  txtEl.textContent = summary;
  txtEl.hidden = summaryEditing;
  if (edEl) edEl.hidden = !summaryEditing;
  if (btn) btn.hidden = summaryEditing;
}

export function startEditReviewSummary() {
  summaryEditing = true;
  const inp = $("rwSummaryInput");
  if (inp) inp.value = (state.analysis && state.analysis.summary) || "";
  renderReviewSummary();
  if (inp) inp.focus();
}

export function cancelEditReviewSummary() {
  summaryEditing = false;
  renderReviewSummary();
}

export async function saveReviewSummary() {
  const inp = $("rwSummaryInput");
  const val = (inp ? inp.value : "").trim();
  if (!val) return showToast("摘要内容不能为空", "err");
  try {
    const res = await api("/api/analysis/items/summary/main", {
      method: "PATCH",
      body: JSON.stringify({ summary: val }),
    });
    if (res.analysis) state.analysis = res.analysis;
    if (typeof res.prd_markdown === "string") state.prd_markdown = res.prd_markdown;
    summaryEditing = false;
    renderReviewSummary();
    renderReviewPrd(val);
    pulsePrdSync("摘要已同步");
    hooks.renderAnalysis({ flip: false, syncLinks: false });
    showToast("已更新会议摘要并同步 PRD");
  } catch (e) {
    showToast("更新摘要失败：" + e.message, "err");
  }
}

/* ───────── Closing Progress Bar & Things Radial Pie Helper ───────── */
function radialPieSvg(done, total) {
  const r = 6;
  const c = 2 * Math.PI * r;
  const ratio = total > 0 ? Math.max(0, Math.min(1, done / total)) : 1;
  const offset = (c * (1 - ratio)).toFixed(2);
  return `<svg class="pie-ico" viewBox="0 0 16 16" aria-hidden="true"><circle class="pie-track" cx="8" cy="8" r="${r}"/><circle class="pie-fill" cx="8" cy="8" r="${r}" stroke-dasharray="${c.toFixed(2)}" stroke-dashoffset="${offset}"/></svg>`;
}

function renderClosingProgress() {
  const mainEl = $("rwProgMain");
  const subEl = $("rwProgSub");
  const fillEl = $("rwProgFill");
  const exportBtn = $("btnRwExportPrd");
  if (!mainEl) return;

  const a = state.analysis || {};
  const cs = a.code_conflicts || [];
  const reqs = a.confirmed_requirements || [];
  const qs = a.open_questions || [];
  const rj = a.rejected_decisions || [];

  const pendingC = cs.filter((c) => !c.edited_by_user).length;
  const unassignedR = reqs.filter((r) => !r.owner_type || r.owner_type === "unassigned").length;
  const openQ = qs.filter((q) => !q.resolved && !q.converted_to).length;

  const totalUnits = cs.length + reqs.length + qs.length;
  const doneUnits = (cs.length - pendingC) + (reqs.length - unassignedR) + (qs.length - openQ);
  const pct = totalUnits > 0 ? Math.round((doneUnits / totalUnits) * 100) : 100;

  if (fillEl) fillEl.style.width = `${pct}%`;

  const allDone = totalUnits > 0 && pendingC === 0 && unassignedR === 0 && openQ === 0;
  if (exportBtn) exportBtn.classList.toggle("is-ready", allDone);

  if (pendingC > 0) {
    mainEl.className = "rw-progress-main is-alert";
    mainEl.textContent = `还有 ${pendingC} 项冲突待人工确认`;
  } else if (unassignedR > 0 || openQ > 0) {
    mainEl.className = "rw-progress-main";
    mainEl.textContent = `还剩 ${unassignedR + openQ} 项归属或追问待收口`;
  } else if (totalUnits === 0) {
    mainEl.className = "rw-progress-main";
    mainEl.textContent = "暂无待审定条目";
  } else {
    mainEl.className = "rw-progress-main is-done";
    mainEl.textContent = "全部审定完成，可以导出 PRD";
  }

  if (subEl) {
    const parts = [];
    if (reqs.length) parts.push(`${reqs.length} 项需求${unassignedR ? `（${unassignedR} 待认领）` : ""}`);
    if (qs.length) parts.push(`${openQ} 项追问待清`);
    if (rj.length) parts.push(`${rj.length} 项已否决`);
    subEl.textContent = parts.join(" · ") || "会议结论会实时汇总到此";
  }
}

/* ───────── Shared De-Pillified Metadata Helpers for Review Rows ───────── */
function reviewCodeUnits(files) {
  return (files || []).filter(Boolean).map((f) => {
    const parsed = parseRepoFileRef(f);
    const display = parsed.alias ? `[${parsed.alias}]/${parsed.rel}` : (parsed.rel || f);
    return `<button class="meta-link" type="button" data-preview-file="${escapeHtml(f)}" title="浮层预览只读源码：${escapeHtml(f)}">${escapeHtml(display)}</button>` +
      `<button class="meta-ide" type="button" data-open-ide="${escapeHtml(f)}" title="在本地 IDE 打开">IDE</button>`;
  });
}

function reviewAnchorUnit(ids) {
  const nums = (Array.isArray(ids) ? ids : [])
    .map((n) => parseInt(String(n).replace(/^#/, ""), 10))
    .filter((n) => Number.isFinite(n) && n > 0);
  if (!nums.length) return "";
  return Array.from(new Set(nums)).map((id) => {
    const lbl = formatEntryAnchorLabel(id) || `#${pad2(id)}`;
    return `<button class="meta-link" type="button" data-jump-eid="${id}" title="浮层定位原话 ${escapeHtml(lbl)}">${escapeHtml(lbl)}</button>`;
  }).join(`<span class="meta-dot" aria-hidden="true">/</span>`);
}

function rowToolsHtml(cat, id) {
  const delKey = `${cat}:${id}`;
  const isArmed = armedDeleteKey === delKey;
  return `<div class="item-actions${isArmed ? " is-always" : ""}">
    <button class="row-act" type="button" data-copy-card="${escapeHtml(cat)}:${escapeHtml(id)}" title="复制该条结论" aria-label="复制该条结论">${icon("copy")}</button>
    <button class="row-act" type="button" data-rw-edit="${escapeHtml(cat)}:${escapeHtml(id)}">${icon("edit")}<span>编辑</span></button>
    <button class="row-act ${isArmed ? "is-danger" : ""}" type="button" data-rw-del="${escapeHtml(cat)}:${escapeHtml(id)}">${isArmed ? "确认删除" : "删除"}</button>
  </div>`;
}

/* ───────── 4 Hairline Review Row Renderers ───────── */
function renderConflictRowHtml(c) {
  const id = String(c.id || "");
  const cardKey = `conflict:${id}`;
  const isEditing = activeEditKey === cardKey;
  const sev = String(c.severity || "warning").toLowerCase();
  const isHigh = sev === "error" || sev === "critical" || sev === "high";
  const ctype = String(c.conflict_type || "code").toLowerCase();
  const href = c.history_ref && typeof c.history_ref === "object" ? c.history_ref : null;
  const isHist = Boolean(href && (ctype === "history_decision" || ctype === "history_rejected"));
  const badgeLbl = isHist ? "历史冲突" : (isHigh ? "严重" : (sev === "info" ? "提示" : "警告"));
  const badgeCls = (isHist || isHigh) ? "badge-conflict" : "badge-warn";

  if (isEditing) {
    return `<article class="doc-row is-conflict is-editing" data-rw-card="${escapeHtml(cardKey)}">
      <div class="inline-editor">
        <div class="inline-editor-row">
          <select data-field="severity">
            <option value="error"${sev === "error" ? " selected" : ""}>严重阻塞</option>
            <option value="warning"${sev === "warning" ? " selected" : ""}>风险警告</option>
            <option value="info"${sev === "info" ? " selected" : ""}>提示</option>
          </select>
          <input type="text" data-field="file" value="${escapeHtml(c.file || "")}" placeholder="冲突文件及行号（如 backend/models.py:12）" />
        </div>
        <input type="text" data-field="title" value="${escapeHtml(c.title || "")}" placeholder="冲突标题" />
        <textarea rows="2" data-field="detail" placeholder="冲突详情与兼容建议">${escapeHtml(c.detail || "")}</textarea>
        <div class="inline-editor-acts">
          <button class="btn-quiet" type="button" data-rw-cancel-edit="1">取消</button>
          <button class="btn-primary" style="height:28px;padding:0 12px;font-size:12px" type="button" data-rw-save-edit="${escapeHtml(cardKey)}">保存并锁定实墨</button>
        </div>
      </div>
    </article>`;
  }

  let histUnit = "";
  if (isHist && href && href.archive_id) {
    const sd = formatHistoryShortDate(href.meeting_date);
    const lbl = ctype === "history_rejected" ? "否决方案重提" : "推翻往期拍板";
    histUnit = `<button class="meta-link is-hist" type="button" data-open-history-ref="${escapeHtml(href.archive_id)}">${escapeHtml(sd ? `${lbl} · ${sd}` : lbl)} →</button>`;
  }
  const units = [
    ...reviewCodeUnits(c.file ? [c.file] : []),
    reviewAnchorUnit(c.source_entry_ids),
    histUnit,
  ].filter(Boolean);
  const tail = c.edited_by_user ? `<span class="meta-locked">已审定</span>` : `<span>AI</span>`;

  return `<article class="doc-row is-conflict ${c.edited_by_user ? "is-human-edited" : ""} ${linkedReviewKey === cardKey ? "is-linked" : ""}" data-rw-card="${escapeHtml(cardKey)}" data-prd-needle="${escapeHtml(c.title || "")}">
    <div class="item-body">
      <div class="item-top">
        <div class="item-top-l">
          <span class="badge ${badgeCls}">${escapeHtml(badgeLbl)}</span>
          <span class="mono">${escapeHtml(id.toUpperCase())}</span>
        </div>
        ${rowToolsHtml("conflict", id)}
      </div>
      <div class="item-title">${escapeHtml(c.title || "")}</div>
      ${c.detail ? `<p class="item-desc">${escapeHtml(c.detail)}</p>` : ""}
      ${buildOrphanProofMeta(units, tail)}
    </div>
  </article>`;
}

function renderRequirementRowHtml(r, idx) {
  const id = String(r.id || "");
  const cardKey = `requirement:${id}`;
  const isEditing = activeEditKey === cardKey;
  const ot = (r.owner_type === "me" || r.owner_type === "other") ? r.owner_type : "unassigned";
  const myLbl = (state.my_profile && state.my_profile.display_label) || "我";
  const ownerTxt = ot === "me" ? `归我 · ${String(r.owner || myLbl).replace(/\(我\)$/, "")}` : (ot === "other" ? (r.owner || "其他同事") : "待认领");
  const badgeCls = ot === "me" ? "badge-ok" : "badge-neutral";

  if (isEditing) {
    return `<article class="doc-row is-editing" data-rw-card="${escapeHtml(cardKey)}">
      <div class="inline-editor">
        <div class="inline-editor-row">
          <input type="text" data-field="module" value="${escapeHtml(r.module || "通用")}" placeholder="所属模块" />
          <select data-field="owner_type">
            <option value="me"${ot === "me" ? " selected" : ""}>归我</option>
            <option value="other"${ot === "other" ? " selected" : ""}>他人</option>
            <option value="unassigned"${ot === "unassigned" ? " selected" : ""}>待认领</option>
          </select>
        </div>
        <input type="text" data-field="owner" value="${escapeHtml(r.owner || "")}" placeholder="负责人姓名（选他人时填写）" />
        <textarea rows="2" data-field="content" placeholder="明确需求描述">${escapeHtml(r.content || "")}</textarea>
        <input type="text" data-field="owner_reason" value="${escapeHtml(r.owner_reason || "")}" placeholder="分工依据（可选）" />
        <input type="text" data-field="related_files" value="${escapeHtml((r.related_files || []).join(", "))}" placeholder="关联文件路径（逗号分隔）" />
        <div class="inline-editor-acts">
          <button class="btn-quiet" type="button" data-rw-cancel-edit="1">取消</button>
          <button class="btn-primary" style="height:28px;padding:0 12px;font-size:12px" type="button" data-rw-save-edit="${escapeHtml(cardKey)}">保存并锁定实墨</button>
        </div>
      </div>
    </article>`;
  }

  let ownerPopHtml = "";
  if (activeOwnerPopId === id) {
    const known = getKnownOwnerNames();
    const curOtherName = ot === "other" ? (r.owner || "") : "";
    ownerPopHtml = `<div class="inline-editor rw-owner-pop" data-rw-owner-pop="${escapeHtml(id)}">
      <div class="rw-inline-row">
        <button class="btn btn-sm ${ot === "me" ? "btn-dark" : ""}" type="button" data-rw-quick-owner="${escapeHtml(id)}:me">归我（${escapeHtml(myLbl)}）</button>
        <button class="btn btn-sm ${ot === "unassigned" ? "btn-dark" : ""}" type="button" data-rw-quick-owner="${escapeHtml(id)}:unassigned">设为待认领</button>
      </div>
      <div class="rw-inline-row">
        <input type="text" data-field="other_owner_name" list="rwOwnerNames" value="${escapeHtml(curOtherName)}" placeholder="指派给具体负责人（输入姓名回车）" />
        <datalist id="rwOwnerNames">${known.map((n) => `<option value="${escapeHtml(n)}"></option>`).join("")}</datalist>
        <button class="btn btn-sm btn-dark" type="button" data-rw-save-other-owner="${escapeHtml(id)}" style="flex:0 0 auto">指派他人</button>
        <button class="btn-quiet" type="button" data-rw-close-owner="1" style="flex:0 0 auto">取消</button>
      </div>
    </div>`;
  }

  const units = [
    ...reviewCodeUnits(r.related_files),
    reviewAnchorUnit(r.source_entry_ids),
  ].filter(Boolean);
  const tail = r.edited_by_user ? `<span class="meta-locked">已审定</span>` : `<span>AI</span>`;

  return `<article class="doc-row ${r.edited_by_user ? "is-human-edited" : ""} ${linkedReviewKey === cardKey ? "is-linked" : ""}" data-rw-card="${escapeHtml(cardKey)}" data-prd-needle="${escapeHtml(r.content || "")}">
    <span class="row-idx">${pad2(idx + 1)}</span>
    <div class="item-body">
      <div class="item-top">
        <div class="item-top-l">
          <button type="button" class="badge ${badgeCls} rw-owner-btn" data-rw-owner-open="${escapeHtml(id)}" title="点击快捷修改归属人">${escapeHtml(ownerTxt)} ▾</button>
          ${r.module ? `<span>${escapeHtml(r.module)}</span>` : ""}
        </div>
        ${rowToolsHtml("requirement", id)}
      </div>
      <div class="item-title">${escapeHtml(r.content || "")}</div>
      ${r.owner_reason ? `<p class="item-desc">依据：${escapeHtml(r.owner_reason)}</p>` : ""}
      ${buildOrphanProofMeta(units, tail)}
      ${ownerPopHtml}
    </div>
  </article>`;
}

function renderQuestionRowHtml(q) {
  const id = String(q.id || "");
  const cardKey = `question:${id}`;
  const isEditing = activeEditKey === cardKey;
  const isRes = !!q.resolved;
  const convTo = q.converted_to ? String(q.converted_to).toUpperCase() : "";
  const prio = String(q.priority || "medium").toLowerCase();
  const badgeHtml = isRes
    ? (convTo ? `<span class="badge badge-ok">已转 ${escapeHtml(convTo)}</span>` : "")
    : (prio === "high" ? `<span class="badge badge-warn">P0</span>` : `<span class="badge badge-neutral">${prio === "low" ? "补充" : "P1"}</span>`);

  if (isEditing) {
    return `<article class="doc-row is-editing" data-rw-card="${escapeHtml(cardKey)}">
      <div class="inline-editor">
        <div class="inline-editor-row">
          <select data-field="priority">
            <option value="high"${prio === "high" ? " selected" : ""}>P0 高优先</option>
            <option value="medium"${prio === "medium" ? " selected" : ""}>P1 中优先</option>
            <option value="low"${prio === "low" ? " selected" : ""}>补充</option>
          </select>
          <input type="text" data-field="related_files" value="${escapeHtml((q.related_files || []).join(", "))}" placeholder="关联文件路径（逗号分隔）" />
        </div>
        <textarea rows="2" data-field="question" placeholder="待确认追问内容">${escapeHtml(q.question || "")}</textarea>
        <input type="text" data-field="reason" value="${escapeHtml(q.reason || "")}" placeholder="追问原因 / 依据" />
        <div class="inline-editor-acts">
          <button class="btn-quiet" type="button" data-rw-cancel-edit="1">取消</button>
          <button class="btn-primary" style="height:28px;padding:0 12px;font-size:12px" type="button" data-rw-save-edit="${escapeHtml(cardKey)}">保存修改</button>
        </div>
      </div>
    </article>`;
  }

  const convOpen = activeConvertState && activeConvertState.qid === id ? activeConvertState.target : "";
  let convFormHtml = "";
  if (convOpen === "requirement") {
    const myLbl = (state.my_profile && state.my_profile.display_label) || "我";
    convFormHtml = `<div class="inline-editor" data-rw-convert-form="${escapeHtml(id)}" data-target="requirement">
      <strong style="font-size:12.5px;color:var(--ink-primary)">转为已明确需求</strong>
      <div class="inline-editor-row">
        <input type="text" data-field="module" value="通用" placeholder="所属模块" />
        <select data-field="owner_type" data-rw-conv-otype="1">
          <option value="me">归我（${escapeHtml(myLbl)}）</option>
          <option value="other">指派他人</option>
          <option value="unassigned" selected>待认领</option>
        </select>
      </div>
      <input type="text" data-field="owner" value="" placeholder="负责人姓名（选他人时填写）" />
      <textarea rows="2" data-field="content" placeholder="补充拍板结论（默认沿用追问要点）">${escapeHtml(q.question || "")}</textarea>
      <div class="inline-editor-acts">
        <button class="btn-quiet" type="button" data-rw-cancel-convert="1">取消</button>
        <button class="btn-primary" style="height:28px;padding:0 12px;font-size:12px" type="button" data-rw-submit-convert="${escapeHtml(id)}">确认转为需求</button>
      </div>
    </div>`;
  } else if (convOpen === "rejected") {
    convFormHtml = `<div class="inline-editor" data-rw-convert-form="${escapeHtml(id)}" data-target="rejected">
      <strong style="font-size:12.5px;color:var(--ink-primary)">转为已否决方案</strong>
      <input type="text" data-field="proposal" value="${escapeHtml(q.question || "")}" placeholder="被否决的方案简述" />
      <textarea rows="2" data-field="reason" placeholder="填写否决原因（为何不做 / 暂缓）">${escapeHtml(q.reason || "")}</textarea>
      <div class="inline-editor-acts">
        <button class="btn-quiet" type="button" data-rw-cancel-convert="1">取消</button>
        <button class="btn-primary" style="height:28px;padding:0 12px;font-size:12px" type="button" data-rw-submit-convert="${escapeHtml(id)}">确认移入已否决</button>
      </div>
    </div>`;
  }

  const units = [
    ...reviewCodeUnits(q.related_files),
    reviewAnchorUnit(q.source_entry_ids),
  ].filter(Boolean);
  const tail = q.edited_by_user ? `<span class="meta-locked">已审定</span>` : `<span>AI</span>`;

  return `<article class="doc-row ${isRes ? "is-resolved" : ""} ${q.edited_by_user ? "is-human-edited" : ""} ${linkedReviewKey === cardKey ? "is-linked" : ""}" data-rw-card="${escapeHtml(cardKey)}" data-prd-needle="${escapeHtml(q.question || "")}">
    <button class="q-tick" type="button" role="checkbox" aria-checked="${isRes ? "true" : "false"}" aria-label="${isRes ? "标记为未确认" : "标记为已问清"}" data-toggle-q="${escapeHtml(id)}">${icon("check")}</button>
    <div class="item-body">
      <div class="item-top">
        <div class="item-top-l">
          ${badgeHtml}
          ${isRes && !convTo ? `<span>已问清</span>` : ""}
        </div>
        ${rowToolsHtml("question", id)}
      </div>
      <div class="item-title">${escapeHtml(q.question || "")}</div>
      ${q.reason ? `<p class="item-desc">${escapeHtml(q.reason)}</p>` : ""}
      ${buildOrphanProofMeta(units, tail)}
      ${!convTo ? `<div class="rw-convert-links">
        <button class="text-link" type="button" data-rw-open-convert="${escapeHtml(id)}:requirement">转为已定需求 →</button>
        <span class="meta-dot">·</span>
        <button class="btn-quiet" style="height:24px;padding:0 6px;font-size:12px" type="button" data-rw-open-convert="${escapeHtml(id)}:rejected">移入已否决</button>
      </div>` : ""}
      ${convFormHtml}
    </div>
  </article>`;
}

function renderRejectedRowHtml(d) {
  const id = String(d.id || "");
  const cardKey = `rejected:${id}`;
  const isEditing = activeEditKey === cardKey;

  if (isEditing) {
    return `<article class="doc-row is-editing" data-rw-card="${escapeHtml(cardKey)}">
      <div class="inline-editor">
        <input type="text" data-field="proposal" value="${escapeHtml(d.proposal || "")}" placeholder="被否决方案简述" />
        <textarea rows="2" data-field="reason" placeholder="否决原因">${escapeHtml(d.reason || "")}</textarea>
        <div class="inline-editor-acts">
          <button class="btn-quiet" type="button" data-rw-cancel-edit="1">取消</button>
          <button class="btn-primary" style="height:28px;padding:0 12px;font-size:12px" type="button" data-rw-save-edit="${escapeHtml(cardKey)}">保存修改</button>
        </div>
      </div>
    </article>`;
  }

  const units = [reviewAnchorUnit(d.source_entry_ids)].filter(Boolean);
  const tail = d.edited_by_user ? `<span class="meta-locked">已审定</span>` : `<span>AI</span>`;

  return `<article class="doc-row ${d.edited_by_user ? "is-human-edited" : ""} ${linkedReviewKey === cardKey ? "is-linked" : ""}" data-rw-card="${escapeHtml(cardKey)}" data-prd-needle="${escapeHtml(d.proposal || "")}">
    <div class="item-body">
      <div class="item-top">
        <div class="item-top-l">
          <span class="badge badge-neutral">已否决</span>
          <span class="mono">${escapeHtml(id.toUpperCase())}</span>
        </div>
        ${rowToolsHtml("rejected", id)}
      </div>
      <div class="item-title rej-prop">${escapeHtml(d.proposal || "")}</div>
      ${d.reason ? `<p class="item-desc">原因：${escapeHtml(d.reason)}</p>` : ""}
      ${buildOrphanProofMeta(units, tail)}
    </div>
  </article>`;
}

function renderSectionHtml(secKey, title, done, total, itemsHtml, emptyMsg) {
  return `<section class="doc-sec rw-sec" data-rw-sec="${secKey}">
    <div class="sec-head">
      <div class="sec-head-l">
        ${radialPieSvg(done, total)}
        <h3 class="sec-title">${escapeHtml(title)}</h3>
        <span class="sec-meta">${done}/${total}</span>
      </div>
    </div>
    <div class="row-list">${itemsHtml || `<div class="doc-empty">${escapeHtml(emptyMsg)}</div>`}</div>
  </section>`;
}

/* ───────── Master Review Render (WS-Safe Active Edit DOM Preservation) ───────── */
export function renderReviewWorkbench({ preserveActiveEdit = false, highlightNeedle = "" } = {}) {
  if (!isReviewMode()) return;
  renderClosingProgress();
  if (!summaryEditing || !preserveActiveEdit) {
    renderReviewSummary();
  }
  renderReviewPrd(highlightNeedle);

  const container = $("rwSections");
  if (!container) return;

  let preservedCardKey = "";
  if (preserveActiveEdit) {
    if (activeEditKey) preservedCardKey = activeEditKey;
    else if (activeConvertState && activeConvertState.qid) preservedCardKey = `question:${activeConvertState.qid}`;
    else if (activeOwnerPopId) preservedCardKey = `requirement:${activeOwnerPopId}`;
  }
  let savedEditEl = null;
  let savedFocusEl = null;
  let savedSelStart = null;
  let savedSelEnd = null;
  if (preservedCardKey) {
    savedEditEl = container.querySelector(`[data-rw-card="${CSS.escape(preservedCardKey)}"]`);
    if (savedEditEl && document.activeElement && savedEditEl.contains(document.activeElement)) {
      savedFocusEl = document.activeElement;
      if (typeof savedFocusEl.selectionStart === "number") {
        savedSelStart = savedFocusEl.selectionStart;
        savedSelEnd = savedFocusEl.selectionEnd;
      }
    }
  }

  const a = state.analysis || {};
  const cs = a.code_conflicts || [];
  const reqs = a.confirmed_requirements || [];
  const qs = a.open_questions || [];
  const rj = a.rejected_decisions || [];

  const blocks = [];
  if (rwTab === "all" || rwTab === "conflicts") {
    const doneC = cs.filter((c) => c.edited_by_user).length;
    blocks.push(renderSectionHtml(
      "conflicts",
      "代码与历史冲突",
      doneC,
      cs.length,
      cs.map(renderConflictRowHtml).join(""),
      "暂未发现代码或历史冲突风险。",
    ));
  }
  if (rwTab === "all" || rwTab === "reqs") {
    const doneR = reqs.filter((r) => r.owner_type === "me" || r.owner_type === "other").length;
    blocks.push(renderSectionHtml(
      "reqs",
      "已明确需求（点击归属徽标改人）",
      doneR,
      reqs.length,
      reqs.map((r, i) => renderRequirementRowHtml(r, i)).join(""),
      "暂无已明确需求，可将下方追问一键转为需求。",
    ));
  }
  if (rwTab === "all" || rwTab === "questions") {
    const doneQ = qs.filter((q) => q.resolved || q.converted_to).length;
    blocks.push(renderSectionHtml(
      "questions",
      "待确认追问（可一键转需求或否决）",
      doneQ,
      qs.length,
      qs.map(renderQuestionRowHtml).join(""),
      "暂无待确认追问。",
    ));
  }
  if (rwTab === "all" || rwTab === "rejected") {
    blocks.push(renderSectionHtml(
      "rejected",
      "已否决方案",
      rj.length,
      rj.length,
      rj.map(renderRejectedRowHtml).join(""),
      "暂无已否决方案。",
    ));
  }

  const leftScroller = container.closest(".rw-left");
  const prevScroll = leftScroller ? leftScroller.scrollTop : 0;
  container.innerHTML = blocks.join("");

  if (savedEditEl && preservedCardKey) {
    const freshPlaceholder = container.querySelector(`[data-rw-card="${CSS.escape(preservedCardKey)}"]`);
    if (freshPlaceholder && freshPlaceholder.parentNode) {
      freshPlaceholder.parentNode.replaceChild(savedEditEl, freshPlaceholder);
      if (savedFocusEl && typeof savedFocusEl.focus === "function") {
        savedFocusEl.focus({ preventScroll: true });
        if (savedSelStart !== null && typeof savedFocusEl.setSelectionRange === "function") {
          try { savedFocusEl.setSelectionRange(savedSelStart, savedSelEnd); } catch (_) {}
        }
      }
    }
  }
  if (leftScroller) leftScroller.scrollTop = prevScroll;
}

export function onReviewAnalysisUpdated(msg) {
  syncReviewToggleButton();
  if (!isReviewMode()) return;
  const isUserOwnEdit = Boolean(msg && msg.source === "user_edit");
  renderReviewWorkbench({ preserveActiveEdit: !isUserOwnEdit });
  if (!isUserOwnEdit) pulsePrdSync("分析已刷新");
}

async function patchItem(cat, id, payload, okMsg, needle = "") {
  try {
    const res = await api(`/api/analysis/items/${encodeURIComponent(cat)}/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
    if (res.analysis) state.analysis = res.analysis;
    if (typeof res.prd_markdown === "string") state.prd_markdown = res.prd_markdown;
    activeEditKey = "";
    activeOwnerPopId = "";
    linkedReviewKey = `${cat}:${id}`;
    clearDeleteArm();
    renderReviewWorkbench({ highlightNeedle: needle });
    pulsePrdSync("已同步 PRD");
    hooks.renderAnalysis({ flip: false, syncLinks: false });
    if (okMsg) showToast(okMsg);
  } catch (e) {
    showToast("保存失败：" + e.message, "err");
  }
}

async function submitInlineEdit(cardKey, cardEl) {
  const [cat, ...rest] = cardKey.split(":");
  const id = rest.join(":");
  if (!cat || !id || !cardEl) return;
  const getVal = (field) => {
    const el = cardEl.querySelector(`[data-field="${field}"]`);
    return el ? el.value : undefined;
  };
  const payload = {};
  let needle = "";
  if (cat === "question") {
    payload.priority = getVal("priority");
    payload.question = (getVal("question") || "").trim();
    payload.reason = (getVal("reason") || "").trim();
    payload.related_files = (getVal("related_files") || "").split(/[,，\n]+/).map((s) => s.trim()).filter(Boolean);
    needle = payload.question;
  } else if (cat === "requirement") {
    payload.module = (getVal("module") || "").trim();
    payload.owner_type = getVal("owner_type");
    payload.owner = (getVal("owner") || "").trim();
    payload.content = (getVal("content") || "").trim();
    payload.owner_reason = (getVal("owner_reason") || "").trim();
    payload.related_files = (getVal("related_files") || "").split(/[,，\n]+/).map((s) => s.trim()).filter(Boolean);
    needle = payload.content;
  } else if (cat === "conflict") {
    payload.severity = getVal("severity");
    payload.title = (getVal("title") || "").trim();
    payload.detail = (getVal("detail") || "").trim();
    payload.file = (getVal("file") || "").trim();
    needle = payload.title;
  } else if (cat === "rejected") {
    payload.proposal = (getVal("proposal") || "").trim();
    payload.reason = (getVal("reason") || "").trim();
    needle = payload.proposal;
  }
  await patchItem(cat, id, payload, "已保存人工审定并同步右侧 PRD", needle);
}

async function submitQuestionConvert(qid, formEl) {
  if (!formEl) return;
  const target = formEl.dataset.target;
  const getVal = (f) => {
    const el = formEl.querySelector(`[data-field="${f}"]`);
    return el ? el.value.trim() : "";
  };
  const payload = { target };
  let needle = "";
  if (target === "requirement") {
    payload.module = getVal("module") || "通用";
    payload.owner_type = getVal("owner_type") || "unassigned";
    payload.owner = getVal("owner");
    payload.content = getVal("content");
    needle = payload.content;
  } else {
    payload.proposal = getVal("proposal");
    payload.reason = getVal("reason");
    needle = payload.proposal;
  }
  try {
    const res = await api(`/api/analysis/questions/${encodeURIComponent(qid)}/convert`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
    if (res.analysis) state.analysis = res.analysis;
    if (typeof res.prd_markdown === "string") state.prd_markdown = res.prd_markdown;
    activeConvertState = null;
    renderReviewWorkbench({ highlightNeedle: needle });
    pulsePrdSync("已同步 PRD");
    hooks.renderAnalysis({ flip: false, syncLinks: false });
    showToast(target === "requirement" ? "已转为已明确需求并同步 PRD" : "已移入已否决方案并同步 PRD");
  } catch (e) {
    showToast("流转失败：" + e.message, "err");
  }
}

export function initReviewWorkbench() {
  const filterSeg = $("rwFilterSeg");
  if (filterSeg) {
    filterSeg.addEventListener("click", (e) => {
      const b = e.target.closest("button[data-rwtab]");
      if (!b) return;
      rwTab = b.dataset.rwtab;
      filterSeg.querySelectorAll("button").forEach((x) => {
        const on = x === b;
        x.setAttribute("aria-pressed", String(on));
        x.setAttribute("aria-selected", String(on));
      });
      renderReviewWorkbench();
    });
  }

  const prdSeg = $("rwPrdSeg");
  if (prdSeg) {
    prdSeg.addEventListener("click", (e) => {
      const b = e.target.closest("button[data-rw-prd-view]");
      if (!b) return;
      rwPrdView = b.dataset.rwPrdView;
      prdSeg.querySelectorAll("button").forEach((x) => {
        const on = x === b;
        x.setAttribute("aria-pressed", String(on));
        x.setAttribute("aria-selected", String(on));
      });
      renderReviewPrd();
    });
  }

  const sections = $("rwSections");
  if (sections) {
    sections.addEventListener("click", (e) => {
      const editBtn = e.target.closest("[data-rw-edit]");
      if (editBtn) {
        activeEditKey = editBtn.dataset.rwEdit;
        activeOwnerPopId = "";
        activeConvertState = null;
        clearDeleteArm();
        renderReviewWorkbench();
        return;
      }
      if (e.target.closest("[data-rw-cancel-edit]")) {
        activeEditKey = "";
        renderReviewWorkbench();
        return;
      }
      const saveEditBtn = e.target.closest("[data-rw-save-edit]");
      if (saveEditBtn) {
        const card = saveEditBtn.closest("[data-rw-card]");
        submitInlineEdit(saveEditBtn.dataset.rwSaveEdit, card);
        return;
      }
      const delBtn = e.target.closest("[data-rw-del]");
      if (delBtn) {
        const key = delBtn.dataset.rwDel;
        if (armedDeleteKey !== key) {
          armedDeleteKey = key;
          clearTimeout(armedDeleteTimer);
          armedDeleteTimer = setTimeout(() => {
            armedDeleteKey = "";
            renderReviewWorkbench({ preserveActiveEdit: true });
          }, 4000);
          renderReviewWorkbench({ preserveActiveEdit: true });
          return;
        }
        const [cat, ...rest] = key.split(":");
        patchItem(cat, rest.join(":"), { deleted: true }, "已删除条目并更新 PRD");
        return;
      }
      const ownerBtn = e.target.closest("[data-rw-owner-open]");
      if (ownerBtn) {
        const rid = ownerBtn.dataset.rwOwnerOpen;
        activeOwnerPopId = activeOwnerPopId === rid ? "" : rid;
        activeEditKey = "";
        renderReviewWorkbench();
        return;
      }
      if (e.target.closest("[data-rw-close-owner]")) {
        activeOwnerPopId = "";
        renderReviewWorkbench();
        return;
      }
      const quickOwner = e.target.closest("[data-rw-quick-owner]");
      if (quickOwner) {
        const [rid, otype] = quickOwner.dataset.rwQuickOwner.split(":");
        patchItem("requirement", rid, { owner_type: otype }, otype === "me" ? "已设为归我负责" : "已设为待认领");
        return;
      }
      const saveOtherOwner = e.target.closest("[data-rw-save-other-owner]");
      if (saveOtherOwner) {
        const rid = saveOtherOwner.dataset.rwSaveOtherOwner;
        const pop = saveOtherOwner.closest("[data-rw-owner-pop]");
        const inp = pop ? pop.querySelector('[data-field="other_owner_name"]') : null;
        const name = (inp ? inp.value : "").trim();
        if (!name) return showToast("请输入负责人姓名", "err");
        patchItem("requirement", rid, { owner_type: "other", owner: name }, `已指派给 ${name}`);
        return;
      }
      const openConv = e.target.closest("[data-rw-open-convert]");
      if (openConv) {
        const [qid, target] = openConv.dataset.rwOpenConvert.split(":");
        activeConvertState = (activeConvertState && activeConvertState.qid === qid && activeConvertState.target === target)
          ? null
          : { qid, target };
        activeEditKey = "";
        renderReviewWorkbench();
        return;
      }
      if (e.target.closest("[data-rw-cancel-convert]")) {
        activeConvertState = null;
        renderReviewWorkbench();
        return;
      }
      const submitConv = e.target.closest("[data-rw-submit-convert]");
      if (submitConv) {
        const form = submitConv.closest("[data-rw-convert-form]");
        submitQuestionConvert(submitConv.dataset.rwSubmitConvert, form);
        return;
      }

      // Clicking a non-interactive part of a review row highlights & flashes its paired PRD item
      const row = e.target.closest(".doc-row[data-prd-needle]");
      if (row && !e.target.closest("button, input, textarea, select")) {
        linkedReviewKey = row.dataset.rwCard || "";
        sections.querySelectorAll(".doc-row.is-linked").forEach((el) => el.classList.remove("is-linked"));
        row.classList.add("is-linked");
        if (rwPrdView !== "preview") {
          rwPrdView = "preview";
          if (prdSeg) {
            prdSeg.querySelectorAll("button").forEach((x) => {
              const on = x.dataset.rwPrdView === "preview";
              x.setAttribute("aria-pressed", String(on));
              x.setAttribute("aria-selected", String(on));
            });
          }
          renderReviewPrd(row.dataset.prdNeedle);
        } else {
          flashMatchingPrdLine(row.dataset.prdNeedle);
        }
        pulsePrdSync("已定位右侧 PRD");
      }
    });

    sections.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && e.target.matches('[data-field="other_owner_name"]')) {
        e.preventDefault();
        const pop = e.target.closest("[data-rw-owner-pop]");
        const btn = pop ? pop.querySelector("[data-rw-save-other-owner]") : null;
        if (btn) btn.click();
      }
    });
  }
}
