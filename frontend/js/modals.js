/* HearParse · Modals (Settings, Dual-Engine AI, Archives, PRD Drawer, Help & Updates) */
import {
  $, escapeHtml, hasSessionContent, hooks, icon,
  positionSegThumb, showToast, state, ui, writeClipboard,
} from "./store.js";
import { api } from "./api.js";

/* ───────── Profile & Workspace & Patch Summary ───────── */
export function renderProfile() {
  const p = state.my_profile || {};
  const s = state.settings || {};
  const name = p.name ?? s.my_name ?? "";
  const aliases = p.aliases_raw ?? s.my_aliases ?? "";
  const role = p.role ?? s.my_role ?? "";
  const label = p.display_label || (name ? `${name}(我)` : "我");

  const nEl = $("inpMyName"), aEl = $("inpMyAliases"), rEl = $("inpMyRole");
  if (nEl && document.activeElement !== nEl) nEl.value = name;
  if (aEl && document.activeElement !== aEl) aEl.value = aliases;
  if (rEl && document.activeElement !== rEl) rEl.value = role;

  if ($("lblMicChannel")) $("lblMicChannel").textContent = name ? `${name}麦克风` : "我的麦克风";
  if ($("modalMicLabel")) $("modalMicLabel").textContent = name ? `CH-B · ${label}（本地麦克风）` : "CH-B · 我的声音（本地麦克风）";
  if ($("optManualMe")) $("optManualMe").textContent = label;
  const myChar = name ? Array.from(name)[0] : "我";
  const displayPair = name ? (role ? `${name} · ${role}` : name) : "";
  if ($("rpOptMeName")) $("rpOptMeName").textContent = label;
  if ($("rpOptMeAv")) $("rpOptMeAv").textContent = myChar;
  if (typeof hooks.syncRolePickerUI === "function") hooks.syncRolePickerUI(false);
  if ($("meAvatar")) $("meAvatar").textContent = myChar;
  if ($("mePillLabel")) $("mePillLabel").textContent = displayPair || "设置身份";
  if ($("railMeAv")) $("railMeAv").textContent = myChar;
  if ($("railMeName")) $("railMeName").textContent = name || "身份";
  if ($("obMeName")) $("obMeName").textContent = displayPair || "我（未设置）";
  if ($("launchMeName")) $("launchMeName").textContent = displayPair || "我";
  if ($("readyMeAv")) $("readyMeAv").textContent = myChar;
  if ($("readyMeTitle")) $("readyMeTitle").textContent = displayPair || "未设置身份";
  if ($("readyMeSub")) {
    $("readyMeSub").textContent = name
      ? `${aliases ? `别名：${aliases} · ` : ""}麦克风自动标为「${label}」，需求自动分拣归我/他人`
      : "设置姓名与别名后，麦克风发言自动标为本人，需求自动分拣归我/他人";
  }
  hooks.syncShellStage();
}

export async function saveProfile() {
  const my_name = ($("inpMyName")?.value || "").trim();
  const my_aliases = ($("inpMyAliases")?.value || "").trim();
  const my_role = ($("inpMyRole")?.value || "").trim();
  try {
    const res = await api("/api/settings", { method: "POST", body: JSON.stringify({ my_name, my_aliases, my_role }) });
    if (res.my_profile) state.my_profile = res.my_profile;
    if (res.settings) state.settings = res.settings;
    renderProfile();
    showToast(my_name ? `已更新身份：${my_name}(我)` : "已恢复默认身份：我");
  } catch (e) {
    showToast("保存身份失败：" + e.message, "err");
  }
}

export function renderWorkspace() {
  const path = state.current_workspace || "";
  const name = state.workspace_name || (path ? path.split(/[\\/]/).filter(Boolean).pop() : "");
  const tbEl = $("tbWsName");
  if (tbEl) {
    tbEl.textContent = name || "未选择工作区";
    tbEl.classList.toggle("is-empty", !name);
  }

  const pw = $("patchWs");
  if (pw) {
    pw.textContent = name || "未选择";
    pw.classList.toggle("is-empty", !name);
  }

  if ($("modalWsName")) $("modalWsName").textContent = name || "未选择";
  if ($("modalWsPath")) $("modalWsPath").textContent = path || "选择后将在该目录创建 .meeting-copilot/ 同步协议文件夹";
  if ($("prdPathFoot")) $("prdPathFoot").textContent = name ? `${name} / docs / PRD_draft.md` : "docs / PRD_draft.md";

  if ($("recentWs")) {
    $("recentWs").innerHTML = (state.recent_workspaces || []).map((p) => `<option value="${escapeHtml(p)}"></option>`).join("");
  }
  renderWorkspaceMeta();
  hooks.syncShellStage();
}

export function renderWorkspaceMeta() {
  const hasWs = !!state.current_workspace;
  const hw = state.hotwords || { auto: [], muted: [], manual: [], manual_text: "", candidates: [] };
  const manual = Array.isArray(hw.manual) ? hw.manual : [];
  const autoList = Array.isArray(hw.auto) ? hw.auto : (Array.isArray(hw.candidates) ? hw.candidates : []);
  const mutedList = Array.isArray(hw.muted) ? hw.muted : [];
  const inp = $("hotwordsInput");
  if (inp && document.activeElement !== inp) {
    inp.value = hw.manual_text || manual.join("\n");
  }
  if (inp) inp.disabled = !hasWs;
  const btnSave = $("btnSaveHotwords");
  const btnClear = $("btnClearHotwords");
  const btnRef = $("btnRefreshRepoMap");
  if (btnSave) btnSave.disabled = !hasWs;
  if (btnClear) btnClear.disabled = !hasWs || manual.length === 0;
  if (btnRef) btnRef.disabled = !hasWs;
  const cntEl = $("hotwordsCountHint");
  if (cntEl) cntEl.textContent = hasWs ? `${manual.length} 项自定义 · ${autoList.length} 项自动` : "未选择工作区";

  const autoWrap = $("hotwordAutoWrap");
  const autoEl = $("hotwordAutoList");
  if (autoWrap && autoEl) {
    if (hasWs && autoList.length) {
      autoWrap.hidden = false;
      autoEl.innerHTML = autoList.map((t) =>
        `<span class="hw-auto-chip"><span title="自动提取并生效：${escapeHtml(t)}">${escapeHtml(t)}</span><button class="hw-mute-btn" type="button" data-mute-hotword="${escapeHtml(t)}" aria-label="屏蔽热词 ${escapeHtml(t)}" title="屏蔽该自动热词">×</button></span>`
      ).join("");
    } else {
      autoWrap.hidden = true;
      autoEl.innerHTML = "";
    }
  }

  const mutedWrap = $("hotwordMutedWrap");
  const mutedSum = $("hotwordMutedSummary");
  const mutedEl = $("hotwordMutedList");
  if (mutedWrap && mutedEl) {
    if (hasWs && mutedList.length) {
      mutedWrap.hidden = false;
      if (mutedSum) mutedSum.textContent = `已屏蔽 ${mutedList.length} 项自动热词（点击可恢复）`;
      mutedEl.innerHTML = mutedList.map((t) =>
        `<button class="hw-muted-chip" type="button" data-unmute-hotword="${escapeHtml(t)}" title="点击恢复该自动热词">${escapeHtml(t)}</button>`
      ).join("");
    } else {
      mutedWrap.hidden = true;
      mutedEl.innerHTML = "";
    }
  }

  const rmEl = $("repoMapMeta");
  if (rmEl) {
    const rm = state.repo_map;
    if (!hasWs) {
      rmEl.textContent = "选择工作区后后台静默构建";
    } else if (rm && rm.ready) {
      const kb = ((rm.chars || 0) / 1024).toFixed(1);
      const tmRaw = rm.updated_at || rm.generated_at || "";
      const tm = tmRaw ? ` · ${String(tmRaw).replace(/^\d{4}-\d{2}-\d{2}\s+/, "")}` : "";
      const fCnt = rm.file_count ?? rm.tree_count ?? 0;
      const sCnt = rm.symbol_count ?? 0;
      const rCnt = rm.route_count ?? 0;
      const tCnt = rm.table_count ?? 0;
      const extra = (rCnt || tCnt) ? ` / ${rCnt} 路由 / ${tCnt} 表` : "";
      const lrCnt = Number(rm.linked_repo_count || 0);
      const repoTag = lrCnt > 0 ? ` · 主仓+${lrCnt} 关联仓` : "";
      rmEl.textContent = `已持久化${repoTag} · ${fCnt} 文件 / ${sCnt} 符号${extra} · ${kb} KB${tm}`;
    } else {
      rmEl.textContent = "后台增量扫描中…";
    }
  }
  renderLinkedRepos();
  renderMemoryLedgerMeta();
  renderIdeSettings();
}

export function renderMemoryLedgerMeta() {
  const hasWs = !!state.current_workspace;
  const chk = $("chkMemoryLedger");
  const btn = $("btnRebuildMemoryLedger");
  const metaEl = $("memoryLedgerMeta");
  const enabled = state.settings ? state.settings.memory_ledger_enabled !== false : true;
  if (chk) chk.checked = enabled;
  if (btn) btn.disabled = !hasWs;
  if (!metaEl) return;
  if (!hasWs) {
    metaEl.textContent = "选择工作区后自动从最近 15 场归档提炼";
    return;
  }
  const ml = state.memory_ledger;
  if (!enabled) {
    metaEl.textContent = "已关闭跨会议记忆预警（历史归档不受影响）";
    return;
  }
  if (ml && Number(ml.source_archive_count || 0) > 0) {
    const reqC = Number(ml.requirement_count || 0);
    const rejC = Number(ml.rejected_count || 0);
    const tmRaw = ml.updated_at || "";
    const tm = tmRaw ? ` · ${String(tmRaw).replace(/^\d{4}-\d{2}-\d{2}\s+/, "")}` : "";
    metaEl.textContent = `已提炼 ${ml.source_archive_count} 场归档 · ${reqC} 条拍板 / ${rejC} 条否决${tm}`;
  } else {
    metaEl.textContent = "当前暂无历史归档记录（归档会议后自动增量生成）";
  }
}

export async function saveMemoryLedgerSetting() {
  const chk = $("chkMemoryLedger");
  const enabled = chk ? Boolean(chk.checked) : true;
  try {
    const res = await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({ memory_ledger_enabled: enabled }),
    });
    if (res.settings) state.settings = res.settings;
    renderMemoryLedgerMeta();
    showToast(enabled ? "已开启跨会议历史记忆预警" : "已关闭跨会议历史记忆预警");
  } catch (e) {
    showToast("保存记忆设置失败：" + e.message, "err");
  }
}

export async function rebuildMemoryLedger() {
  if (!state.current_workspace) return showToast("请先选择一个项目工作区", "err");
  const btn = $("btnRebuildMemoryLedger");
  if (btn) btn.disabled = true;
  try {
    const res = await api("/api/memory/rebuild", { method: "POST" });
    if (res.memory_ledger) state.memory_ledger = res.memory_ledger;
    renderMemoryLedgerMeta();
    showToast("已重新从历史归档提炼项目决策账本");
  } catch (e) {
    showToast("重建历史账本失败：" + e.message, "err");
  } finally {
    if (btn) btn.disabled = !state.current_workspace;
  }
}

export async function openHistoryRefModal(archiveId = "") {
  const aid = String(archiveId || "").trim();
  const metaEl = $("historyRefMeta");
  const bodyEl = $("historyRefBody");
  if (!bodyEl) return;

  hooks.openEvidenceDrawer("history");

  if (!state.current_workspace) {
    if (metaEl) metaEl.textContent = "memory_ledger.json · 未选择工作区";
    bodyEl.innerHTML = `<div class="code-state-box">请先选择项目工作区，即可只读回溯往期会议的拍板结论与已否决方案。</div>`;
    return;
  }

  if (!aid) {
    if (metaEl) metaEl.textContent = "memory_ledger.json · 近期归档索引";
    bodyEl.innerHTML = `<div class="code-state-box">正在加载历史归档列表…</div>`;
    try {
      const res = await api("/api/sessions/archives");
      const list = Array.isArray(res.archives) ? res.archives : [];
      if (!list.length) {
        bodyEl.innerHTML = `<div class="code-state-box">当前工作区暂无历史归档记录。会议归档后会自动生成跨会议决策账本。</div>`;
        return;
      }
      bodyEl.innerHTML = `<div class="hist-head"><strong>历史会议决策账本（${list.length} 场）</strong><span>点击任意会议回看只读拍板与否决结论</span></div>` +
        list.slice(0, 15).map((it) => {
          const id = escapeHtml(it.id || "");
          const title = escapeHtml(it.title || it.id || "历史会议");
          const dt = escapeHtml(it.archived_at || "");
          const rCnt = Number(it.requirement_count || 0);
          const cCnt = Number(it.conflict_count || 0);
          return `<button class="hist-pick-row" type="button" data-open-history-ref="${id}">
            <strong>${title}</strong>
            <span class="mono">${dt} · ${rCnt} 拍板 / ${cCnt} 冲突</span>
          </button>`;
        }).join("");
    } catch (e) {
      bodyEl.innerHTML = `<div class="code-state-box is-err">${escapeHtml(e.message || "加载历史归档失败")}</div>`;
    }
    return;
  }

  ui.activeHistoryId = aid;
  if (metaEl) metaEl.textContent = `正在加载归档 ${aid}…`;
  bodyEl.innerHTML = `<div class="code-state-box">正在只读加载历史归档决策…</div>`;

  try {
    const params = new URLSearchParams({ archive_id: aid });
    const res = await api(`/api/memory/ledger?${params.toString()}`);
    const detail = res && res.detail;
    if (!detail) {
      if (metaEl) metaEl.textContent = `归档 ID：${aid}`;
      bodyEl.innerHTML = `<div class="code-state-box">未在当前历史决策账本中找到该归档（可能已被删除）。</div>`;
      return;
    }
    const meetingTitle = detail.meeting_title || aid;
    const meetingDate = detail.meeting_date || "未知日期";
    if (metaEl) metaEl.textContent = `${meetingDate} · 归档 ${detail.archive_id}`;
    const rej = Array.isArray(detail.rejected) ? detail.rejected : [];
    const reqs = Array.isArray(detail.requirements) ? detail.requirements : [];
    const sections = [
      `<div class="hist-head">
        <div class="hist-head-row">
          <strong>${escapeHtml(meetingTitle)}</strong>
          <button class="btn-quiet" type="button" onclick="openHistoryRefModal('')">全部归档</button>
        </div>
        <span>${escapeHtml(meetingDate)} · 归档 ${escapeHtml(detail.archive_id)} · 只读回溯</span>
      </div>`
    ];
    if (rej.length) {
      sections.push(`<div class="hist-group-lbl">已否决方案（${rej.length}）</div>${rej.map((d) =>
        `<div class="hist-row is-rej">` +
          `<span class="badge badge-conflict">已否决</span>` +
          `<div class="item-title">${escapeHtml(d.summary || "")}</div>` +
          (d.reason ? `<p class="item-desc">原因：${escapeHtml(d.reason)}</p>` : "") +
          (d.related_files && d.related_files.length ? hooks.chipsHtml(d.related_files) : "") +
        `</div>`
      ).join("")}`);
    }
    if (reqs.length) {
      sections.push(`<div class="hist-group-lbl">已拍板结论（${reqs.length}）</div>${reqs.map((r) =>
        `<div class="hist-row">` +
          `<span class="badge badge-ok">${escapeHtml(r.module || "通用")}</span>` +
          `<div class="item-title">${escapeHtml(r.summary || "")}</div>` +
          (r.reason ? `<p class="item-desc">备注：${escapeHtml(r.reason)}</p>` : "") +
          (r.related_files && r.related_files.length ? hooks.chipsHtml(r.related_files) : "") +
        `</div>`
      ).join("")}`);
    }
    bodyEl.innerHTML = sections.length > 1
      ? sections.join("")
      : `${sections[0]}<div class="code-state-box">该历史归档暂未记录已拍板需求或已否决方案。</div>`;
  } catch (e) {
    bodyEl.innerHTML = `<div class="code-state-box is-err">${escapeHtml(e.message || "加载历史归档失败")}</div>`;
  }
}

export function closeHistoryRefModal() {
  hooks.closeEvidenceDrawer();
}

export function renderLinkedRepos() {
  const hasWs = !!state.current_workspace;
  const list = Array.isArray(state.linked_repos) ? state.linked_repos : [];
  const enabledCnt = list.filter((r) => r && r.enabled).length;
  const tbBadge = $("tbLinkedBadge");
  if (tbBadge) {
    tbBadge.hidden = !hasWs || enabledCnt <= 0;
    tbBadge.textContent = enabledCnt > 0 ? `+${enabledCnt} 关联仓` : "";
  }

  const hintEl = $("linkedReposHint");
  if (hintEl) {
    hintEl.textContent = hasWs
      ? `${enabledCnt} / ${list.length} 已启用 · 关联仓零写入`
      : "请先选择主工作区";
  }
  const pathInp = $("linkedRepoPathInput");
  const aliasInp = $("linkedRepoAliasInput");
  const btnBrowse = $("btnBrowseLinkedRepo");
  const btnAdd = $("btnAddLinkedRepo");
  if (pathInp) pathInp.disabled = !hasWs;
  if (aliasInp) aliasInp.disabled = !hasWs;
  if (btnBrowse) btnBrowse.disabled = !hasWs;
  if (btnAdd) btnAdd.disabled = !hasWs;

  const box = $("linkedReposList");
  if (!box) return;
  if (!hasWs) {
    box.innerHTML = "";
    return;
  }
  if (!list.length) {
    box.innerHTML = `<div class="lr-empty">暂未绑定关联仓（如前端/微服务/协议仓库），添加后将与主仓联合检索代码与提取热词。</div>`;
    return;
  }
  box.innerHTML = list.map((r) => {
    const alias = String(r.alias || "");
    const rpath = String(r.path || "");
    const enabled = Boolean(r.enabled);
    const exists = r.exists !== false;
    const fCnt = Number(r.file_count || 0);
    let statText = "";
    let statCls = "lr-stat";
    if (!exists) {
      statText = "目录不存在";
      statCls = "lr-stat is-err";
    } else if (!enabled) {
      statText = "已停用";
      statCls = "lr-stat is-muted";
    } else if (r.ready) {
      statText = `${fCnt} 文件`;
    } else {
      statText = "待索引";
    }
    return `<div class="lr-row${enabled ? "" : " is-disabled"}">` +
      `<label class="lr-toggle" title="${enabled ? "停用该关联仓库" : "启用该关联仓库"}">` +
        `<input type="checkbox" data-lr-toggle="${escapeHtml(alias)}"${enabled ? " checked" : ""} />` +
      `</label>` +
      `<button class="lr-alias-pill" type="button" data-lr-rename="${escapeHtml(alias)}" title="点击修改别名（引用格式：[${escapeHtml(alias)}]/path）">[${escapeHtml(alias)}]</button>` +
      `<span class="lr-path mono" title="${escapeHtml(rpath)}">${escapeHtml(rpath)}</span>` +
      `<span class="${statCls}">${escapeHtml(statText)}</span>` +
      `<button class="lr-remove-btn" type="button" data-lr-remove="${escapeHtml(alias)}" title="移除关联仓库 ${escapeHtml(alias)}" aria-label="移除关联仓库 ${escapeHtml(alias)}">×</button>` +
    `</div>`;
  }).join("");
}

export async function browseLinkedRepoFolder() {
  if (!state.current_workspace) return showToast("请先选择主工作区", "err");
  try {
    const res = await api("/api/workspace/linked-repos/browse", { method: "POST" });
    if (res.cancelled || !res.path) return;
    const pathInp = $("linkedRepoPathInput");
    const aliasInp = $("linkedRepoAliasInput");
    if (pathInp) pathInp.value = res.path;
    if (aliasInp && !aliasInp.value.trim() && res.suggested_alias) {
      aliasInp.value = res.suggested_alias;
    }
    if (aliasInp) aliasInp.focus();
  } catch (e) {
    showToast("选择文件夹失败：" + e.message, "err");
  }
}

export async function addLinkedRepo() {
  if (!state.current_workspace) return showToast("请先选择主工作区", "err");
  const pathInp = $("linkedRepoPathInput");
  const aliasInp = $("linkedRepoAliasInput");
  const path = pathInp ? pathInp.value.trim() : "";
  const alias = aliasInp ? aliasInp.value.trim() : "";
  if (!path) return showToast("请填写或选择关联仓库目录路径", "err");
  const btn = $("btnAddLinkedRepo");
  if (btn) btn.disabled = true;
  try {
    const res = await api("/api/workspace/linked-repos", {
      method: "POST",
      body: JSON.stringify({ action: "add", path, alias, enabled: true }),
    });
    if (Array.isArray(res.linked_repos)) state.linked_repos = res.linked_repos;
    if (res.index || res.repo_map) state.repo_map = res.index || res.repo_map;
    if (res.hotwords) state.hotwords = res.hotwords;
    if (pathInp) pathInp.value = "";
    if (aliasInp) aliasInp.value = "";
    renderWorkspaceMeta();
    showToast("已添加关联只读仓库并完成增量索引");
  } catch (e) {
    showToast("添加关联仓库失败：" + e.message, "err");
  } finally {
    if (btn) btn.disabled = !state.current_workspace;
  }
}

export async function toggleLinkedRepo(alias, enabled) {
  if (!state.current_workspace || !alias) return;
  try {
    const res = await api("/api/workspace/linked-repos", {
      method: "POST",
      body: JSON.stringify({ action: "toggle", alias, enabled: Boolean(enabled) }),
    });
    if (Array.isArray(res.linked_repos)) state.linked_repos = res.linked_repos;
    if (res.index || res.repo_map) state.repo_map = res.index || res.repo_map;
    if (res.hotwords) state.hotwords = res.hotwords;
    renderWorkspaceMeta();
    showToast(enabled ? `已启用关联仓 [${alias}]` : `已停用关联仓 [${alias}]`);
  } catch (e) {
    renderLinkedRepos();
    showToast("更新关联仓状态失败：" + e.message, "err");
  }
}

export async function renameLinkedRepo(alias) {
  if (!state.current_workspace || !alias) return;
  const next = window.prompt(`修改关联仓 [${alias}] 的简短别名（不支持 / \\ .. [ ]）：`, alias);
  if (next === null) return;
  const trimmed = next.trim();
  if (!trimmed || trimmed === alias) return;
  try {
    const res = await api("/api/workspace/linked-repos", {
      method: "POST",
      body: JSON.stringify({ action: "rename", alias, new_alias: trimmed }),
    });
    if (Array.isArray(res.linked_repos)) state.linked_repos = res.linked_repos;
    if (res.index || res.repo_map) state.repo_map = res.index || res.repo_map;
    if (res.hotwords) state.hotwords = res.hotwords;
    renderWorkspaceMeta();
    showToast(`已将别名 [${alias}] 修改为 [${trimmed}]`);
  } catch (e) {
    showToast("修改别名失败：" + e.message, "err");
  }
}

export async function removeLinkedRepo(alias) {
  if (!state.current_workspace || !alias) return;
  try {
    const res = await api("/api/workspace/linked-repos", {
      method: "POST",
      body: JSON.stringify({ action: "remove", alias }),
    });
    if (Array.isArray(res.linked_repos)) state.linked_repos = res.linked_repos;
    if (res.index || res.repo_map) state.repo_map = res.index || res.repo_map;
    if (res.hotwords) state.hotwords = res.hotwords;
    renderWorkspaceMeta();
    showToast(`已移除关联只读仓库 [${alias}]`);
  } catch (e) {
    showToast("移除关联仓库失败：" + e.message, "err");
  }
}

export function renderIdeSettings() {
  const s = state.settings || {};
  const pref = s.preferred_ide || "vscode";
  const sel = $("selPreferredIde");
  if (sel && document.activeElement !== sel) {
    sel.value = Array.from(sel.options).some((o) => o.value === pref) ? pref : "vscode";
  }
  const customWrap = $("customIdeWrap");
  const customInp = $("inpCustomIdeCmd");
  if (customWrap) customWrap.hidden = (sel ? sel.value : pref) !== "custom";
  if (customInp && document.activeElement !== customInp) {
    customInp.value = s.custom_ide_cmd || "";
  }
  const hintEl = $("ideDetectedHint");
  if (hintEl) {
    const ides = Array.isArray(state.installed_ides) ? state.installed_ides : [];
    const avail = ides.filter((x) => x.available).map((x) => x.name);
    hintEl.textContent = avail.length ? `已检测到：${avail.join(" / ")}` : "未检测到常见 IDE，可填自定义命令";
  }
}

export function onPreferredIdeChange() {
  const sel = $("selPreferredIde");
  const wrap = $("customIdeWrap");
  if (wrap && sel) wrap.hidden = sel.value !== "custom";
}

export async function saveIdeSettings() {
  const preferred_ide = $("selPreferredIde") ? $("selPreferredIde").value : "vscode";
  const custom_ide_cmd = $("inpCustomIdeCmd") ? $("inpCustomIdeCmd").value.trim() : "";
  if (preferred_ide === "custom" && !custom_ide_cmd) {
    return showToast("请先填写自定义编辑器启动命令模板", "err");
  }
  try {
    const res = await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({ preferred_ide, custom_ide_cmd }),
    });
    if (res.settings) state.settings = res.settings;
    renderIdeSettings();
    hooks.renderAnalysis({ flip: false, syncLinks: false });
    showToast("已保存默认代码编辑器设置");
  } catch (e) {
    showToast("保存编辑器设置失败：" + e.message, "err");
  }
}

export async function syncWorkspaceMetaFromServer() {
  if (!state.current_workspace) return;
  try {
    const [hw, rm, lr, ml] = await Promise.all([
      api("/api/workspace/hotwords"),
      api("/api/index/status"),
      api("/api/workspace/linked-repos"),
      api("/api/memory/ledger"),
    ]);
    state.hotwords = hw;
    state.repo_map = rm;
    if (lr && Array.isArray(lr.linked_repos)) state.linked_repos = lr.linked_repos;
    if (ml && typeof ml === "object") state.memory_ledger = ml;
    renderWorkspaceMeta();
  } catch (_) {}
}

export async function saveWorkspaceHotwords() {
  if (!state.current_workspace) return showToast("请先选择一个项目工作区", "err");
  const raw = $("hotwordsInput").value || "";
  try {
    const hw = await api("/api/workspace/hotwords", {
      method: "POST",
      body: JSON.stringify({ hotwords: raw }),
    });
    state.hotwords = hw;
    $("hotwordsInput").blur();
    renderWorkspaceMeta();
    showToast(hw.manual.length ? `已保存 ${hw.manual.length} 项自定义热词` : "已清空自定义项目热词");
  } catch (e) {
    showToast("保存热词失败：" + e.message, "err");
  }
}

export async function muteAutoHotword(term) {
  if (!state.current_workspace || !term) return;
  try {
    const hw = await api("/api/workspace/hotwords", {
      method: "POST",
      body: JSON.stringify({ mute_term: term }),
    });
    state.hotwords = hw;
    renderWorkspaceMeta();
    showToast(`已屏蔽自动热词「${term}」`);
  } catch (e) {
    showToast("屏蔽失败：" + e.message, "err");
  }
}

export async function unmuteAutoHotword(term) {
  if (!state.current_workspace || !term) return;
  try {
    const hw = await api("/api/workspace/hotwords", {
      method: "POST",
      body: JSON.stringify({ unmute_term: term }),
    });
    state.hotwords = hw;
    renderWorkspaceMeta();
    showToast(`已恢复自动热词「${term}」`);
  } catch (e) {
    showToast("恢复失败：" + e.message, "err");
  }
}

export async function clearWorkspaceHotwords() {
  if (!state.current_workspace) return;
  $("hotwordsInput").value = "";
  await saveWorkspaceHotwords();
}

export function appendCandidateHotword(term) {
  const inp = $("hotwordsInput");
  if (!inp || !term) return;
  const cur = inp.value.trim();
  const parts = cur ? cur.split(/[\r\n,，、;；]+/).map((s) => s.trim()).filter(Boolean) : [];
  if (parts.some((p) => p.toLowerCase() === term.toLowerCase())) return;
  parts.push(term);
  inp.value = parts.join("\n");
  inp.focus();
}

export async function refreshRepoMap() {
  if (!state.current_workspace) return showToast("请先选择一个项目工作区", "err");
  const btn = $("btnRefreshRepoMap");
  if (btn) btn.disabled = true;
  try {
    const res = await api("/api/index/rebuild", { method: "POST" });
    if (res.index || res.repo_map) state.repo_map = res.index || res.repo_map;
    if (res.hotwords) state.hotwords = res.hotwords;
    if (Array.isArray(res.linked_repos)) state.linked_repos = res.linked_repos;
    renderWorkspaceMeta();
    showToast("已全量重建持久化代码索引与自动热词");
  } catch (e) {
    showToast("重建索引失败：" + e.message, "err");
  } finally {
    if (btn) btn.disabled = !state.current_workspace;
  }
}


export function renderAppMeta() {
  const appInfo = state.app || {};
  const verEl = $("appVerText");
  if (verEl && appInfo.version) {
    const modeLbl = appInfo.frozen ? "桌面端" : "源码模式";
    verEl.textContent = `听析 HearParse v${appInfo.version} · ${modeLbl}`;
  }
  const updVerEl = $("updCurrentVer");
  if (updVerEl && appInfo.version) {
    updVerEl.textContent = `v${appInfo.version}`;
  }
  const bundled = (state.asr && state.asr.bundled_models) || [];
  const bEl = $("appBundleText");
  if (bEl) {
    bEl.textContent = bundled.includes("sensevoice")
      ? "已内置 SenseVoice-Small 离线模型 · 零上传"
      : "本地离线 · 零上传";
  }
  const svOpt = $("selLocalModel")?.querySelector('option[value="sensevoice"]');
  if (svOpt) {
    svOpt.textContent = bundled.includes("sensevoice")
      ? "SenseVoice-Small · 已内置离线（推荐）"
      : "SenseVoice-Small · 极速推荐 (~226MB)";
  }
}

export function renderAgentStatus() {
  const st = state.agent_status || {};
  const connected = !!st.connected;
  const runner = state.ai_runner || {};
  const readyDef = runner.ready_default || {};
  if ($("agentDot")) $("agentDot").className = "ag-dot " + (st.status || "waiting");
  if ($("agentStatusText")) $("agentStatusText").textContent = st.message || "等待 AI 助手接入";
  const actEl = $("agentActText");
  if (actEl) actEl.textContent = connected ? "管理" : (readyDef.available ? "秒连" : "接入");
  const nameEl = $("agentName");
  if (nameEl) {
    const nm = connected
      ? (st.agent_name || "AI 助手")
      : (readyDef.available ? `就绪 · ${readyDef.label}` : (st.agent_name ? `${st.agent_name} (离线)` : "尚未接入"));
    nameEl.textContent = nm;
    nameEl.classList.toggle("is-empty", !connected && !readyDef.available);
  }
  renderAiLiveBar();
  hooks.renderPipeline();
  hooks.refreshGuide();
  hooks.syncShellStage();
}


/* ───────── Escape-First Markdown Renderer & Frosted PRD Drawer ───────── */
export function renderMarkdown(md) {
  const lines = String(md || "").replace(/\r\n?/g, "\n").split("\n");
  const inline = (s) => escapeHtml(s).replace(/`([^`]+)`|\*\*([^*]+)\*\*|(?:^|(?<=[^\w]))_([^_\n]+)_(?!\w)/g, (_, code, bold, em) =>
    code !== undefined ? `<code>${code}</code>` : (bold !== undefined ? `<strong>${bold}</strong>` : `<em>${em}</em>`)
  );
  const isSpecial = (l) => /^(#{1,6}\s|```|\s*[-*+]\s|\s*\d+[.)]\s|\s*>|\s*\|)/.test(l) || /^\s*(-{3,}|\*{3,})\s*$/.test(l);
  const out = [];
  let i = 0;
  while (i < lines.length) {
    const l = lines[i];
    let m;
    if (/^```/.test(l)) {
      const buf = []; i++;
      while (i < lines.length && !/^```/.test(lines[i])) { buf.push(lines[i]); i++; }
      i++;
      out.push(`<pre><code>${escapeHtml(buf.join("\n"))}</code></pre>`);
      continue;
    }
    if ((m = l.match(/^(#{1,6})\s+(.*)$/))) {
      const lv = Math.min(6, m[1].length + 2);
      out.push(`<h${lv}>${inline(m[2])}</h${lv}>`);
      i++; continue;
    }
    if (/^\s*(-{3,}|\*{3,})\s*$/.test(l)) { out.push("<hr>"); i++; continue; }
    if (/^\s*\|/.test(l)) {
      const rows = [];
      while (i < lines.length && /^\s*\|/.test(lines[i])) { rows.push(lines[i]); i++; }
      const cells = (r) => r.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
      const isSep = (r) => r.includes("-") && /^\s*\|?[\s:|-]+\|?\s*$/.test(r);
      const body = rows.filter((r) => !isSep(r));
      const [head, ...rest] = body;
      if (head) {
        out.push(`<table><thead><tr>${cells(head).map((c) => `<th>${inline(c)}</th>`).join("")}</tr></thead><tbody>${rest.map((r) => `<tr>${cells(r).map((c) => `<td>${inline(c)}</td>`).join("")}</tr>`).join("")}</tbody></table>`);
      }
      continue;
    }
    if (/^\s*[-*+]\s+/.test(l)) {
      const items = [];
      while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) { items.push(lines[i].replace(/^\s*[-*+]\s+/, "")); i++; }
      out.push(`<ul>${items.map((t) => {
        const tm = t.match(/^\[( |x|X)\]\s+(.*)$/);
        if (tm) {
          const done = !!tm[1].trim();
          return `<li class="task"><span class="tbox ${done ? "done" : ""}" aria-hidden="true">${done ? "✓" : ""}</span><span>${inline(tm[2])}</span></li>`;
        }
        return `<li>${inline(t)}</li>`;
      }).join("")}</ul>`);
      continue;
    }
    if (/^\s*\d+[.)]\s+/.test(l)) {
      const items = [];
      while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) { items.push(lines[i].replace(/^\s*\d+[.)]\s+/, "")); i++; }
      out.push(`<ol>${items.map((t) => `<li>${inline(t)}</li>`).join("")}</ol>`);
      continue;
    }
    if (/^\s*>/.test(l)) {
      const buf = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) { buf.push(lines[i].replace(/^\s*>\s?/, "")); i++; }
      out.push(`<blockquote>${buf.map(inline).join("<br>")}</blockquote>`);
      continue;
    }
    if (!l.trim()) { i++; continue; }
    const buf = [l]; i++;
    while (i < lines.length && lines[i].trim() && !isSpecial(lines[i])) { buf.push(lines[i]); i++; }
    out.push(`<p>${buf.map(inline).join("<br>")}</p>`);
  }
  return out.join("");
}

export function renderPrdBody() {
  const md = state.prd_markdown || "";
  const body = $("prdDrawerBody");
  const name = state.workspace_name || "workspace";
  const updated = state.analysis && state.analysis.updated_at ? String(state.analysis.updated_at).replace(/^\d{4}-\d{2}-\d{2}\s+/, "") : "";
  if (!md.trim()) {
    body.innerHTML = `<div class="empty-box" style="margin-top:16vh"><div class="glyph">文</div><h3>暂无需求文档草稿</h3><p>AI 分析会议内容后会持续更新 PRD 草稿，会后可一键导出到工作区 docs/ 目录。</p></div>`;
    return;
  }
  const meta = `<div class="prd-meta"><span>${escapeHtml(name)} / docs / PRD_draft.md</span>${updated ? `<span class="pill round green">自动同步 · ${escapeHtml(updated)}</span>` : ""}</div>`;
  body.innerHTML = meta + (ui.prdView === "source"
    ? `<pre class="prd-src">${escapeHtml(md)}</pre>`
    : `<article class="doc">${renderMarkdown(md)}</article>`);
}

let prdReturnFocus = null;
export function openPrdDrawer() {
  prdReturnFocus = document.activeElement;
  renderPrdBody();
  const el = $("prdDrawer");
  el.classList.add("open");
  el.setAttribute("aria-hidden", "false");
  requestAnimationFrame(() => positionSegThumb($("prdSeg"), false));
  setTimeout(() => $("prdCloseBtn").focus(), 40);
}
export function closePrdDrawer() {
  const el = $("prdDrawer");
  el.classList.remove("open");
  el.setAttribute("aria-hidden", "true");
  if (prdReturnFocus && prdReturnFocus.focus) prdReturnFocus.focus();
}


/* ───────── Settings Modal ───────── */
let settingsReturnFocus = null;
export function switchSettingsTab(tab, animate = true) {
  ui.settingsTab = tab;
  $("settingsSeg").querySelectorAll("button[data-stab]").forEach((b) => {
    const on = b.dataset.stab === tab;
    b.setAttribute("aria-pressed", String(on));
    b.setAttribute("aria-selected", String(on));
  });
  ["ws", "audio", "ai", "profile"].forEach((k) => { $("stab-" + k).hidden = k !== tab; });
  if (tab === "ws") {
    renderWorkspaceMeta();
    syncWorkspaceMetaFromServer();
  }
  if (tab === "ai") {
    renderAiSettingsTab();
    syncMcpConfigFromServer();
  }
  positionSegThumb($("settingsSeg"), animate);
}

export function openSettingsModal(tab = "ws", focusId = "") {
  settingsReturnFocus = document.activeElement;
  const el = $("settingsModal");
  el.classList.add("open");
  el.setAttribute("aria-hidden", "false");
  switchSettingsTab(tab, false);
  requestAnimationFrame(() => {
    positionSegThumb($("settingsSeg"), false);
    if (focusId) {
      const target = $(focusId);
      if (target && typeof target.scrollIntoView === "function") {
        target.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    }
  });
  setTimeout(() => $("settingsCloseBtn").focus(), 40);
}

export function closeSettingsModal() {
  const el = $("settingsModal");
  el.classList.remove("open");
  el.setAttribute("aria-hidden", "true");
  if (settingsReturnFocus && settingsReturnFocus.focus) settingsReturnFocus.focus();
}


export async function browseWorkspace() {
  try {
    const res = await api("/api/workspace/browse", { method: "POST" });
    if (!res.cancelled) showToast("已切换工作区：" + res.state.workspace_name);
  } catch (e) {
    showToast("选择文件夹失败：" + e.message, "err");
  }
}

export async function selectWorkspaceFromInput() {
  const path = $("workspaceInput").value.trim();
  if (!path) return showToast("请输入或选择一个本地目录", "err");
  try {
    const res = await api("/api/workspace/select", { method: "POST", body: JSON.stringify({ path }) });
    showToast("已切换工作区：" + res.workspace_name);
  } catch (e) {
    showToast(e.message, "err");
  }
}


/* ───────── Session End / Archive & Delete Modal ───────── */
let seTab = "current";
let seReturnFocus = null;
let seDeleteArmed = false;
let seDeleteTimer = 0;
let seArchives = [];
let archDeleteArmedId = "";
let archDeleteTimer = 0;



export function maybePromptSessionEnd() {
  const promptEnabled = !state.settings || state.settings.prompt_on_stop !== false;
  if (!promptEnabled || !state.current_workspace || !hasSessionContent()) return;
  if ($("sessionEndModal").classList.contains("open")) return;
  openSessionEndModal("stopped");
}

function resetDeleteArm() {
  seDeleteArmed = false;
  clearTimeout(seDeleteTimer);
  const btn = $("btnSeDelete");
  const hint = $("seDeleteHint");
  if (btn) {
    btn.className = "btn btn-danger-ghost";
    btn.innerHTML = `${icon("trash")}直接删除`;
  }
  if (hint) hint.hidden = true;
}

export function switchSessionTab(tab, animate = true) {
  seTab = tab;
  const seg = $("sessionSeg");
  if (seg) {
    seg.querySelectorAll("button[data-sstab]").forEach((b) => {
      const on = b.dataset.sstab === tab;
      b.setAttribute("aria-pressed", String(on));
      b.setAttribute("aria-selected", String(on));
    });
  }
  ["current", "archives"].forEach((k) => {
    const el = $("sstab-" + k);
    if (el) el.hidden = k !== tab;
  });
  if (tab === "archives") loadArchivesList();
  if (seg) positionSegThumb(seg, animate);
}

export function openSessionEndModal(trigger = "manual", initialTab = null) {
  if (!state.current_workspace) {
    showToast("请先选择一个项目工作区", "err");
    return;
  }
  resetDeleteArm();
  archDeleteArmedId = "";
  const isStop = trigger === "stopped";
  const txLen = (state.transcript || []).length;
  const a = state.analysis || {};
  const qLen = (a.open_questions || []).length;
  const cLen = (a.code_conflicts || []).length;
  const rLen = (a.confirmed_requirements || []).length;
  const hasAny = hasSessionContent();

  $("seModalTitle").innerHTML = `${isStop ? "收听已停止 · 处理本次会议" : "会议归档与管理"} <span class="pill ${hasAny ? "azure" : "neutral"}" id="seModeBadge">${hasAny ? txLen + " 条发言" : "空白会话"}</span>`;
  $("seDesc").textContent = isStop
    ? "本次会议监听已结束。你可以归档保存并开启新会、直接删除不留记录，或暂存保留以便复盘和继续收听。"
    : "选择将当前会议归档保存或直接删除清空，也可以切到「历史归档」载入查看或删除旧记录。";
  $("seStatTx").textContent = String(txLen);
  $("seStatQ").textContent = String(qLen);
  $("seStatC").textContent = String(cLen);
  $("seStatR").textContent = String(rLen);
  $("seEmptyNote").hidden = hasAny;
  if ($("seReviewCta")) $("seReviewCta").hidden = !hasAny;
  $("seActionCard").hidden = !hasAny;
  $("inpArchiveTitle").value = "";
  $("chkEndExportPrd").checked = false;
  $("chkEndDisconnectAi").checked = false;
  $("chkPromptOnStop").checked = !state.settings || state.settings.prompt_on_stop !== false;
  $("archTabCount").textContent = String(state.archive_count || 0);

  seReturnFocus = document.activeElement;
  const el = $("sessionEndModal");
  el.classList.add("open");
  el.setAttribute("aria-hidden", "false");
  const targetTab = initialTab || (!hasAny && (state.archive_count || 0) > 0 ? "archives" : "current");
  switchSessionTab(targetTab, false);
  requestAnimationFrame(() => positionSegThumb($("sessionSeg"), false));
  loadArchivesList(true);
  setTimeout(() => $("seCloseBtn").focus(), 40);
}

export function closeSessionEndModal() {
  resetDeleteArm();
  archDeleteArmedId = "";
  clearTimeout(archDeleteTimer);
  const el = $("sessionEndModal");
  el.classList.remove("open");
  el.setAttribute("aria-hidden", "true");
  if (seReturnFocus && seReturnFocus.focus) seReturnFocus.focus();
}

export function handleDeleteSessionClick() {
  if (!seDeleteArmed) {
    seDeleteArmed = true;
    const btn = $("btnSeDelete");
    if (btn) {
      btn.className = "btn btn-danger-solid";
      btn.innerHTML = `${icon("trash")}确认永久删除`;
    }
    if ($("seDeleteHint")) $("seDeleteHint").hidden = false;
    clearTimeout(seDeleteTimer);
    seDeleteTimer = setTimeout(resetDeleteArm, 6000);
    return;
  }
  submitSessionAction("delete");
}

export async function submitSessionAction(action) {
  const btnA = $("btnSeArchive");
  const btnD = $("btnSeDelete");
  if (btnA) btnA.disabled = true;
  if (btnD) btnD.disabled = true;
  try {
    const res = await api("/api/transcript/clear", {
      method: "POST",
      body: JSON.stringify({
        action,
        title: action === "archive" ? $("inpArchiveTitle").value.trim() : "",
        export_prd: action === "archive" ? $("chkEndExportPrd").checked : false,
        disconnect_ai: $("chkEndDisconnectAi").checked
      })
    });
    closeSessionEndModal();
    const info = res.last_action || {};
    if (action === "delete") {
      showToast("已直接删除本次会议记录（未归档）");
    } else if (info.exported_prd_path) {
      showToast("已归档并导出 PRD 到 docs/，开启新会议");
    } else {
      showToast("已归档到 .meeting-copilot/archive/，开启新会议");
    }
  } catch (e) {
    showToast(e.message, "err");
  } finally {
    if (btnA) btnA.disabled = false;
    if (btnD) btnD.disabled = false;
    resetDeleteArm();
  }
}

export async function savePromptOnStop() {
  try {
    const on = $("chkPromptOnStop").checked;
    const res = await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({ prompt_on_stop: on })
    });
    if (res.settings) state.settings = res.settings;
    showToast(on ? "已开启：停止收听后自动弹出归档/删除选择" : "已关闭自动弹窗，可随时点「归档/新会」处理");
  } catch (e) {
    showToast(e.message, "err");
  }
}

export async function loadArchivesList(countOnly = false) {
  try {
    const res = await api("/api/sessions/archives");
    seArchives = res.archives || [];
    state.archive_count = seArchives.length;
    if ($("archTabCount")) $("archTabCount").textContent = String(seArchives.length);
    if ($("railHistCnt")) {
      $("railHistCnt").hidden = seArchives.length <= 0;
      $("railHistCnt").textContent = String(seArchives.length);
    }
    if (!countOnly || seTab === "archives") renderArchivesList();
  } catch (e) {
    if (!countOnly) showToast("读取历史归档失败：" + e.message, "err");
  }
}

export function renderArchivesList() {
  const box = $("archList");
  if (!box) return;
  if (!seArchives.length) {
    box.innerHTML = `<div class="arch-empty">当前工作区暂无历史归档记录。</div>`;
    return;
  }
  box.innerHTML = seArchives.map((it) => {
    const armed = archDeleteArmedId === it.id;
    const sum = (it.summary || "").trim();
    return `<article class="arch-item">
      <div class="arch-top">
        <span class="arch-title">${escapeHtml(it.title || it.id)}</span>
        <span class="arch-time">${escapeHtml(it.archived_at || it.id)}</span>
      </div>
      ${sum ? `<div class="arch-sum">${escapeHtml(sum)}</div>` : ""}
      <div class="arch-foot">
        <span class="arch-pills">
          <span class="pill round neutral">${Number(it.entry_count || 0)} 条</span>
          <span class="pill round azure">${Number(it.question_count || 0)} 追问</span>
          <span class="pill round ${Number(it.conflict_count || 0) > 0 ? "amber" : "neutral"}">${Number(it.conflict_count || 0)} 冲突</span>
          <span class="pill round green">${Number(it.requirement_count || 0)} 需求</span>
        </span>
        <span class="field-row" style="gap:6px">
          <button class="btn btn-sm" type="button" data-arch-restore="${escapeHtml(it.id)}">载入查看</button>
          <button class="btn btn-sm ${armed ? "btn-danger-solid" : "btn-danger-ghost"}" type="button" data-arch-del="${escapeHtml(it.id)}">${armed ? "确认删除?" : "删除"}</button>
        </span>
      </div>
    </article>`;
  }).join("");
}

export async function restoreArchiveItem(aid) {
  try {
    const hadCurrent = hasSessionContent();
    await api(`/api/sessions/archives/${encodeURIComponent(aid)}/restore`, {
      method: "POST",
      body: JSON.stringify({ archive_current: hadCurrent })
    });
    closeSessionEndModal();
    showToast(hadCurrent ? "已自动归档当前记录，并载入历史会议" : "已载入历史会议记录");
  } catch (e) {
    showToast("载入失败：" + e.message, "err");
  }
}

export async function deleteArchiveItem(aid) {
  if (archDeleteArmedId !== aid) {
    archDeleteArmedId = aid;
    renderArchivesList();
    clearTimeout(archDeleteTimer);
    archDeleteTimer = setTimeout(() => {
      archDeleteArmedId = "";
      renderArchivesList();
    }, 5000);
    return;
  }
  archDeleteArmedId = "";
  clearTimeout(archDeleteTimer);
  try {
    const res = await api(`/api/sessions/archives/${encodeURIComponent(aid)}`, { method: "DELETE" });
    seArchives = res.archives || [];
    state.archive_count = seArchives.length;
    if ($("archTabCount")) $("archTabCount").textContent = String(seArchives.length);
    renderArchivesList();
    showToast("已永久删除该条历史归档");
  } catch (e) {
    showToast("删除失败：" + e.message, "err");
  }
}

export function openReviewFromStopModal() {
  closeSessionEndModal();
  hooks.enterReviewMode();
}

export function clearSession() {
  openSessionEndModal("manual");
}


export async function copyPrd() {
  await writeClipboard(state.prd_markdown || "");
  showToast("需求文档 Markdown 已复制");
}

export async function exportPrd() {
  try {
    const res = await api("/api/prd/export", { method: "POST" });
    showToast("已导出到：" + res.path);
  } catch (e) {
    showToast(e.message, "err");
  }
}

/* ───────── Dual-Engine AI Connect Modal (CLI + API BYOK + Manual) ───────── */
let agentGuides = [];
let selectedAgentId = "antigravity";
let autoCreateAvailable = false;
let modalReturnFocus = null;
let aiModalTab = "cli";
let selectedCliProvider = "agy";
let apiKeyClearedFlag = false;

export function switchAiModalTab(tab, animate = true) {
  aiModalTab = tab;
  const seg = $("aiEngineSeg");
  if (seg) {
    seg.querySelectorAll("button[data-aitab]").forEach((b) => {
      const on = b.dataset.aitab === tab;
      b.setAttribute("aria-pressed", String(on));
      b.setAttribute("aria-selected", String(on));
    });
  }
  ["cli", "api", "manual"].forEach((k) => {
    const el = $("aiTab-" + k);
    if (el) el.hidden = k !== tab;
  });
  const mb = $("modalModeBadge");
  if (mb) {
    if (tab === "cli") {
      mb.textContent = "A · 后台托管（免 Key）";
      mb.hidden = false;
    } else if (tab === "api") {
      mb.textContent = "B · 直连 API / Ollama";
      mb.hidden = false;
    } else {
      const g = agentGuides.find((x) => x.id === selectedAgentId) || agentGuides[0];
      mb.textContent = (g && g.mode_badge) || "手动协议";
      mb.hidden = !mb.textContent;
    }
  }
  if (seg) positionSegThumb(seg, animate);
}

export function renderAiLiveBar() {
  const bar = $("aiLiveBar");
  const errBox = $("aiErrBox");
  if (!bar) return;
  const st = state.agent_status || {};
  const runner = state.ai_runner || {};
  if (st.connected) {
    bar.hidden = false;
    const busy = st.status === "analyzing";
    bar.classList.toggle("is-busy", busy);
    $("aiLiveDot").className = "ag-dot " + (busy ? "analyzing" : "listening");
    const modeTag = runner.active
      ? (runner.engine === "cli" ? "本机 CLI 深度模式" : (runner.dual_pass_mode === "dual_pass" ? "API 快慢双通道" : "API 直连"))
      : "外部客户端";
    $("aiLiveTitle").textContent = `${st.agent_name || "AI 助手"} · ${modeTag}`;
    const stg = st.analysis_stage || runner.analysis_stage || "";
    const busyText = (runner.engine === "cli" || stg === "cli_deep")
      ? "CLI 深度核查中（单段直出精确结果）…"
      : (stg === "fast" ? "快检分析中…" : (stg === "slow" ? "后台深度核验代码行号…" : "正在只读查代码并分析需求…"));
    const parts = [busy ? busyText : "实时监听中"];
    if (runner.active && runner.turns_completed > 0) {
      parts.push(`已完成 ${runner.turns_completed} 轮`);
      if (runner.last_run_sec) parts.push(`上轮 ${runner.last_run_sec}s`);
      if (runner.session_resumed) parts.push("上下文续聊");
    }
    $("aiLiveSub").textContent = parts.join(" · ");
    $("btnDisconnectAi").hidden = !runner.active;
  } else {
    bar.hidden = true;
  }
  if (errBox) {
    const err = (runner.last_error || "").trim();
    errBox.hidden = !err;
    if (err) errBox.textContent = `最近一轮异常：${err}`;
  }
}

export function renderAiLogsAndBanner() {
  renderAiLiveBar();
  const runner = state.ai_runner || {};
  const logs = runner.logs || [];
  const cnt = $("aiLogCount");
  const box = $("aiLogBox");
  if (cnt) cnt.textContent = String(logs.length);
  if (box) {
    if (!logs.length) {
      box.textContent = "(暂无运行日志)";
    } else {
      box.innerHTML = logs.map((l) => {
        const cls = l.level === "error" ? ' class="err"' : "";
        return `<div${cls}>[${escapeHtml(l.ts)}] ${escapeHtml(l.msg)}</div>`;
      }).join("");
      box.scrollTop = box.scrollHeight;
    }
  }
}

export function renderCliGrid() {
  const grid = $("cliGrid");
  if (!grid) return;
  const runner = state.ai_runner || {};
  const clis = runner.clis || [];
  if (!clis.length) {
    grid.innerHTML = `<div class="hint">正在扫描本机 CLI…</div>`;
    return;
  }
  if (!clis.some((c) => c.id === selectedCliProvider)) {
    const firstOk = clis.find((c) => c.available);
    selectedCliProvider = firstOk ? firstOk.id : clis[0].id;
  }
  grid.innerHTML = clis.map((c) => {
    const on = c.id === selectedCliProvider;
    const ok = !!c.available;
    const badgeCls = ok ? "green" : "neutral";
    const badgeText = c.id === "custom" ? (ok ? "已配置" : "自定义") : (ok ? "已安装" : "未检测到");
    const pathTxt = ok ? c.path : (c.id === "custom" ? "填写任意支持 stdin 的命令" : `未在 PATH 中找到 ${c.binary}`);
    return `<button type="button" class="cli-card${ok ? "" : " is-miss"}" data-cli-id="${escapeHtml(c.id)}" aria-pressed="${on}" title="${escapeHtml(pathTxt)}">
      <span class="cli-card-top">
        <span class="cli-card-name"><span class="cli-dot${ok ? " ok" : ""}"></span>${escapeHtml(c.name)}</span>
        <span class="pill round ${badgeCls}">${badgeText}</span>
      </span>
      <span class="cli-path">${escapeHtml(pathTxt)}</span>
    </button>`;
  }).join("");

  const cur = clis.find((c) => c.id === selectedCliProvider) || clis[0];
  if (cur) {
    $("cliProviderTip").textContent = cur.tip || "";
    $("inpCliModel").placeholder = cur.model_placeholder || "留空用默认";
    $("cliCustomWrap").hidden = cur.id !== "custom";
  }
}

export function populateApiPresets(currentPreset) {
  const sel = $("selApiPreset");
  if (!sel) return;
  const presets = (state.ai_runner && state.ai_runner.api_presets) || [];
  if (!presets.length) return;
  sel.innerHTML = presets.map((p) =>
    `<option value="${escapeHtml(p.id)}">${escapeHtml(p.name)}${p.badge ? " · " + escapeHtml(p.badge) : ""}</option>`
  ).join("");
  sel.value = presets.some((p) => p.id === currentPreset) ? currentPreset : presets[0].id;
  const picked = presets.find((p) => p.id === sel.value);
  $("apiPresetHint").textContent = (picked && picked.hint) || "";
}

export function onApiPresetChange() {
  const presets = (state.ai_runner && state.ai_runner.api_presets) || [];
  const pid = $("selApiPreset").value;
  const p = presets.find((x) => x.id === pid);
  if (!p) return;
  $("apiPresetHint").textContent = p.hint || "";
  if (p.base_url) $("inpApiBaseUrl").value = p.base_url;
  if (p.default_model) $("inpApiModel").value = p.default_model;
  const cfg = (state.ai_runner && state.ai_runner.config) || {};
  if (!p.key_required) {
    $("inpApiKey").placeholder = "本机离线模型无需填写 API Key";
  } else if (cfg.ai_api_key_set && !apiKeyClearedFlag) {
    $("inpApiKey").placeholder = `已保存 ${cfg.ai_api_key_masked}（留空保持不变）`;
  } else {
    $("inpApiKey").placeholder = "粘贴你的 API Key（sk-...）";
  }
}

export function renderAiModalData(resetInputs = true) {
  const runner = state.ai_runner || {};
  const cfg = runner.config || state.settings || {};
  const clis = runner.clis || [];

  if (resetInputs) {
    apiKeyClearedFlag = false;
    const pref = cfg.ai_cli_provider || "auto";
    if (pref !== "auto" && clis.some((c) => c.id === pref)) {
      selectedCliProvider = pref;
    } else {
      const firstOk = clis.find((c) => c.available);
      selectedCliProvider = firstOk ? firstOk.id : "agy";
    }
    $("inpCliModel").value = cfg.ai_cli_model || "";
    $("inpCliCustomCmd").value = cfg.ai_cli_custom_cmd || "";
    populateApiPresets(cfg.ai_api_preset || "deepseek");
    $("inpApiBaseUrl").value = cfg.ai_api_base_url || "";
    $("inpApiModel").value = cfg.ai_api_model || "";
    $("inpApiKey").value = "";
    $("chkApiTools").checked = cfg.ai_api_enable_tools !== false;
    if ($("chkApiDualPass")) $("chkApiDualPass").checked = cfg.ai_dual_pass_enabled !== false;
    if ($("inpApiFastModel")) $("inpApiFastModel").value = cfg.ai_api_fast_model || "";
    const tm = $("apiTestMsg");
    if (tm) { tm.hidden = true; tm.textContent = ""; }
  }

  const keySet = !!cfg.ai_api_key_set && !apiKeyClearedFlag;
  $("btnClearApiKey").style.display = keySet ? "inline-flex" : "none";
  const presets = runner.api_presets || [];
  const curPreset = presets.find((p) => p.id === ($("selApiPreset").value || cfg.ai_api_preset));
  if (curPreset && !curPreset.key_required && !keySet) {
    $("inpApiKey").placeholder = "本机离线模型无需填写 API Key";
  } else {
    $("inpApiKey").placeholder = keySet
      ? `已保存 ${cfg.ai_api_key_masked}（留空保持不变）`
      : "sk-...（本机 Ollama 可留空）";
  }

  $("chkModalAutoConnect").checked = cfg.ai_auto_connect !== false;
  const hk = (cfg.quick_hotkey || "").trim();
  const chip = $("modalHotkeyChip");
  if (chip) {
    const hkInfo = state.hotkey || {};
    chip.textContent = hk
      ? `应急热键 ${hk}${hkInfo.supported && !hkInfo.registered ? "（被占用）" : ""}`
      : "应急热键：已关闭";
  }

  renderCliGrid();
  renderAiLogsAndBanner();
}

export function renderAiSettingsTab() {
  const cfg = (state.ai_runner && state.ai_runner.config) || state.settings || {};
  const selMode = $("selAiDefaultMode");
  if (selMode) selMode.value = cfg.ai_mode || "auto";
  const chkAuto = $("chkSetAutoConnect");
  if (chkAuto) chkAuto.checked = cfg.ai_auto_connect !== false;
  const selHk = $("selQuickHotkey");
  if (selHk) {
    const hk = String(cfg.quick_hotkey ?? "Ctrl+Alt+L").trim();
    selHk.value = Array.from(selHk.options).some((o) => o.value === hk) ? hk : "Ctrl+Alt+L";
  }
  const rdHint = $("setAiReadyHint");
  if (rdHint) {
    const rd = (state.ai_runner && state.ai_runner.ready_default) || {};
    rdHint.textContent = rd.available
      ? `当前默认就绪：${rd.label}（${rd.engine === "cli" ? "本机 CLI 免 Key" : "API 直连"}）`
      : (rd.label || "尚未就绪，可点下方按钮配置 CLI 或 API Key");
  }
  const hkHint = $("hotkeyStatusHint");
  if (hkHint) {
    const h = state.hotkey || {};
    hkHint.textContent = h.message || "托盘右键也可一键点击「应急开会 · 收听+连 AI」。";
  }
  renderTelemetryCard();
  renderMcpSettingsCard();
}

let mcpTransportMode = "stdio"; // "stdio" | "http" (manual preview)
let mcpManualTemplate = "generic"; // "generic" | "antigravity" | "deepseek_harness"
let mcpInstallTransport = ""; // "" (auto from server default_transport) | "stdio" | "http"
let mcpConfigCache = null;
let mcpClientsCache = null;
let mcpClientsLoading = false;
let mcpBusyClientId = "";
let mcpRestartNoticeText = "";
let mcpRestartNoticeShowVerify = false;

const MCP_QUICK_PROMPTS = {
  verify: {
    label: "联通自检",
    text: "请调用 hearparse 的 MCP 工具，读取当前会议上下文、最新 PRD 摘要和历史归档列表，确认连接正常。",
  },
  todo: {
    label: "我的待办开工",
    text: "请调用 hearparse 的 MCP 工具，读取本次会议归我负责的拍板需求、关联仓库文件路径和原话时间戳，结合当前工作区代码给出具体实现与改动方案。",
  },
  conflicts: {
    label: "冲突与追问排查",
    text: "请调用 hearparse 的 MCP 工具，列出本次会议的代码冲突、跨会历史冲突和尚未关闭的待确认追问，结合对应源码行号给我排查与处理建议。",
  },
  history: {
    label: "查历史拍板",
    text: "请调用 hearparse 的 MCP 工具检索历史会议决策账本，查一下之前关于【请替换为模块/功能关键词】的往期拍板结论与已否决方案。",
  },
};

function _resolveMcpViewData() {
  const origin = (window.location && window.location.origin && !window.location.origin.startsWith("file:"))
    ? window.location.origin.replace(/\/$/, "")
    : "http://127.0.0.1:8765";
  const fallbackUrl = `${origin}/mcp`;
  const stMcp = state.mcp || {};
  const cfg = mcpConfigCache || {};
  const enabled = typeof cfg.enabled === "boolean"
    ? cfg.enabled
    : (state.settings ? state.settings.mcp_enabled !== false : stMcp.enabled !== false);
  const token = typeof cfg.token === "string" ? cfg.token : "";
  const tokenSet = typeof cfg.token_set === "boolean" ? cfg.token_set : Boolean(token || stMcp.token_set);
  const endpointUrl = cfg.endpoint_url || fallbackUrl;
  const stdio = cfg.stdio || stMcp.stdio || { frozen: false, command: "hearparse-mcp.exe", args: [] };
  const toolsCount = Array.isArray(cfg.tools) ? cfg.tools.length : (stMcp.tools_count || 5);
  const stdioReady = Boolean(stdio && stdio.frozen && stdio.exe_exists);
  const defaultTransport = (mcpClientsCache && mcpClientsCache.default_transport)
    || (stdioReady ? "stdio" : "http");
  return { enabled, token, tokenSet, endpointUrl, stdio, toolsCount, stdioReady, defaultTransport };
}

function _yamlQuote(val) {
  return `'${String(val ?? "").replace(/'/g, "''")}'`;
}

function _buildManualMcpSnippet(tpl = mcpManualTemplate, mode = mcpTransportMode) {
  const { endpointUrl, token, stdio } = _resolveMcpViewData();
  const cmd = stdio.command || "hearparse-mcp.exe";
  const args = Array.isArray(stdio.args) ? [...stdio.args] : [];

  if (tpl === "deepseek_harness") {
    const lines = [
      "- insert:",
      "    - id: mcp-hearparse",
      "      name: '@deepseek-ai/dsh-mcp-client'",
      "      config:",
      "        serverName: hearparse",
    ];
    if (mode === "stdio") {
      lines.push("        transport: stdio");
      lines.push(`        command: ${_yamlQuote(cmd)}`);
      if (args.length) {
        lines.push("        args:");
        args.forEach((a) => lines.push(`          - ${_yamlQuote(a)}`));
      } else {
        lines.push("        args: []");
      }
      if (token) {
        lines.push("        env:");
        lines.push(`          HEARPARSE_MCP_TOKEN: ${_yamlQuote(token)}`);
      }
    } else {
      lines.push("        transport: streamable-http");
      lines.push(`        url: ${_yamlQuote(endpointUrl)}`);
      if (token) {
        lines.push("        headers:");
        lines.push(`          Authorization: ${_yamlQuote(`Bearer ${token}`)}`);
      }
    }
    return lines.join("\n");
  }

  if (mode === "stdio") {
    const entry = { command: cmd, args };
    if (token) entry.env = { HEARPARSE_MCP_TOKEN: token };
    return JSON.stringify({ mcpServers: { hearparse: entry } }, null, 2);
  }

  const urlKey = tpl === "antigravity" ? "serverUrl" : "url";
  const entry = { [urlKey]: endpointUrl };
  if (token) {
    entry.headers = { Authorization: `Bearer ${token}` };
  }
  return JSON.stringify({ mcpServers: { hearparse: entry } }, null, 2);
}

function _buildClaudeCodeMcpCmd(mode = mcpTransportMode) {
  const { endpointUrl, token, stdio } = _resolveMcpViewData();
  if (mode === "stdio") {
    const cmd = stdio.command || "hearparse-mcp.exe";
    const args = Array.isArray(stdio.args) ? stdio.args : [];
    const envPart = token ? ` -e HEARPARSE_MCP_TOKEN="${token}"` : "";
    const cmdTail = [cmd, ...args].map((p) => (/\s/.test(p) ? `"${p}"` : p)).join(" ");
    return `claude mcp add -s user --transport stdio${envPart} hearparse -- ${cmdTail}`;
  }
  if (token) {
    return `claude mcp add -s user --transport http --header "Authorization: Bearer ${token}" hearparse ${endpointUrl}`;
  }
  return `claude mcp add -s user --transport http hearparse ${endpointUrl}`;
}

export async function refreshMcpClients(showFeedback = false) {
  const btn = $("btnRefreshMcpClients");
  mcpClientsLoading = true;
  if (btn) btn.disabled = true;
  renderMcpClientsList();
  try {
    const res = await api("/api/mcp/clients");
    if (res && typeof res === "object") {
      mcpClientsCache = res;
      if (!mcpInstallTransport) {
        mcpInstallTransport = res.default_transport === "stdio" ? "stdio" : "http";
        mcpTransportMode = mcpInstallTransport;
      }
      if (showFeedback) {
        const installedCount = (res.clients || []).filter((c) => c.installed).length;
        const cfgCount = (res.clients || []).filter((c) => c.configured).length;
        showToast(`扫描完成：检测到 ${installedCount} 个客户端，已接入 ${cfgCount} 个`);
      }
    }
  } catch (e) {
    if (showFeedback) showToast("扫描客户端失败：" + e.message, "err");
  } finally {
    mcpClientsLoading = false;
    if (btn) btn.disabled = false;
    renderMcpSettingsCard();
  }
}

export async function syncMcpConfigFromServer() {
  try {
    const [cfgRes, clientsRes] = await Promise.all([
      api("/api/mcp/config").catch(() => null),
      api("/api/mcp/clients").catch(() => null),
    ]);
    if (cfgRes && typeof cfgRes === "object") {
      mcpConfigCache = cfgRes;
      state.mcp = {
        enabled: Boolean(cfgRes.enabled),
        token_set: Boolean(cfgRes.token_set),
        stdio: cfgRes.stdio,
        tools_count: Array.isArray(cfgRes.tools) ? cfgRes.tools.length : 5,
      };
    }
    if (clientsRes && typeof clientsRes === "object") {
      mcpClientsCache = clientsRes;
      if (!mcpInstallTransport) {
        mcpInstallTransport = clientsRes.default_transport === "stdio" ? "stdio" : "http";
        mcpTransportMode = mcpInstallTransport;
      }
    }
    renderMcpSettingsCard();
  } catch (_) {}
}

export function renderMcpClientsList() {
  const listEl = $("mcpClientsList");
  if (!listEl) return;
  const info = _resolveMcpViewData();
  const activeTransport = mcpInstallTransport || info.defaultTransport;

  const noticeEl = $("mcpRestartNotice");
  if (noticeEl) {
    noticeEl.hidden = !mcpRestartNoticeText;
    if (mcpRestartNoticeText) {
      const verifyBtn = mcpRestartNoticeShowVerify
        ? `<button class="btn btn-sm" type="button" data-mcp-prompt="verify" style="flex:none"><svg class="i"><use href="#i-copy"/></svg>复制联通测试提示词</button>`
        : "";
      noticeEl.innerHTML = `<span class="mcp-restart-text">${escapeHtml(mcpRestartNoticeText)}</span>${verifyBtn}`;
    } else {
      noticeEl.innerHTML = "";
    }
  }

  const rawClients = mcpClientsCache && Array.isArray(mcpClientsCache.clients) ? mcpClientsCache.clients : null;
  if (!rawClients) {
    listEl.innerHTML = `<div class="hint">${mcpClientsLoading ? "正在扫描本机已安装的 AI 客户端…" : "尚未扫描客户端，点击右上角「重新扫描」检测。"}</div>`;
    return;
  }

  // Show detected or already-configured clients first, preserving canonical order inside each group
  const ordered = [
    ...rawClients.filter((c) => c.installed || c.configured),
    ...rawClients.filter((c) => !c.installed && !c.configured),
  ];

  listEl.innerHTML = ordered.map((c) => {
    const cid = escapeHtml(c.id);
    const busy = mcpBusyClientId === c.id;
    const isStdioOnly = Array.isArray(c.supported_transports)
      && c.supported_transports.length === 1
      && c.supported_transports[0] === "stdio";
    const effTransport = isStdioOnly ? "stdio" : activeTransport;
    const trLabel = effTransport === "stdio" ? "Stdio" : "HTTP";
    const curTrLabel = c.configured_transport === "stdio"
      ? "Stdio"
      : (c.configured_transport === "http" ? "HTTP" : "");

    let pillHtml = `<span class="pill neutral" style="font-size:10px">未检测到</span>`;
    if (c.config_error) {
      pillHtml = `<span class="pill live" style="font-size:10px">配置损坏</span>`;
    } else if (c.configured) {
      pillHtml = `<span class="pill green" style="font-size:10px">已接入${curTrLabel ? ` · ${curTrLabel}` : ""}</span>`;
    } else if (c.installed) {
      pillHtml = `<span class="pill azure" style="font-size:10px">已检测到</span>`;
    }

    const cliMissing = c.id === "claude_code" && !c.installed;
    const primaryLabel = busy
      ? "处理中…"
      : (c.configured
        ? (curTrLabel && curTrLabel !== trLabel ? `切换为 ${trLabel}` : "更新接入")
        : (c.installed ? "一键接入" : "写入配置"));
    const primaryCls = c.configured ? "btn btn-sm" : (c.installed ? "btn btn-sm btn-dark" : "btn btn-sm");
    const primaryDisabled = busy || cliMissing || Boolean(c.config_error);
    const primaryTitle = cliMissing
      ? "未检测到 claude 命令行工具"
      : (c.config_error
        ? "配置文件损坏，请先打开目录修复后再接入"
        : `按 ${trLabel} 模式写入 ${c.name} 配置`);

    const canReveal = Boolean(c.config_exists || c.installed);
    const dimCls = (!c.installed && !c.configured) ? " is-miss" : "";
    const extraHint = isStdioOnly ? ` <span class="mcp-client-tag">仅 Stdio</span>` : "";

    return `<div class="mcp-client-row${dimCls}">
      <div class="mcp-client-main">
        <div class="mcp-client-head">
          <span class="mcp-client-name">${escapeHtml(c.name)}</span>
          ${pillHtml}${extraHint}
        </div>
        <div class="mcp-client-path mono" title="${escapeHtml(c.config_path || "")}">${escapeHtml(c.config_path || "")}</div>
        ${c.config_error ? `<div class="mcp-client-err">${escapeHtml(c.config_error)}</div>` : ""}
      </div>
      <div class="mcp-client-ops">
        <button class="${primaryCls}" type="button" data-mcp-install="${cid}" title="${escapeHtml(primaryTitle)}" ${primaryDisabled ? "disabled" : ""}>${escapeHtml(primaryLabel)}</button>
        ${c.configured ? `<button class="btn btn-sm btn-danger-ghost" type="button" data-mcp-uninstall="${cid}" ${busy ? "disabled" : ""}>移除</button>` : ""}
        <button class="btn btn-icon mcp-reveal-btn" type="button" data-mcp-reveal="${cid}" title="在资源管理器中定位配置文件/目录" ${!canReveal ? "disabled" : ""} aria-label="定位 ${escapeHtml(c.name)} 配置目录"><svg class="i"><use href="#i-folder"/></svg></button>
      </div>
    </div>`;
  }).join("");
}

export function renderMcpSettingsCard() {
  const info = _resolveMcpViewData();
  const activeInstallMode = mcpInstallTransport || info.defaultTransport;

  const chk = $("chkMcpEnabled");
  if (chk) chk.checked = info.enabled;

  const pill = $("mcpStatusPill");
  if (pill) {
    pill.textContent = info.enabled ? `已开启 · ${info.toolsCount} 个只读工具` : "已关闭";
    pill.className = `pill ${info.enabled ? "green" : "neutral"}`;
  }

  const authHint = $("mcpAuthHint");
  const btnClearTok = $("btnClearMcpToken");
  if (authHint) {
    authHint.textContent = info.tokenSet
      ? "鉴权：已开启 Bearer Token 保护（一键写入与手动模板已自动带入）"
      : "鉴权：免密本机回环（可选启用 Bearer Token 加强隔离）";
  }
  if (btnClearTok) btnClearTok.hidden = !info.tokenSet;

  const btnInstStdio = $("btnMcpInstallStdio");
  const btnInstHttp = $("btnMcpInstallHttp");
  if (btnInstStdio) {
    btnInstStdio.classList.toggle("is-active", activeInstallMode === "stdio");
    btnInstStdio.textContent = info.stdioReady ? "Stdio 推荐" : "Stdio";
  }
  if (btnInstHttp) {
    btnInstHttp.classList.toggle("is-active", activeInstallMode === "http");
    btnInstHttp.textContent = info.stdioReady ? "HTTP" : "HTTP 推荐";
  }

  const policyHint = $("mcpInstallPolicyHint");
  if (policyHint) {
    policyHint.innerHTML = info.stdioReady
      ? "打包态默认 <strong>Stdio（hearparse-mcp.exe）</strong>，自动适配动态端口与 Token；写入前自动备份 <code>*.hearparse.bak</code>，写入后重启对应客户端生效。"
      : "源码运行态默认 <strong>Streamable HTTP</strong>（可切换 Stdio）；写入前自动备份 <code>*.hearparse.bak</code>，写入后重启对应客户端生效。";
  }

  renderMcpClientsList();

  // Advanced manual templates
  const tplButtons = {
    generic: $("btnMcpTplGeneric"),
    antigravity: $("btnMcpTplAntigravity"),
    deepseek_harness: $("btnMcpTplDsh"),
  };
  Object.entries(tplButtons).forEach(([k, el]) => {
    if (el) el.classList.toggle("is-active", mcpManualTemplate === k);
  });

  const btnHttp = $("btnMcpModeHttp");
  const btnStdio = $("btnMcpModeStdio");
  if (btnHttp) btnHttp.classList.toggle("is-active", mcpTransportMode === "http");
  if (btnStdio) btnStdio.classList.toggle("is-active", mcpTransportMode === "stdio");

  const manualHint = $("mcpManualHint");
  if (manualHint) {
    if (mcpManualTemplate === "antigravity") {
      manualHint.textContent = "Antigravity 配置文件：~/.gemini/config/mcp_config.json（HTTP 字段为 serverUrl）。";
    } else if (mcpManualTemplate === "deepseek_harness") {
      manualHint.textContent = "DeepSeek Harness 配置：追加到 ~/.dsh/cordis.patch.yml（或 profiles/desktop/cordis.patch.yml）。";
    } else {
      manualHint.textContent = "适用于 Cursor / Cherry Studio / Trae / Cline 等标准 mcpServers JSON 客户端。";
    }
  }

  const jsonPre = $("mcpJsonPreview");
  if (jsonPre) jsonPre.textContent = _buildManualMcpSnippet(mcpManualTemplate, mcpTransportMode);

  const claudePre = $("mcpClaudeCmdPreview");
  if (claudePre) claudePre.textContent = _buildClaudeCodeMcpCmd(mcpTransportMode);

  const plainUrl = $("mcpPlainUrl");
  if (plainUrl) plainUrl.textContent = info.endpointUrl;

  const plainStdio = $("mcpPlainStdio");
  if (plainStdio) {
    const argsStr = Array.isArray(info.stdio.args) && info.stdio.args.length ? ` ${info.stdio.args.join(" ")}` : "";
    plainStdio.textContent = `${info.stdio.command || "hearparse-mcp.exe"}${argsStr}`;
  }

  const plainTok = $("mcpPlainToken");
  const btnCopyTok = $("btnCopyMcpToken");
  if (plainTok) {
    plainTok.textContent = info.token
      ? info.token
      : (info.tokenSet ? "已启用（加载中…）" : "未启用（本机免密）");
  }
  if (btnCopyTok) btnCopyTok.disabled = !info.token;
}

export function setMcpInstallTransport(mode) {
  mcpInstallTransport = mode === "http" ? "http" : "stdio";
  mcpTransportMode = mcpInstallTransport;
  renderMcpSettingsCard();
}

export function setMcpManualTemplate(tpl) {
  if (tpl === "antigravity" || tpl === "deepseek_harness" || tpl === "generic") {
    mcpManualTemplate = tpl;
  } else {
    mcpManualTemplate = "generic";
  }
  renderMcpSettingsCard();
}

export function setMcpTransportMode(mode) {
  mcpTransportMode = mode === "http" ? "http" : "stdio";
  renderMcpSettingsCard();
}

export async function installMcpClientAction(clientId) {
  const cid = String(clientId || "").trim();
  if (!cid || mcpBusyClientId) return;
  const info = _resolveMcpViewData();
  const row = (mcpClientsCache && Array.isArray(mcpClientsCache.clients))
    ? mcpClientsCache.clients.find((c) => c.id === cid)
    : null;
  const isStdioOnly = row && Array.isArray(row.supported_transports)
    && row.supported_transports.length === 1
    && row.supported_transports[0] === "stdio";
  const transport = isStdioOnly ? "stdio" : (mcpInstallTransport || info.defaultTransport);

  mcpBusyClientId = cid;
  renderMcpClientsList();
  try {
    const res = await api(`/api/mcp/clients/${encodeURIComponent(cid)}/install`, {
      method: "POST",
      body: JSON.stringify({ transport }),
    });
    if (res && Array.isArray(res.clients)) {
      mcpClientsCache = { ...(mcpClientsCache || {}), clients: res.clients };
    }
    const bakNote = res.backup_path ? "（原文件已备份为 .hearparse.bak）" : "";
    mcpRestartNoticeText = `${res.restart_hint || `已写入 ${res.client_name || cid} 配置，请重启客户端生效。`}${bakNote}`;
    mcpRestartNoticeShowVerify = true;
    showToast(`${res.client_name || cid} 已写入（${String(res.transport || transport).toUpperCase()}），请重启客户端生效`);
  } catch (e) {
    showToast("一键接入失败：" + e.message, "err");
  } finally {
    mcpBusyClientId = "";
    renderMcpSettingsCard();
  }
}

export async function uninstallMcpClientAction(clientId) {
  const cid = String(clientId || "").trim();
  if (!cid || mcpBusyClientId) return;
  mcpBusyClientId = cid;
  renderMcpClientsList();
  try {
    const res = await api(`/api/mcp/clients/${encodeURIComponent(cid)}/uninstall`, {
      method: "POST",
    });
    if (res && Array.isArray(res.clients)) {
      mcpClientsCache = { ...(mcpClientsCache || {}), clients: res.clients };
    }
    mcpRestartNoticeText = res.message || `已从 ${res.client_name || cid} 移除 hearparse 接入。`;
    mcpRestartNoticeShowVerify = false;
    showToast(res.removed ? `已移除 ${res.client_name || cid} 的 hearparse 接入` : (res.message || "无需移除"));
  } catch (e) {
    showToast("移除接入失败：" + e.message, "err");
  } finally {
    mcpBusyClientId = "";
    renderMcpSettingsCard();
  }
}

export async function copyMcpQuickPrompt(promptKey) {
  const key = String(promptKey || "verify").trim();
  const item = MCP_QUICK_PROMPTS[key] || MCP_QUICK_PROMPTS.verify;
  await writeClipboard(item.text);
  showToast(`已复制「${item.label}」提示词，重启 AI 客户端后直接粘贴发送`);
}

export async function revealMcpClientAction(clientId) {
  const cid = String(clientId || "").trim();
  if (!cid) return;
  try {
    const res = await api(`/api/mcp/clients/${encodeURIComponent(cid)}/reveal`, {
      method: "POST",
    });
    showToast(`已定位：${res.revealed_path || ""}`);
  } catch (e) {
    showToast("无法定位配置目录：" + e.message, "err");
  }
}

export async function toggleMcpEnabled() {
  const chk = $("chkMcpEnabled");
  const enabled = chk ? Boolean(chk.checked) : true;
  try {
    const res = await api("/api/mcp/config", {
      method: "POST",
      body: JSON.stringify({ enabled }),
    });
    mcpConfigCache = res;
    if (res.settings) state.settings = res.settings;
    renderMcpSettingsCard();
    showToast(enabled ? "已开启本地只读 MCP Server" : "已关闭本地 MCP Server");
  } catch (e) {
    renderMcpSettingsCard();
    showToast("切换 MCP 状态失败：" + e.message, "err");
  }
}

export async function generateMcpToken() {
  try {
    const res = await api("/api/mcp/config", {
      method: "POST",
      body: JSON.stringify({ action: "generate_token" }),
    });
    mcpConfigCache = res;
    if (res.settings) state.settings = res.settings;
    renderMcpSettingsCard();
    showToast("已生成新的 MCP Bearer Token，请为已接入客户端点击「更新接入」");
  } catch (e) {
    showToast("生成 Token 失败：" + e.message, "err");
  }
}

export async function clearMcpToken() {
  try {
    const res = await api("/api/mcp/config", {
      method: "POST",
      body: JSON.stringify({ action: "clear_token" }),
    });
    mcpConfigCache = res;
    if (res.settings) state.settings = res.settings;
    renderMcpSettingsCard();
    showToast("已清除 MCP Token，恢复为本机回环免密接入");
  } catch (e) {
    showToast("清除 Token 失败：" + e.message, "err");
  }
}

export async function copyMcpUniversalJson() {
  const txt = _buildManualMcpSnippet(mcpManualTemplate, mcpTransportMode);
  await writeClipboard(txt);
  const nameMap = {
    generic: "通用 MCP JSON",
    antigravity: "Antigravity MCP JSON",
    deepseek_harness: "DeepSeek Harness YAML",
  };
  showToast(`已复制 ${nameMap[mcpManualTemplate] || "MCP"}（${mcpTransportMode === "stdio" ? "Stdio" : "HTTP"}）`);
}

export async function copyMcpClaudeCmd() {
  const cmd = _buildClaudeCodeMcpCmd(mcpTransportMode);
  await writeClipboard(cmd);
  showToast("已复制 Claude Code 接入命令");
}

export async function copyMcpPlainField(field) {
  const info = _resolveMcpViewData();
  if (field === "url") {
    await writeClipboard(info.endpointUrl);
    showToast("已复制 MCP HTTP 端点 URL");
    return;
  }
  if (field === "stdio") {
    const argsStr = Array.isArray(info.stdio.args) && info.stdio.args.length ? ` ${info.stdio.args.join(" ")}` : "";
    await writeClipboard(`${info.stdio.command || "hearparse-mcp.exe"}${argsStr}`);
    showToast("已复制 Stdio 桥接路径");
    return;
  }
  if (field === "token") {
    if (!info.token) return showToast("当前未启用 Bearer Token", "err");
    await writeClipboard(info.token);
    showToast("已复制 Bearer Token");
  }
}

export function renderTelemetryCard() {
  const t = state.telemetry || {};
  const row = $("telemetryCompactRow");
  const configured = Boolean(t.configured);
  if (row) row.hidden = !configured;
  const chk = $("chkTelemetry");
  if (chk) chk.checked = t.enabled !== false && (!state.settings || state.settings.telemetry_enabled !== false);
  const stEl = $("telemetryStatusText");
  if (stEl) stEl.textContent = t.summary || "未配置统计端点 · 当前保持 100% 离线零联网";
  const box = $("telemetryPayloadBox");
  if (box) {
    box.textContent = t.sample_payload ? JSON.stringify(t.sample_payload, null, 2) : "{}";
  }
}

export async function saveTelemetrySetting() {
  const on = $("chkTelemetry").checked;
  try {
    const res = await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({ telemetry_enabled: on })
    });
    if (res.settings) state.settings = res.settings;
    if (res.telemetry) state.telemetry = res.telemetry;
    renderTelemetryCard();
    showToast(on ? "已开启匿名活跃统计（每日最多 1 次）" : "已关闭匿名统计，客户端不再发送心跳");
  } catch (e) {
    showToast(e.message, "err");
  }
}

export async function resetTelemetryId() {
  try {
    const res = await api("/api/telemetry/reset-id", { method: "POST" });
    if (res.telemetry) state.telemetry = res.telemetry;
    renderTelemetryCard();
    showToast("已重新生成随机匿名 ID");
  } catch (e) {
    showToast(e.message, "err");
  }
}

export async function saveAiQuickSettings() {
  try {
    const res = await api("/api/ai/config", {
      method: "POST",
      body: JSON.stringify({
        ai_mode: $("selAiDefaultMode").value,
        ai_auto_connect: $("chkSetAutoConnect").checked,
        quick_hotkey: $("selQuickHotkey").value
      })
    });
    if (res.ai_runner) state.ai_runner = res.ai_runner;
    if (res.settings) state.settings = res.settings;
    if (res.hotkey) state.hotkey = res.hotkey;
    renderAgentStatus();
    renderAiSettingsTab();
    showToast(res.hotkey && res.hotkey.supported && $("selQuickHotkey").value && !res.hotkey.registered
      ? res.hotkey.message
      : "已更新 AI 自动接入与热键设置",
      res.hotkey && res.hotkey.supported && $("selQuickHotkey").value && !res.hotkey.registered ? "err" : ""
    );
  } catch (e) {
    showToast(e.message, "err");
  }
}

export async function toggleAutoConnectFromModal() {
  try {
    const on = $("chkModalAutoConnect").checked;
    const res = await api("/api/ai/config", { method: "POST", body: JSON.stringify({ ai_auto_connect: on }) });
    if (res.ai_runner) state.ai_runner = res.ai_runner;
    if (res.settings) state.settings = res.settings;
    renderAiSettingsTab();
    showToast(on ? "已开启：开始收听时自动接入默认 AI" : "已关闭自动接入，可随时手动点秒连");
  } catch (e) {
    showToast(e.message, "err");
  }
}

export async function refreshAiStatus(refreshCli = false) {
  const btn = $("btnScanCli");
  if (btn) btn.disabled = true;
  try {
    const res = await api(`/api/ai/status?refresh=${refreshCli ? "true" : "false"}`);
    state.ai_runner = res.ai_runner;
    state.agent_status = res.agent_status;
    if (res.hotkey) state.hotkey = res.hotkey;
    renderAgentStatus();
    renderAiModalData(false);
    if (refreshCli) {
      const found = (res.ai_runner.clis || []).filter((c) => c.id !== "custom" && c.available).map((c) => c.name);
      showToast(found.length ? `检测到：${found.join("、")}` : "未检测到本地 AI CLI，可切换到「直连 API」或「手动复制」");
    }
  } catch (e) {
    showToast(e.message, "err");
  } finally {
    if (btn) btn.disabled = false;
  }
}

export async function saveAndConnectCli(connectNow) {
  const btn = $("btnConnectCli");
  if (btn) btn.disabled = true;
  try {
    const payload = {
      ai_mode: "cli",
      ai_cli_provider: selectedCliProvider,
      ai_cli_model: $("inpCliModel").value.trim(),
      ai_cli_custom_cmd: $("inpCliCustomCmd").value.trim(),
      connect_now: !!connectNow,
      connect_mode: "cli"
    };
    const res = await api("/api/ai/config", { method: "POST", body: JSON.stringify(payload) });
    state.ai_runner = res.ai_runner;
    state.agent_status = res.agent_status;
    state.settings = res.settings;
    renderAgentStatus();
    renderAiSettingsTab();
    renderAiModalData(false);
    showToast(res.message || (connectNow ? "已接入本地 CLI" : "已保存默认 CLI"), res.ok ? "" : "err");
  } catch (e) {
    showToast(e.message, "err");
  } finally {
    if (btn) btn.disabled = false;
  }
}

export function clearSavedApiKey() {
  apiKeyClearedFlag = true;
  $("inpApiKey").value = "";
  $("btnClearApiKey").style.display = "none";
  $("inpApiKey").placeholder = "已标记清除，点「保存」后生效";
}

export async function testApiConn() {
  const btn = $("btnTestApi");
  const msgEl = $("apiTestMsg");
  if (btn) { btn.disabled = true; btn.textContent = "测试中…"; }
  if (msgEl) { msgEl.hidden = false; msgEl.className = "api-test-msg"; msgEl.textContent = "正在请求接口测试连通性…"; }
  try {
    const res = await api("/api/ai/test", {
      method: "POST",
      body: JSON.stringify({
        ai_api_preset: $("selApiPreset").value,
        ai_api_base_url: $("inpApiBaseUrl").value.trim(),
        ai_api_model: $("inpApiModel").value.trim(),
        ai_api_key: $("inpApiKey").value.trim() || "__KEEP__",
        clear_api_key: apiKeyClearedFlag
      })
    });
    if (msgEl) {
      msgEl.className = "api-test-msg " + (res.ok ? "ok" : "err");
      msgEl.textContent = res.message || (res.ok ? "连接成功" : "连接失败");
    }
  } catch (e) {
    if (msgEl) { msgEl.className = "api-test-msg err"; msgEl.textContent = e.message; }
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "测试连接"; }
  }
}

export async function saveAndConnectApi(connectNow) {
  const btn = $("btnConnectApi");
  if (btn) btn.disabled = true;
  try {
    const rawKey = $("inpApiKey").value.trim();
    const payload = {
      ai_mode: "api",
      ai_api_preset: $("selApiPreset").value,
      ai_api_base_url: $("inpApiBaseUrl").value.trim(),
      ai_api_model: $("inpApiModel").value.trim(),
      ai_api_fast_model: $("inpApiFastModel") ? $("inpApiFastModel").value.trim() : "",
      ai_api_enable_tools: $("chkApiTools").checked,
      ai_dual_pass_enabled: $("chkApiDualPass") ? $("chkApiDualPass").checked : true,
      clear_api_key: apiKeyClearedFlag && !rawKey,
      connect_now: !!connectNow,
      connect_mode: "api"
    };
    if (rawKey) payload.ai_api_key = rawKey;
    const res = await api("/api/ai/config", { method: "POST", body: JSON.stringify(payload) });
    apiKeyClearedFlag = false;
    $("inpApiKey").value = "";
    state.ai_runner = res.ai_runner;
    state.agent_status = res.agent_status;
    state.settings = res.settings;
    renderAgentStatus();
    renderAiSettingsTab();
    renderAiModalData(false);
    showToast(res.message || (connectNow ? "已接入直连 API" : "已保存 API 配置"), res.ok ? "" : "err");
  } catch (e) {
    showToast(e.message, "err");
  } finally {
    if (btn) btn.disabled = false;
  }
}

export async function quickConnectAi() {
  try {
    const res = await api("/api/ai/connect", { method: "POST", body: JSON.stringify({}) });
    if (res.ai_runner) state.ai_runner = res.ai_runner;
    if (res.agent_status) state.agent_status = res.agent_status;
    renderAgentStatus();
    showToast(res.message || (res.ok ? "已接入 AI 助手" : "接入失败"), res.ok ? "" : "err");
    if (!res.ok) openAgentModal();
  } catch (e) {
    showToast(e.message, "err");
  }
}

export async function disconnectManagedAi() {
  try {
    const res = await api("/api/ai/disconnect", { method: "POST" });
    state.ai_runner = res.ai_runner;
    state.agent_status = res.agent_status;
    renderAgentStatus();
    renderAiLogsAndBanner();
    showToast("已断开后台 AI 助手");
  } catch (e) {
    showToast(e.message, "err");
  }
}

export function renderAgentModalTab() {
  $("agentTabs").innerHTML = agentGuides.map((g) =>
    `<button class="agent-tab" type="button" data-agent="${escapeHtml(g.id)}" aria-pressed="${g.id === selectedAgentId}">${escapeHtml(g.name)}</button>`
  ).join("");
  const g = agentGuides.find((x) => x.id === selectedAgentId) || agentGuides[0];
  if (!g) return;
  if (aiModalTab === "manual") {
    const mb = $("modalModeBadge");
    mb.textContent = g.mode_badge || "";
    mb.hidden = !g.mode_badge;
  }
  $("modalDesc").textContent = g.tip || "";
  $("modalPrimaryLabel").textContent = g.primary_label || "推荐提示词：";
  $("modalShortCmd").textContent = g.primary_text || "";
  $("modalSecondaryLabel").textContent = `查看：${g.secondary_label || "备选提示词"}`;
  $("btnCopySecondary").innerHTML = `${icon("copy")}复制${g.id === "antigravity" ? "完整提示词" : (g.id === "cursor" ? "持续监听版" : "单次分析版")}`;
  $("modalFullPrompt").textContent = g.secondary_text || "";
  $("modalSecondaryWrap").open = false;
  $("btnAutoCreateAgy").style.display = (g.id === "antigravity" && autoCreateAvailable) ? "inline-flex" : "none";
}

export async function openAgentModal(preferredTab = null) {
  try {
    const [statusRes, guidesRes] = await Promise.all([
      api("/api/ai/status"),
      state.current_workspace ? api("/api/agents/guides").catch(() => null) : Promise.resolve(null)
    ]);
    state.ai_runner = statusRes.ai_runner;
    state.agent_status = statusRes.agent_status;
    if (statusRes.hotkey) state.hotkey = statusRes.hotkey;
    if (guidesRes) {
      agentGuides = guidesRes.agent_guides || [];
      autoCreateAvailable = !!guidesRes.auto_create_available;
      if (!agentGuides.some((g) => g.id === selectedAgentId) && agentGuides.length) selectedAgentId = agentGuides[0].id;
    }
    renderAiModalData(true);
    if (agentGuides.length) {
      renderAgentModalTab();
    } else {
      $("agentTabs").innerHTML = "";
      $("modalDesc").textContent = "请先在「设置 → 项目工作区」中选择一个本地项目目录，再生成对应的手动复制提示词。";
      $("modalShortCmd").textContent = "(尚未选择工作区)";
      $("modalFullPrompt").textContent = "";
      $("btnAutoCreateAgy").style.display = "none";
    }
    const cfg = (state.ai_runner && state.ai_runner.config) || {};
    const initTab = preferredTab || (
      state.ai_runner && state.ai_runner.active
        ? state.ai_runner.engine
        : (cfg.ai_mode === "api" ? "api" : (cfg.ai_mode === "manual" ? "manual" : "cli"))
    );
    modalReturnFocus = document.activeElement;
    const el = $("launchModal");
    el.classList.add("open");
    el.setAttribute("aria-hidden", "false");
    switchAiModalTab(initTab, false);
    requestAnimationFrame(() => positionSegThumb($("aiEngineSeg"), false));
    setTimeout(() => $("modalClose").focus(), 40);
  } catch (e) {
    showToast(e.message, "err");
  }
}

export async function autoCreateAntigravity() {
  try {
    const res = await api("/api/antigravity/launch", { method: "POST" });
    showToast(res.created ? "已在 Antigravity 创建旁听会话" : (res.message || "请复制上方提示词手动粘贴"));
  } catch (e) {
    showToast(e.message, "err");
  }
}

export function closeLaunchModal() {
  const el = $("launchModal");
  el.classList.remove("open");
  el.setAttribute("aria-hidden", "true");
  if (modalReturnFocus && modalReturnFocus.focus) modalReturnFocus.focus();
}

export async function copyText(elId) {
  await writeClipboard($(elId).textContent);
  const g = agentGuides.find((x) => x.id === selectedAgentId);
  showToast(`已复制，去 ${g ? g.name : "AI 助手"} 粘贴发送即可`);
}


/* ───────── Module Inline Tutorial Popover (?) ───────── */
const MODULE_HELP = {
  capture: {
    eyebrow: "01 · 音频与热键控制",
    title: "声学采集",
    role: "免拉机器人、免虚拟声卡，同时内录电脑播放的对方声音（支持飞书、钉钉、腾讯会议、微信等桌面端通话）与本地麦克风（我的声音），并在右侧黑底示波器实时显示双路声纹。",
    steps: [
      "点击蓝色<strong>「开始收听」</strong>即启动双路采集；若已开启自动接入，会同步秒连默认 AI 助手。",
      "收听途中可随时点击下方<strong>「对方声音 / 麦克风」</strong>瓷贴实时静音或恢复，静音后会立刻丢弃未转写缓冲。",
      "点击<strong>「停止收听」</strong>结束会议后，会自动弹出归档/删除选择；Windows 桌面端支持全局热键 <strong>Ctrl+Alt+L</strong> 一键应急开会。"
    ],
    tip: "<strong>小技巧：</strong>收听约 6 秒后声纹区会自动收进顶部黑色灵动岛胶囊，点击胶囊可随时展开查看或停录。"
  },
  transcript: {
    eyebrow: "02 · 双通道转写流",
    title: "实时语音流",
    role: "把对方（左侧灰气泡）与本人（右侧蓝气泡）的语音通过本机离线模型实时转成文字，并自动同步写入工作区 .meeting-copilot/ 供 AI 分析。",
    steps: [
      "按引导卡片完成<strong>选工作区 → 秒连 AI → 开始收听</strong>即可自动出字，全程原始音频不落盘、不上传。",
      "不开会时也可在底部输入框切换角色（对方发言 / 我 / 备注），直接输入<strong>模拟发言</strong>回车测试分析链路。",
      "向上翻看历史记录时不会强制滚底，点击悬浮<strong>「↓ 新发言」</strong>胶囊即可一键回到最新一条。"
    ],
    tip: "<strong>小技巧：</strong>可在「设置 → 我的身份」填写姓名、别名与岗位，AI 会自动区分“归我 / 他人 / 待认领”（含同音字兜底）。"
  },
  questions: {
    eyebrow: "03 · 会中即时提醒",
    title: "待确认追问",
    role: "AI 对照工作区真实代码核查会议发言后，按优先级（P0 高 / P1 中）列出对方没讲清的边界条件、字段枚举与缺失细节，方便你在会上当场追问。",
    steps: [
      "顶部<strong>「摘要」</strong>实时概括当前会议诉求与确认进度，右上角显示最近同步时间。",
      "问完并确认后点击卡片左侧圆圈<strong>勾选已解决</strong>，后续 AI 增量更新会自动保留你的勾选状态。",
      "若卡片带有<strong>时间戳 / #编号</strong>徽章，点击可直接跳转并高亮左侧对应原话；点击代码文件名可一键复制路径。"
    ],
    tip: "<strong>小技巧：</strong>想立刻刷新结果时，点右上角<strong>「⚡ 立即分析」</strong>；若尚未连接 AI 且本机 CLI/API 就绪，会自动补连。"
  },
  conflicts: {
    eyebrow: "04 · 真实源码核对",
    title: "代码冲突",
    role: "结合你选定的项目代码库（全程严格只读，不修改任何业务源码），第一时间标出需求与现有逻辑/表结构的冲突，以及口头技术判断偏差。",
    steps: [
      "查看每条预警的严重级别（阻塞 / 风险 / 提示）、具体原因与建议的兼容方案。",
      "点击卡片上的<strong>文件路径标签</strong>可一键复制路径，方便回到 IDE 快速定位源码。",
      "预警较多时，点击右上角<strong>「展开」</strong>或底部提示按钮即可完整展开全部冲突卡片。"
    ],
    tip: "<strong>小技巧：</strong>本机 CLI 模式（如 Antigravity / Claude Code）查全库代码最深；直连 API 模式内置只读 list/search/read 工具，响应更快。"
  },
  requirements: {
    eyebrow: "05 · 沉淀与导出 PRD",
    title: "已明确需求",
    role: "把会议中双方已经敲定的结论自动结构化沉淀为需求条目，按所属模块和负责人归属分类，并持续同步生成 Markdown 格式 PRD 草稿。",
    steps: [
      "使用顶部分段开关按<strong>「全部 / 归我 / 他人 / 待认领」</strong>快速筛选，会后直接拿到自己的待办清单。",
      "点击左下<strong>「预览 PRD」</strong>打开侧滑抽屉，可在排版预览与 Markdown 源码间切换并一键复制。",
      "点击右下<strong>「导出到 docs/」</strong>将完整需求文档保存到当前项目 <code>docs/PRD_*.md</code>。"
    ],
    tip: "<strong>小技巧：</strong>散会后点右上<strong>「归档/新会」</strong>可自定义名称归档并勾选同时导出 PRD，也能在「历史归档」中随时载入复盘或删除。"
  }
};
const MODULE_HELP_ORDER = ["capture", "transcript", "questions", "conflicts", "requirements"];
let helpPopKey = "";
let helpPopAnchor = null;

function getVisibleHelpKeys() {
  const docked = document.querySelector(".app")?.classList.contains("is-docked");
  return MODULE_HELP_ORDER.filter((k) => {
    if (docked && k === "capture") return false;
    const btn = document.querySelector(`[data-help="${k}"]`);
    if (!btn) return false;
    const r = btn.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  });
}

function positionHelpPop(anchor, closeIfOffscreen = false) {
  const pop = $("helpPop");
  if (!pop || !anchor) return;
  const ar = anchor.getBoundingClientRect();
  if (ar.width === 0 || ar.height === 0) { closeHelpPop(false); return; }
  if (closeIfOffscreen && (ar.bottom < 48 || ar.top > window.innerHeight)) {
    closeHelpPop(false);
    return;
  }
  const margin = 12;
  const gap = 10;
  const pw = pop.offsetWidth || 320;
  const ph = pop.offsetHeight || 260;

  const anchorCx = ar.left + ar.width / 2;
  let left = anchorCx - 30;
  left = Math.max(margin, Math.min(window.innerWidth - pw - margin, left));

  const spaceBelow = window.innerHeight - ar.bottom - margin;
  const spaceAbove = ar.top - margin;
  const placeAbove = spaceBelow < ph + gap && spaceAbove > spaceBelow;
  let top = placeAbove ? (ar.top - ph - gap) : (ar.bottom + gap);
  top = Math.max(margin, Math.min(window.innerHeight - ph - margin, top));

  const arrowX = Math.max(18, Math.min(pw - 18, anchorCx - left));
  pop.classList.toggle("is-above", placeAbove);
  pop.style.left = `${Math.round(left)}px`;
  pop.style.top = `${Math.round(top)}px`;
  pop.style.setProperty("--hp-arrow-x", `${Math.round(arrowX)}px`);
  pop.style.setProperty("--hp-ox", `${Math.round(arrowX)}px`);
}

export function openHelpPop(key, anchor) {
  const info = MODULE_HELP[key];
  const pop = $("helpPop");
  if (!info || !pop || !anchor) return;
  if (helpPopAnchor && helpPopAnchor !== anchor) {
    helpPopAnchor.setAttribute("aria-expanded", "false");
  }
  helpPopKey = key;
  helpPopAnchor = anchor;
  anchor.setAttribute("aria-expanded", "true");

  $("hpEyebrow").textContent = info.eyebrow;
  $("hpTitle").textContent = info.title;
  $("hpRole").textContent = info.role;
  $("hpSteps").innerHTML = info.steps.map((s) => `<li>${s}</li>`).join("");
  $("hpTip").innerHTML = info.tip;

  const keys = getVisibleHelpKeys();
  const idx = Math.max(0, keys.indexOf(key));
  const total = Math.max(1, keys.length);
  $("hpStepIdx").textContent = `${idx + 1} / ${total}`;
  $("hpPrev").disabled = total <= 1;
  $("hpNext").textContent = idx >= total - 1 ? "知道了" : "下一项";

  pop.setAttribute("aria-hidden", "false");
  positionHelpPop(anchor);
  requestAnimationFrame(() => {
    if (helpPopKey === key) {
      positionHelpPop(anchor);
      pop.classList.add("open");
    }
  });
}

export function closeHelpPop(restoreFocus = false) {
  const pop = $("helpPop");
  const prev = helpPopAnchor;
  helpPopKey = "";
  helpPopAnchor = null;
  if (prev) prev.setAttribute("aria-expanded", "false");
  if (pop) {
    pop.classList.remove("open");
    pop.setAttribute("aria-hidden", "true");
  }
  if (restoreFocus && prev && prev.focus) prev.focus();
}

export function toggleHelpPop(key, anchor) {
  if (helpPopKey === key) { closeHelpPop(false); return; }
  openHelpPop(key, anchor);
}

export function stepHelpPop(delta) {
  const keys = getVisibleHelpKeys();
  if (!keys.length) return closeHelpPop(false);
  const cur = keys.indexOf(helpPopKey);
  if (delta > 0 && cur >= keys.length - 1) return closeHelpPop(true);
  const nextIdx = (cur + delta + keys.length) % keys.length;
  const nextKey = keys[nextIdx];
  const nextBtn = document.querySelector(`[data-help="${nextKey}"]`);
  if (!nextBtn) return closeHelpPop(false);
  const nr = nextBtn.getBoundingClientRect();
  if (nr.top < 56 || nr.bottom > window.innerHeight - 16) {
    nextBtn.scrollIntoView({ behavior: "auto", block: "center" });
  }
  openHelpPop(nextKey, nextBtn);
}


let latestUpdateVersion = "";
let latestUpdateInfo = null;
let lastUpdateCheckAt = 0;
const UPDATE_SOURCE_LABELS = {
  pages: "官网 CDN",
  github_redirect: "GitHub Releases",
  github_api: "GitHub API",
};

export function applyUpdateStatus(res) {
  if (!res || typeof res !== "object") return;
  latestUpdateInfo = res;
  if (res.checked) lastUpdateCheckAt = Date.now();

  const pill = $("updatePill");
  const link = $("updateLink");
  const railDot = $("railUpdateDot");
  const verEl = $("updCurrentVer");
  const card = $("updateSettingsRow");
  const statusEl = $("updSettingsStatus");
  const notesEl = $("updSettingsNotes");
  const dlBtn = $("btnDownloadUpdate");

  if (verEl && res.current_version) {
    verEl.textContent = `v${res.current_version}`;
  }

  const hasUpd = Boolean(res.has_update && res.latest_version && res.release_url);
  const dismissed = Boolean(res.dismissed);

  if (hasUpd) {
    latestUpdateVersion = String(res.latest_version);
    const url = String(res.release_url);
    if (link) {
      link.href = url;
      link.textContent = `v${latestUpdateVersion} 可用`;
      link.title = `发现新版本 v${latestUpdateVersion}（当前 v${res.current_version || ""}），点击前往下载页`;
    }
    if (pill) pill.hidden = dismissed;
    if (railDot) railDot.hidden = dismissed;
    if (card) card.classList.add("has-update");
    if (statusEl) {
      const src = UPDATE_SOURCE_LABELS[res.source] || "";
      const suffix = src ? ` · ${src}` : "";
      statusEl.textContent = `发现新版本 v${latestUpdateVersion}（当前 v${res.current_version || ""}）${suffix}`;
    }
    if (dlBtn) {
      dlBtn.href = url;
      dlBtn.textContent = `下载 v${latestUpdateVersion}`;
      dlBtn.hidden = false;
    }
    if (notesEl) {
      const notes = String(res.release_notes || "").trim();
      notesEl.textContent = notes;
      notesEl.hidden = !notes;
    }
  } else {
    if (pill) pill.hidden = true;
    if (railDot) railDot.hidden = true;
    if (card) card.classList.remove("has-update");
    if (dlBtn) dlBtn.hidden = true;
    if (notesEl) {
      notesEl.textContent = "";
      notesEl.hidden = true;
    }
    if (statusEl) {
      if (res.checked) {
        const src = UPDATE_SOURCE_LABELS[res.source] || "";
        const tm = res.checked_at ? String(res.checked_at).replace(/^\d{4}-\d{2}-\d{2}\s+/, "").slice(0, 5) : "";
        const meta = [src, tm].filter(Boolean).join(" · ");
        statusEl.textContent = `当前已是最新版本${meta ? `（${meta}）` : ""}`;
      } else if (res.error === "rate_limited") {
        statusEl.textContent = "更新服务暂时触发限流，请稍后再试";
      } else if (res.error) {
        statusEl.textContent = "暂时无法连接更新服务，请检查网络后重试";
      }
    }
  }
}

export async function checkForUpdates(opts = {}) {
  const force = Boolean(opts && opts.force);
  const silent = opts && typeof opts.silent === "boolean" ? opts.silent : !force;
  const btn = $("btnCheckUpdate");
  if (!silent && btn) {
    btn.disabled = true;
    btn.textContent = "检查中…";
  }
  try {
    const res = await api(force ? "/api/update/check?force=true" : "/api/update/check");
    applyUpdateStatus(res);
    if (!silent) {
      if (res && res.has_update && res.latest_version) {
        showToast(`发现新版本 v${res.latest_version}，可点击「下载」前往获取`);
      } else if (res && res.checked) {
        showToast(`当前已是最新版本 v${res.current_version || ""}`);
      } else {
        showToast("暂时无法连接更新服务，请检查网络后重试", "err");
      }
    }
    return res;
  } catch (_) {
    if (!silent) showToast("暂时无法连接更新服务，请检查网络后重试", "err");
    return null;
  } finally {
    if (!silent && btn) {
      btn.disabled = false;
      btn.textContent = "检查更新";
    }
  }
}

export async function manualCheckForUpdates() {
  return checkForUpdates({ force: true, silent: false });
}

export function maybeRecheckUpdatesOnFocus() {
  const SIX_HOURS_MS = 6 * 3600 * 1000;
  if (!lastUpdateCheckAt || Date.now() - lastUpdateCheckAt >= SIX_HOURS_MS) {
    checkForUpdates({ force: false, silent: true });
  }
}

export async function openUpdateRelease(ev) {
  const url =
    (ev && ev.currentTarget && ev.currentTarget.href) ||
    (latestUpdateInfo && latestUpdateInfo.release_url) ||
    "https://github.com/zzhqqa478850-lang/hearparse/releases/latest";
  if (!document.documentElement.classList.contains("is-desktop")) {
    return;
  }
  if (ev) ev.preventDefault();
  try {
    await api("/api/update/open", {
      method: "POST",
      body: JSON.stringify({ url }),
    });
  } catch (_) {
    window.open(url, "_blank", "noopener,noreferrer");
  }
}

export async function dismissUpdateBanner(ev) {
  if (ev) { ev.preventDefault(); ev.stopPropagation(); }
  const pill = $("updatePill");
  const railDot = $("railUpdateDot");
  if (pill) pill.hidden = true;
  if (railDot) railDot.hidden = true;
  if (!latestUpdateVersion) return;
  try {
    await api("/api/update/dismiss", {
      method: "POST",
      body: JSON.stringify({ version: latestUpdateVersion }),
    });
  } catch (_) {}
}

export function isHelpPopOpen() {
  return Boolean(helpPopKey);
}

export function selectCliProvider(providerId) {
  selectedCliProvider = providerId;
  renderCliGrid();
}

export function selectAgentGuide(agentId) {
  selectedAgentId = agentId;
  renderAgentModalTab();
}

export function initHelpPopoverListeners() {
  window.addEventListener("resize", () => {
    if (helpPopKey && helpPopAnchor) positionHelpPop(helpPopAnchor, false);
  }, { passive: true });
  window.addEventListener("scroll", () => {
    if (helpPopKey && helpPopAnchor) positionHelpPop(helpPopAnchor, true);
  }, { passive: true });
}
