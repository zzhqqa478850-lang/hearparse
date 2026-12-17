/* HearParse · Post-Meeting Interactive PRD Review Workbench (v1.2) */
import {
  $, escapeHtml, formatEntryAnchorLabel, formatHistoryShortDate, hooks, icon, pad2,
  positionSegThumb, showToast, state, ui, winFlags, writeClipboard,
} from "./store.js";
import { api } from "./api.js";

let rwTab = "all"; // "all" | "questions" | "reqs" | "conflicts" | "rejected"
let rwPrdView = "preview"; // "preview" | "source"
let activeEditKey = ""; // e.g. "requirement:r1", "question:q2", "conflict:c1", "rejected:d1"
let activeOwnerPopId = ""; // requirement id whose inline owner popover is open
let activeConvertState = null; // { qid: string, target: "requirement" | "rejected" }
let summaryEditing = false;
let armedDeleteKey = "";
let armedDeleteTimer = 0;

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
  btn.title = on ? "返回实时三栏听析视图" : "切换到宽屏会后交互式 PRD 审定台";
}

export function enterReviewMode() {
  if (!state.current_workspace) {
    showToast("请先选择一个项目工作区", "err");
    hooks.openSettingsModal("ws");
    return;
  }
  // Automatically exit narrow compact mode AND cancel always-on-top so wide workbench doesn't block screen
  if (winFlags.compact || winFlags.on_top) {
    hooks.exitCompactAndUnpin();
  }
  ui.reviewMode = true;
  const appEl = document.querySelector(".app");
  if (appEl) appEl.classList.add("is-review");
  const wb = $("reviewWorkbench");
  if (wb) wb.hidden = false;
  syncReviewToggleButton();
  renderReviewWorkbench();
  requestAnimationFrame(() => {
    positionSegThumb($("rwFilterSeg"), false);
    positionSegThumb($("rwPrdSeg"), false);
  });
}

export function exitReviewMode() {
  ui.reviewMode = false;
  activeEditKey = "";
  activeOwnerPopId = "";
  activeConvertState = null;
  summaryEditing = false;
  clearDeleteArm();
  const appEl = document.querySelector(".app");
  if (appEl) appEl.classList.remove("is-review");
  const wb = $("reviewWorkbench");
  if (wb) wb.hidden = true;
  syncReviewToggleButton();
  hooks.renderAnalysis({ flip: false, syncLinks: false });
}

export function toggleReviewMode() {
  if (isReviewMode()) exitReviewMode();
  else enterReviewMode();
}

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
      const reason = d.reason ? ` — 否决原因：${d.reason}` : "";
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
      const rPart = q.reason ? ` — ${q.reason}` : "";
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

export function renderReviewPrd() {
  const body = $("rwPrdBody");
  if (!body) return;
  const md = state.prd_markdown || "";
  const name = state.workspace_name || "workspace";
  const updated = state.analysis && state.analysis.updated_at
    ? String(state.analysis.updated_at).replace(/^\d{4}-\d{2}-\d{2}\s+/, "")
    : "";
  if (!md.trim()) {
    body.innerHTML = `<div class="empty-box" style="margin-top:14vh"><div class="glyph">文</div><h3>暂无需求文档草稿</h3><p>审定台内的任何修改会实时同步并渲染到此处，确认后可一键导出到 docs/ 目录。</p></div>`;
    return;
  }
  const meta = `<div class="prd-meta"><span>${escapeHtml(name)} / docs / PRD_draft.md</span>${updated ? `<span class="pill round green">所见即所得 · ${escapeHtml(updated)}</span>` : ""}</div>`;
  body.innerHTML = meta + (rwPrdView === "source"
    ? `<pre class="prd-src">${escapeHtml(md)}</pre>`
    : `<article class="doc">${hooks.renderMarkdown(md)}</article>`);
}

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
    renderReviewPrd();
    hooks.renderAnalysis({ flip: false, syncLinks: false });
    showToast("已更新会议摘要并同步 PRD");
  } catch (e) {
    showToast("更新摘要失败：" + e.message, "err");
  }
}

function renderStatsBar() {
  const el = $("rwStats");
  if (!el) return;
  const a = state.analysis || {};
  const qs = a.open_questions || [];
  const openQ = qs.filter((q) => !q.resolved).length;
  const reqs = a.confirmed_requirements || [];
  const unassigned = reqs.filter((r) => !r.owner_type || r.owner_type === "unassigned").length;
  const cs = a.code_conflicts || [];
  const rj = a.rejected_decisions || [];
  el.innerHTML = [
    `<span class="pill round ${openQ ? "orange" : "green"}">待清追问 ${openQ}</span>`,
    `<span class="pill round green">已定需求 ${reqs.length}</span>`,
    unassigned ? `<span class="pill round neutral">待认领 ${unassigned}</span>` : "",
    `<span class="pill round ${cs.length ? "crimson" : "neutral"}">冲突 ${cs.length}</span>`,
    `<span class="pill round neutral">已否决 ${rj.length}</span>`,
  ].filter(Boolean).join("");
}

function cardActionToolsHtml(cat, id) {
  const delKey = `${cat}:${id}`;
  const isArmed = armedDeleteKey === delKey;
  return `<span class="rw-card-tools">
    <button class="card-copy-btn" type="button" data-copy-card="${escapeHtml(cat)}:${escapeHtml(id)}" title="复制该条结论（适合发飞书/钉钉群）" aria-label="复制该条结论">${icon("copy")}</button>
    <button class="btn btn-sm" type="button" data-rw-edit="${escapeHtml(cat)}:${escapeHtml(id)}" style="height:22px;padding:0 7px;font-size:11px">${icon("edit")}编辑</button>
    <button class="btn btn-sm ${isArmed ? "btn-danger" : ""}" type="button" data-rw-del="${escapeHtml(cat)}:${escapeHtml(id)}" style="height:22px;padding:0 7px;font-size:11px">${isArmed ? "确认删除" : "删除"}</button>
  </span>`;
}

function renderQuestionCardHtml(q) {
  const id = String(q.id || "");
  const cardKey = `question:${id}`;
  const isEditing = activeEditKey === cardKey;
  const isRes = !!q.resolved;
  const convTo = q.converted_to ? String(q.converted_to).toUpperCase() : "";
  const prio = String(q.priority || "medium").toLowerCase();
  const prioLbl = isRes ? (convTo ? `已转 ${convTo}` : "已问清") : (prio === "high" ? "P0 优先" : (prio === "low" ? "补充" : "P1 建议"));
  const prioCls = isRes ? "green" : (prio === "high" ? "orange-solid" : (prio === "low" ? "neutral" : "azure"));

  if (isEditing) {
    return `<article class="rw-card is-editing" data-rw-card="${escapeHtml(cardKey)}">
      <div class="rw-inline-form" style="margin-top:0;border:none;padding:0;background:transparent">
        <div class="rw-inline-row">
          <select data-field="priority">
            <option value="high"${prio === "high" ? " selected" : ""}>P0 高优先</option>
            <option value="medium"${prio === "medium" ? " selected" : ""}>P1 中优先</option>
            <option value="low"${prio === "low" ? " selected" : ""}>补充</option>
          </select>
          <input type="text" data-field="related_files" value="${escapeHtml((q.related_files || []).join(", "))}" placeholder="关联文件路径（逗号分隔，如 backend/server.py:42）" />
        </div>
        <textarea rows="2" data-field="question" placeholder="待确认追问内容">${escapeHtml(q.question || "")}</textarea>
        <input type="text" data-field="reason" value="${escapeHtml(q.reason || "")}" placeholder="追问原因 / 依据" />
        <div class="rw-inline-actions">
          <button class="btn btn-sm" type="button" data-rw-cancel-edit="1">取消</button>
          <button class="btn btn-sm btn-dark" type="button" data-rw-save-edit="${escapeHtml(cardKey)}">保存修改</button>
        </div>
      </div>
    </article>`;
  }

  const convOpen = activeConvertState && activeConvertState.qid === id ? activeConvertState.target : "";
  let convFormHtml = "";
  if (convOpen === "requirement") {
    const myLbl = (state.my_profile && state.my_profile.display_label) || "我";
    convFormHtml = `<div class="rw-inline-form" data-rw-convert-form="${escapeHtml(id)}" data-target="requirement">
      <strong style="font-size:12px">转为已明确需求</strong>
      <div class="rw-inline-row">
        <input type="text" data-field="module" value="通用" placeholder="所属模块" />
        <select data-field="owner_type" data-rw-conv-otype="1">
          <option value="me">归我（${escapeHtml(myLbl)}）</option>
          <option value="other">指派他人</option>
          <option value="unassigned" selected>待认领</option>
        </select>
        <input type="text" data-field="owner" value="" placeholder="负责人姓名（选他人时填写）" />
      </div>
      <textarea rows="2" data-field="content" placeholder="补充拍板结论（默认沿用追问要点）">${escapeHtml(q.question || "")}</textarea>
      <div class="rw-inline-actions">
        <button class="btn btn-sm" type="button" data-rw-cancel-convert="1">取消</button>
        <button class="btn btn-sm btn-dark" type="button" data-rw-submit-convert="${escapeHtml(id)}">确认转为需求</button>
      </div>
    </div>`;
  } else if (convOpen === "rejected") {
    convFormHtml = `<div class="rw-inline-form" data-rw-convert-form="${escapeHtml(id)}" data-target="rejected">
      <strong style="font-size:12px">转为已否决方案</strong>
      <input type="text" data-field="proposal" value="${escapeHtml(q.question || "")}" placeholder="被否决的方案简述" />
      <textarea rows="2" data-field="reason" placeholder="填写否决原因（为何不做 / 暂缓）">${escapeHtml(q.reason || "")}</textarea>
      <div class="rw-inline-actions">
        <button class="btn btn-sm" type="button" data-rw-cancel-convert="1">取消</button>
        <button class="btn btn-sm btn-dark" type="button" data-rw-submit-convert="${escapeHtml(id)}">确认移入已否决</button>
      </div>
    </div>`;
  }

  return `<article class="rw-card ${convTo ? "is-converted" : ""}" data-rw-card="${escapeHtml(cardKey)}">
    <div class="rw-card-top">
      <span class="rw-card-meta">
        <button class="tick" type="button" role="checkbox" aria-checked="${isRes ? "true" : "false"}" data-toggle-q="${escapeHtml(id)}" style="width:18px;height:18px">${icon("check")}</button>
        <span class="pill ${prioCls}">${escapeHtml(prioLbl)}</span>
        <span class="q-id">${escapeHtml(id.toUpperCase())}</span>
        ${q.edited_by_user ? `<span class="pill neutral" style="font-size:10px">已审定</span>` : ""}
      </span>
      ${cardActionToolsHtml("question", id)}
    </div>
    <h4 class="rw-card-title">${escapeHtml(q.question || "")}</h4>
    ${q.reason ? `<p class="rw-card-desc">${escapeHtml(q.reason)}</p>` : ""}
    ${hooks.chipsHtml(q.related_files)}
    ${!convTo ? `<div class="rw-card-actions">
      <button class="btn btn-sm btn-ghost-blue" type="button" data-rw-open-convert="${escapeHtml(id)}:requirement">转为已定需求</button>
      <button class="btn btn-sm" type="button" data-rw-open-convert="${escapeHtml(id)}:rejected">转为已否决方案</button>
    </div>` : ""}
    ${convFormHtml}
  </article>`;
}

function renderRequirementCardHtml(r) {
  const id = String(r.id || "");
  const cardKey = `requirement:${id}`;
  const isEditing = activeEditKey === cardKey;
  const ot = (r.owner_type === "me" || r.owner_type === "other") ? r.owner_type : "unassigned";
  const myLbl = (state.my_profile && state.my_profile.display_label) || "我";
  const ownerTxt = ot === "me" ? `归我 · ${String(r.owner || myLbl).replace(/\(我\)$/, "")}` : (ot === "other" ? (r.owner || "其他同事") : "待认领");
  const tone = ot === "me" ? "green" : (ot === "other" ? "azure" : "neutral");

  if (isEditing) {
    return `<article class="rw-card is-editing" data-rw-card="${escapeHtml(cardKey)}">
      <div class="rw-inline-form" style="margin-top:0;border:none;padding:0;background:transparent">
        <div class="rw-inline-row">
          <input type="text" data-field="module" value="${escapeHtml(r.module || "通用")}" placeholder="所属模块" />
          <select data-field="owner_type">
            <option value="me"${ot === "me" ? " selected" : ""}>归我</option>
            <option value="other"${ot === "other" ? " selected" : ""}>他人</option>
            <option value="unassigned"${ot === "unassigned" ? " selected" : ""}>待认领</option>
          </select>
          <input type="text" data-field="owner" value="${escapeHtml(r.owner || "")}" placeholder="负责人姓名" />
        </div>
        <textarea rows="2" data-field="content" placeholder="明确需求描述">${escapeHtml(r.content || "")}</textarea>
        <input type="text" data-field="owner_reason" value="${escapeHtml(r.owner_reason || "")}" placeholder="分工依据（可选）" />
        <input type="text" data-field="related_files" value="${escapeHtml((r.related_files || []).join(", "))}" placeholder="关联文件路径（逗号分隔）" />
        <div class="rw-inline-actions">
          <button class="btn btn-sm" type="button" data-rw-cancel-edit="1">取消</button>
          <button class="btn btn-sm btn-dark" type="button" data-rw-save-edit="${escapeHtml(cardKey)}">保存修改</button>
        </div>
      </div>
    </article>`;
  }

  let ownerPopHtml = "";
  if (activeOwnerPopId === id) {
    const known = getKnownOwnerNames();
    const curOtherName = ot === "other" ? (r.owner || "") : "";
    ownerPopHtml = `<div class="rw-owner-pop" data-rw-owner-pop="${escapeHtml(id)}">
      <div class="rw-inline-row">
        <button class="btn btn-sm ${ot === "me" ? "btn-dark" : ""}" type="button" data-rw-quick-owner="${escapeHtml(id)}:me">归我（${escapeHtml(myLbl)}）</button>
        <button class="btn btn-sm ${ot === "unassigned" ? "btn-dark" : ""}" type="button" data-rw-quick-owner="${escapeHtml(id)}:unassigned">设为待认领</button>
      </div>
      <div class="rw-inline-row">
        <input type="text" data-field="other_owner_name" list="rwOwnerNames" value="${escapeHtml(curOtherName)}" placeholder="指派给具体负责人（输入姓名回车）" />
        <datalist id="rwOwnerNames">${known.map((n) => `<option value="${escapeHtml(n)}"></option>`).join("")}</datalist>
        <button class="btn btn-sm btn-dark" type="button" data-rw-save-other-owner="${escapeHtml(id)}" style="flex:0 0 auto">指派他人</button>
        <button class="btn btn-sm" type="button" data-rw-close-owner="1" style="flex:0 0 auto">取消</button>
      </div>
    </div>`;
  }

  return `<article class="rw-card" data-rw-card="${escapeHtml(cardKey)}">
    <div class="rw-card-top">
      <span class="rw-card-meta">
        <button type="button" class="pill ${tone} rw-owner-btn" data-rw-owner-open="${escapeHtml(id)}" title="点击快捷修改归属人">${escapeHtml(ownerTxt)} ▾</button>
        <span class="r-mod">${escapeHtml(r.module || "通用")}</span>
        <span class="q-id">${escapeHtml(id.toUpperCase())}</span>
        ${r.edited_by_user ? `<span class="pill neutral" style="font-size:10px">已审定</span>` : ""}
      </span>
      ${cardActionToolsHtml("requirement", id)}
    </div>
    <p class="rw-card-title" style="font-weight:500">${escapeHtml(r.content || "")}</p>
    ${r.owner_reason ? `<p class="rw-card-desc">依据：${escapeHtml(r.owner_reason)}</p>` : ""}
    ${((r.related_files && r.related_files.length) || (r.source_entry_ids && r.source_entry_ids.length))
      ? `<div class="r-refs">${hooks.chipsHtml(r.related_files)}${hooks.entryRefChipsHtml(r.source_entry_ids)}</div>`
      : ""}
    ${ownerPopHtml}
  </article>`;
}

function renderConflictCardHtml(c) {
  const id = String(c.id || "");
  const cardKey = `conflict:${id}`;
  const isEditing = activeEditKey === cardKey;
  const sev = String(c.severity || "warning").toLowerCase();
  const isHigh = sev === "error" || sev === "critical" || sev === "high";
  const sevLabel = isHigh ? "严重" : (sev === "info" ? "提示" : "警告");

  if (isEditing) {
    return `<article class="rw-card is-editing" data-rw-card="${escapeHtml(cardKey)}">
      <div class="rw-inline-form" style="margin-top:0;border:none;padding:0;background:transparent">
        <div class="rw-inline-row">
          <select data-field="severity">
            <option value="error"${sev === "error" ? " selected" : ""}>严重阻塞</option>
            <option value="warning"${sev === "warning" ? " selected" : ""}>风险警告</option>
            <option value="info"${sev === "info" ? " selected" : ""}>提示</option>
          </select>
          <input type="text" data-field="file" value="${escapeHtml(c.file || "")}" placeholder="冲突文件及行号（如 backend/models.py:12）" />
        </div>
        <input type="text" data-field="title" value="${escapeHtml(c.title || "")}" placeholder="冲突标题" />
        <textarea rows="2" data-field="detail" placeholder="冲突详情与兼容建议">${escapeHtml(c.detail || "")}</textarea>
        <div class="rw-inline-actions">
          <button class="btn btn-sm" type="button" data-rw-cancel-edit="1">取消</button>
          <button class="btn btn-sm btn-dark" type="button" data-rw-save-edit="${escapeHtml(cardKey)}">保存修改</button>
        </div>
      </div>
    </article>`;
  }

  const ctype = String(c.conflict_type || "code").toLowerCase();
  const href = c.history_ref && typeof c.history_ref === "object" ? c.history_ref : null;
  let histBadge = "";
  let histFoot = "";
  if (href && (ctype === "history_decision" || ctype === "history_rejected")) {
    const sd = formatHistoryShortDate(href.meeting_date);
    const lbl = ctype === "history_rejected" ? "否决方案重提" : "推翻往期拍板";
    const cls = ctype === "history_rejected" ? "is-rejected" : "is-decision";
    histBadge = `<span class="hist-badge ${cls}">${escapeHtml(sd ? `${lbl} · ${sd}` : lbl)}</span>`;
    if (href.archive_id) {
      const mtitle = href.meeting_title || href.archive_id;
      const mdate = href.meeting_date ? `（${href.meeting_date}）` : "";
      histFoot = `<div class="hist-ref-row"><button class="hist-ref-btn" type="button" data-open-history-ref="${escapeHtml(href.archive_id)}"><span>来源会议：${escapeHtml(mtitle)}${escapeHtml(mdate)}</span><span class="hist-ref-act">查看原结论 →</span></button></div>`;
    }
  }

  return `<article class="rw-card" data-rw-card="${escapeHtml(cardKey)}">
    <div class="rw-card-top">
      <span class="rw-card-meta">
        <span class="pill ${isHigh ? "crimson" : "amber"}">${escapeHtml(sevLabel)}</span>
        ${histBadge}
        <span class="q-id">${escapeHtml(id.toUpperCase())}</span>
        ${c.edited_by_user ? `<span class="pill neutral" style="font-size:10px">已审定</span>` : ""}
      </span>
      ${cardActionToolsHtml("conflict", id)}
    </div>
    <h4 class="rw-card-title">${escapeHtml(c.title || "")}</h4>
    ${c.detail ? `<p class="rw-card-desc">${escapeHtml(c.detail)}</p>` : ""}
    ${hooks.chipsHtml(c.file ? [c.file] : [])}
    ${histFoot}
  </article>`;
}

function renderRejectedCardHtml(d) {
  const id = String(d.id || "");
  const cardKey = `rejected:${id}`;
  const isEditing = activeEditKey === cardKey;

  if (isEditing) {
    return `<article class="rw-card is-editing" data-rw-card="${escapeHtml(cardKey)}">
      <div class="rw-inline-form" style="margin-top:0;border:none;padding:0;background:transparent">
        <input type="text" data-field="proposal" value="${escapeHtml(d.proposal || "")}" placeholder="被否决方案简述" />
        <textarea rows="2" data-field="reason" placeholder="否决原因">${escapeHtml(d.reason || "")}</textarea>
        <div class="rw-inline-actions">
          <button class="btn btn-sm" type="button" data-rw-cancel-edit="1">取消</button>
          <button class="btn btn-sm btn-dark" type="button" data-rw-save-edit="${escapeHtml(cardKey)}">保存修改</button>
        </div>
      </div>
    </article>`;
  }

  return `<article class="rw-card" data-rw-card="${escapeHtml(cardKey)}">
    <div class="rw-card-top">
      <span class="rw-card-meta">
        <span class="rej-tag">已否决</span>
        <span class="q-id">${escapeHtml(id.toUpperCase())}</span>
        ${d.edited_by_user ? `<span class="pill neutral" style="font-size:10px">已审定</span>` : ""}
      </span>
      ${cardActionToolsHtml("rejected", id)}
    </div>
    <h4 class="rw-card-title">${escapeHtml(d.proposal || "")}</h4>
    ${d.reason ? `<p class="rw-card-desc">原因：${escapeHtml(d.reason)}</p>` : ""}
    ${(d.source_entry_ids && d.source_entry_ids.length) ? `<div class="r-refs">${hooks.entryRefChipsHtml(d.source_entry_ids)}</div>` : ""}
  </article>`;
}

function renderSectionHtml(secKey, title, count, itemsHtml, emptyMsg) {
  return `<section class="rw-sec" data-rw-sec="${secKey}">
    <div class="rw-sec-head">
      <span class="rw-sec-title">${escapeHtml(title)} <span class="pill round neutral mono">${pad2(count)}</span></span>
    </div>
    <div class="rw-cards">${itemsHtml || `<div class="rw-empty">${escapeHtml(emptyMsg)}</div>`}</div>
  </section>`;
}

export function renderReviewWorkbench({ preserveActiveEdit = false } = {}) {
  if (!isReviewMode()) return;
  renderStatsBar();
  if (!summaryEditing || !preserveActiveEdit) {
    renderReviewSummary();
  }
  renderReviewPrd();

  const container = $("rwSections");
  if (!container) return;

  // Snapshot live DOM element of currently active card (editing / converting / owner popover)
  // AND its active focus/caret so background WS analysis_updated pushes never interrupt user typing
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
  const qs = a.open_questions || [];
  const reqs = a.confirmed_requirements || [];
  const cs = a.code_conflicts || [];
  const rj = a.rejected_decisions || [];

  const blocks = [];
  if (rwTab === "all" || rwTab === "questions") {
    blocks.push(renderSectionHtml(
      "questions",
      "待确认追问（可一键转需求或转否决）",
      qs.length,
      qs.map(renderQuestionCardHtml).join(""),
      "暂无待确认追问。",
    ));
  }
  if (rwTab === "all" || rwTab === "reqs") {
    blocks.push(renderSectionHtml(
      "reqs",
      "已明确需求（点击归属标签快捷改人）",
      reqs.length,
      reqs.map(renderRequirementCardHtml).join(""),
      "暂无已明确需求，可将上方追问一键转为需求。",
    ));
  }
  if (rwTab === "all" || rwTab === "conflicts") {
    blocks.push(renderSectionHtml(
      "conflicts",
      "代码冲突与架构风险",
      cs.length,
      cs.map(renderConflictCardHtml).join(""),
      "暂未发现代码冲突风险。",
    ));
  }
  if (rwTab === "all" || rwTab === "rejected") {
    blocks.push(renderSectionHtml(
      "rejected",
      "已否决方案及原因",
      rj.length,
      rj.map(renderRejectedCardHtml).join(""),
      "暂无已否决方案。",
    ));
  }

  const prevScroll = $("rwSections").parentElement ? $("rwSections").parentElement.scrollTop : 0;
  container.innerHTML = blocks.join("");

  // Restore untouched live editing card node + focus/caret if background update arrived mid-edit
  if (savedEditEl && preservedCardKey) {
    const freshPlaceholder = container.querySelector(`[data-rw-card="${CSS.escape(preservedCardKey)}"]`);
    if (freshPlaceholder && freshPlaceholder.parentNode) {
      freshPlaceholder.parentNode.replaceChild(savedEditEl, freshPlaceholder);
      if (savedFocusEl && typeof savedFocusEl.focus === "function") {
        savedFocusEl.focus({ preventScroll: true });
        if (savedSelStart !== null && typeof savedFocusEl.setSelectionRange === "function") {
          try {
            savedFocusEl.setSelectionRange(savedSelStart, savedSelEnd);
          } catch (_) {}
        }
      }
    }
  }
  if ($("rwSections").parentElement) {
    $("rwSections").parentElement.scrollTop = prevScroll;
  }
}

export function onReviewAnalysisUpdated(msg) {
  syncReviewToggleButton();
  if (!isReviewMode()) return;
  const isUserOwnEdit = Boolean(msg && msg.source === "user_edit");
  renderReviewWorkbench({ preserveActiveEdit: !isUserOwnEdit });
}

async function patchItem(cat, id, payload, okMsg) {
  try {
    const res = await api(`/api/analysis/items/${encodeURIComponent(cat)}/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
    if (res.analysis) state.analysis = res.analysis;
    if (typeof res.prd_markdown === "string") state.prd_markdown = res.prd_markdown;
    activeEditKey = "";
    activeOwnerPopId = "";
    clearDeleteArm();
    renderReviewWorkbench();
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
  if (cat === "question") {
    payload.priority = getVal("priority");
    payload.question = (getVal("question") || "").trim();
    payload.reason = (getVal("reason") || "").trim();
    payload.related_files = (getVal("related_files") || "").split(/[,，\n]+/).map((s) => s.trim()).filter(Boolean);
  } else if (cat === "requirement") {
    payload.module = (getVal("module") || "").trim();
    payload.owner_type = getVal("owner_type");
    payload.owner = (getVal("owner") || "").trim();
    payload.content = (getVal("content") || "").trim();
    payload.owner_reason = (getVal("owner_reason") || "").trim();
    payload.related_files = (getVal("related_files") || "").split(/[,，\n]+/).map((s) => s.trim()).filter(Boolean);
  } else if (cat === "conflict") {
    payload.severity = getVal("severity");
    payload.title = (getVal("title") || "").trim();
    payload.detail = (getVal("detail") || "").trim();
    payload.file = (getVal("file") || "").trim();
  } else if (cat === "rejected") {
    payload.proposal = (getVal("proposal") || "").trim();
    payload.reason = (getVal("reason") || "").trim();
  }
  await patchItem(cat, id, payload, "已保存修改并同步 PRD");
}

async function submitQuestionConvert(qid, formEl) {
  if (!formEl) return;
  const target = formEl.dataset.target;
  const getVal = (f) => {
    const el = formEl.querySelector(`[data-field="${f}"]`);
    return el ? el.value.trim() : "";
  };
  const payload = { target };
  if (target === "requirement") {
    payload.module = getVal("module") || "通用";
    payload.owner_type = getVal("owner_type") || "unassigned";
    payload.owner = getVal("owner");
    payload.content = getVal("content");
  } else {
    payload.proposal = getVal("proposal");
    payload.reason = getVal("reason");
  }
  try {
    const res = await api(`/api/analysis/questions/${encodeURIComponent(qid)}/convert`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
    if (res.analysis) state.analysis = res.analysis;
    if (typeof res.prd_markdown === "string") state.prd_markdown = res.prd_markdown;
    activeConvertState = null;
    renderReviewWorkbench();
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
      filterSeg.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      positionSegThumb(filterSeg, true);
      renderReviewWorkbench();
    });
  }

  const prdSeg = $("rwPrdSeg");
  if (prdSeg) {
    prdSeg.addEventListener("click", (e) => {
      const b = e.target.closest("button[data-rw-prd-view]");
      if (!b) return;
      rwPrdView = b.dataset.rwPrdView;
      prdSeg.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      positionSegThumb(prdSeg, true);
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

  syncReviewToggleButton();
}
