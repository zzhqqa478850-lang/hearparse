/* HearParse · Live Dual-Channel Transcript Stream & Role Picker */
import { $, buildLinkMaps, escapeHtml, formatOffsetMmss, hooks, isCompactViewport, pad2, reducedMotion, showToast, state, ui } from "./store.js";
import { api } from "./api.js";

export function focusTranscriptEntry(entryId) {
  hooks.openEvidenceDrawer("transcript", { focusEntryId: entryId });
  requestAnimationFrame(() => {
    const list = $("transcriptList");
    if (!list) return;
    const row = list.querySelector(`.tx-row[data-eid="${CSS.escape(String(entryId))}"]`);
    if (!row) {
      showToast(`未在当前转写列表中找到原话 #${entryId}`);
      return;
    }
    row.scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth", block: "center" });
    row.classList.remove("is-ping");
    void row.offsetWidth;
    row.classList.add("is-ping");
  });
}

/* ───────── Module 01: Transcript ───────── */
function roleOf(e) {
  if (e.speaker_role === "me" || e.speaker_role === "other" || e.speaker_role === "note") return e.speaker_role;
  const isMe = Boolean(e.is_me) || e.speaker === "我" || String(e.speaker || "").endsWith("(我)");
  return isMe ? "me" : (e.speaker === "对方发言" || e.speaker === "飞书语音" ? "other" : "note");
}

function shortSpeaker(e, role) {
  const raw = String(e.speaker || "");
  if (role === "other" && (raw === "对方发言" || raw === "飞书语音")) return "对方";
  if (role === "note" && raw === "手动补充") return "补充";
  if (role === "me") return raw.replace(/\(我\)$/, "") || "我";
  return raw.slice(0, 6);
}

function txAvatarChar(label, role) {
  const s = String(label || "").trim();
  if (!s) return role === "me" ? "我" : "对";
  return Array.from(s)[0];
}

function sameTxGroup(a, b) {
  if (!a || !b) return false;
  const ra = roleOf(a), rb = roleOf(b);
  if (ra === "note" || rb === "note") return false;
  return ra === rb && shortSpeaker(a, ra) === shortSpeaker(b, rb);
}

function txRowHtml(e, enter, linkedQs, grp = "single", isNewTurn = false) {
  const role = roleOf(e);
  const who = shortSpeaker(e, role);
  const hasLink = linkedQs && linkedQs.length > 0;
  const linkHtml = hasLink
    ? `<span class="tx-link-tag">→ 关联追问 ${escapeHtml(linkedQs.map((x) => String(x).toUpperCase()).join(" / "))}</span>`
    : "";

  const mmss = formatOffsetMmss(e.offset_sec);
  const idTag = mmss ? `#${pad2(e.id)} · ${mmss}` : `#${pad2(e.id)}`;

  if (role === "note") {
    const cls = ["tx-row", "role-note", hasLink ? "is-linked" : "", enter ? "enter" : ""].filter(Boolean).join(" ");
    return `<article class="${cls}" data-eid="${escapeHtml(e.id)}" data-role="note" data-who="${escapeHtml(who)}">
      <div class="tx-note-pill">
        <span class="tx-note-tag">${escapeHtml(who)} · ${escapeHtml(e.ts)} · ${escapeHtml(idTag)}</span>
        <span class="tx-note-text">${escapeHtml(e.text)}</span>
      </div>
      ${linkHtml}
    </article>`;
  }

  const cls = [
    "tx-row",
    `role-${role}`,
    `grp-${grp}`,
    isNewTurn ? "grp-new" : "",
    hasLink ? "is-linked" : "",
    enter ? "enter" : ""
  ].filter(Boolean).join(" ");
  const av = txAvatarChar(who, role);
  const whoLabel = role === "other" && (who === "对方" || who === "飞书") ? "对方" : who;
  return `<article class="${cls}" data-eid="${escapeHtml(e.id)}" data-role="${escapeHtml(role)}" data-who="${escapeHtml(who)}">
    <div class="tx-turn-head">
      <span class="tx-who">${escapeHtml(whoLabel)}</span>
      <time>${escapeHtml(e.ts)}</time>
    </div>
    <div class="tx-line">
      <span class="tx-av" aria-hidden="true">${escapeHtml(av)}</span>
      <div class="tx-stack">
        <div class="tx-bubble">
          <p class="tx-text">${escapeHtml(e.text)}</p>
        </div>
        ${linkHtml}
      </div>
      <span class="tx-aside">
        <span class="tx-ts-hover">${escapeHtml(e.ts)}</span>
        <span>${escapeHtml(idTag)}</span>
      </span>
    </div>
  </article>`;
}

function guideHtml() {
  const hasWs = !!state.current_workspace;
  const ag = state.agent_status || {};
  const rd = (state.ai_runner && state.ai_runner.ready_default) || {};
  const running = !!(state.audio && state.audio.running);
  const aiConfigured = Boolean(ag.connected || rd.available);
  if (hasWs && aiConfigured) {
    const wsName = escapeHtml(state.workspace_name || state.current_workspace);
    const aiDesc = ag.connected ? escapeHtml(ag.agent_name || "AI 助手") : escapeHtml(rd.label || "默认 AI 助手");
    const title = running ? "正在实时收听，等待发言…" : "环境已就绪，随时开会";
    const body = running
      ? `已锁定工作区 <strong>${wsName}</strong> 并连接 <strong>${aiDesc}</strong>，识别到的双路语音会实时显示在此处。`
      : `工作区 <strong>${wsName}</strong> 与 <strong>${aiDesc}</strong> 已配置完成。点击上方主控按钮开始收听，或直接在下方输入模拟发言。`;
    return `<div class="guide-ready" id="guide">
      <div class="guide-ready-top">
        <span class="guide-ready-badge">${title}</span>
      </div>
      <p>${body}</p>
      <details>
        <summary>查看旁听说明</summary>
        <ol>
          <li>电脑播放的对方声音与本地麦克风会分通道实时转写（只读代码，不改动业务仓库）。</li>
          <li>右侧会并行更新待确认追问、代码冲突、已明确需求与已否决方案。</li>
          <li>点击任意文件名标签可在应用内只读预览源码，无需切出 IDE。</li>
        </ol>
      </details>
    </div>`;
  }
  const step = (n, done, title, sub, action) => `
    <li class="${done ? "done" : ""}">
      <span class="g-num">${done ? "✓" : "0" + n}</span>
      <span class="g-txt">${title}<small>${sub}</small></span>
      ${done ? `<span class="g-done">已完成</span>` : action}
    </li>`;
  return `<div class="guide" id="guide">
    <h3>三步开始旁听</h3>
    <p>电脑播放的对方声音与你的麦克风会实时转成文字（支持飞书、钉钉、腾讯会议、微信等），并同步给已接入的 AI 助手，对照代码库在右侧并行给出追问、冲突与已定需求。</p>
    <ol>
      ${step(1, hasWs, "选择项目工作区", hasWs ? escapeHtml(state.current_workspace) : "AI 只读该目录源码", `<button class="btn btn-sm" type="button" onclick="openSettingsModal('ws')">选择</button>`)}
      ${(() => {
        const sub = ag.connected
          ? escapeHtml(ag.message || "已连接")
          : (rd.available ? `已就绪 · ${escapeHtml(rd.label)}（点开始收听自动连）` : "支持本机 CLI 秒连 / API / 手动复制");
        const btns = rd.available && hasWs
          ? `<span style="display:inline-flex;gap:5px"><button class="btn btn-sm btn-ghost-blue" type="button" onclick="quickConnectAi()">秒连</button><button class="btn btn-sm" type="button" onclick="openAgentModal()">配置</button></span>`
          : `<button class="btn btn-sm" type="button" onclick="openAgentModal()">接入</button>`;
        return step(2, !!ag.connected, "接入 AI 助手", sub, btns);
      })()}
      ${step(3, running, "开始实时收听", "自动采集对方声音与麦克风（可自动接入 AI）", `<button class="btn btn-sm btn-dark" type="button" onclick="toggleAudio()">开始</button>`)}
    </ol>
    <p style="margin-top:14px;margin-bottom:0;color:var(--faint);font-size:11.5px">也可直接在下方输入模拟发言，立即测试转写与分析链路。</p>
  </div>`;
}

export function refreshGuide() {
  if ((state.transcript || []).length) return;
  const box = $("transcriptList");
  if (!box) return;
  if (box.querySelector("#guide") || !box.children.length) box.innerHTML = guideHtml();
}

export function updateTxCount() {
  const n = (state.transcript || []).length;
  if ($("txCount")) $("txCount").textContent = `${pad2(n)} 条`;
  if ($("topTxCount")) $("topTxCount").textContent = pad2(n);
  if ($("ctCntT")) $("ctCntT").textContent = String(n);
  hooks.syncAuditStrip();
}

export function nearBottom(el) {
  if (!el) return true;
  return el.scrollHeight - el.scrollTop - el.clientHeight < 76;
}

export function renderTranscript(preserveScroll = false) {
  const box = $("transcriptList");
  if (!box) return;
  const list = state.transcript || [];
  const prevTop = box.scrollTop;
  const wasBottom = nearBottom(box);
  updateTxCount();
  if (!preserveScroll) {
    ui.unseenTx = 0;
    if ($("jumpBtn")) $("jumpBtn").classList.remove("show");
  }
  if (!list.length) {
    box.innerHTML = guideHtml();
    return;
  }
  const { entryToQs } = buildLinkMaps();
  box.innerHTML = list.map((e, i) => {
    const prev = i > 0 ? list[i - 1] : null;
    const next = i < list.length - 1 ? list[i + 1] : null;
    const samePrev = sameTxGroup(prev, e);
    const sameNext = sameTxGroup(e, next);
    const grp = samePrev ? (sameNext ? "mid" : "last") : (sameNext ? "first" : "single");
    const isNewTurn = i > 0 && !samePrev;
    return txRowHtml(e, false, entryToQs.get(e.id), grp, isNewTurn);
  }).join("");
  box.style.scrollBehavior = "auto";
  box.scrollTop = (preserveScroll && !wasBottom) ? prevTop : box.scrollHeight;
  box.style.scrollBehavior = "";
}

export function appendTranscriptEntry(entry) {
  const box = $("transcriptList");
  if (!box) { updateTxCount(); return; }
  if (!box.querySelector(".tx-row")) { renderTranscript(); return; }
  const stick = nearBottom(box);
  const prevEl = box.lastElementChild && box.lastElementChild.classList.contains("tx-row")
    ? box.lastElementChild
    : null;
  const role = roleOf(entry);
  const who = shortSpeaker(entry, role);
  const joinPrev = Boolean(
    prevEl &&
    role !== "note" &&
    prevEl.dataset.role === role &&
    prevEl.dataset.who === who
  );
  if (joinPrev) {
    if (prevEl.classList.contains("grp-single")) {
      prevEl.classList.remove("grp-single");
      prevEl.classList.add("grp-first");
    } else if (prevEl.classList.contains("grp-last")) {
      prevEl.classList.remove("grp-last");
      prevEl.classList.add("grp-mid");
    }
  }
  const grp = joinPrev ? "last" : "single";
  const isNewTurn = Boolean(prevEl && !joinPrev);
  box.insertAdjacentHTML("beforeend", txRowHtml(entry, true, null, grp, isNewTurn));
  updateTxCount();
  if (stick) {
    box.scrollTop = box.scrollHeight;
  } else {
    ui.unseenTx++;
    if ($("jumpText")) $("jumpText").textContent = `↓ ${ui.unseenTx} 条新发言`;
    if ($("jumpBtn")) $("jumpBtn").classList.add("show");
  }
}

export function scrollTranscriptToEnd() {
  const box = $("transcriptList");
  if (!box) return;
  box.scrollTop = box.scrollHeight;
  ui.unseenTx = 0;
  if ($("jumpBtn")) $("jumpBtn").classList.remove("show");
}


export async function sendManual() {
  const input = $("manualText");
  const text = input.value.trim();
  if (!text) return;
  try {
    await api("/api/transcript/manual", { method: "POST", body: JSON.stringify({ speaker: $("manualSpeaker").value, text }) });
    input.value = "";
    const sb = $("btnSendManual");
    if (sb && !reducedMotion()) {
      sb.classList.remove("is-sent");
      void sb.offsetWidth;
      sb.classList.add("is-sent");
    }
  } catch (e) {
    showToast(e.message, "err");
  }
}


/* ───────── Composer · Custom Frosted Apple Role Picker ───────── */
let roleFocusIdx = 0;

function roleOptions() {
  const menu = $("roleMenu");
  return menu ? Array.from(menu.querySelectorAll(".rp-opt")) : [];
}

function moveRoleHighlight(opt) {
  const hl = $("rpHl");
  if (!hl || !opt) return;
  hl.style.height = opt.offsetHeight + "px";
  hl.style.transform = `translate3d(0, ${opt.offsetTop}px, 0)`;
  hl.classList.add("is-on");
}

export function syncRolePickerUI(animate = false) {
  const sel = $("manualSpeaker");
  const btn = $("rolePickerBtn");
  const av = $("rpTrigAv");
  const lbl = $("rpTrigLbl");
  const inp = $("manualText");
  if (!sel || !btn || !av || !lbl) return;

  const val = sel.value || "对方发言";
  const meName = ($("optManualMe")?.textContent || "我").trim();
  const meShort = meName.replace(/\(我\)$/, "") || "我";
  const meChar = Array.from(meShort)[0] || "我";

  const meta = val === "我"
    ? { role: "me", av: meChar, avCls: "t-me", text: meName, ph: `以「${meShort}」发言（右侧蓝气泡）· Enter` }
    : (val === "手动补充"
      ? { role: "note", av: "补", avCls: "t-note", text: "手动补充", ph: "添加居中会议纪要 · Enter" }
      : { role: "other", av: "对", avCls: "t-other", text: "对方发言", ph: "模拟对方发言（左侧灰气泡）· Enter" });

  btn.dataset.role = meta.role;
  av.className = `rp-av ${meta.avCls}`;
  av.textContent = meta.av;
  lbl.textContent = meta.text;
  if (inp) inp.placeholder = meta.ph;

  if (animate && !reducedMotion()) {
    av.classList.remove("is-pop");
    lbl.classList.remove("is-swap");
    void av.offsetWidth;
    av.classList.add("is-pop");
    lbl.classList.add("is-swap");
  }

  roleOptions().forEach((opt) => {
    opt.setAttribute("aria-selected", String(opt.dataset.val === val));
  });
}

function openRolePicker(focusList = false) {
  const wrap = $("rolePicker");
  const btn = $("rolePickerBtn");
  const menu = $("roleMenu");
  if (!wrap || !btn || !menu) return;
  wrap.classList.add("is-open");
  btn.setAttribute("aria-expanded", "true");
  menu.setAttribute("aria-hidden", "false");
  const opts = roleOptions();
  const cur = Math.max(0, opts.findIndex((o) => o.dataset.val === $("manualSpeaker").value));
  roleFocusIdx = cur;
  requestAnimationFrame(() => moveRoleHighlight(opts[cur]));
  if (focusList && opts[cur]) setTimeout(() => opts[cur].focus({ preventScroll: true }), 20);
}

export function closeRolePicker(restoreBtn = false) {
  const wrap = $("rolePicker");
  const btn = $("rolePickerBtn");
  const menu = $("roleMenu");
  if (!wrap || !wrap.classList.contains("is-open")) return;
  wrap.classList.remove("is-open");
  btn.setAttribute("aria-expanded", "false");
  menu.setAttribute("aria-hidden", "true");
  if (restoreBtn) btn.focus({ preventScroll: true });
}

function selectRoleValue(val, focusInput = true) {
  const sel = $("manualSpeaker");
  if (!sel) return;
  const changed = sel.value !== val;
  sel.value = val;
  syncRolePickerUI(changed);
  closeRolePicker(false);
  if (focusInput && $("manualText")) $("manualText").focus({ preventScroll: true });
}

export function initRolePicker() {
  const wrap = $("rolePicker");
  const btn = $("rolePickerBtn");
  const menu = $("roleMenu");
  const sel = $("manualSpeaker");
  if (!wrap || !btn || !menu || !sel) return;

  btn.addEventListener("click", (e) => {
    e.stopPropagation();
    if (wrap.classList.contains("is-open")) closeRolePicker(false);
    else openRolePicker(false);
  });
  btn.addEventListener("keydown", (e) => {
    if (e.key === "ArrowUp" || e.key === "ArrowDown" || e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      openRolePicker(true);
    }
  });

  const opts = roleOptions();
  opts.forEach((opt, i) => {
    opt.addEventListener("pointerenter", () => {
      roleFocusIdx = i;
      moveRoleHighlight(opt);
    });
    opt.addEventListener("focus", () => {
      roleFocusIdx = i;
      moveRoleHighlight(opt);
    });
    opt.addEventListener("click", (e) => {
      e.stopPropagation();
      selectRoleValue(opt.dataset.val, true);
    });
  });

  menu.addEventListener("keydown", (e) => {
    if (!opts.length) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      roleFocusIdx = (roleFocusIdx + (e.key === "ArrowDown" ? 1 : -1) + opts.length) % opts.length;
      opts[roleFocusIdx].focus({ preventScroll: true });
      moveRoleHighlight(opts[roleFocusIdx]);
    } else if (e.key === "Home" || e.key === "End") {
      e.preventDefault();
      roleFocusIdx = e.key === "Home" ? 0 : opts.length - 1;
      opts[roleFocusIdx].focus({ preventScroll: true });
      moveRoleHighlight(opts[roleFocusIdx]);
    } else if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      selectRoleValue(opts[roleFocusIdx].dataset.val, true);
    } else if (e.key === "Tab") {
      closeRolePicker(false);
    }
  });

  sel.addEventListener("change", () => syncRolePickerUI(true));
  document.addEventListener("pointerdown", (e) => {
    if (wrap.classList.contains("is-open") && !wrap.contains(e.target)) closeRolePicker(false);
  });

  syncRolePickerUI(false);
}

export function initTranscriptListeners() {
  const list = $("transcriptList");
  if (!list) return;
  list.addEventListener("scroll", () => {
    if (ui.unseenTx && nearBottom(list)) {
      ui.unseenTx = 0;
      $("jumpBtn").classList.remove("show");
    }
  }, { passive: true });
}
