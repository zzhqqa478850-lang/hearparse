/* HearParse · Application Entrypoint, Event Delegation, WebSocket Dispatch & Desktop Shell Bridge */
import {
  $, agentLabel, initSegmentedControls, mergeState, pctToDb,
  positionSegThumb, registerHooks, showToast, state, ui, winFlags, writeClipboard,
} from "./store.js";
import { connectWS, loadInitialState } from "./api.js";
import {
  alignMiniIslandUnderRail, dockScope, focusListenButton, initAkWave,
  initDynamicIslandDock, initPipeIsland, refreshDevices, renderAsrStatus,
  renderAudioButton, renderDevices, renderPatchSummary, renderPipeline,
  saveAsrSettings, saveAutoTrigger, syncChannelTiles, toggleAudio,
  toggleChannel, toggleLocalModelVisibility, vpInit, vpReset, vpSetLevel,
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
  addLinkedRepo, appendCandidateHotword, autoCreateAntigravity,
  browseLinkedRepoFolder, browseWorkspace,
  checkForUpdates, clearMcpToken, clearSavedApiKey, clearSession, clearWorkspaceHotwords,
  closeHelpPop, closeHistoryRefModal, closeLaunchModal, closePrdDrawer, closeSessionEndModal,
  closeSettingsModal, copyMcpClaudeCmd, copyMcpPlainField, copyMcpQuickPrompt, copyMcpUniversalJson, copyPrd, copyText,
  deleteArchiveItem, disconnectManagedAi, dismissUpdateBanner, exportPrd,
  generateMcpToken, handleDeleteSessionClick, initHelpPopoverListeners, installMcpClientAction, isHelpPopOpen,
  loadArchivesList, maybePromptSessionEnd, muteAutoHotword, onApiPresetChange,
  onPreferredIdeChange, openAgentModal, openHistoryRefModal, openPrdDrawer, openReviewFromStopModal,
  openSessionEndModal, openSettingsModal, quickConnectAi,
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

/* ───────── Global Render ───────── */
function renderAll() {
  $("workspaceInput").value = state.current_workspace || "";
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
});

/* ───────── WebSocket Event Dispatch Table ───────── */
const wsHandlers = {
  audio_level(msg) {
    const pct = Math.max(0, Math.min(100, msg.level || 0));
    vpSetLevel(msg.channel, pct);
    const label = `${Math.round(pct)}% · ${pctToDb(pct)}`;
    if (msg.channel === "loopback") {
      $("valLoopback").textContent = label;
      $("modalValLoop").textContent = `${Math.round(pct)}%`;
      $("meterLoopback").style.width = pct + "%";
    } else if (msg.channel === "mic") {
      $("valMic").textContent = label;
      $("modalValMic").textContent = `${Math.round(pct)}%`;
      $("meterMic").style.width = pct + "%";
    }
  },
  transcript_entry(msg) {
    state.transcript.push(msg.entry);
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
    }
    renderAudioButton();
    renderAsrStatus();
  },
  workspace_changed(msg) {
    mergeState(msg.state);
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

  document.addEventListener("click", (e) => {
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
    if (e.key !== "Escape") return;
    if (isHelpPopOpen()) return closeHelpPop(true);
    if ($("rolePicker") && $("rolePicker").classList.contains("is-open")) return closeRolePicker(true);
    if ($("historyRefModal") && $("historyRefModal").classList.contains("open")) return closeHistoryRefModal();
    if ($("sessionEndModal").classList.contains("open")) return closeSessionEndModal();
    if ($("launchModal").classList.contains("open")) return closeLaunchModal();
    if ($("settingsModal").classList.contains("open")) return closeSettingsModal();
    if ($("codeDrawer").classList.contains("open")) return closeCodePreview();
    if ($("prdDrawer").classList.contains("open")) return closePrdDrawer();
  });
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
    renderCompactTabs();
    if (!flags.compact) {
      requestAnimationFrame(() => {
        alignMiniIslandUnderRail();
        positionSegThumb($("reqSeg"), false);
        syncConflictOverflow();
      });
    } else if (ui.compactTab === "reqs") {
      requestAnimationFrame(() => positionSegThumb($("reqSeg"), false));
    }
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

  const INTERACTIVE = "button, a, input, select, textarea, [role='button'], .pipe-rail, .win-ctls";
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
  autoCreateAntigravity,
  browseLinkedRepoFolder,
  browseWorkspace,
  cancelEditReviewSummary,
  clearMcpToken,
  clearSavedApiKey,
  clearSession,
  clearWorkspaceHotwords,
  closeCodePreview,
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
  enterReviewMode,
  exitReviewMode,
  exportPrd,
  focusListenButton,
  generateMcpToken,
  handleDeleteSessionClick,
  loadArchivesList,
  onApiPresetChange,
  onPreferredIdeChange,
  openAgentModal,
  openCodePreviewInIde,
  openPrdDrawer,
  openReviewFromStopModal,
  openSessionEndModal,
  openSettingsModal,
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
  setMcpInstallTransport,
  setMcpManualTemplate,
  setMcpTransportMode,
  startEditReviewSummary,
  stepCodePreview,
  stepHelpPop,
  submitSessionAction,
  testApiConn,
  toggleAudio,
  toggleAutoConnectFromModal,
  toggleChannel,
  toggleCompactMode,
  toggleConflictExpand,
  toggleMcpEnabled,
  togglePinTop,
  toggleRejectedSection,
  toggleReviewMode,
  triggerAnalysis,
});

/* ───────── Bootstrap ───────── */
initDesktopTitlebar();
initGlobalEvents();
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
setTimeout(checkForUpdates, 2500);
