/* HearParse · Dual-Channel Oscilloscope, Dynamic Island & Audio Controls */
import { $, agentLabel, hooks, pad2, reducedMotion, showToast, state } from "./store.js";
import { api } from "./api.js";

/* ───────── 60fps Optical Glass Oscilloscope w/ Attack/Decay & Peak-Hold (M3) ───────── */
const vp = {
  canvas: null, ctx: null, w: 0, h: 0, dpr: 1,
  hist: { loopback: [], mic: [] },
  peak: { loopback: [], mic: [] },
  peakTime: { loopback: [], mic: [] },
  target: { loopback: 0, mic: 0 },
  smooth: { loopback: 0, mic: 0 },
  lastMsg: { loopback: 0, mic: 0 },
  running: false, raf: 0, lastFrame: 0, lastPush: 0, max: 220,
  startedAt: 0, elapsedMs: 0, lastTimerStr: ""
};

function rRect(ctx, x, y, w, h, r) {
  const rad = Math.min(r, w / 2, h / 2);
  if (ctx.roundRect) {
    ctx.beginPath();
    ctx.roundRect(x, y, w, h, rad);
    ctx.fill();
    return;
  }
  ctx.beginPath();
  ctx.moveTo(x + rad, y);
  ctx.arcTo(x + w, y, x + w, y + h, rad);
  ctx.arcTo(x + w, y + h, x, y + h, rad);
  ctx.arcTo(x, y + h, x, y, rad);
  ctx.arcTo(x, y, x + w, y, rad);
  ctx.closePath();
  ctx.fill();
}

function formatElapsed(ms) {
  const totalTenths = Math.floor(Math.max(0, ms) / 100);
  const tenths = totalTenths % 10;
  const totalSec = Math.floor(totalTenths / 10);
  const s = totalSec % 60;
  const m = Math.floor(totalSec / 60) % 60;
  const h = Math.floor(totalSec / 3600);
  return `${pad2(h)}:${pad2(m)}:${pad2(s)}.${tenths}`;
}

function updateScopeTimer(now) {
  const total = vp.running ? (vp.elapsedMs + (now - vp.startedAt)) : vp.elapsedMs;
  const str = formatElapsed(total);
  if (str !== vp.lastTimerStr) {
    vp.lastTimerStr = str;
    const st = $("scopeTimer");
    if (st) st.textContent = str;
    const secs = Math.floor(Math.max(0, total) / 1000);
    const hh = Math.floor(secs / 3600);
    const mm = Math.floor((secs % 3600) / 60);
    const ss = secs % 60;
    const shortStr = hh > 0 ? `${pad2(hh)}:${pad2(mm)}:${pad2(ss)}` : `${pad2(mm)}:${pad2(ss)}`;
    const mt = $("miniTimer");
    if (mt) mt.textContent = shortStr;
    const ct = $("compactTimer");
    if (ct) ct.textContent = shortStr;
    const capT = $("capTimer");
    if (capT) capT.textContent = shortStr;
  }
}

export function vpInit() {
  vp.canvas = $("vpCanvas");
  if (!vp.canvas) return;
  vp.ctx = vp.canvas.getContext("2d");
  const resize = () => {
    const r = vp.canvas.getBoundingClientRect();
    vp.dpr = Math.min(2, window.devicePixelRatio || 1);
    vp.w = Math.max(1, Math.round(r.width));
    vp.h = Math.max(1, Math.round(r.height));
    vp.canvas.width = vp.w * vp.dpr;
    vp.canvas.height = vp.h * vp.dpr;
    vp.ctx.setTransform(vp.dpr, 0, 0, vp.dpr, 0, 0);
    vpDraw(performance.now());
  };
  if ("ResizeObserver" in window) new ResizeObserver(resize).observe(vp.canvas);
  else window.addEventListener("resize", resize);
  resize();
}

export function invalidateAudioThemeCache() {
  vp.colors = null;
  akWave.pal = null;
  if (vp.ctx) vpDraw(performance.now());
  if (dockState.docked) drawMiniIslandWave(performance.now());
  if (akWave.ctx && akWave.amp > 0.003) drawAkWave();
}

export function vpSetLevel(ch, pct) {
  if (!(ch in vp.target)) return;
  vp.target[ch] = Math.max(0, Math.min(100, pct));
  vp.lastMsg[ch] = performance.now();
}

export function vpReset() {
  vp.hist.loopback = []; vp.hist.mic = [];
  vp.peak.loopback = []; vp.peak.mic = [];
  vp.peakTime.loopback = []; vp.peakTime.mic = [];
  vp.target.loopback = vp.target.mic = 0;
  vp.smooth.loopback = vp.smooth.mic = 0;
  vp.elapsedMs = 0;
  vp.startedAt = performance.now();
  updateScopeTimer(performance.now());
  if ($("vpIdle")) $("vpIdle").hidden = vp.running;
  vpDraw(performance.now());
}

function vpLoop(t) {
  const dt = vp.lastFrame ? Math.min(80, t - vp.lastFrame) : 16;
  vp.lastFrame = t;

  // Exponential Attack (35ms) / Decay (280ms) smoothing
  for (const ch of ["loopback", "mic"]) {
    const tgt = (t - vp.lastMsg[ch] > 320) ? 0 : vp.target[ch];
    const cur = vp.smooth[ch];
    const tau = tgt > cur ? 35 : 280;
    const k = 1 - Math.exp(-dt / tau);
    vp.smooth[ch] = cur + (tgt - cur) * k;
    if (vp.smooth[ch] < 0.15) vp.smooth[ch] = 0;
  }

  // Push new scrolling spectrum column every 68ms
  if (t - vp.lastPush >= 68) {
    vp.lastPush = t;
    for (const ch of ["loopback", "mic"]) {
      const val = vp.smooth[ch];
      vp.hist[ch].push(val);
      vp.peak[ch].push(val);
      vp.peakTime[ch].push(t);
      if (vp.hist[ch].length > vp.max) {
        vp.hist[ch].shift();
        vp.peak[ch].shift();
        vp.peakTime[ch].shift();
      }
    }
  }

  // Update live peak-hold dot decay (hold 650ms then gentle gravity fall)
  const decayStep = dt * 0.045;
  for (const ch of ["loopback", "mic"]) {
    const len = vp.hist[ch].length;
    if (len > 0) {
      const last = len - 1;
      vp.hist[ch][last] = Math.max(vp.hist[ch][last] * 0.88, vp.smooth[ch]);
      if (vp.smooth[ch] >= vp.peak[ch][last]) {
        vp.peak[ch][last] = vp.smooth[ch];
        vp.peakTime[ch][last] = t;
      }
    }
    for (let i = 0; i < len; i++) {
      const age = t - vp.peakTime[ch][i];
      if (age > 650 && vp.peak[ch][i] > vp.hist[ch][i]) {
        vp.peak[ch][i] = Math.max(vp.hist[ch][i], vp.peak[ch][i] - decayStep);
      }
    }
  }

  updateScopeTimer(t);
  vpDraw(t);
  if (dockState.docked) drawMiniIslandWave(t);
  if (vp.running) vp.raf = requestAnimationFrame(vpLoop);
}

export function vpSetRunning(on) {
  const now = performance.now();
  if (on && !vp.running) {
    vp.running = true;
    vp.startedAt = now;
    vp.lastFrame = now;
    vp.lastPush = 0;
    vp.raf = requestAnimationFrame(vpLoop);
  } else if (!on && vp.running) {
    vp.elapsedMs += Math.max(0, now - vp.startedAt);
    vp.running = false;
    cancelAnimationFrame(vp.raf);
    vp.target.loopback = vp.target.mic = 0;
    updateScopeTimer(now);
    vpDraw(now);
  }
  if ($("scopeTimer")) $("scopeTimer").classList.toggle("is-live", on);
  if ($("liveBadge")) {
    $("liveBadge").textContent = on ? "收听中" : "待机";
    $("liveBadge").classList.toggle("is-live", on);
  }
  if ($("drawerLiveTag")) $("drawerLiveTag").classList.toggle("is-live", on);
  if ($("vpIdle")) $("vpIdle").hidden = on || vp.hist.loopback.length > 0;
  if (typeof syncAutoDockOnAudio === "function") syncAutoDockOnAudio(on);
}

function vpDraw() {
  const { ctx, w, h } = vp;
  if (!ctx) return;
  ctx.clearRect(0, 0, w, h);

  const mid = Math.round(h / 2) + 0.5;
  const padL = 28;
  const padR = 4;
  const amp = Math.max(10, h / 2 - 7);
  const step = 7;
  const barW = 3.5;
  const maxCols = Math.max(1, Math.floor((w - padL - padR) / step));
  const baseAlpha = vp.running ? 1 : 0.34;

  if (!vp.colors) {
    const cs = getComputedStyle(document.documentElement);
    const tok = (k) => cs.getPropertyValue(k).trim();
    vp.colors = {
      gridMid: tok("--scope-grid-mid"),
      gridSub: tok("--scope-grid-sub"),
      gridV: tok("--scope-grid-v"),
      scale: tok("--on-dark-subtle"),
      chA: tok("--primary-on-dark"),
      chAPeak: tok("--primary-on-dark-peak"),
      chAHot: tok("--status-live-dot"),
      chAHotPeak: tok("--status-live-peak"),
      chB: tok("--status-ok-dot"),
      chBPeak: tok("--status-ok-peak")
    };
  }
  const pal = vp.colors;

  // Subtle oscilloscope gridlines
  for (const ratio of [-0.74, -0.37, 0, 0.37, 0.74]) {
    const y = Math.round(mid + ratio * (h / 2 - 3)) + 0.5;
    ctx.strokeStyle = ratio === 0 ? pal.gridMid : pal.gridSub;
    ctx.lineWidth = ratio === 0 ? 1 : 0.7;
    ctx.beginPath();
    ctx.moveTo(ratio === 0 ? padL - 6 : padL, y);
    ctx.lineTo(w, y);
    ctx.stroke();
  }
  ctx.strokeStyle = pal.gridV;
  ctx.lineWidth = 0.7;
  for (let gx = padL + 42; gx < w; gx += 68) {
    ctx.beginPath();
    ctx.moveTo(gx, 0);
    ctx.lineTo(gx, h);
    ctx.stroke();
  }

  // dB Scale labels
  ctx.font = '400 8px "SF Mono", "Cascadia Mono", Consolas, monospace';
  ctx.fillStyle = pal.scale;
  ctx.textBaseline = "middle";
  ctx.fillText("0", 1, Math.max(6, mid - amp + 2));
  ctx.fillText("-12", 0, mid - amp * 0.48);
  ctx.fillText("dB", 1, mid);
  ctx.fillText("-12", 0, mid + amp * 0.48);
  ctx.fillText("0", 1, Math.min(h - 5, mid + amp - 2));

  const drawTrack = (arr, pkArr, dir) => {
    const len = arr.length;
    const start = Math.max(0, len - maxCols);
    for (let i = start; i < len; i++) {
      const x = w - padR - (len - 1 - i) * step - barW;
      if (x < padL) continue;
      const fade = Math.min(1, (x - padL) / 96);
      const norm = Math.sqrt(Math.max(0, Math.min(100, arr[i])) / 100);
      const bh = Math.max(2, norm * amp);
      const hot = dir < 0 && norm > 0.76;
      ctx.globalAlpha = baseAlpha * (0.24 + 0.76 * fade);
      ctx.fillStyle = dir < 0 ? (hot ? pal.chAHot : pal.chA) : pal.chB;
      if (dir < 0) rRect(ctx, x, mid - 1.5 - bh, barW, bh, 1.75);
      else rRect(ctx, x, mid + 1.5, barW, bh, 1.75);

      // Floating Peak-Hold Dot
      const pkNorm = Math.sqrt(Math.max(0, Math.min(100, pkArr[i] || 0)) / 100);
      if (pkNorm > 0.34 && (i % 2 === (dir < 0 ? 0 : 1))) {
        const pkh = pkNorm * amp;
        const gap = Math.max(2.5, pkh - bh + 2.5);
        ctx.globalAlpha = baseAlpha * (0.42 + 0.55 * fade);
        ctx.fillStyle = dir < 0 ? (hot ? pal.chAHotPeak : pal.chAPeak) : pal.chBPeak;
        if (dir < 0) rRect(ctx, x, Math.max(2, mid - 1.5 - bh - gap - 1.5), barW, 1.8, 0.9);
        else rRect(ctx, x, Math.min(h - 3.5, mid + 1.5 + bh + gap), barW, 1.8, 0.9);
      }
    }
    ctx.globalAlpha = 1;
  };

  drawTrack(vp.hist.loopback, vp.peak.loopback, -1);
  drawTrack(vp.hist.mic, vp.peak.mic, 1);
}


export function renderPatchSummary() {
  const s = state.settings || {};
  const eng = $("selAsrEngine")?.value || s.asr_engine || "sherpa-onnx";
  const mod = $("selLocalModel")?.value || s.local_model || "sensevoice";
  if ($("patchAsr")) {
    $("patchAsr").textContent = eng === "gemini" ? "Gemini 云端" : (mod === "firered" ? "FireRedASR" : "SenseVoice");
  }

  const priv = $("scopePrivacy");
  if (priv) {
    if (eng === "gemini") {
      priv.textContent = "Gemini 云端识别";
      priv.classList.add("is-cloud");
    } else {
      priv.textContent = "本地离线 · 零上传";
      priv.classList.remove("is-cloud");
    }
  }

  const lbSel = $("selLoopback");
  const lbOpt = lbSel && lbSel.options[lbSel.selectedIndex];
  const rawName = lbOpt ? lbOpt.textContent.replace(/^★\s*/, "") : "";
  const shortDev = rawName
    ? rawName.replace(/\(Realtek.*?Audio\)/i, "Realtek").replace(/\[Loopback\]/i, "").trim()
    : "系统默认";
  if ($("patchDev")) $("patchDev").textContent = shortDev || "系统默认";
  hooks.syncShellStage();
}

export function syncChannelTiles() {
  const lbOn = $("chkLoopback") ? $("chkLoopback").checked : true;
  const micOn = $("chkMic") ? $("chkMic").checked : true;
  const autoOn = $("chkAutoTrigger") ? $("chkAutoTrigger").checked : true;
  if ($("stLoopback")) $("stLoopback").textContent = lbOn ? "ON" : "OFF";
  if ($("stMic")) $("stMic").textContent = micOn ? "ON" : "OFF";
  if ($("stAuto")) $("stAuto").textContent = autoOn ? "ON" : "OFF";
  if ($("chRowLoop")) $("chRowLoop").classList.toggle("is-muted", !lbOn);
  if ($("chRowMic")) $("chRowMic").classList.toggle("is-muted", !micOn);
  const micBtn = $("btnCapMicToggle");
  if (micBtn) {
    micBtn.classList.toggle("is-muted", !micOn);
    micBtn.title = micOn ? "点击静音我的麦克风采集" : "麦克风已静音 · 点击恢复采集";
    micBtn.setAttribute("aria-pressed", String(!micOn));
  }
}

export function toggleCapMic() {
  const chk = $("chkMic");
  if (!chk) return;
  chk.checked = !chk.checked;
  toggleChannel("mic");
}

export function updateCapsuleWave(channel, pct) {
  if (reducedMotion()) return;
  const btn = $("btnCapMicToggle");
  if (!btn || btn.classList.contains("is-muted")) return;
  const running = !!(state.audio && state.audio.running);
  if (!running) return;
  const bars = btn.querySelectorAll("i");
  if (bars.length < 3) return;
  const norm = Math.max(0.22, Math.min(1, Math.sqrt(Math.max(0, Math.min(100, pct)) / 100)));
  if (channel === "loopback") {
    bars[0].style.transform = `scaleY(${(0.24 + norm * 0.72).toFixed(2)})`;
  } else {
    bars[1].style.transform = `scaleY(${(0.28 + norm * 0.72).toFixed(2)})`;
    bars[2].style.transform = `scaleY(${(0.22 + norm * 0.62).toFixed(2)})`;
  }
}

/* ───────── Pipeline Rail · Dynamic Island Dual-Edge Spring ───────── */
const pipeIsland = {
  left: 0, right: 0,
  vl: 0, vr: 0,
  targetLeft: 0, targetRight: 0,
  dir: 0,
  squeeze: 1,
  pressScale: 1,
  pressed: false,
  activeId: "nodeListen",
  previewId: null,
  primed: false,
  raf: 0,
  lastTs: 0
};

export function focusListenButton() {
  if (typeof dockState !== "undefined" && dockState.docked) {
    dockScope(false, true);
    return;
  }
  const btn = $("btnToggleAudio");
  if (!btn) return;
  btn.scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth", block: "nearest" });
  btn.focus({ preventScroll: true });
  btn.classList.remove("is-attn");
  void btn.offsetWidth;
  btn.classList.add("is-attn");
}

function applyPipePillStyle() {
  const pill = $("pipePill");
  if (!pill) return;
  const w = Math.max(20, pipeIsland.right - pipeIsland.left);
  const sx = pipeIsland.pressScale;
  const sy = pipeIsland.squeeze * (pipeIsland.pressed ? 0.91 : 1);
  pill.style.width = w.toFixed(2) + "px";
  pill.style.transform = `translate3d(${pipeIsland.left.toFixed(2)}px, 0, 0) scale(${sx.toFixed(4)}, ${sy.toFixed(4)})`;
}

function triggerRailBreath() {
  if (reducedMotion()) return;
  const rail = $("pipeRail");
  if (!rail) return;
  rail.classList.remove("is-breath");
  void rail.offsetWidth;
  rail.classList.add("is-breath");
}

function stepPipeIsland(ts) {
  const dt = pipeIsland.lastTs ? Math.min(0.032, Math.max(0.001, (ts - pipeIsland.lastTs) / 1000)) : 0.016;
  pipeIsland.lastTs = ts;

  // Two semi-implicit Euler substeps keep the dual-edge spring stable across 30–240Hz
  const h = dt * 0.5;
  const kLead = 360, cLead = 27.5;
  const kTrail = 205, cTrail = 22.5;
  const kSame = 300, cSame = 26.0;

  const kl = pipeIsland.dir < 0 ? kLead : (pipeIsland.dir > 0 ? kTrail : kSame);
  const cl = pipeIsland.dir < 0 ? cLead : (pipeIsland.dir > 0 ? cTrail : cSame);
  const kr = pipeIsland.dir > 0 ? kLead : (pipeIsland.dir < 0 ? kTrail : kSame);
  const cr = pipeIsland.dir > 0 ? cLead : (pipeIsland.dir < 0 ? cTrail : cSame);

  for (let s = 0; s < 2; s++) {
    const al = kl * (pipeIsland.targetLeft - pipeIsland.left) - cl * pipeIsland.vl;
    const ar = kr * (pipeIsland.targetRight - pipeIsland.right) - cr * pipeIsland.vr;
    pipeIsland.vl += al * h;
    pipeIsland.vr += ar * h;
    pipeIsland.left += pipeIsland.vl * h;
    pipeIsland.right += pipeIsland.vr * h;
  }

  // Volume-conserving vertical micro-squeeze proportional to travel speed
  const centerVel = Math.abs(pipeIsland.vl + pipeIsland.vr) * 0.5;
  const targetSqueeze = 1 - Math.min(0.085, centerVel * 0.000095);
  pipeIsland.squeeze += (targetSqueeze - pipeIsland.squeeze) * Math.min(1, dt * 18);

  const targetPress = pipeIsland.pressed ? 0.96 : 1;
  pipeIsland.pressScale += (targetPress - pipeIsland.pressScale) * Math.min(1, dt * 22);

  applyPipePillStyle();

  const done =
    Math.abs(pipeIsland.targetLeft - pipeIsland.left) < 0.08 &&
    Math.abs(pipeIsland.targetRight - pipeIsland.right) < 0.08 &&
    Math.abs(pipeIsland.vl) < 0.4 &&
    Math.abs(pipeIsland.vr) < 0.4 &&
    Math.abs(1 - pipeIsland.squeeze) < 0.002 &&
    Math.abs(targetPress - pipeIsland.pressScale) < 0.002;

  if (done) {
    pipeIsland.left = pipeIsland.targetLeft;
    pipeIsland.right = pipeIsland.targetRight;
    pipeIsland.vl = pipeIsland.vr = 0;
    pipeIsland.squeeze = 1;
    pipeIsland.pressScale = targetPress;
    applyPipePillStyle();
    pipeIsland.raf = 0;
    pipeIsland.lastTs = 0;
    return;
  }
  pipeIsland.raf = requestAnimationFrame(stepPipeIsland);
}

function movePipeIsland(targetId, opts = {}) {
  const rail = $("pipeRail");
  const pill = $("pipePill");
  const node = $(targetId);
  if (!rail || !pill || !node) return;

  const nextLeft = node.offsetLeft;
  const nextRight = nextLeft + node.offsetWidth;
  if (node.offsetWidth === 0) return;

  rail.querySelectorAll(".p-node").forEach((el) => {
    el.classList.toggle("is-lit", el === node);
  });
  pill.dataset.tone = node.dataset.state || "idle";

  const instant = !!opts.instant || !pipeIsland.primed || reducedMotion();
  if (instant) {
    cancelAnimationFrame(pipeIsland.raf);
    pipeIsland.raf = 0;
    pipeIsland.lastTs = 0;
    pipeIsland.left = pipeIsland.targetLeft = nextLeft;
    pipeIsland.right = pipeIsland.targetRight = nextRight;
    pipeIsland.vl = pipeIsland.vr = 0;
    pipeIsland.squeeze = 1;
    pipeIsland.pressScale = pipeIsland.pressed ? 0.96 : 1;
    pipeIsland.primed = true;
    applyPipePillStyle();
    pill.classList.add("is-ready");
    return;
  }

  const curCenter = (pipeIsland.left + pipeIsland.right) * 0.5;
  const nextCenter = (nextLeft + nextRight) * 0.5;
  const delta = nextCenter - curCenter;
  pipeIsland.dir = Math.abs(delta) > 6 ? (delta > 0 ? 1 : -1) : 0;
  pipeIsland.targetLeft = nextLeft;
  pipeIsland.targetRight = nextRight;

  if (opts.breath && Math.abs(delta) > 18) triggerRailBreath();

  if (!pipeIsland.raf) {
    pipeIsland.lastTs = 0;
    pipeIsland.raf = requestAnimationFrame(stepPipeIsland);
  }
}

export function initPipeIsland() {
  const rail = $("pipeRail");
  if (!rail) return;
  const finePointer = () => window.matchMedia && window.matchMedia("(hover: hover) and (pointer: fine)").matches;

  rail.querySelectorAll(".p-node").forEach((node) => {
    node.addEventListener("pointerenter", () => {
      if (!finePointer()) return;
      pipeIsland.previewId = node.id;
      movePipeIsland(node.id, { breath: false });
    });
    node.addEventListener("pointerdown", () => {
      pipeIsland.pressed = true;
      if (!pipeIsland.raf && !reducedMotion()) {
        pipeIsland.lastTs = 0;
        pipeIsland.raf = requestAnimationFrame(stepPipeIsland);
      } else {
        applyPipePillStyle();
      }
    });
    node.addEventListener("focus", () => {
      pipeIsland.previewId = node.id;
      movePipeIsland(node.id, { breath: false });
    });
    node.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        node.click();
      }
    });
  });

  const releasePress = () => {
    if (!pipeIsland.pressed) return;
    pipeIsland.pressed = false;
    if (!pipeIsland.raf && !reducedMotion()) {
      pipeIsland.lastTs = 0;
      pipeIsland.raf = requestAnimationFrame(stepPipeIsland);
    } else {
      applyPipePillStyle();
    }
  };
  window.addEventListener("pointerup", releasePress, { passive: true });
  window.addEventListener("pointercancel", releasePress, { passive: true });

  rail.addEventListener("pointerleave", () => {
    if (!pipeIsland.previewId) return;
    pipeIsland.previewId = null;
    movePipeIsland(pipeIsland.activeId, { breath: false });
  });
  rail.addEventListener("focusout", (e) => {
    if (rail.contains(e.relatedTarget)) return;
    if (!pipeIsland.previewId) return;
    pipeIsland.previewId = null;
    movePipeIsland(pipeIsland.activeId, { breath: false });
  });

  let lastWinW = window.innerWidth;
  if (window.ResizeObserver) {
    new ResizeObserver(() => {
      const vpChanged = window.innerWidth !== lastWinW;
      lastWinW = window.innerWidth;
      movePipeIsland(pipeIsland.previewId || pipeIsland.activeId, { instant: vpChanged || !pipeIsland.primed });
    }).observe(rail);
  }
  if (document.fonts && document.fonts.ready) {
    document.fonts.ready.then(() => {
      movePipeIsland(pipeIsland.previewId || pipeIsland.activeId, { instant: true });
    });
  }
  requestAnimationFrame(() => movePipeIsland(pipeIsland.activeId, { instant: true }));
}

export function renderPipeline() {
  const set = (id, st, text, isPill) => {
    const el = $(id);
    if (!el) return;
    el.dataset.state = st;
    el.classList.toggle("is-pill", !!isPill);
    const stEl = $(id + "State");
    if (stEl) stEl.textContent = text;
  };
  const audio = state.audio || {};
  const asr = state.asr || {};
  const ag = state.agent_status || {};
  const reqs = (state.analysis && state.analysis.confirmed_requirements) || [];

  const activeKey = (audio.running || audio.last_error) ? "listen"
    : (asr.status === "loading" ? "asr"
    : (ag.status === "analyzing" ? "agent"
    : (ag.status === "listening" ? "agent"
    : (reqs.length ? "doc" : "listen"))));

  const keyToId = { listen: "nodeListen", asr: "nodeAsr", agent: "nodeAgent", doc: "nodeDoc" };
  const nextActiveId = keyToId[activeKey] || "nodeListen";
  const stageChanged = pipeIsland.primed && pipeIsland.activeId !== nextActiveId;
  pipeIsland.activeId = nextActiveId;

  if (!state.current_workspace) set("nodeListen", "idle", "选工作区", activeKey === "listen");
  else if (audio.running) set("nodeListen", "live", "LIVE", activeKey === "listen");
  else if (audio.last_error) set("nodeListen", "error", "异常", activeKey === "listen");
  else set("nodeListen", "idle", "待机", activeKey === "listen");

  if (asr.status === "ready") set("nodeAsr", "ready", "就绪", activeKey === "asr");
  else if (asr.status === "loading") set("nodeAsr", "busy", `${Math.round(asr.download_percent || 0)}%`, activeKey === "asr");
  else if (asr.status === "error") set("nodeAsr", "error", "异常", activeKey === "asr");
  else set("nodeAsr", "idle", "待加载", activeKey === "asr");

  const runnerErr = !!(state.ai_runner && state.ai_runner.state === "error");
  const readyAvail = !!(state.ai_runner && state.ai_runner.ready_default && state.ai_runner.ready_default.available);
  let agentShort = "未接入";
  if (ag.status === "analyzing") {
    const stg = ag.analysis_stage || (state.ai_runner && state.ai_runner.analysis_stage) || "";
    const isCli = ag.engine === "cli" || stg === "cli_deep";
    if (isCli) {
      set("nodeAgent", "busy", "CLI 深度核查", activeKey === "agent");
      agentShort = "CLI 深度核查中…";
    } else if (stg === "fast") {
      set("nodeAgent", "busy", "快检中", activeKey === "agent");
      agentShort = "快检中…";
    } else if (stg === "slow") {
      set("nodeAgent", "busy", "核验中", activeKey === "agent");
      agentShort = "深度核验中…";
    } else {
      set("nodeAgent", "busy", "分析中", activeKey === "agent");
      agentShort = "分析中…";
    }
  } else if (ag.status === "listening") {
    set("nodeAgent", "ready", "在线", activeKey === "agent");
    agentShort = "AI 在线";
  } else if (runnerErr || (!ag.managed && ag.status === "idle" && audio.running && !readyAvail)) {
    set("nodeAgent", "error", "已离线", activeKey === "agent");
    agentShort = "AI 已离线";
  } else if (ag.status === "idle" || (state.current_workspace && readyAvail && ag.status === "waiting")) {
    set("nodeAgent", "idle", "待命", activeKey === "agent");
    agentShort = "AI 待命";
  } else if (ag.status === "disconnected" && state.current_workspace) {
    set("nodeAgent", "error", "已离线", activeKey === "agent");
    agentShort = "AI 已离线";
  } else {
    set("nodeAgent", "idle", "未接入", activeKey === "agent");
    agentShort = "AI 未接入";
  }
  const cAg = $("compactAgentText");
  if (cAg) cAg.textContent = agentShort;

  if (reqs.length) set("nodeDoc", "done", pad2(reqs.length), activeKey === "doc");
  else set("nodeDoc", "idle", "00", activeKey === "doc");

  requestAnimationFrame(() => {
    movePipeIsland(pipeIsland.previewId || pipeIsland.activeId, { breath: stageChanged });
  });
}

/* ───────── Devices / Audio / ASR / Agent ───────── */
export function renderDevices(force = false) {
  const devs = state.devices || {};
  const fill = (sel, list) => {
    sel.innerHTML = "";
    list.forEach((d) => {
      const opt = document.createElement("option");
      opt.value = d.index;
      opt.textContent = (d.is_default ? "★ " : "") + d.name;
      if (d.is_default) opt.selected = true;
      sel.appendChild(opt);
    });
  };
  const lbSel = $("selLoopback"), micSel = $("selMic");
  if ((force || lbSel.options.length === 0) && devs.loopback_devices) fill(lbSel, devs.loopback_devices);
  if ((force || micSel.options.length === 0) && devs.mic_devices) fill(micSel, devs.mic_devices);
  renderPatchSummary();
}

export async function refreshDevices() {
  const btn = $("btnRefreshDev");
  if (btn) {
    btn.classList.remove("is-spinning");
    void btn.offsetWidth;
    btn.classList.add("is-spinning");
  }
  try {
    state.devices = await api("/api/devices");
    renderDevices(true);
    showToast("已刷新系统音频设备");
  } catch (e) {
    showToast("刷新设备失败：" + e.message, "err");
  }
}

export function renderAudioButton() {
  const btn = $("btnToggleAudio");
  const running = !!(state.audio && state.audio.running);
  if (btn) {
    btn.classList.toggle("is-live", running);
    const lbl = btn.querySelector(".lbl");
    if (lbl) lbl.textContent = running ? "停止收听" : "开始收听";
    btn.setAttribute("aria-pressed", String(running));
  }
  if ($("akTag")) $("akTag").textContent = running ? "REC" : "IDLE";

  // Floating live capsule (r5)
  const cap = $("liveCapsule");
  const capBtn = $("btnCapStop");
  const capSq = $("capStopSq");
  const capLbl = $("capStopLbl");
  if (cap) cap.classList.toggle("is-stopped", !running);
  if (capBtn) capBtn.classList.toggle("is-resume", !running);
  if (capSq) capSq.hidden = !running;
  if (capLbl) capLbl.textContent = running ? "停止" : "开始收听";

  // Compact header indicator & strip
  if ($("cmpLiveDot")) $("cmpLiveDot").hidden = !running;
  if ($("cmpStageLbl")) $("cmpStageLbl").textContent = running ? "旁听中" : "待机";
  const cStrip = $("compactStrip");
  const cBtn = $("btnCompactListen");
  if (cStrip) cStrip.classList.toggle("is-live", running);
  if (cBtn) {
    cBtn.textContent = running ? "停止" : "开始";
    cBtn.classList.toggle("is-live", running);
    cBtn.classList.toggle("is-primary", !running);
  }
  vpSetRunning(running);
  renderPipeline();
  hooks.refreshGuide();
  hooks.syncAuditStrip();
  hooks.syncShellStage();
}

export function renderAsrStatus() {
  const asr = state.asr || {};
  const msg = asr.message || "就绪";
  const st = asr.status || "idle";
  const vadAvail = Boolean(state.audio && state.audio.vad_model_available);
  const vadTag = (state.audio && state.audio.driver && state.audio.driver.startsWith("win"))
    ? (vadAvail ? "Silero VAD · " : "能量门限 · ")
    : "";
  if ($("asrStatusText")) {
    $("asrStatusText").textContent = `16 kHz · ${vadTag}${msg}`;
    $("asrStatusText").dataset.state = st;
  }
  if ($("modalAsrStatus")) $("modalAsrStatus").textContent = msg;

  const pct = Math.max(2, Math.min(100, asr.download_percent || 0)) + "%";
  const loading = st === "loading";
  if ($("scopeProgressWrap")) $("scopeProgressWrap").hidden = !loading;
  if ($("asrProgressWrap")) $("asrProgressWrap").hidden = !loading;
  if (loading) {
    if ($("scopeProgressBar")) $("scopeProgressBar").style.width = pct;
    if ($("asrProgressBar")) $("asrProgressBar").style.width = pct;
  }
  renderPatchSummary();
  renderPipeline();
  hooks.renderAppMeta();
}


export async function toggleAudio() {
  if (state.audio && state.audio.running) {
    try {
      await api("/api/audio/stop", { method: "POST" });
      if (state.audio) state.audio.running = false;
      renderAudioButton();
      showToast("已停止收听");
      hooks.maybePromptSessionEnd();
    } catch (e) {
      showToast(e.message, "err");
    }
    return;
  }
  try {
    const lbVal = $("selLoopback").value;
    const micVal = $("selMic").value;
    const res = await api("/api/audio/start", {
      method: "POST",
      body: JSON.stringify({
        loopback_enabled: $("chkLoopback").checked,
        mic_enabled: $("chkMic").checked,
        loopback_device_index: lbVal !== "" ? Number(lbVal) : null,
        mic_device_index: micVal !== "" ? Number(micVal) : null
      })
    });
    if (res.agent_status) state.agent_status = res.agent_status;
    if (res.ai_runner) state.ai_runner = res.ai_runner;
    hooks.renderAgentStatus();
    const aic = res.ai_connect || {};
    const connected = !!(state.agent_status && state.agent_status.connected);
    if (aic.ok && !aic.already_connected) {
      showToast(`已开始收听 · 自动接入 ${aic.display_name || "AI 助手"}`);
    } else if (connected) {
      showToast(`开始实时收听（${agentLabel()} 已在线）`);
    } else {
      showToast("开始实时收听（未接入 AI 助手，仅实时转写）");
    }
  } catch (e) {
    showToast(e.message, "err");
  }
}

export function toggleLocalModelVisibility() {
  const isLocal = $("selAsrEngine").value === "sherpa-onnx";
  $("localModelWrap").hidden = !isLocal;
  $("mirrorWrap").hidden = !isLocal;
  renderPatchSummary();
}

export async function saveAsrSettings() {
  toggleLocalModelVisibility();
  try {
    await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({
        asr_engine: $("selAsrEngine").value,
        local_model: $("selLocalModel").value,
        use_hf_mirror: $("chkMirror").checked
      })
    });
    showToast("已更新语音识别配置");
  } catch (e) {
    showToast(e.message, "err");
  }
}

export async function toggleChannel(channel) {
  syncChannelTiles();
  const lbOn = $("chkLoopback").checked;
  const micOn = $("chkMic").checked;
  if (!(state.audio && state.audio.running)) return;
  try {
    const res = await api("/api/audio/channels", {
      method: "POST",
      body: JSON.stringify({ loopback_enabled: lbOn, mic_enabled: micOn })
    });
    if (res && res.audio) state.audio = res.audio;
    if (channel === "mic") {
      if (!micOn) {
        vpSetLevel("mic", 0);
        if ($("valMic")) $("valMic").textContent = "0% · -∞ dB";
        if ($("modalValMic")) $("modalValMic").textContent = "0%";
        if ($("meterMic")) $("meterMic").style.width = "0%";
        if ($("readyMicBar")) $("readyMicBar").style.width = "0%";
        if ($("readyMicLbl")) $("readyMicLbl").textContent = "0%";
      }
      showToast(micOn ? "已开启麦克风采集" : "已静音麦克风（已丢弃未转写缓冲）");
    } else {
      if (!lbOn) {
        vpSetLevel("loopback", 0);
        if ($("valLoopback")) $("valLoopback").textContent = "0% · -∞ dB";
        if ($("modalValLoop")) $("modalValLoop").textContent = "0%";
        if ($("meterLoopback")) $("meterLoopback").style.width = "0%";
        if ($("readyLoopBar")) $("readyLoopBar").style.width = "0%";
        if ($("readyLoopLbl")) $("readyLoopLbl").textContent = "0%";
      }
      showToast(lbOn ? "已开启对方声音采集" : "已静音对方声音（已丢弃未转写缓冲）");
    }
  } catch (e) {
    showToast("切换声道失败：" + e.message, "err");
  }
}

export async function saveAutoTrigger() {
  syncChannelTiles();
  try {
    await api("/api/settings", { method: "POST", body: JSON.stringify({ auto_trigger_enabled: $("chkAutoTrigger").checked }) });
    showToast($("chkAutoTrigger").checked ? "已开启自动分析" : "已关闭自动分析，可手动点「立即分析」");
  } catch (e) {
    showToast(e.message, "err");
  }
}


/* ───────── Action Button · Siri-Inspired Acoustic Hover Wave ───────── */
const akWave = {
  ctx: null, w: 0, h: 0, dpr: 1,
  active: false,
  amp: 0, vAmp: 0,
  boost: 0,
  phase: 0,
  peakX: 0.5, targetX: 0.5, lastPx: null,
  raf: 0, lastTs: 0,
  pal: null
};

function resizeAkWave() {
  const c = $("akWave");
  if (!c) return;
  const r = c.getBoundingClientRect();
  if (!r.width || !r.height) return;
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  akWave.w = r.width;
  akWave.h = r.height;
  akWave.dpr = dpr;
  c.width = Math.max(1, Math.round(r.width * dpr));
  c.height = Math.max(1, Math.round(r.height * dpr));
  akWave.ctx = c.getContext("2d");
  akWave.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
}

function drawAkWave() {
  const { ctx, w, h } = akWave;
  if (!ctx || !w || !h) return;
  if (!akWave.pal) {
    const cs = getComputedStyle(document.documentElement);
    const tok = (k) => cs.getPropertyValue(k).trim();
    akWave.pal = {
      s1: tok("--ak-wave-s1"), f1: tok("--ak-wave-f1"),
      s2: tok("--ak-wave-s2"), f2: tok("--ak-wave-f2"),
      s3: tok("--ak-wave-s3"), f3: tok("--ak-wave-f3"),
      sheen: tok("--ak-sheen")
    };
  }
  ctx.clearRect(0, 0, w, h);
  const a = Math.max(0, akWave.amp);
  if (a < 0.003) return;

  const p = akWave.pal;
  const cx = akWave.peakX * w;
  const energy = a * (1 + akWave.boost);

  // Subtle pointer-following translucent optical sheen
  const rg = ctx.createRadialGradient(cx, h * 0.5, 4, cx, h * 0.5, Math.max(62, w * 0.34));
  rg.addColorStop(0, p.sheen);
  rg.addColorStop(1, "transparent");
  ctx.globalAlpha = Math.min(1, a * 0.85);
  ctx.fillStyle = rg;
  ctx.fillRect(0, 0, w, h);

  // Three layered translucent white harmonic ribbons
  const layers = [
    { stroke: p.s3, fill: p.f3, freq: 2.3, speed: -1.15, shift: 2.1, maxA: 10.5, lw: 1.0, yOff: 4.5 },
    { stroke: p.s2, fill: p.f2, freq: 3.1, speed: 1.45,  shift: 0.9, maxA: 12.0, lw: 1.15, yOff: 2.0 },
    { stroke: p.s1, fill: p.f1, freq: 4.0, speed: 2.05,  shift: 0.0, maxA: 13.5, lw: 1.35, yOff: 0.0 }
  ];
  const baseY = h * 0.54;
  const steps = Math.max(36, Math.round(w / 4));

  for (const L of layers) {
    const ys = new Float32Array(steps + 1);
    for (let i = 0; i <= steps; i++) {
      const u = i / steps;
      const edge = Math.pow(Math.sin(Math.PI * u), 1.3);
      const dist = (u - akWave.peakX) / 0.28;
      const focus = 0.42 + 0.78 * Math.exp(-dist * dist);
      const ph = u * Math.PI * 2 * L.freq - akWave.phase * L.speed + L.shift;
      const mod = 0.72 + 0.28 * Math.sin(u * Math.PI * 3 + akWave.phase * 1.1 + L.shift);
      ys[i] = baseY + L.yOff + Math.sin(ph) * L.maxA * energy * edge * focus * mod;
    }

    // Translucent silk fill below ribbon
    ctx.beginPath();
    ctx.moveTo(0, h);
    for (let i = 0; i <= steps; i++) ctx.lineTo((i / steps) * w, ys[i]);
    ctx.lineTo(w, h);
    ctx.closePath();
    ctx.globalAlpha = Math.min(1, a);
    ctx.fillStyle = L.fill;
    ctx.fill();

    // Crisp glowing white harmonic hairline
    ctx.beginPath();
    for (let i = 0; i <= steps; i++) {
      const x = (i / steps) * w;
      if (i === 0) ctx.moveTo(x, ys[i]);
      else ctx.lineTo(x, ys[i]);
    }
    ctx.strokeStyle = L.stroke;
    ctx.lineWidth = L.lw;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.stroke();
  }
  ctx.globalAlpha = 1;
}

function stepAkWave(ts) {
  const dt = akWave.lastTs ? Math.min(0.032, Math.max(0.001, (ts - akWave.lastTs) / 1000)) : 0.016;
  akWave.lastTs = ts;

  const target = akWave.active ? 1 : 0;
  const k = akWave.active ? 150 : 120;
  const c = akWave.active ? 19 : 21;
  const acc = k * (target - akWave.amp) - c * akWave.vAmp;
  akWave.vAmp += acc * dt;
  akWave.amp += akWave.vAmp * dt;
  if (akWave.amp < 0) { akWave.amp = 0; if (!akWave.active) akWave.vAmp = 0; }

  akWave.boost *= Math.exp(-dt * 4.8);
  akWave.peakX += (akWave.targetX - akWave.peakX) * Math.min(1, dt * 11);
  akWave.phase += dt * (2.6 + akWave.boost * 2.4);

  drawAkWave();

  if (!akWave.active && akWave.amp < 0.003 && Math.abs(akWave.vAmp) < 0.02) {
    akWave.amp = akWave.vAmp = akWave.boost = 0;
    if (akWave.ctx) akWave.ctx.clearRect(0, 0, akWave.w, akWave.h);
    $("btnToggleAudio")?.classList.remove("is-waving");
    akWave.raf = 0;
    akWave.lastTs = 0;
    return;
  }
  akWave.raf = requestAnimationFrame(stepAkWave);
}

function kickAkWave() {
  if (reducedMotion()) return;
  if (!akWave.w) resizeAkWave();
  $("btnToggleAudio")?.classList.add("is-waving");
  if (!akWave.raf) {
    akWave.lastTs = 0;
    akWave.raf = requestAnimationFrame(stepAkWave);
  }
}

export function initAkWave() {
  const btn = $("btnToggleAudio");
  if (!btn) return;
  const finePointer = () => window.matchMedia && window.matchMedia("(hover: hover) and (pointer: fine)").matches;

  const setX = (clientX) => {
    const r = btn.getBoundingClientRect();
    if (!r.width) return;
    const u = Math.max(0.08, Math.min(0.92, (clientX - r.left) / r.width));
    if (akWave.lastPx !== null) {
      const speed = Math.abs(clientX - akWave.lastPx);
      akWave.boost = Math.min(0.65, akWave.boost + speed * 0.012);
    }
    akWave.lastPx = clientX;
    akWave.targetX = u;
  };

  btn.addEventListener("pointerenter", (e) => {
    if (!finePointer() || reducedMotion()) return;
    akWave.lastPx = null;
    setX(e.clientX);
    akWave.peakX = akWave.targetX;
    akWave.active = true;
    akWave.boost = Math.max(akWave.boost, 0.28);
    kickAkWave();
  });
  btn.addEventListener("pointermove", (e) => {
    if (!akWave.active || !finePointer()) return;
    setX(e.clientX);
  }, { passive: true });
  btn.addEventListener("pointerleave", () => {
    akWave.active = false;
    akWave.lastPx = null;
    akWave.targetX = 0.5;
  });
  btn.addEventListener("pointerdown", () => {
    if (reducedMotion()) return;
    akWave.boost = Math.min(0.75, akWave.boost + 0.5);
    if (!akWave.active) {
      akWave.amp = Math.max(akWave.amp, 0.45);
      kickAkWave();
    }
  });
  btn.addEventListener("focus", () => {
    if (!btn.matches(":focus-visible") || reducedMotion()) return;
    akWave.targetX = 0.5;
    akWave.active = true;
    kickAkWave();
  });
  btn.addEventListener("blur", () => {
    akWave.active = false;
  });

  if (window.ResizeObserver) {
    new ResizeObserver(() => resizeAkWave()).observe(btn);
  }
  resizeAkWave();
}


/* ───────── Dynamic Island Oscilloscope Docking (Auto 6s + Manual Morph) ───────── */
const AUTO_DOCK_MS = 6000;
const dockState = {
  docked: false,
  morphing: false,
  userPinned: false,
  hoveringDeck: false,
  remainMs: AUTO_DOCK_MS,
  timerId: 0,
  lastTick: 0,
  miniCtx: null,
  miniW: 0,
  miniH: 0,
  miniDpr: 1,
  anim: null
};

export function alignMiniIslandUnderRail() {
  const anchor = $("miniIslandAnchor");
  const rail = $("pipeRail") || $("stageLane");
  const dock = $("liveIslandDock");
  if (!anchor || !rail || !dock) return;
  if (window.innerWidth <= 1020) {
    anchor.style.setProperty("--mi-dx", "0px");
    return;
  }
  const rr = rail.getBoundingClientRect();
  const dr = dock.getBoundingClientRect();
  if (!rr.width || !dr.width) return;
  const dx = (rr.left + rr.width * 0.5) - (dr.left + dr.width * 0.5);
  const maxShift = Math.max(0, dr.width * 0.25);
  const clamped = Math.max(-maxShift, Math.min(maxShift, dx));
  anchor.style.setProperty("--mi-dx", `${clamped.toFixed(1)}px`);
}

function resizeMiniWave() {
  const c = $("miniWaveCanvas");
  if (!c) return;
  const r = c.getBoundingClientRect();
  const w = Math.max(88, Math.round(r.width || 156));
  const h = Math.max(22, Math.round(r.height || 26));
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  dockState.miniW = w;
  dockState.miniH = h;
  dockState.miniDpr = dpr;
  c.width = w * dpr;
  c.height = h * dpr;
  dockState.miniCtx = c.getContext("2d");
  dockState.miniCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
}

function drawMiniIslandWave(ts = performance.now()) {
  const c = $("miniWaveCanvas");
  if (!c) return;
  if (!dockState.miniCtx || !dockState.miniW) resizeMiniWave();
  const { miniCtx: ctx, miniW: w, miniH: h } = dockState;
  if (!ctx || !w || !h) return;

  if (!vp.colors) {
    const cs = getComputedStyle(document.documentElement);
    const tok = (k) => cs.getPropertyValue(k).trim();
    vp.colors = {
      gridMid: tok("--scope-grid-mid"),
      gridSub: tok("--scope-grid-sub"),
      gridV: tok("--scope-grid-v"),
      scale: tok("--on-dark-subtle"),
      chA: tok("--primary-on-dark"),
      chAPeak: tok("--primary-on-dark-peak"),
      chAHot: tok("--status-live-dot"),
      chAHotPeak: tok("--status-live-peak"),
      chB: tok("--status-ok-dot"),
      chBPeak: tok("--status-ok-peak")
    };
  }
  const pal = vp.colors;
  ctx.clearRect(0, 0, w, h);

  const mid = Math.round(h * 0.5) + 0.5;
  const amp = Math.max(6, h * 0.5 - 2.5);
  const step = 4.6;
  const barW = 2.4;
  const cols = Math.max(12, Math.floor((w - 2) / step));
  const startX = (w - (cols * step - (step - barW))) * 0.5;

  // Center zero axis hairline
  ctx.strokeStyle = pal.gridMid;
  ctx.lineWidth = 0.75;
  ctx.beginPath();
  ctx.moveTo(2, mid);
  ctx.lineTo(w - 2, mid);
  ctx.stroke();

  const drawHalf = (hist, smooth, dir) => {
    const len = hist.length;
    const curNorm = Math.sqrt(Math.max(0, Math.min(100, smooth)) / 100);
    const breath = 0.08 + 0.045 * Math.sin(ts * 0.004 + (dir < 0 ? 0 : 1.7));
    for (let i = 0; i < cols; i++) {
      const u = cols > 1 ? i / (cols - 1) : 0.5;
      const env = 0.55 + 0.45 * Math.sin(Math.PI * u);
      const hi = len - cols + i;
      const sample = hi >= 0 ? hist[hi] : 0;
      let norm = Math.sqrt(Math.max(0, Math.min(100, sample)) / 100);
      // Blend gentle live symmetric energy so incoming sound visibly dances across the mini island
      const liveRipple = curNorm * (0.45 + 0.55 * Math.abs(Math.sin(u * Math.PI * 3.5 + ts * (dir < 0 ? 0.011 : -0.013))));
      norm = Math.max(norm * 0.9, liveRipple * 0.78) * env;
      const bh = Math.max(1.5, Math.max(breath, norm) * amp);
      const x = startX + i * step;
      const isHot = dir < 0 && norm > 0.78;
      ctx.globalAlpha = 0.34 + 0.66 * Math.min(1, norm * 1.4 + 0.18);
      ctx.fillStyle = dir < 0 ? (isHot ? pal.chAHot : pal.chA) : pal.chB;
      if (dir < 0) rRect(ctx, x, mid - 1 - bh, barW, bh, barW * 0.5);
      else rRect(ctx, x, mid + 1, barW, bh, barW * 0.5);
    }
    ctx.globalAlpha = 1;
  };

  drawHalf(vp.hist.loopback, vp.smooth.loopback, -1); // Upper: Blue (Feishu / listening)
  drawHalf(vp.hist.mic, vp.smooth.mic, 1);           // Lower: Green (Mic / speaking)

  // Synchronize outer top (blue) & bottom (green) aura ribbons + legend highlights
  const nA = Math.sqrt(Math.max(0, Math.min(100, vp.smooth.loopback)) / 100);
  const nB = Math.sqrt(Math.max(0, Math.min(100, vp.smooth.mic)) / 100);
  const topAura = $("miAuraTop");
  const botAura = $("miAuraBot");
  if (topAura) {
    topAura.style.opacity = (0.16 + nA * 0.84).toFixed(3);
    topAura.style.transform = `scaleX(${(0.28 + nA * 0.72).toFixed(3)})`;
  }
  if (botAura) {
    botAura.style.opacity = (0.16 + nB * 0.84).toFixed(3);
    botAura.style.transform = `scaleX(${(0.28 + nB * 0.72).toFixed(3)})`;
  }
  $("miLegA")?.classList.toggle("is-hot", nA > 0.16);
  $("miLegB")?.classList.toggle("is-hot", nB > 0.16);
}

function updateDockButtonLabel() {
  const btn = $("btnDockScope");
  const lbl = $("dockScopeLbl");
  if (!btn || !lbl) return;
  btn.hidden = !vp.running;
  if (!vp.running) return;
  if (!dockState.userPinned && !dockState.docked && !dockState.hoveringDeck && dockState.remainMs > 0) {
    const s = Math.max(1, Math.ceil(dockState.remainMs / 1000));
    lbl.textContent = `收入顶栏 · ${s}s`;
  } else {
    lbl.textContent = "收入顶栏";
  }
}

function stopAutoDockTimer() {
  if (dockState.timerId) {
    clearInterval(dockState.timerId);
    dockState.timerId = 0;
  }
}

function startAutoDockTimer() {
  stopAutoDockTimer();
  if (!vp.running || dockState.docked || dockState.userPinned) {
    updateDockButtonLabel();
    return;
  }
  dockState.remainMs = AUTO_DOCK_MS;
  dockState.lastTick = performance.now();
  updateDockButtonLabel();
  dockState.timerId = setInterval(() => {
    const now = performance.now();
    const dt = now - dockState.lastTick;
    dockState.lastTick = now;
    if (!vp.running || dockState.docked || dockState.userPinned) {
      stopAutoDockTimer();
      updateDockButtonLabel();
      return;
    }
    if (!dockState.hoveringDeck) {
      dockState.remainMs = Math.max(0, dockState.remainMs - dt);
    }
    updateDockButtonLabel();
    if (dockState.remainMs <= 0) {
      stopAutoDockTimer();
      dockScope(true, false);
    }
  }, 250);
}

function finishIslandMorph() {
  const morph = $("islandMorph");
  const scope = $("scopeShell");
  if (dockState.anim) {
    try { dockState.anim.cancel(); } catch (_) {}
    dockState.anim = null;
  }
  if (morph) morph.style.display = "none";
  if (scope) scope.classList.remove("is-morph-hide");
  dockState.morphing = false;
}

export function dockScope(toDock, manual = false) {
  const app = document.querySelector(".app");
  const scope = $("scopeShell");
  const dock = $("liveIslandDock");
  const mini = $("miniIsland");
  const morph = $("islandMorph");
  const tb = document.querySelector(".titlebar");
  if (!app || !scope || !dock || !mini) return;

  if (toDock && !vp.running) return;
  if (toDock === dockState.docked && !dockState.morphing) return;

  finishIslandMorph();
  stopAutoDockTimer();

  if (manual) dockState.userPinned = !toDock;
  dockState.docked = toDock;
  dock.setAttribute("aria-hidden", String(!toDock));
  alignMiniIslandUnderRail();

  const useMotion = !reducedMotion() && morph && typeof morph.animate === "function";

  if (toDock) {
    const from = scope.getBoundingClientRect();
    mini.classList.remove("is-shown", "is-catch");
    app.classList.add("is-docked");

    const targetW = Math.min(window.innerWidth - 20, Math.max(280, mini.offsetWidth || 348));
    const targetH = 36;
    const railRect = $("pipeRail")?.getBoundingClientRect();
    const tbRect = tb?.getBoundingClientRect();
    const cx = (window.innerWidth > 1020 && railRect && railRect.width)
      ? (railRect.left + railRect.width * 0.5)
      : (window.innerWidth * 0.5);
    const toLeft = Math.max(10, Math.min(window.innerWidth - targetW - 10, cx - targetW * 0.5));
    const toTop = (tbRect ? tbRect.bottom : 48) + 7;

    const revealMini = (bounce) => {
      finishIslandMorph();
      alignMiniIslandUnderRail();
      resizeMiniWave();
      drawMiniIslandWave(performance.now());
      mini.classList.add("is-shown");
      if (bounce) {
        mini.classList.remove("is-catch");
        void mini.offsetWidth;
        mini.classList.add("is-catch");
        triggerRailBreath();
      }
      requestAnimationFrame(hooks.syncConflictOverflow);
      setTimeout(hooks.syncConflictOverflow, 440);
    };

    if (!useMotion || from.width < 20 || from.height < 20) {
      revealMini(false);
      return;
    }

    dockState.morphing = true;
    scope.classList.add("is-morph-hide");
    morph.style.display = "block";
    const midW = from.width * 0.42 + targetW * 0.58;
    const midH = Math.max(targetH, from.height * 0.34);
    const midLeft = (from.left + from.width * 0.5) * 0.25 + cx * 0.75 - midW * 0.5;
    const midTop = from.top * 0.22 + toTop * 0.78;

    dockState.anim = morph.animate([
      { left: `${from.left}px`, top: `${from.top}px`, width: `${from.width}px`, height: `${from.height}px`, borderRadius: "18px", opacity: 1 },
      { left: `${midLeft}px`, top: `${midTop}px`, width: `${midW}px`, height: `${midH}px`, borderRadius: "9999px", opacity: 1, offset: 0.62 },
      { left: `${toLeft}px`, top: `${toTop}px`, width: `${targetW}px`, height: `${targetH}px`, borderRadius: "9999px", opacity: 1 }
    ], {
      duration: 430,
      easing: "cubic-bezier(.22, 1.06, .36, 1)",
      fill: "forwards"
    });
    dockState.anim.onfinish = () => { if (dockState.docked) revealMini(true); };
  } else {
    const from = mini.getBoundingClientRect();
    mini.classList.remove("is-shown", "is-catch");
    app.classList.remove("is-docked");
    updateDockButtonLabel();

    const revealFull = () => {
      finishIslandMorph();
      vpDraw(performance.now());
      requestAnimationFrame(hooks.syncConflictOverflow);
      setTimeout(hooks.syncConflictOverflow, 440);
    };

    if (!useMotion || from.width < 20 || from.height < 20) {
      revealFull();
      return;
    }

    dockState.morphing = true;
    scope.classList.add("is-morph-hide");
    const tbRect = tb?.getBoundingClientRect();
    const deckEl = $("acousticDeck");
    const isDesktop = window.innerWidth > 1020;
    const sideW = window.innerWidth <= 1280 ? (250 + 304) : (274 + 348);
    const toW = isDesktop ? Math.max(220, (deckEl ? deckEl.clientWidth : window.innerWidth) - 32 - 24 - sideW) : (window.innerWidth - 20);
    const toLeft = isDesktop ? (16 + (window.innerWidth <= 1280 ? 250 : 274) + 12) : 10;
    const toTop = (tbRect ? tbRect.bottom : 48) + 12;
    const toH = isDesktop ? 152 : 140;

    morph.style.display = "block";
    dockState.anim = morph.animate([
      { left: `${from.left}px`, top: `${from.top}px`, width: `${from.width}px`, height: `${from.height}px`, borderRadius: "9999px", opacity: 1 },
      { left: `${toLeft}px`, top: `${toTop}px`, width: `${toW}px`, height: `${toH}px`, borderRadius: "18px", opacity: 1 }
    ], {
      duration: 360,
      easing: "cubic-bezier(.22, 1.02, .36, 1)",
      fill: "forwards"
    });
    dockState.anim.onfinish = () => { if (!dockState.docked) revealFull(); };
  }
}

export function syncAutoDockOnAudio(on) {
  if (on) {
    dockState.userPinned = false;
    dockState.hoveringDeck = false;
    updateDockButtonLabel();
    startAutoDockTimer();
  } else {
    stopAutoDockTimer();
    dockState.userPinned = false;
    updateDockButtonLabel();
    if (dockState.docked) dockScope(false, false);
  }
}

export function initDynamicIslandDock() {
  const pauseTargets = document.querySelectorAll("#acousticDeck .cc-row, #acousticDeck .patch-pod");
  const mini = $("miniIsland");
  pauseTargets.forEach((el) => {
    el.addEventListener("pointerenter", () => {
      dockState.hoveringDeck = true;
      updateDockButtonLabel();
    });
    el.addEventListener("pointerleave", () => {
      dockState.hoveringDeck = false;
      dockState.lastTick = performance.now();
      updateDockButtonLabel();
    });
  });
  if (mini) {
    mini.addEventListener("click", () => dockScope(false, true));
    mini.addEventListener("keydown", (e) => {
      if (e.target !== mini) return;
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        dockScope(false, true);
      }
    });
  }
  window.addEventListener("resize", () => {
    alignMiniIslandUnderRail();
    if (dockState.docked) resizeMiniWave();
  }, { passive: true });
  updateDockButtonLabel();
}
