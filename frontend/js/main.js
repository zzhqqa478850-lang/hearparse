/* HearParse · Application Entrypoint, Event Delegation, WebSocket Dispatch & Desktop Shell Bridge */
import {
  $, agentLabel, escapeHtml, formatEntryAnchorLabel, hasSessionContent, initSegmentedControls, isAiReady, isCompactViewport,
  mergeState, pctToDb, positionSegThumb, registerHooks, showToast, state, ui, winFlags, writeClipboard,
} from "./store.js";
import { api, connectWS, loadInitialState } from "./api.js";
import {
  alignMiniIslandUnderRail, dockScope, focusListenButton, initAkWave,
  initDynamicIslandDock, initPipeIsland, invalidateAudioThemeCache, refreshDevices, renderAsrStatus,
  renderAudioButton, renderDevices, renderPatchSummary, renderPipeline,
  saveAsrSettings, saveAutoTrigger, syncChannelTiles, toggleAudio, toggleCapMic,
  toggleChannel, toggleLocalModelVisibility, updateCapsuleWave, vpInit, vpReset, vpSetLevel,
} from "./audio_ui.js";
import {
  appendTranscriptEntry, closeRolePicker, focusTranscriptEntry,
  initRolePicker, initTranscriptListeners, refreshGuide, renderTranscript,
  scrollTranscriptToEnd, sendManual, syncRolePickerUI,
} from "./transcript_panel.js";
import {
  chipsHtml, copyCardForChat, entryRefChipsHtml, initAnalysisListeners, markFresh, primeSeen, renderAnalysis,
  renderCompactTabs, setCompactTab, setReqFilter, syncConflictOverflow,
  toggleConflictExpand, toggleQuestion, toggleRejectedSection, triggerAnalysis,
} from "./analysis_panel.js";
import {
  closeCodePreview, copyCodePreviewPath, copyCodePreviewText,
  openCodePreview, openCodePreviewInIde, openFileInIde, stepCodePreview,
} from "./code_preview.js";
import {
  cancelEditReviewSummary, copyAiDevContext, enterReviewMode, exitReviewMode,
  initReviewWorkbench, isReviewMode, onReviewAnalysisUpdated,
  renderReviewPrd, saveReviewSummary, startEditReviewSummary, toggleReviewMode,
} from "./review_workbench.js";
import {
  addLinkedRepo, appendCandidateHotword, applyUpdateStatus, autoCreateAntigravity,
  browseLinkedRepoFolder, browseWorkspace,
  checkForUpdates, clearMcpToken, clearSavedApiKey, clearSession, clearWorkspaceHotwords,
  closeHelpPop, closeHistoryRefModal, closeLaunchModal, closePrdDrawer, closeSessionEndModal,
  closeSettingsModal, copyMcpClaudeCmd, copyMcpPlainField, copyMcpQuickPrompt, copyMcpUniversalJson, copyPrd, copyText,
  deleteArchiveItem, disconnectManagedAi, dismissUpdateBanner, exportPrd,
  generateMcpToken, handleDeleteSessionClick, initHelpPopoverListeners, installMcpClientAction, isHelpPopOpen,
  loadArchivesList, manualCheckForUpdates, maybePromptSessionEnd, maybeRecheckUpdatesOnFocus, muteAutoHotword, onApiPresetChange,
  onPreferredIdeChange, openAgentModal, openHistoryRefModal, openPrdDrawer, openReviewFromStopModal,
  openSessionEndModal, openSettingsModal, openUpdateRelease, quickConnectAi,
  rebuildMemoryLedger, refreshAiStatus, refreshMcpClients, refreshRepoMap, removeLinkedRepo, renameLinkedRepo,
  renderAgentStatus, renderAiLogsAndBanner,
  renderAiModalData, renderAiSettingsTab, renderAppMeta, renderMarkdown,
  renderMcpSettingsCard, renderMemoryLedgerMeta, renderPrdBody, renderProfile, renderWorkspace, renderWorkspaceMeta,
  resetTelemetryId, restoreArchiveItem, revealMcpClientAction, saveAiQuickSettings,
  saveAndConnectApi, saveAndConnectCli, saveIdeSettings, saveMemoryLedgerSetting, saveProfile,
  savePromptOnStop, saveTelemetrySetting, saveWorkspaceHotwords,
  selectAgentGuide, selectCliProvider, selectWorkspaceFromInput, setMcpInstallTransport, setMcpManualTemplate, setMcpTransportMode, stepHelpPop,
  submitSessionAction, switchAiModalTab, switchSessionTab, switchSettingsTab,
  testApiConn, toggleAutoConnectFromModal, toggleHelpPop, toggleLinkedRepo, toggleMcpEnabled,
  uninstallMcpClientAction, unmuteAutoHotword,
} from "./modals.js";

/* ───────── Theme (1A Warm Paper Light ↔ 1B Warm Graphite Dark) ───────── */
function applyTheme(nextTheme, persist = true) {
  const theme = nextTheme === "dark" ? "dark" : "light";
  ui.theme = theme;
  document.documentElement.setAttribute("data-theme", theme);
  const meta = $("metaColorScheme");
  if (meta) meta.setAttribute("content", theme);
  if (persist) {
    try { localStorage.setItem("hearparse_theme", theme); } catch (_) {}
  }
  const icoUse = $("icoTheme")?.querySelector("use");
  if (icoUse) icoUse.setAttribute("href", theme === "dark" ? "#i-sun" : "#i-moon");
  const topBtn = $("btnThemeTop");
  if (topBtn) {
    const lbl = theme === "dark" ? "切换到暖纸面亮色主题" : "切换到暖石墨暗色主题";
    topBtn.setAttribute("aria-label", lbl);
    topBtn.title = lbl;
  }
  const btnL = $("btnSetThemeLight");
  const btnD = $("btnSetThemeDark");
  if (btnL) btnL.classList.toggle("is-active", theme === "light");
  if (btnD) btnD.classList.toggle("is-active", theme === "dark");
  invalidateAudioThemeCache();
}

function initTheme() {
  let saved = "light";
  try {
    saved = localStorage.getItem("hearparse_theme") === "dark" ? "dark" : "light";
  } catch (_) {}
  applyTheme(saved, false);
}

function toggleTheme() {
  applyTheme(ui.theme === "dark" ? "light" : "dark", true);
}

/* ───────── Lifecycle Main Lane & Pre-Meeting Dual-State (1A / 1B) ───────── */
function _resolveAiShortLabel() {
  const st = state.agent_status || {};
  const runner = state.ai_runner || {};
  const rd = runner.ready_default || {};
  if (st.connected && st.agent_name) return st.agent_name;
  if (rd.available && rd.label) return rd.label;
  return "";
}

function _resolveDeviceName(selId) {
  const sel = $(selId);
  const opt = sel && sel.options && sel.options[sel.selectedIndex];
  const raw = opt ? opt.textContent.replace(/^★\s*/, "").trim() : "";
  return raw || "系统默认";
}

function syncPreMeetingViews(hasWs, aiReady) {
  const wsName = state.workspace_name || (state.current_workspace ? state.current_workspace.split(/[\\/]/).filter(Boolean).pop() : "");
  const wsPath = state.current_workspace || "";
  const linked = (Array.isArray(state.linked_repos) ? state.linked_repos : []).filter((r) => r && r.enabled);
  const rm = state.repo_map || {};
  const fileCount = Number(rm.file_count ?? rm.tree_count ?? 0);
  const aiName = _resolveAiShortLabel();
  const cfg = (state.ai_runner && state.ai_runner.config) || state.settings || {};
  const hk = (cfg.quick_hotkey || "Ctrl+Alt+L").trim() || "Ctrl+Alt+L";

  // ── 1A New-User Step Onboarding ──
  const doneCnt = (hasWs ? 1 : 0) + (aiReady ? 1 : 0);
  if ($("obProgressTxt")) $("obProgressTxt").textContent = `${doneCnt} / 2 已完成`;
  if ($("obProgressFill")) $("obProgressFill").style.width = `${(doneCnt / 2) * 100}%`;

  const s1 = $("obStep1"), s2 = $("obStep2"), s3 = $("obStep3");
  const n1 = $("obNum1"), n2 = $("obNum2"), n3 = $("obNum3");
  const chkSvg = '<svg class="ico" aria-hidden="true"><use href="#i-check"/></svg>';
  if (s1 && n1) {
    s1.className = "onb-step " + (hasWs ? "is-done" : "is-current");
    n1.innerHTML = hasWs ? chkSvg : "01";
  }
  if (s2 && n2) {
    const st2 = aiReady ? "is-done" : (hasWs ? "is-current" : "is-next");
    s2.className = "onb-step " + st2;
    n2.innerHTML = aiReady ? chkSvg : "02";
  }
  if (s3 && n3) {
    const st3 = (hasWs && aiReady) ? "is-current is-final" : "is-next is-final";
    s3.className = "onb-step " + st3;
    n3.textContent = "03";
  }
  if ($("obRepoPath")) $("obRepoPath").textContent = wsPath || "未选择";
  if ($("obRepoMeta")) $("obRepoMeta").textContent = fileCount > 0 ? `· ${fileCount} 个文件 · 只读` : "· 只读";
  if ($("obAiName")) $("obAiName").textContent = aiName || "AI 助手";
  if ($("obHotkeyKbd")) $("obHotkeyKbd").textContent = hk;
  const obLaunch = $("btnObLaunch");
  const obNote = $("obLaunchNote");
  if (obLaunch) obLaunch.disabled = !(hasWs && aiReady);
  if (obNote) {
    obNote.textContent = (hasWs && aiReady)
      ? "准备就绪，随时点击开始"
      : (!hasWs ? "完成上两步即可开会" : "完成第 2 步连接 AI 即可开会");
  }

  // ── 1B Returning-User Launchpad ──
  if ($("readyWsTitle")) $("readyWsTitle").textContent = wsName || "工作区";
  if ($("readyHotkeyKbd")) $("readyHotkeyKbd").textContent = hk;
  if ($("healthWsName")) $("healthWsName").textContent = wsName || "未选择";
  if ($("healthLinkedTxt")) $("healthLinkedTxt").textContent = linked.length ? `（+${linked.length} 关联仓）` : "";
  const audioErr = Boolean(state.audio && state.audio.last_error);
  if ($("healthAudioTxt")) $("healthAudioTxt").textContent = audioErr ? "音频需检查" : "双路音频正常";
  if ($("healthAiTxt")) {
    const connected = Boolean(state.agent_status && state.agent_status.connected);
    $("healthAiTxt").textContent = aiName
      ? `${aiName} ${connected ? "已在线" : "已就绪"}`
      : "AI 待配置";
  }

  // Expanded Health Detail Rows
  if ($("readyDetailWsName")) $("readyDetailWsName").textContent = wsName || "未选择";
  if ($("readyDetailWsFiles")) {
    $("readyDetailWsFiles").textContent = fileCount > 0 ? `主仓 · ${fileCount} 文件 · 只读` : "主仓 · 只读";
  }
  if ($("readyDetailLinked")) {
    if (linked.length) {
      $("readyDetailLinked").textContent = "关联只读仓：" + linked.map((r) => `${r.alias}${r.file_count ? `（${r.file_count} 文件）` : ""}`).join("、");
    } else {
      $("readyDetailLinked").textContent = "暂未绑定关联只读仓库（可添加前端/微服务/协议仓联合排查）";
    }
  }
  const p = state.my_profile || {};
  const myLbl = p.display_label || (p.name ? `${p.name}(我)` : "我");
  if ($("readyLoopName")) $("readyLoopName").textContent = `CH-A 对方 · ${_resolveDeviceName("selLoopback")}`;
  if ($("readyMicHead")) $("readyMicHead").textContent = `CH-B ${myLbl} · ${_resolveDeviceName("selMic")}`;

  const s = state.settings || {};
  const asrName = s.asr_engine === "gemini"
    ? "Gemini 云端识别"
    : (s.local_model === "firered" ? "FireRedASR 离线识别" : "SenseVoice-Small 离线识别");
  const runner = state.ai_runner || {};
  const dualTag = runner.dual_pass_mode === "dual_pass" ? "快慢双通道" : (aiName ? "已就绪" : "未接入");
  if ($("readyEngineMain")) $("readyEngineMain").textContent = `${asrName} · ${aiName ? `${aiName} ${dualTag}` : "AI 未接入"}`;

  const ml = state.memory_ledger || {};
  const mlCnt = Number(ml.source_archive_count || state.archive_count || 0);
  const mcpOn = state.settings ? state.settings.mcp_enabled !== false : true;
  if ($("readyEngineSub")) {
    $("readyEngineSub").textContent = `${mlCnt > 0 ? `已加载 ${mlCnt} 场跨会议历史归档账本` : "历史决策账本将在归档后自动生成"} · 本地只读 MCP ${mcpOn ? "已开启" : "已关闭"}`;
  }
}

/* ───────── 3C Optional Single-Line Live Audit Strip (Live Only) ───────── */
function isAuditAllowed() {
  return ui.stage === "live";
}

function setAuditOpen(on) {
  ui.auditStripOpen = Boolean(on);
  const show = ui.auditStripOpen && isAuditAllowed();
  const wrap = $("auditWrap");
  const btn = $("btnAuditToggle");
  if (wrap) {
    wrap.classList.toggle("is-suppressed", !isAuditAllowed());
    wrap.classList.toggle("is-open", show);
    wrap.setAttribute("aria-hidden", String(!show));
  }
  if (btn) btn.setAttribute("aria-pressed", String(show));
  syncAuditStrip();
}

function toggleAuditStrip() {
  if (!isAuditAllowed()) setAppStage("live");
  setAuditOpen(!ui.auditStripOpen);
}

function syncAuditStrip() {
  const tx = state.transcript || [];
  const last = tx.length ? tx[tx.length - 1] : null;
  const spkEl = $("auditSpk");
  const qEl = $("auditQuote");
  if (last) {
    const anchor = formatEntryAnchorLabel(last.id, last.offset_sec) || `#${last.id}`;
    const rawSpk = String(last.speaker || "").replace(/\(我\)$/, "") || "发言";
    if (spkEl) spkEl.textContent = `${anchor} ${rawSpk}`;
    if (qEl) qEl.textContent = `“${last.text || ""}”`;
  } else {
    if (spkEl) spkEl.textContent = state.audio && state.audio.running ? "收听中" : "待机";
    if (qEl) qEl.textContent = "等待实时语音转写或手动输入发言…";
  }

  const running = Boolean(state.audio && state.audio.running);
  const dot = $("auditDot");
  if (dot) {
    dot.classList.toggle("is-live", running);
    dot.classList.toggle("is-idle", !running);
  }

  const stEl = $("auditStageTxt");
  if (stEl) {
    const a = state.analysis || {};
    const ag = state.agent_status || {};
    const stg = ag.analysis_stage || a.analysis_stage || "";
    const isFast = stg === "fast" || (a.code_conflicts || []).some((c) => c.confidence_stage === "fast") || (a.open_questions || []).some((q) => q.confidence_stage === "fast");
    if (ag.status === "analyzing" || isFast) {
      stEl.className = "audit-stage";
      stEl.textContent = isFast ? "快检初判 · 正在深查行号" : "AI 正在深度核查代码…";
    } else if (a.updated_at) {
      stEl.className = "audit-stage is-verified";
      stEl.textContent = `深度核验已同步 · ${String(a.updated_at).replace(/^\d{4}-\d{2}-\d{2}\s+/, "")}`;
    } else {
      stEl.className = "audit-stage is-idle";
      stEl.textContent = running ? "实时转写中" : "待分析";
    }
  }
}

/* ───────── r5 Unified 3-Tab Evidence Drawer (Right-Column Takeover / Overlay) ───────── */
let drawerHome = null;

function drawerMode() {
  if (ui.stage === "live" && !isCompactViewport() && window.innerWidth >= 1024) return "takeover";
  return "overlay";
}

function applyTakeoverWidth() {
  const split = $("liveSplit");
  if (!split) return;
  split.style.gridTemplateColumns = ui.takeoverWidth ? `minmax(0, 1fr) ${ui.takeoverWidth}px` : "";
}

function syncDrawerLayout() {
  const shell = $("bodyShell");
  const drawer = $("evidenceDrawer");
  const split = $("liveSplit");
  const viewLive = $("viewLive");
  const colRight = $("liveColRight");
  if (!shell || !drawer) return;
  if (!drawerHome) drawerHome = shell;

  const mode = drawerMode();
  shell.style.setProperty("--drawer-w", `${ui.evidenceWidth}px`);

  const takeover = ui.evidenceOpen && mode === "takeover" && Boolean(split);
  if (takeover) {
    if (drawer.parentNode !== split) split.appendChild(drawer);
  } else if (drawer.parentNode !== drawerHome) {
    drawerHome.appendChild(drawer);
  }

  if (split) {
    split.classList.toggle("is-takeover", takeover);
    if (takeover) applyTakeoverWidth();
    else split.style.gridTemplateColumns = "";
  }
  if (viewLive) viewLive.classList.toggle("is-takeover", takeover);
  if (colRight) colRight.setAttribute("aria-hidden", String(takeover));

  const btn = $("btnDrawerToggle");
  const modeTxt = $("drawerModeTxt");
  if (!ui.evidenceOpen) {
    ui.takeoverWidth = null;
    drawer.classList.remove("is-open");
    drawer.style.width = "";
    drawer.setAttribute("aria-hidden", "true");
    if (btn) btn.setAttribute("aria-pressed", "false");
    return;
  }

  drawer.dataset.drawerMode = mode;
  drawer.classList.add("is-open");
  drawer.setAttribute("aria-hidden", "false");
  if (btn) btn.setAttribute("aria-pressed", "true");
  if (mode === "takeover") {
    drawer.style.width = "";
    if (modeTxt) modeTxt.textContent = "";
  } else {
    if (modeTxt) modeTxt.textContent = ui.stage === "review" ? "审定浮层" : "浮层";
  }
}

function openEvidenceDrawer(tab = "transcript") {
  if (ui.stage === "prep") setAppStage("live");
  ui.evidenceOpen = true;
  ui.evidenceTab = tab;
  document.querySelectorAll("#evidenceTabs .dtab").forEach((b) => {
    b.setAttribute("aria-selected", String(b.dataset.etab === tab));
  });
  ["transcript", "code", "history"].forEach((k) => {
    const p = $("epane-" + k);
    if (p) p.hidden = k !== tab;
  });
  syncDrawerLayout();
  if (tab === "transcript") {
    renderTranscript(true);
  }
}

function closeEvidenceDrawer() {
  if (!ui.evidenceOpen) return;
  ui.evidenceOpen = false;
  syncDrawerLayout();
  if (isCompactViewport() && ui.compactTab === "transcript") {
    setCompactTab("conflicts");
  }
}

function toggleEvidenceDrawer() {
  if (ui.evidenceOpen) closeEvidenceDrawer();
  else openEvidenceDrawer(ui.evidenceTab || "transcript");
}

function toggleLiveSummary() {
  const box = $("liveSummary");
  const btn = $("btnSummaryToggle");
  if (!box || !btn) return;
  const open = box.hidden;
  box.hidden = !open;
  btn.setAttribute("aria-expanded", String(open));
}

/* ───────── Instant 0ms Ctrl+K Command Palette ───────── */
let cmdSelIdx = 0;
let cmdFiltered = [];
let cmdReturnFocus = null;

function getCmdActions() {
  const running = Boolean(state.audio && state.audio.running);
  return [
    { label: "切换到 1 准备（会前引导 / 起飞台）", kbd: "1", run: () => setAppStage("prep") },
    { label: "切换到 2 旁听（会中 55/45 双栏）", kbd: "2", run: () => setAppStage("live") },
    { label: "切换到 3 审定（会后 PRD 审定台）", kbd: "3", run: () => setAppStage("review") },
    { label: running ? "停止实时收听" : "开始实时收听", kbd: "L", run: () => toggleAudio() },
    { label: "立即让 AI 分析最新发言", kbd: "⚡", run: () => triggerAnalysis() },
    { label: "切换主题（1A 暖纸面亮色 ↔ 1B 暖石墨暗色）", kbd: "T", run: () => toggleTheme() },
    { label: "展开 / 收起会中单行实时监听条", kbd: "A", run: () => toggleAuditStrip() },
    { label: "打开证据抽屉 · 实时转写与模拟发言", kbd: "E", run: () => openEvidenceDrawer("transcript") },
    { label: "打开证据抽屉 · 只读源码预览", kbd: "C", run: () => openEvidenceDrawer("code") },
    { label: "打开证据抽屉 · 跨会议历史溯源", kbd: "H", run: () => openHistoryRefModal(ui.activeHistoryId || "") },
    { label: "配置本机 AI 客户端一键 MCP 接入", kbd: "M", run: () => openMcpSettings() },
    { label: "修改我的会议身份（姓名 / 别名 / 岗位）", kbd: "U", run: () => openSettingsModal("profile") },
    { label: "切换项目工作区与关联只读仓库", kbd: "W", run: () => openSettingsModal("ws") },
    { label: "配置 AI 引擎（本机 CLI / API Key）", kbd: "I", run: () => openAgentModal() },
    { label: "会议归档、删除与历史管理", kbd: "G", run: () => openSessionEndModal("manual") },
    { label: "复制为 AI 研发上下文", kbd: "P", run: () => copyAiDevContext() },
    { label: "导出 PRD 到 docs/", kbd: "X", run: () => exportPrd() },
    { label: "检查软件更新（官网 CDN / GitHub）", kbd: "↑", run: () => { openSettingsModal("ai", "updateSettingsRow"); manualCheckForUpdates(); } },
  ];
}

function renderCmdPaletteList(query = "") {
  const listEl = $("cmdList");
  if (!listEl) return;
  const q = String(query || "").trim().toLowerCase();
  const all = getCmdActions();
  cmdFiltered = all.filter((c) => !q || c.label.toLowerCase().includes(q) || c.kbd.toLowerCase() === q);
  cmdSelIdx = Math.min(cmdSelIdx, Math.max(0, cmdFiltered.length - 1));
  if (!cmdFiltered.length) {
    listEl.innerHTML = `<div class="cmd-empty">无匹配快捷动作</div>`;
    return;
  }
  listEl.innerHTML = cmdFiltered.map((c, idx) =>
    `<button class="cmd-row${idx === cmdSelIdx ? " is-sel" : ""}" type="button" data-cmd-idx="${idx}">` +
      `<span>${escapeHtml(c.label)}</span>` +
      `<span class="kbd">${escapeHtml(c.kbd)}</span>` +
    `</button>`
  ).join("");
}

function openCmdPalette() {
  const modal = $("cmdModal");
  const inp = $("cmdInput");
  if (!modal || !inp) return;
  cmdReturnFocus = document.activeElement;
  modal.classList.add("is-open");
  modal.setAttribute("aria-hidden", "false");
  inp.value = "";
  cmdSelIdx = 0;
  renderCmdPaletteList("");
  inp.focus();
}

function closeCmdPalette() {
  const modal = $("cmdModal");
  if (!modal || !modal.classList.contains("is-open")) return;
  modal.classList.remove("is-open");
  modal.setAttribute("aria-hidden", "true");
  if (cmdReturnFocus && typeof cmdReturnFocus.focus === "function") {
    cmdReturnFocus.focus({ preventScroll: true });
  }
}

function initCmdPalette() {
  const inp = $("cmdInput");
  const listEl = $("cmdList");
  if (inp) {
    inp.addEventListener("input", () => {
      cmdSelIdx = 0;
      renderCmdPaletteList(inp.value);
    });
    inp.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        cmdSelIdx = (cmdSelIdx + 1) % Math.max(1, cmdFiltered.length);
        renderCmdPaletteList(inp.value);
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        cmdSelIdx = (cmdSelIdx - 1 + Math.max(1, cmdFiltered.length)) % Math.max(1, cmdFiltered.length);
        renderCmdPaletteList(inp.value);
      } else if (e.key === "Enter" && cmdFiltered[cmdSelIdx]) {
        e.preventDefault();
        const fn = cmdFiltered[cmdSelIdx].run;
        closeCmdPalette();
        fn();
      }
    });
  }
  if (listEl) {
    listEl.addEventListener("click", (e) => {
      const row = e.target.closest("[data-cmd-idx]");
      if (!row) return;
      const item = cmdFiltered[Number(row.dataset.cmdIdx)];
      if (item) {
        closeCmdPalette();
        item.run();
      }
    });
  }
}

function initDrawerResize() {
  const handle = $("drawerHandle");
  const drawer = $("evidenceDrawer");
  const shell = $("bodyShell");
  if (!handle || !drawer || !shell) return;
  let dragging = false, startX = 0, startW = 440;

  handle.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || isCompactViewport()) return;
    dragging = true;
    startX = e.clientX;
    startW = drawer.getBoundingClientRect().width;
    handle.classList.add("is-active");
    shell.classList.add("is-dragging");
    try { handle.setPointerCapture(e.pointerId); } catch (_) {}
    e.preventDefault();
  });

  handle.addEventListener("pointermove", (e) => {
    if (!dragging) return;
    if (drawer.dataset.drawerMode === "takeover") {
      const split = $("liveSplit");
      const splitW = split ? split.getBoundingClientRect().width : window.innerWidth;
      const maxW = Math.max(360, Math.min(720, splitW - 420));
      ui.takeoverWidth = Math.max(340, Math.min(maxW, Math.round(startW + (startX - e.clientX))));
      applyTakeoverWidth();
      return;
    }
    const maxW = Math.min(640, Math.round(window.innerWidth * 0.85));
    ui.evidenceWidth = Math.max(340, Math.min(maxW, Math.round(startW + (startX - e.clientX))));
    drawer.style.width = `${ui.evidenceWidth}px`;
  });

  const endDrag = () => {
    if (!dragging) return;
    dragging = false;
    handle.classList.remove("is-active");
    shell.classList.remove("is-dragging");
    shell.style.setProperty("--drawer-w", `${ui.evidenceWidth}px`);
    if (drawer.dataset.drawerMode !== "takeover") drawer.style.width = "";
  };
  handle.addEventListener("pointerup", endDrag);
  handle.addEventListener("pointercancel", endDrag);

  handle.addEventListener("keydown", (e) => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    const dir = e.key === "ArrowLeft" ? 1 : -1;
    if (drawer.dataset.drawerMode === "takeover") {
      const split = $("liveSplit");
      const splitW = split ? split.getBoundingClientRect().width : window.innerWidth;
      const cur = ui.takeoverWidth || Math.round(splitW * 0.45);
      ui.takeoverWidth = Math.max(340, Math.min(Math.round(splitW - 420), cur + dir * 24));
      applyTakeoverWidth();
    } else {
      ui.evidenceWidth = Math.max(340, Math.min(640, ui.evidenceWidth + dir * 24));
      syncDrawerLayout();
    }
  });
}

function syncShellStage() {
  const hasWs = Boolean(state.current_workspace);
  const aiReady = isAiReady();
  const prepDone = hasWs && aiReady;
  const running = Boolean(state.audio && state.audio.running);
  const hasContent = hasSessionContent();

  if (ui.reviewMode) ui.stage = "review";
  else if (ui.stage !== "prep" && ui.stage !== "live") ui.stage = (running || hasContent) ? "live" : "prep";

  const stage = ui.stage;
  const chkSvg = '<svg class="i" aria-hidden="true"><use href="#i-check"/></svg>';

  const lanePrep = $("lanePrep"), laneLive = $("laneLive"), laneReview = $("laneReview");
  if (lanePrep) {
    const isCur = stage === "prep";
    lanePrep.setAttribute("aria-current", isCur ? "step" : "false");
    lanePrep.classList.toggle("is-done", !isCur && prepDone);
    const num = $("lanePrepNum");
    if (num) num.innerHTML = (!isCur && prepDone) ? chkSvg : "1";
  }
  if (laneLive) {
    const isCur = stage === "live";
    laneLive.setAttribute("aria-current", isCur ? "step" : "false");
    laneLive.classList.toggle("is-done", stage === "review" && hasContent);
    const num = $("laneLiveNum");
    if (num) num.innerHTML = (stage === "review" && hasContent) ? chkSvg : "2";
    const dot = $("laneLiveDot");
    if (dot) dot.hidden = !running;
  }
  if (laneReview) {
    laneReview.setAttribute("aria-current", stage === "review" ? "step" : "false");
  }

  const histCnt = Number(state.archive_count || 0);
  const railDot = $("railHistCnt");
  if (railDot) {
    railDot.hidden = histCnt <= 0;
    railDot.textContent = String(histCnt);
  }

  const showPrep = stage === "prep";
  const showLive = stage === "live";
  const showReview = stage === "review";

  if ($("viewOnboard")) $("viewOnboard").hidden = !(showPrep && !prepDone);
  if ($("viewReady")) $("viewReady").hidden = !(showPrep && prepDone);
  if ($("viewLive")) $("viewLive").hidden = !showLive;
  if ($("reviewWorkbench")) $("reviewWorkbench").hidden = !showReview;

  // Contextual topbar tools: never show recording audit strip outside live views
  if ($("btnAuditToggle")) $("btnAuditToggle").hidden = !showLive;
  if ($("btnDrawerToggle")) $("btnDrawerToggle").hidden = showPrep;
  if ($("tbToolSep")) $("tbToolSep").hidden = showPrep;

  const auditWrap = $("auditWrap");
  if (auditWrap) {
    auditWrap.classList.toggle("is-suppressed", !showLive);
    if (!showLive) {
      auditWrap.classList.remove("is-open");
      auditWrap.setAttribute("aria-hidden", "true");
      if ($("btnAuditToggle")) $("btnAuditToggle").setAttribute("aria-pressed", "false");
    } else {
      setAuditOpen(ui.auditStripOpen);
    }
  }

  if (showPrep && ui.evidenceOpen) closeEvidenceDrawer();
  else syncDrawerLayout();

  syncPreMeetingViews(hasWs, aiReady);
}

function setAppStage(nextStage) {
  if (nextStage === "review") {
    enterReviewMode();
    return;
  }
  if (isReviewMode()) {
    ui.stage = nextStage === "live" ? "live" : "prep";
    exitReviewMode();
  } else {
    ui.stage = nextStage === "live" ? "live" : "prep";
    syncShellStage();
  }
  if (ui.stage === "live") {
    requestAnimationFrame(() => {
      if ($("liveColLeft")) $("liveColLeft").scrollTop = 0;
      if ($("liveColRight")) $("liveColRight").scrollTop = 0;
    });
  }
}

function openMcpSettings() {
  openSettingsModal("ai", "mcpSettingsCard");
}

function startMeetingFromPrep() {
  setAppStage("live");
  if (!(state.audio && state.audio.running)) {
    toggleAudio();
  }
}

function enterOfflineTrial() {
  setAppStage("live");
  openEvidenceDrawer("transcript");
  const inp = $("manualText");
  if (inp) {
    setTimeout(() => inp.focus(), 50);
  }
  if (!state.current_workspace) {
    showToast("可先选一个本地项目目录，再输入一句话体验代码核对");
  }
}

function toggleLaunchSim() {
  const box = $("launchSim");
  const btn = $("btnLaunchSimToggle");
  if (!box || !btn) return;
  const nextOpen = box.hidden;
  box.hidden = !nextOpen;
  btn.setAttribute("aria-expanded", String(nextOpen));
  if (nextOpen) {
    const inp = $("readySimInput");
    if (inp) inp.focus();
  }
}

async function sendReadySim() {
  const inp = $("readySimInput");
  if (!inp) return;
  const text = inp.value.trim();
  if (!text) return inp.focus();
  try {
    await api("/api/transcript/manual", {
      method: "POST",
      body: JSON.stringify({ speaker: "对方发言", text }),
    });
    inp.value = "";
    const box = $("launchSim");
    const btn = $("btnLaunchSimToggle");
    if (box) box.hidden = true;
    if (btn) btn.setAttribute("aria-expanded", "false");
    setAppStage("live");
    showToast("已发送试跑发言，正在对照代码分析…");
  } catch (e) {
    showToast(e.message, "err");
  }
}

function toggleHealthDetail() {
  const detail = $("healthDetail");
  const btn = $("btnHealthToggle");
  const lbl = $("healthToggleLbl");
  if (!detail || !btn) return;
  const nextOpen = detail.hidden;
  detail.hidden = !nextOpen;
  btn.setAttribute("aria-expanded", String(nextOpen));
  if (lbl) lbl.textContent = nextOpen ? "收起环境详情" : "展开检查音频与环境";
}

/* ───────── Global Render ───────── */
function renderAll() {
  if ($("workspaceInput")) $("workspaceInput").value = state.current_workspace || "";
  if (!ui.stageAutoInit) {
    ui.stageAutoInit = true;
    ui.stage = ((state.audio && state.audio.running) || hasSessionContent()) ? "live" : "prep";
  }
  renderWorkspace();
  renderDevices();
  if (state.settings) {
    $("selAsrEngine").value = state.settings.asr_engine || "sherpa-onnx";
    $("selLocalModel").value = state.settings.local_model || "sensevoice";
    $("chkMirror").checked = state.settings.use_hf_mirror !== false;
    $("chkAutoTrigger").checked = state.settings.auto_trigger_enabled !== false;
    toggleLocalModelVisibility();
  }
  syncChannelTiles();
  renderAudioButton();
  renderAsrStatus();
  renderAgentStatus();
  renderAiSettingsTab();
  renderProfile();
  renderTranscript();
  renderAnalysis();
  if (isReviewMode()) onReviewAnalysisUpdated({ source: "user_edit" });
  renderPatchSummary();
  renderPipeline();
  renderAppMeta();
  syncShellStage();
}

function exitCompactAndUnpin() {
  const api = (window.pywebview && window.pywebview.api) ? window.pywebview.api : null;
  if (winFlags.compact) {
    if (api && typeof api.set_compact_mode === "function") {
      Promise.resolve(api.set_compact_mode(false)).then((st) => applyWindowFlagsUi(st)).catch(() => {});
    } else {
      applyWindowFlagsUi({ compact: false });
    }
  }
  if (winFlags.on_top) {
    if (api && typeof api.set_on_top === "function") {
      Promise.resolve(api.set_on_top(false)).then((st) => applyWindowFlagsUi(st)).catch(() => {});
    } else {
      applyWindowFlagsUi({ on_top: false });
    }
  }
}

/* Wire acyclic cross-module hooks before any init runs */
registerHooks({
  renderAll,
  renderPipeline,
  renderAgentStatus,
  renderAppMeta,
  renderPrdBody,
  renderMarkdown,
  renderTranscript,
  renderAnalysis,
  chipsHtml,
  entryRefChipsHtml,
  refreshGuide,
  syncRolePickerUI,
  syncConflictOverflow,
  setCompactTab,
  maybePromptSessionEnd,
  openAgentModal,
  openSettingsModal,
  enterReviewMode,
  exitReviewMode,
  onReviewAnalysisUpdated,
  exitCompactAndUnpin,
  syncShellStage,
  applyTheme,
  invalidateAudioThemeCache,
  openEvidenceDrawer,
  closeEvidenceDrawer,
  syncAuditStrip,
});

/* ───────── WebSocket Event Dispatch Table ───────── */
const wsHandlers = {
  audio_level(msg) {
    const pct = Math.max(0, Math.min(100, msg.level || 0));
    vpSetLevel(msg.channel, pct);
    updateCapsuleWave(msg.channel, pct);
    const label = `${Math.round(pct)}% · ${pctToDb(pct)}`;
    if (msg.channel === "loopback") {
      if ($("valLoopback")) $("valLoopback").textContent = label;
      if ($("modalValLoop")) $("modalValLoop").textContent = `${Math.round(pct)}%`;
      if ($("meterLoopback")) $("meterLoopback").style.width = pct + "%";
      if ($("readyLoopBar")) $("readyLoopBar").style.width = pct + "%";
      if ($("readyLoopLbl")) $("readyLoopLbl").textContent = `${Math.round(pct)}%`;
    } else if (msg.channel === "mic") {
      if ($("valMic")) $("valMic").textContent = label;
      if ($("modalValMic")) $("modalValMic").textContent = `${Math.round(pct)}%`;
      if ($("meterMic")) $("meterMic").style.width = pct + "%";
      if ($("readyMicBar")) $("readyMicBar").style.width = pct + "%";
      if ($("readyMicLbl")) $("readyMicLbl").textContent = `${Math.round(pct)}%`;
    }
  },
  transcript_entry(msg) {
    state.transcript.push(msg.entry);
    if (ui.stage === "prep") setAppStage("live");
    appendTranscriptEntry(msg.entry);
  },
  analysis_updated(msg) {
    clearTimeout(ui.pendingFlipTimer);
    state.analysis = msg.analysis;
    const isFast = msg.stage === "fast";
    const isSettled = Boolean(msg.settled);
    const isUserEdit = msg.source === "user_edit";
    markFresh();
    renderAnalysis({ flashLede: !isFast && !isSettled && !isUserEdit, flip: !isFast && !isUserEdit, syncLinks: !isFast && !isUserEdit });
    onReviewAnalysisUpdated(msg);
    if (isFast) {
      showToast("快检已给出初步预警，后台正在深度核验代码行号…");
    } else if (!isSettled && !isUserEdit) {
      showToast(`${agentLabel()} 已更新需求分析`);
    }
  },
  prd_updated(msg) {
    state.prd_markdown = msg.prd_markdown;
    if ($("prdDrawer").classList.contains("open")) renderPrdBody();
    if (isReviewMode()) renderReviewPrd();
    renderPipeline();
  },
  agent_status(msg) {
    state.agent_status = msg.agent_status;
    if (msg.ai_runner) state.ai_runner = msg.ai_runner;
    renderAgentStatus();
    if ($("launchModal").classList.contains("open")) renderAiLogsAndBanner();
  },
  ai_config_updated(msg) {
    if (msg.settings) state.settings = { ...(state.settings || {}), ...msg.settings };
    if (msg.ai_runner) state.ai_runner = msg.ai_runner;
    if (msg.agent_status) state.agent_status = msg.agent_status;
    if (msg.hotkey) state.hotkey = msg.hotkey;
    renderAgentStatus();
    renderAiSettingsTab();
    if ($("launchModal").classList.contains("open")) renderAiModalData(false);
  },
  ai_error(msg) {
    if (msg.message) showToast(msg.message, "err");
  },
  quick_meeting_event(msg) {
    if (msg.message) showToast(msg.message, msg.action === "error" || msg.action === "need_workspace" ? "err" : "");
    if (msg.action === "need_workspace") openSettingsModal("ws");
    if (msg.action === "stopped") maybePromptSessionEnd();
  },
  archives_updated(msg) {
    state.archive_count = Number(msg.archive_count || 0);
    if ($("archTabCount")) $("archTabCount").textContent = String(state.archive_count);
    if (msg.memory_ledger) {
      state.memory_ledger = msg.memory_ledger;
      renderMemoryLedgerMeta();
    }
    syncShellStage();
  },
  memory_ledger_updated(msg) {
    if (msg.memory_ledger) {
      state.memory_ledger = msg.memory_ledger;
      renderMemoryLedgerMeta();
    }
  },
  mcp_config_updated(msg) {
    if (msg.mcp) state.mcp = msg.mcp;
    if (msg.settings) state.settings = { ...(state.settings || {}), ...msg.settings };
    renderMcpSettingsCard();
  },
  update_status(msg) {
    if (msg.update) applyUpdateStatus(msg.update);
  },
  asr_status(msg) {
    state.asr = msg.asr;
    renderAsrStatus();
  },
  profile_updated(msg) {
    state.my_profile = msg.my_profile;
    if (msg.settings) state.settings = { ...(state.settings || {}), ...msg.settings };
    if (msg.hotwords) { state.hotwords = msg.hotwords; renderWorkspaceMeta(); }
    if (msg.ai_runner) state.ai_runner = msg.ai_runner;
    if (msg.hotkey) state.hotkey = msg.hotkey;
    if (msg.telemetry) state.telemetry = msg.telemetry;
    renderProfile();
    renderAiSettingsTab();
  },
  hotwords_updated(msg) {
    state.hotwords = msg.hotwords;
    renderWorkspaceMeta();
  },
  repo_map_updated(msg) {
    if (msg.repo_map) state.repo_map = msg.repo_map;
    if (msg.hotwords) state.hotwords = msg.hotwords;
    if (Array.isArray(msg.linked_repos)) state.linked_repos = msg.linked_repos;
    renderWorkspaceMeta();
  },
  audio_status(msg) {
    state.audio = msg.audio;
    if (msg.audio && msg.audio.running) {
      if (typeof msg.audio.loopback_enabled === "boolean") $("chkLoopback").checked = msg.audio.loopback_enabled;
      if (typeof msg.audio.mic_enabled === "boolean") $("chkMic").checked = msg.audio.mic_enabled;
      syncChannelTiles();
      if (ui.stage === "prep") setAppStage("live");
    }
    renderAudioButton();
    renderAsrStatus();
  },
  workspace_changed(msg) {
    mergeState(msg.state);
    ui.stageAutoInit = false;
    vpReset();
    primeSeen();
    renderAll();
  },
  trigger_sent(msg) {
    const connected = !!(state.agent_status && state.agent_status.connected);
    const isManual = msg.trigger && msg.trigger.reason === "manual_button";
    if (connected) {
      showToast(`已通知 ${agentLabel()} 分析最新发言`);
    } else if (isManual) {
      showToast("尚未接入 AI 助手，请先点击「AI 助手 · 接入」");
    }
  },
};

/* ───────── Event Delegation ───────── */
function initGlobalEvents() {
  $("reqSeg").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-filter]");
    if (b) setReqFilter(b.dataset.filter);
  });

  $("prdSeg").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-prd-view]");
    if (!b) return;
    ui.prdView = b.dataset.prdView;
    $("prdSeg").querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    positionSegThumb($("prdSeg"), true);
    renderPrdBody();
  });

  $("settingsSeg").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-stab]");
    if (b) switchSettingsTab(b.dataset.stab, true);
  });

  $("aiEngineSeg").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-aitab]");
    if (b) switchAiModalTab(b.dataset.aitab, true);
  });

  $("sessionSeg").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-sstab]");
    if (b) switchSessionTab(b.dataset.sstab, true);
  });

  if ($("evidenceTabs")) {
    $("evidenceTabs").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-etab]");
      if (!b) return;
      const tab = b.dataset.etab;
      if (tab === "history") {
        openHistoryRefModal(ui.activeHistoryId || "");
      } else {
        openEvidenceDrawer(tab);
      }
    });
  }

  document.addEventListener("click", (e) => {
    const jmp = e.target.closest("[data-jump]");
    if (jmp) {
      const target = document.querySelector(jmp.dataset.jump);
      if (!target) return;
      if (ui.evidenceOpen && $("liveColRight") && $("liveColRight").contains(target) && drawerMode() === "takeover") {
        closeEvidenceDrawer();
      }
      if (target.id === "secRejected" && !ui.rejectedExpanded) toggleRejectedSection();
      requestAnimationFrame(() => target.scrollIntoView({ behavior: "smooth", block: "start" }));
      return;
    }
    const q = e.target.closest("[data-toggle-q]");
    if (q) return toggleQuestion(q.dataset.toggleQ, q);
    const j = e.target.closest("[data-jump-eid]");
    if (j) return focusTranscriptEntry(j.dataset.jumpEid);
    const pf = e.target.closest("[data-preview-file]");
    if (pf) return openCodePreview(pf.dataset.previewFile);
    const ideBtn = e.target.closest("[data-open-ide]");
    if (ideBtn) return openFileInIde(ideBtn.dataset.openIde);
    const copyCardBtn = e.target.closest("[data-copy-card]");
    if (copyCardBtn) {
      const [cat, ...rest] = String(copyCardBtn.dataset.copyCard || "").split(":");
      if (cat && rest.length) return copyCardForChat(cat, rest.join(":"));
    }
    const hwAdd = e.target.closest("[data-add-hotword]");
    if (hwAdd) return appendCandidateHotword(hwAdd.dataset.addHotword);
    const hwMute = e.target.closest("[data-mute-hotword]");
    if (hwMute) return muteAutoHotword(hwMute.dataset.muteHotword);
    const hwUnmute = e.target.closest("[data-unmute-hotword]");
    if (hwUnmute) return unmuteAutoHotword(hwUnmute.dataset.unmuteHotword);
    const lrRename = e.target.closest("[data-lr-rename]");
    if (lrRename) return renameLinkedRepo(lrRename.dataset.lrRename);
    const lrRemove = e.target.closest("[data-lr-remove]");
    if (lrRemove) return removeLinkedRepo(lrRemove.dataset.lrRemove);
    const histRef = e.target.closest("[data-open-history-ref]");
    if (histRef) return openHistoryRefModal(histRef.dataset.openHistoryRef);
    const mcpInst = e.target.closest("[data-mcp-install]");
    if (mcpInst) return installMcpClientAction(mcpInst.dataset.mcpInstall);
    const mcpUninst = e.target.closest("[data-mcp-uninstall]");
    if (mcpUninst) return uninstallMcpClientAction(mcpUninst.dataset.mcpUninstall);
    const mcpRev = e.target.closest("[data-mcp-reveal]");
    if (mcpRev) return revealMcpClientAction(mcpRev.dataset.mcpReveal);
    const mcpPrompt = e.target.closest("[data-mcp-prompt]");
    if (mcpPrompt) return copyMcpQuickPrompt(mcpPrompt.dataset.mcpPrompt);
    const ctBtn = e.target.closest("#compactTabs button[data-ctab]");
    if (ctBtn) return setCompactTab(ctBtn.dataset.ctab);
    const c = e.target.closest("[data-copy]");
    if (c) return writeClipboard(c.dataset.copy).then(() => showToast("已复制路径：" + c.dataset.copy));
    const ar = e.target.closest("[data-arch-restore]");
    if (ar) return restoreArchiveItem(ar.dataset.archRestore);
    const ad = e.target.closest("[data-arch-del]");
    if (ad) return deleteArchiveItem(ad.dataset.archDel);
    const cli = e.target.closest("[data-cli-id]");
    if (cli) { selectCliProvider(cli.dataset.cliId); return; }
    const hp = e.target.closest("[data-help]");
    if (hp) { toggleHelpPop(hp.dataset.help, hp); return; }
    if (isHelpPopOpen() && !e.target.closest("#helpPop")) closeHelpPop(false);
    const a = e.target.closest("[data-agent]");
    if (a) { selectAgentGuide(a.dataset.agent); }
  });

  document.addEventListener("change", (e) => {
    const lrToggle = e.target.closest("input[data-lr-toggle]");
    if (lrToggle) return toggleLinkedRepo(lrToggle.dataset.lrToggle, lrToggle.checked);
  });

  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      if ($("cmdModal") && $("cmdModal").classList.contains("is-open")) closeCmdPalette();
      else openCmdPalette();
      return;
    }
    if (e.key !== "Escape") return;
    if ($("cmdModal") && $("cmdModal").classList.contains("is-open")) return closeCmdPalette();
    if (isHelpPopOpen()) return closeHelpPop(true);
    if ($("rolePicker") && $("rolePicker").classList.contains("is-open")) return closeRolePicker(true);
    if ($("sessionEndModal").classList.contains("open")) return closeSessionEndModal();
    if ($("launchModal").classList.contains("open")) return closeLaunchModal();
    if ($("settingsModal").classList.contains("open")) return closeSettingsModal();
    if ($("prdDrawer") && $("prdDrawer").classList.contains("open")) return closePrdDrawer();
    if (ui.evidenceOpen) return closeEvidenceDrawer();
  });

  window.addEventListener("resize", () => syncDrawerLayout(), { passive: true });
}

function applyWindowFlagsUi(flags) {
  if (!flags || typeof flags !== "object") return;
  if (typeof flags.desktop === "boolean") {
    winFlags.desktop = flags.desktop;
    document.documentElement.classList.toggle("is-desktop", flags.desktop);
  }
  if (typeof flags.maximized === "boolean") {
    winFlags.maximized = flags.maximized;
    if (window.__hpSetMaximized) window.__hpSetMaximized(flags.maximized);
  }
  if (typeof flags.on_top === "boolean") {
    winFlags.on_top = flags.on_top;
    const btnPin = $("btnPinTop");
    if (btnPin) {
      btnPin.classList.toggle("is-active", flags.on_top);
      btnPin.setAttribute("aria-pressed", String(flags.on_top));
      btnPin.title = flags.on_top ? "取消窗口置顶" : "切换窗口置顶";
    }
  }
  if (typeof flags.compact === "boolean") {
    winFlags.compact = flags.compact;
    document.documentElement.classList.toggle("is-compact", flags.compact);
    const btnCmp = $("btnCompactMode");
    if (btnCmp) {
      btnCmp.classList.toggle("is-active", flags.compact);
      btnCmp.setAttribute("aria-pressed", String(flags.compact));
      btnCmp.title = flags.compact ? "退出贴边伴随模式" : "切换贴边伴随模式（窄屏单栏）";
    }
    if (flags.compact && ui.stage === "prep") {
      setAppStage("live");
    }
    renderCompactTabs();
    syncDrawerLayout();
  }
}

window.__hpSetWindowFlags = (flags) => applyWindowFlagsUi(flags);

function toggleCompactMode() {
  const api = (window.pywebview && window.pywebview.api) ? window.pywebview.api : null;
  if (api && typeof api.toggle_compact_mode === "function") {
    Promise.resolve(api.toggle_compact_mode()).then((st) => applyWindowFlagsUi(st)).catch(() => {});
    return;
  }
  applyWindowFlagsUi({ compact: !winFlags.compact });
}

function togglePinTop() {
  const api = (window.pywebview && window.pywebview.api) ? window.pywebview.api : null;
  if (api && typeof api.toggle_on_top === "function") {
    Promise.resolve(api.toggle_on_top()).then((st) => applyWindowFlagsUi(st)).catch(() => {});
  }
}

function initDesktopTitlebar() {
  const tb = $("appTitlebar");
  const btnMin = $("btnWinMin");
  const btnMax = $("btnWinMax");
  const btnClose = $("btnWinClose");
  const getApi = () => (window.pywebview && window.pywebview.api) ? window.pywebview.api : null;

  window.__hpSetMaximized = (isMax) => {
    const flag = Boolean(isMax);
    document.documentElement.classList.toggle("is-maximized", flag);
    if (btnMax) {
      const lbl = flag ? "向下还原" : "最大化";
      btnMax.setAttribute("aria-label", lbl);
      btnMax.title = lbl;
    }
    requestAnimationFrame(() => alignMiniIslandUnderRail());
  };

  const syncFromHost = () => {
    const api = getApi();
    if (!api || typeof api.get_state !== "function") return;
    Promise.resolve(api.get_state()).then((st) => {
      if (st) applyWindowFlagsUi(st);
    }).catch(() => {});
  };
  window.addEventListener("pywebviewready", syncFromHost, { once: true });
  syncFromHost();

  if (btnMin) btnMin.addEventListener("click", () => { const a = getApi(); if (a && a.minimize) a.minimize(); });
  if (btnMax) btnMax.addEventListener("click", () => { const a = getApi(); if (a && a.toggle_maximize) a.toggle_maximize(); });
  if (btnClose) btnClose.addEventListener("click", () => { const a = getApi(); if (a && a.close) a.close(); });

  const INTERACTIVE = "button, a, input, select, textarea, [role='button'], .stage-lane, .pipe-rail, .win-ctls";
  if (tb) {
    let dragStart = null;
    const clearDrag = () => { dragStart = null; };
    tb.addEventListener("mousedown", (e) => {
      if (!document.documentElement.classList.contains("is-desktop")) return;
      if (e.button !== 0 || e.detail !== 1) return;
      if (e.target.closest(INTERACTIVE)) return;
      dragStart = { x: e.clientX, y: e.clientY, w: Math.max(1, window.innerWidth) };
    });
    window.addEventListener("mousemove", (e) => {
      if (!dragStart) return;
      if ((e.buttons & 1) === 0) { clearDrag(); return; }
      if (Math.hypot(e.clientX - dragStart.x, e.clientY - dragStart.y) < 4) return;
      const relX = dragStart.x / dragStart.w;
      clearDrag();
      const a = getApi();
      if (a && a.start_drag) a.start_drag(relX);
    }, { passive: true });
    window.addEventListener("mouseup", clearDrag, { passive: true });
    window.addEventListener("blur", clearDrag);

    tb.addEventListener("dblclick", (e) => {
      if (!document.documentElement.classList.contains("is-desktop")) return;
      if (e.target.closest(INTERACTIVE)) return;
      clearDrag();
      const a = getApi();
      if (a && a.toggle_maximize) a.toggle_maximize();
    });
  }

  // 8-direction edge/corner resize handles using host Cursor.Position (DPI-safe)
  document.querySelectorAll(".win-rz").forEach((el) => {
    let activeDir = "";
    let rafPending = false;
    el.addEventListener("pointerdown", (e) => {
      if (e.button !== 0 || document.documentElement.classList.contains("is-maximized")) return;
      const a = getApi();
      if (!a || !a.begin_resize) return;
      activeDir = el.dataset.dir || "";
      if (!activeDir) return;
      e.preventDefault();
      try { el.setPointerCapture(e.pointerId); } catch (_) {}
      a.begin_resize();
    });
    el.addEventListener("pointermove", () => {
      if (!activeDir || rafPending) return;
      rafPending = true;
      requestAnimationFrame(() => {
        rafPending = false;
        const a = getApi();
        if (activeDir && a && a.step_resize) a.step_resize(activeDir);
      });
    });
    const finish = (e) => {
      if (!activeDir) return;
      activeDir = "";
      try { el.releasePointerCapture(e.pointerId); } catch (_) {}
      const a = getApi();
      if (a && a.end_resize) a.end_resize();
    };
    el.addEventListener("pointerup", finish);
    el.addEventListener("pointercancel", finish);
  });
}

/* Expose callbacks invoked by HTML inline event attributes & desktop shell */
Object.assign(window, {
  addLinkedRepo,
  applyTheme,
  autoCreateAntigravity,
  browseLinkedRepoFolder,
  browseWorkspace,
  cancelEditReviewSummary,
  clearMcpToken,
  clearSavedApiKey,
  clearSession,
  clearWorkspaceHotwords,
  closeCmdPalette,
  closeCodePreview,
  closeEvidenceDrawer,
  closeHelpPop,
  closeHistoryRefModal,
  closeLaunchModal,
  closePrdDrawer,
  closeSessionEndModal,
  closeSettingsModal,
  copyAiDevContext,
  copyCodePreviewPath,
  copyCodePreviewText,
  copyMcpClaudeCmd,
  copyMcpPlainField,
  copyMcpQuickPrompt,
  copyMcpUniversalJson,
  copyPrd,
  copyText,
  disconnectManagedAi,
  dismissUpdateBanner,
  dockScope,
  enterOfflineTrial,
  enterReviewMode,
  exitReviewMode,
  exportPrd,
  focusListenButton,
  generateMcpToken,
  handleDeleteSessionClick,
  loadArchivesList,
  manualCheckForUpdates,
  onApiPresetChange,
  onPreferredIdeChange,
  openAgentModal,
  openCmdPalette,
  openCodePreviewInIde,
  openEvidenceDrawer,
  openHistoryRefModal,
  openMcpSettings,
  openPrdDrawer,
  openReviewFromStopModal,
  openSessionEndModal,
  openSettingsModal,
  openUpdateRelease,
  quickConnectAi,
  rebuildMemoryLedger,
  refreshAiStatus,
  refreshDevices,
  refreshMcpClients,
  refreshRepoMap,
  renderPatchSummary,
  resetTelemetryId,
  saveAiQuickSettings,
  saveAndConnectApi,
  saveAndConnectCli,
  saveAsrSettings,
  saveAutoTrigger,
  saveIdeSettings,
  saveMemoryLedgerSetting,
  saveProfile,
  savePromptOnStop,
  saveReviewSummary,
  saveTelemetrySetting,
  saveWorkspaceHotwords,
  scrollTranscriptToEnd,
  selectWorkspaceFromInput,
  sendManual,
  sendReadySim,
  setAppStage,
  setMcpInstallTransport,
  setMcpManualTemplate,
  setMcpTransportMode,
  startEditReviewSummary,
  startMeetingFromPrep,
  stepCodePreview,
  stepHelpPop,
  submitSessionAction,
  testApiConn,
  toggleAuditStrip,
  toggleAudio,
  toggleAutoConnectFromModal,
  toggleCapMic,
  toggleChannel,
  toggleCompactMode,
  toggleConflictExpand,
  toggleEvidenceDrawer,
  toggleHealthDetail,
  toggleLaunchSim,
  toggleLiveSummary,
  toggleMcpEnabled,
  togglePinTop,
  toggleRejectedSection,
  toggleReviewMode,
  toggleTheme,
  triggerAnalysis,
});

/* ───────── Bootstrap ───────── */
initTheme();
initDesktopTitlebar();
initGlobalEvents();
initCmdPalette();
initDrawerResize();
initHelpPopoverListeners();
initTranscriptListeners();
initAnalysisListeners();
vpInit();
initDynamicIslandDock();
initAkWave();
initRolePicker();
initPipeIsland();
initSegmentedControls();
initReviewWorkbench();

loadInitialState(() => {
  primeSeen();
  renderAll();
});
connectWS(wsHandlers);
setTimeout(() => checkForUpdates({ force: false, silent: true }), 2500);
setInterval(() => checkForUpdates({ force: false, silent: true }), 6 * 3600 * 1000);
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") maybeRecheckUpdatesOnFocus();
});
