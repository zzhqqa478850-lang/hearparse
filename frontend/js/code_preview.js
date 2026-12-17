/* HearParse · Read-Only Source File Preview Drawer */
import { $, codePreviewState, escapeHtml, parseRepoFileRef, showToast, state, writeClipboard } from "./store.js";
import { api } from "./api.js";

function updateCodeDrawerHeader(fullRef, repoAlias = "", relPath = "") {
  const parsed = parseRepoFileRef(fullRef);
  const alias = String(repoAlias || parsed.alias || "").trim();
  const displayRel = String(relPath || parsed.rel || fullRef || "源码预览");
  const badge = $("codeDrawerRepoBadge");
  if (badge) {
    if (alias) {
      badge.textContent = alias;
      badge.title = `关联只读仓库：${alias}`;
      badge.hidden = false;
    } else {
      badge.textContent = "";
      badge.hidden = true;
    }
  }
  const titleEl = $("codeDrawerTitle");
  if (titleEl) {
    titleEl.textContent = displayRel;
    titleEl.title = fullRef || displayRel;
  }
}

/* ───────── Read-Only Source File Preview Drawer ───────── */
export async function loadCodePreviewSlice(fileRef, startLine = null, endLine = null) {
  const seq = ++codePreviewState.reqSeq;
  const body = $("codeDrawerBody");
  const foot = $("codeRangeFoot");
  const btnPrev = $("btnCodePrev");
  const btnNext = $("btnCodeNext");
  const btnCopy = $("btnCopyCodeSnippet");
  body.innerHTML = `<div class="code-state-box">正在只读加载 <code>${escapeHtml(fileRef)}</code>…</div>`;
  foot.textContent = "加载中…";
  btnPrev.hidden = true;
  btnNext.hidden = true;
  btnCopy.disabled = true;

  const params = new URLSearchParams({ path: fileRef });
  if (startLine !== null) params.set("start_line", String(startLine));
  if (endLine !== null) params.set("end_line", String(endLine));

  try {
    const res = await api(`/api/workspace/file?${params.toString()}`);
    if (seq !== codePreviewState.reqSeq) return;
    codePreviewState.path = res.path || fileRef;
    codePreviewState.start = res.start_line || 0;
    codePreviewState.end = res.end_line || 0;
    codePreviewState.total = res.total_lines || 0;
    const rows = Array.isArray(res.lines) ? res.lines : [];
    codePreviewState.text = rows.map((r) => r.text).join("\n");
    updateCodeDrawerHeader(codePreviewState.path, res.repo_alias || "", res.rel_path || "");
    if (!rows.length) {
      body.innerHTML = `<div class="code-state-box">（空文件，共 0 行）</div>`;
      foot.textContent = "空文件 · Esc 关闭";
      return;
    }
    const hlS = res.highlight_start;
    const hlE = res.highlight_end || hlS;
    body.innerHTML = `<table class="code-table"><tbody>${rows.map((r) => {
      const isHl = hlS !== null && hlS !== undefined && r.no >= hlS && r.no <= hlE;
      return `<tr${isHl ? ` class="is-hl" data-hl="1"` : ""}><td class="ln">${r.no}</td><td class="lc">${escapeHtml(r.text)}</td></tr>`;
    }).join("")}</tbody></table>`;
    const truncNote = res.truncated ? " · 已按 32 KB 上限截断" : "";
    foot.textContent = `第 ${res.start_line}–${res.end_line} 行 / 共 ${res.total_lines} 行${truncNote}`;
    btnPrev.hidden = !res.has_prev;
    btnNext.hidden = !res.has_next;
    btnCopy.disabled = false;
    const hlRow = body.querySelector("tr[data-hl='1']");
    if (hlRow) {
      requestAnimationFrame(() => hlRow.scrollIntoView({ behavior: "auto", block: "center" }));
    } else {
      body.scrollTop = 0;
    }
  } catch (e) {
    if (seq !== codePreviewState.reqSeq) return;
    codePreviewState.text = "";
    body.innerHTML = `<div class="code-state-box is-err">${escapeHtml(e.message || "无法读取该文件")}</div>`;
    foot.textContent = "Esc 关闭预览";
  }
}

export function openCodePreview(fileRef) {
  const ref = String(fileRef || "").trim();
  if (!ref) return;
  if (!state.current_workspace) {
    writeClipboard(ref).then(() => showToast("未选择工作区，已复制路径：" + ref));
    return;
  }
  codePreviewState.returnFocus = document.activeElement;
  codePreviewState.rawRef = ref;
  codePreviewState.path = ref;
  updateCodeDrawerHeader(ref);
  const el = $("codeDrawer");
  el.classList.add("open");
  el.setAttribute("aria-hidden", "false");
  setTimeout(() => $("codeCloseBtn").focus(), 40);
  loadCodePreviewSlice(ref);
}

export function stepCodePreview(dir) {
  const span = 140;
  const targetPath = codePreviewState.path || codePreviewState.rawRef;
  if (!targetPath) return;
  if (dir < 0) {
    const nextStart = Math.max(1, codePreviewState.start - span);
    loadCodePreviewSlice(targetPath, nextStart, nextStart + span - 1);
  } else {
    const nextStart = codePreviewState.end + 1;
    loadCodePreviewSlice(targetPath, nextStart, nextStart + span - 1);
  }
}

export function closeCodePreview() {
  const el = $("codeDrawer");
  if (!el) return;
  codePreviewState.reqSeq++;
  el.classList.remove("open");
  el.setAttribute("aria-hidden", "true");
  if (codePreviewState.returnFocus && codePreviewState.returnFocus.focus) {
    codePreviewState.returnFocus.focus();
  }
}

export async function copyCodePreviewPath() {
  const p = codePreviewState.path || codePreviewState.rawRef;
  if (!p) return;
  await writeClipboard(p);
  showToast("已复制路径：" + p);
}

export async function copyCodePreviewText() {
  if (!codePreviewState.text) return;
  await writeClipboard(codePreviewState.text);
  showToast("已复制当前代码片段");
}

export async function openFileInIde(fileRef, lineOverride = null) {
  const ref = String(fileRef || "").trim();
  if (!ref) return;
  if (!state.current_workspace) {
    showToast("请先选择一个项目工作区", "err");
    return;
  }
  const payload = { path: ref };
  if (lineOverride !== null && lineOverride !== undefined && Number(lineOverride) > 0) {
    payload.line = Number(lineOverride);
  }
  try {
    const res = await api("/api/workspace/open-in-ide", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    showToast(res.message || `已在 IDE 中打开 ${ref}`);
  } catch (e) {
    showToast("打开本地 IDE 失败：" + e.message, "err");
  }
}

export async function openCodePreviewInIde() {
  const ref = codePreviewState.path || codePreviewState.rawRef;
  if (!ref) return;
  const hlRow = document.querySelector("#codeDrawerBody tr[data-hl='1'] .ln");
  const lineNum = hlRow ? parseInt(hlRow.textContent, 10) : (codePreviewState.start || 1);
  await openFileInIde(ref, Number.isFinite(lineNum) && lineNum > 0 ? lineNum : 1);
}
