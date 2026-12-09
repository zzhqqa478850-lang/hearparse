/* 听析 HearParse 官网交互与版本加载（零外部依赖，支持离线 file:// 与 GitHub Pages） */
(function () {
  "use strict";

  const SITE = Object.assign(
    { githubOwner: "", githubRepo: "hearparse", releaseTimeoutMs: 4500 },
    window.HEARPARSE_SITE || {}
  );
  const FALLBACK = window.HEARPARSE_RELEASE && window.HEARPARSE_RELEASE.latest
    ? window.HEARPARSE_RELEASE.latest
    : null;

  const REDUCE_MQ = window.matchMedia("(prefers-reduced-motion: reduce)");
  let reducedMotion = REDUCE_MQ.matches;

  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

  /* ---------- 工具 ---------- */
  function formatSizeMB(bytes) {
    if (!bytes || !Number.isFinite(bytes)) return "";
    const mb = bytes / (1024 * 1024);
    return mb >= 1024 ? (mb / 1024).toFixed(2) + " GB" : Math.round(mb) + " MB";
  }

  function shortVersion(ver) {
    const clean = String(ver || "1.0.0").replace(/^v/i, "");
    const parts = clean.split(".");
    if (parts.length >= 3 && parts[2] === "0") return parts[0] + "." + parts[1];
    return clean;
  }

  function detectOS() {
    const uad = navigator.userAgentData && navigator.userAgentData.platform
      ? String(navigator.userAgentData.platform).toLowerCase()
      : "";
    const ua = (navigator.userAgent || "").toLowerCase();
    const plat = (navigator.platform || "").toLowerCase();
    const s = uad || plat || ua;
    if (/iphone|ipad|ipod|android|mobile/.test(ua)) return "mobile";
    if (s.includes("win")) return "win";
    if (s.includes("mac")) return "mac";
    if (s.includes("linux") || s.includes("x11")) return "linux";
    return "unknown";
  }

  function announce(msg) {
    let region = $("#srLive");
    if (!region) {
      region = document.createElement("span");
      region.id = "srLive";
      region.setAttribute("aria-live", "polite");
      region.style.cssText =
        "position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap;";
      document.body.appendChild(region);
    }
    region.textContent = "";
    requestAnimationFrame(() => { region.textContent = msg; });
  }

  /* ---------- GitHub 链接绑定 ---------- */
  function applyGitHubLinks(releaseUrl, versionTag) {
    const owner = (SITE.githubOwner || "").trim();
    const repo = (SITE.githubRepo || "hearparse").trim() || "hearparse";
    const base = owner ? `https://github.com/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}` : "";

    $$("[data-gh-link]").forEach((a) => {
      const kind = a.getAttribute("data-gh-link");
      if (!base) {
        a.removeAttribute("href");
        a.setAttribute("role", "link");
        a.setAttribute("aria-disabled", "true");
        a.classList.add("is-pending");
        a.title = "发布页将在正式上线时开放";
        return;
      }
      let url = base;
      if (kind === "releases") url = `${base}/releases`;
      else if (kind === "issues") url = `${base}/issues`;
      else if (kind === "license") url = `${base}/blob/main/LICENSE`;
      else if (kind === "notices") url = `${base}/blob/main/THIRD_PARTY_NOTICES.md`;
      else if (kind === "release") {
        url = releaseUrl || (versionTag ? `${base}/releases/tag/${encodeURIComponent(versionTag)}` : `${base}/releases/latest`);
      }
      a.href = url;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.removeAttribute("aria-disabled");
      a.removeAttribute("role");
      a.classList.remove("is-pending");
      a.removeAttribute("title");
    });
  }

  /* ---------- 渲染版本与下载信息 ---------- */
  const userOS = detectOS();

  function renderRelease(rel) {
    if (!rel) return;
    const ver = String(rel.version || "1.0.0").replace(/^v/i, "");
    const verFull = "v" + ver;
    const tag = rel.tag || verFull;

    $$('[data-rel="version"]').forEach((el) => { el.textContent = shortVersion(ver); });
    $$('[data-rel="version-full"]').forEach((el) => { el.textContent = verFull; });
    if (rel.date) {
      $$('[data-rel="date"]').forEach((el) => { el.textContent = rel.date; });
    }

    const platforms = rel.platforms || {};
    const win = platforms.win || {};
    const winAssets = Array.isArray(win.assets) ? win.assets : [];
    const setup = winAssets.find((a) => a.kind === "setup") || winAssets[0];
    const portable = winAssets.find((a) => a.kind === "portable");

    if (setup && setup.size) {
      const mb = formatSizeMB(setup.size);
      $$('[data-rel="setup-size"]').forEach((el) => { el.textContent = mb; });
    }

    // 线上访问（非本地 file://）且已配置 githubOwner 时，将兜底相对路径转为 GitHub Releases 直链，
    // 防止 GitHub API 超时或限流时下载按钮落到 404
    const owner = (SITE.githubOwner || "").trim();
    const repo = (SITE.githubRepo || "hearparse").trim() || "hearparse";
    const isFileProto = window.location && window.location.protocol === "file:";
    const resolveAssetUrl = (asset) => {
      if (!asset) return "#download";
      const rawUrl = asset.url || "";
      if (owner && !isFileProto && asset.name && (!rawUrl || rawUrl.startsWith("../release/"))) {
        return `https://github.com/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/releases/download/${encodeURIComponent(tag)}/${encodeURIComponent(asset.name)}`;
      }
      return rawUrl || "#download";
    };
    const setupResolved = setup ? Object.assign({}, setup, { url: resolveAssetUrl(setup) }) : null;

    // 绑定 Windows 资产按钮与校验值
    const bindAsset = (kind, asset, extLabel) => {
      const btn = $(`[data-asset="${kind}"]`);
      const meta = $(`[data-asset-meta="${kind}"]`);
      const hashWrap = $(`[data-hash="${kind}"]`);
      if (!asset) {
        if (btn) btn.hidden = true;
        if (hashWrap) hashWrap.hidden = true;
        return;
      }
      if (btn) {
        btn.hidden = false;
        btn.href = resolveAssetUrl(asset);
        if (asset.name) btn.setAttribute("download", asset.name);
      }
      if (meta) {
        const sizeStr = formatSizeMB(asset.size);
        meta.textContent = sizeStr ? `${extLabel} · ${sizeStr}` : extLabel;
      }
      if (hashWrap) {
        const valEl = $("[data-hash-val]", hashWrap);
        const copyBtn = $("[data-copy]", hashWrap);
        if (asset.sha256) {
          hashWrap.hidden = false;
          if (valEl) valEl.textContent = asset.sha256;
          if (copyBtn) {
            copyBtn.dataset.copyValue = asset.sha256;
            copyBtn.disabled = false;
          }
        } else {
          hashWrap.hidden = true;
        }
      }
    };

    bindAsset("setup", setup, ".exe");
    bindAsset("portable", portable, ".zip");

    // 同步 PowerShell 校验命令中的文件名
    const cmdEl = $("#hashCmd");
    if (cmdEl && setup && setup.name) {
      cmdEl.textContent = `Get-FileHash .\\${setup.name} -Algorithm SHA256`;
    }

    // 若未来 macOS / Linux 也在 GitHub Releases 上架，动态激活卡片
    renderFuturePlatform("mac", platforms.mac, ".dmg");
    renderFuturePlatform("linux", platforms.linux, "");

    // 按当前系统高亮对应卡片并设置首屏主按钮
    applyOSHighlight(platforms, setupResolved);
    applyGitHubLinks(rel.htmlUrl, tag);
  }

  function renderFuturePlatform(osKey, info, defaultExt) {
    if (!info || info.status !== "available" || !Array.isArray(info.assets) || !info.assets.length) {
      return;
    }
    const card = $(`.dl-card[data-os="${osKey}"]`);
    if (!card) return;
    card.classList.remove("is-planned");
    const badge = $("[data-dl-status]", card);
    if (badge) badge.textContent = "可下载";
    const req = $("[data-dl-req]", card);
    if (req && info.requirement) req.textContent = info.requirement;
    const soon = $(".dl-soon", card);
    if (soon) soon.hidden = true;

    let actions = $(".dl-actions", card);
    if (!actions) {
      actions = document.createElement("div");
      actions.className = "dl-actions";
      card.appendChild(actions);
    }
    actions.textContent = "";
    info.assets.forEach((asset, idx) => {
      const a = document.createElement("a");
      a.className = idx === 0 ? "pill pill-lg pill-block" : "pill-ghost pill-block";
      a.href = asset.url;
      a.setAttribute("download", asset.name);
      const ext = defaultExt || (asset.name.includes(".") ? "." + asset.name.split(".").pop() : "");
      const label = asset.kind === "dmg" ? "下载安装包"
        : asset.kind === "appimage" ? "下载 AppImage"
        : asset.kind === "deb" ? "下载 deb 包"
        : "下载";
      a.textContent = label;
      const meta = document.createElement("span");
      meta.className = "pill-meta";
      const sizeStr = formatSizeMB(asset.size);
      meta.textContent = sizeStr ? `${ext} · ${sizeStr}` : ext;
      a.appendChild(meta);
      actions.appendChild(a);
    });
  }

  function applyOSHighlight(platforms, winSetup) {
    $$(".dl-card").forEach((c) => c.classList.remove("is-you"));
    const hint = $("#osHint");
    const heroBtn = $("#heroDownload");
    const heroLbl = heroBtn ? $("[data-dl-label]", heroBtn) : null;

    if (userOS === "win") {
      const winCard = $("#dlWin");
      if (winCard) {
        winCard.classList.add("is-you");
        const b = $("[data-dl-status]", winCard);
        if (b) b.textContent = "适合你的电脑";
      }
      if (hint) {
        hint.textContent = "已识别你的系统：Windows（推荐使用安装版，含离线语音模型）";
        hint.hidden = false;
      }
      if (heroBtn && winSetup && winSetup.url) {
        heroBtn.href = winSetup.url;
        if (winSetup.name) heroBtn.setAttribute("download", winSetup.name);
      }
      if (heroLbl) heroLbl.textContent = "下载 Windows 版";
      return;
    }

    if (userOS === "mac" || userOS === "linux") {
      const label = userOS === "mac" ? "macOS" : "Linux";
      const card = $(`.dl-card[data-os="${userOS}"]`);
      const pInfo = platforms[userOS];
      if (card) card.classList.add("is-you");

      if (pInfo && pInfo.status === "available" && pInfo.assets && pInfo.assets[0]) {
        const b = card && $("[data-dl-status]", card);
        if (b) b.textContent = "适合你的电脑";
        if (hint) {
          hint.textContent = `已识别你的系统：${label}`;
          hint.hidden = false;
        }
        if (heroBtn) {
          heroBtn.href = pInfo.assets[0].url;
          heroBtn.setAttribute("download", pInfo.assets[0].name);
        }
        if (heroLbl) heroLbl.textContent = `下载 ${label} 版`;
      } else {
        if (hint) {
          hint.textContent = `已识别你的系统：${label} 版即将推出，当前提供 Windows 版下载。`;
          hint.hidden = false;
        }
        if (heroBtn) {
          heroBtn.href = "#download";
          heroBtn.removeAttribute("download");
        }
        if (heroLbl) heroLbl.textContent = "查看 Windows 版下载";
      }
      return;
    }

    // 移动端或未知平台：主按钮滚动到下载区
    if (heroBtn) {
      heroBtn.href = "#download";
      heroBtn.removeAttribute("download");
    }
    if (userOS === "mobile" && hint) {
      hint.textContent = "听析为电脑桌面应用，请在 Windows 电脑上打开本页下载安装。";
      hint.hidden = false;
    }
  }

  /* ---------- 从 GitHub Releases 读取最新版本（仅在配置了 githubOwner 后触发） ---------- */
  function parseBodyHashes(body) {
    const map = {};
    if (!body) return map;
    const rx = /\b([0-9a-fA-F]{64})\s+\*?([^\s`]+)\b/g;
    let m;
    while ((m = rx.exec(body)) !== null) {
      map[m[2]] = m[1].toLowerCase();
    }
    return map;
  }

  async function refreshFromGitHub() {
    const owner = (SITE.githubOwner || "").trim();
    const repo = (SITE.githubRepo || "hearparse").trim() || "hearparse";
    if (!owner) return;

    const url = `https://api.github.com/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/releases/latest`;
    const ctrl = typeof AbortController === "function" ? new AbortController() : null;
    const timer = ctrl ? setTimeout(() => ctrl.abort(), SITE.releaseTimeoutMs || 4500) : null;

    try {
      const res = await fetch(url, {
        headers: { Accept: "application/vnd.github+json" },
        signal: ctrl ? ctrl.signal : undefined,
      });
      if (!res.ok) return;
      const gh = await res.json();
      if (!gh || !gh.tag_name) return;

      const ver = String(gh.tag_name).replace(/^v/i, "");
      const date = gh.published_at ? String(gh.published_at).slice(0, 10) : (FALLBACK && FALLBACK.date) || "";
      const bodyHashes = parseBodyHashes(gh.body || "");

      // 若版本与内置兜底一致，保留内置的 SHA-256 校验值
      const fbHashes = {};
      if (FALLBACK && String(FALLBACK.version).replace(/^v/i, "") === ver && FALLBACK.platforms) {
        Object.values(FALLBACK.platforms).forEach((p) => {
          (p.assets || []).forEach((a) => {
            if (a.name && a.sha256) fbHashes[a.name] = a.sha256;
          });
        });
      }

      const raw = Array.isArray(gh.assets) ? gh.assets : [];
      const pick = (patterns) => {
        const list = [];
        patterns.forEach(([kind, rx]) => {
          const hit = raw.find((a) => a && a.name && rx.test(a.name));
          if (hit) {
            list.push({
              kind,
              name: hit.name,
              size: hit.size,
              sha256: bodyHashes[hit.name] || fbHashes[hit.name] || "",
              url: hit.browser_download_url,
            });
          }
        });
        return list;
      };

      const winA = pick([
        ["setup", /-win-x64-Setup\.exe$/i],
        ["portable", /-win-x64-portable\.zip$/i],
      ]);
      const macA = pick([["dmg", /-mac(os)?-(universal|arm64|x64)\.dmg$/i]]);
      const linA = pick([
        ["appimage", /-linux-x(64|86_64)\.AppImage$/i],
        ["deb", /-linux-(amd64|x64)\.deb$/i],
      ]);

      const next = {
        version: ver,
        tag: gh.tag_name,
        date,
        htmlUrl: gh.html_url || "",
        platforms: {
          win: winA.length
            ? { status: "available", label: "Windows", requirement: "Windows 10 1809+ / Windows 11 · x64", assets: winA }
            : (FALLBACK && FALLBACK.platforms && FALLBACK.platforms.win) || { status: "planned" },
          mac: macA.length
            ? { status: "available", label: "macOS", requirement: "Apple 芯片与 Intel", assets: macA }
            : { status: "planned", label: "macOS", requirement: "Apple 芯片与 Intel · 规划中" },
          linux: linA.length
            ? { status: "available", label: "Linux", requirement: "x64 · AppImage / deb", assets: linA }
            : { status: "planned", label: "Linux", requirement: "x64 · AppImage / deb · 规划中" },
        },
      };
      renderRelease(next);
    } catch (_) {
      // 网络不可达或超时：静默沿用 releases.js 兜底数据
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  /* ---------- 复制按钮 ---------- */
  async function writeClipboard(text) {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return;
    }
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.cssText = "position:fixed;left:-9999px;top:0;opacity:0;";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    if (!ok) throw new Error("copy failed");
  }

  function initCopyButtons() {
    document.addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-copy], [data-copy-target]");
      if (!btn) return;
      let text = btn.dataset.copyValue || "";
      if (!text && btn.dataset.copyTarget) {
        const target = document.getElementById(btn.dataset.copyTarget);
        text = target ? target.textContent.trim() : "";
      }
      if (!text || text === "—") return;

      const iconOnly = btn.hasAttribute("data-copy-icon");
      const orig = btn.dataset.origLabel || (iconOnly ? (btn.title || "") : btn.textContent);
      btn.dataset.origLabel = orig;
      try {
        await writeClipboard(text);
        if (iconOnly) btn.title = "已复制邮箱";
        else btn.textContent = "已复制 ✓";
        btn.classList.add("is-done");
        announce("已复制到剪贴板");
      } catch (_) {
        if (iconOnly) btn.title = "请手动复制";
        else btn.textContent = "请手动复制";
        announce("复制失败，请手动选中复制");
      }
      clearTimeout(btn._copyTimer);
      btn._copyTimer = setTimeout(() => {
        if (iconOnly) btn.title = orig;
        else btn.textContent = orig;
        btn.classList.remove("is-done");
      }, 1800);
    });
  }

  /* ---------- 联系方式绑定、二维码放大弹窗与提示锚点 ---------- */
  function initContactAndQR() {
    const contact = SITE.contact || {};
    const email = String(contact.email || "").trim();
    const subject = String(contact.emailSubject || "[听析 HearParse 反馈]").trim();
    if (email) {
      const mailto = `mailto:${email}?subject=${encodeURIComponent(subject)}`;
      $$("[data-contact-mailto]").forEach((a) => { a.href = mailto; });
      $$("[data-contact-email]").forEach((el) => { el.textContent = email; });
      $$("[data-contact-copy]").forEach((btn) => { btn.dataset.copyValue = email; });
    }

    const qrs = Array.isArray(contact.qrs) ? contact.qrs : [];
    const qrMap = {};
    qrs.forEach((item) => { if (item && item.id) qrMap[item.id] = item; });

    const dialog = $("#qrDialog");
    const closeBtn = $("#qrDialogClose");
    const lblEl = $("#qrDialogLabel");
    const titleEl = $("#qrDialogTitle");
    const imgEl = $("#qrDialogImg");
    const handleRow = $("#qrDialogHandleRow");
    const handleText = $("#qrDialogHandleText");
    const copyBtn = $("#qrDialogCopy");
    const hintEl = $("#qrDialogHint");
    let lastTrigger = null;

    function openQR(id, trigger) {
      const info = qrMap[id];
      if (!dialog || !info) return;
      lastTrigger = trigger || document.activeElement;
      if (lblEl) lblEl.textContent = info.label || "";
      if (titleEl) titleEl.textContent = info.name || info.label || "";
      if (imgEl) {
        imgEl.src = info.image || "";
        imgEl.alt = info.alt || `${info.label || ""}二维码`;
      }
      if (handleRow && handleText && copyBtn) {
        if (info.handle) {
          handleRow.hidden = false;
          handleText.textContent = info.handleLabel ? `${info.handleLabel} ${info.handle}` : info.handle;
          copyBtn.dataset.copyValue = info.handle;
          copyBtn.textContent = copyBtn.dataset.origLabel || "复制";
          copyBtn.classList.remove("is-done");
        } else {
          handleRow.hidden = true;
        }
      }
      if (hintEl) hintEl.textContent = info.hint || "";

      if (typeof dialog.showModal === "function") {
        if (!dialog.open) dialog.showModal();
      } else {
        dialog.setAttribute("open", "");
      }
      if (closeBtn) closeBtn.focus();
    }

    function closeQR() {
      if (!dialog || !dialog.open) return;
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
    }

    document.addEventListener("click", (e) => {
      const trigger = e.target.closest("[data-open-qr]");
      if (trigger) {
        openQR(trigger.getAttribute("data-open-qr"), trigger);
        return;
      }
      const ssLink = e.target.closest('a[href="#smartscreenTip"]');
      if (ssLink) {
        const det = $("#smartscreenTip");
        if (det) {
          e.preventDefault();
          det.open = true;
          det.scrollIntoView({ behavior: reducedMotion ? "auto" : "smooth", block: "center" });
          const sum = det.querySelector("summary");
          if (sum) sum.focus({ preventScroll: true });
        }
      }
    });

    if (closeBtn) closeBtn.addEventListener("click", closeQR);
    if (dialog) {
      dialog.addEventListener("click", (e) => {
        if (e.target === dialog) closeQR();
      });
      dialog.addEventListener("close", () => {
        if (lastTrigger && typeof lastTrigger.focus === "function") {
          lastTrigger.focus();
          lastTrigger = null;
        }
      });
    }
  }

  /* ---------- 顶部灵动岛双路声纹 ---------- */
  function initIslandWave() {
    const canvas = $("#islandWave");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const BARS = 22;
    let dpr = 1;
    let cw = 120;
    let ch = 22;
    let rafId = 0;

    function resize() {
      const rect = canvas.getBoundingClientRect();
      cw = Math.max(48, Math.round(rect.width || 120));
      ch = Math.max(18, Math.round(rect.height || 22));
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(cw * dpr);
      canvas.height = Math.round(ch * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    function draw(t) {
      ctx.clearRect(0, 0, cw, ch);
      const mid = ch / 2;
      const gap = cw / BARS;
      const barW = Math.max(1.5, Math.min(2.4, gap * 0.44));
      const maxH = mid - 2.2;

      // 交替起伏：模拟对方说话（上蓝）与我回应（下绿）的节奏
      const turnA = 0.52 + 0.48 * Math.sin(t * 0.9);
      const turnB = 0.52 + 0.48 * Math.sin(t * 0.9 + 2.4);

      for (let i = 0; i < BARS; i++) {
        const u = i / (BARS - 1);
        const env = Math.sin(Math.PI * u); // 两端柔和收拢
        const wA =
          0.35 +
          0.38 * Math.abs(Math.sin(t * 3.1 + i * 0.52)) +
          0.27 * Math.abs(Math.sin(t * 5.7 - i * 0.91));
        const wB =
          0.32 +
          0.40 * Math.abs(Math.sin(t * 2.7 - i * 0.47 + 1.3)) +
          0.28 * Math.abs(Math.sin(t * 6.1 + i * 0.83));

        const hA = Math.max(1.6, maxH * env * (0.28 + 0.72 * wA * turnA));
        const hB = Math.max(1.6, maxH * env * (0.28 + 0.72 * wB * turnB));
        const x = i * gap + (gap - barW) / 2;

        // 上方蓝色：会议声音（听）
        ctx.fillStyle = "#2997ff";
        roundRect(ctx, x, mid - 1 - hA, barW, hA, barW / 2);
        ctx.fill();

        // 下方绿色：我的麦克风（说）
        ctx.fillStyle = "#30d158";
        roundRect(ctx, x, mid + 1, barW, hB, barW / 2);
        ctx.fill();
      }
    }

    function roundRect(c, x, y, w, h, r) {
      const rr = Math.min(r, w / 2, h / 2);
      c.beginPath();
      c.moveTo(x + rr, y);
      c.arcTo(x + w, y, x + w, y + h, rr);
      c.arcTo(x + w, y + h, x, y + h, rr);
      c.arcTo(x, y + h, x, y, rr);
      c.arcTo(x, y, x + w, y, rr);
      c.closePath();
    }

    function tick(now) {
      if (reducedMotion || document.hidden) {
        rafId = 0;
        return;
      }
      draw(now * 0.001);
      rafId = requestAnimationFrame(tick);
    }

    function sync() {
      resize();
      if (reducedMotion) {
        if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
        draw(2.15); // 静止版：构图均衡的一帧
      } else if (!document.hidden && !rafId) {
        rafId = requestAnimationFrame(tick);
      }
    }

    if (typeof ResizeObserver === "function") {
      new ResizeObserver(() => {
        resize();
        if (reducedMotion) draw(2.15);
      }).observe(canvas);
    } else {
      window.addEventListener("resize", sync, { passive: true });
    }
    document.addEventListener("visibilitychange", sync);
    sync();
    return sync;
  }

  /* ---------- 黑色隐私区块：双路声纹示波器（入屏从平线渐起） ---------- */
  function initScopeCanvas() {
    const canvas = $("#scopeCanvas");
    const section = $("#privacy");
    if (!canvas || !section) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let cw = 1200;
    let ch = 220;
    let dpr = 1;
    let inView = false;
    let amp = reducedMotion ? 1 : 0;
    let rafId = 0;
    let lastTs = 0;

    function resize() {
      const rect = canvas.getBoundingClientRect();
      cw = Math.max(260, Math.round(rect.width || 960));
      ch = Math.max(120, Math.round(rect.height || 200));
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(cw * dpr);
      canvas.height = Math.round(ch * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    function sampleWave(xNorm, t, seed) {
      const env = Math.pow(Math.sin(Math.PI * xNorm), 0.72);
      // 模拟语音语句包络：有顿挫、有呼吸，不是单调正弦
      const phrase =
        0.55 +
        0.45 * Math.sin(xNorm * 8.5 - t * (seed ? 1.15 : 1.35) + seed * 2.1);
      const speech =
        0.48 * Math.sin(xNorm * 34 - t * 3.8 + seed * 1.4) +
        0.30 * Math.sin(xNorm * 67 + t * 5.2 - seed * 2.3) +
        0.22 * Math.sin(xNorm * 112 - t * 7.4 + seed * 0.7);
      return env * (0.18 + 0.82 * Math.max(0, phrase)) * Math.abs(speech);
    }

    function draw(t, gain) {
      ctx.clearRect(0, 0, cw, ch);
      const mid = ch / 2;

      // 细微示波器刻度线
      ctx.strokeStyle = "rgba(255,255,255,0.06)";
      ctx.lineWidth = 1;
      for (let g = 1; g <= 3; g++) {
        const dy = (mid - 14) * (g / 3);
        ctx.beginPath();
        ctx.moveTo(0, Math.round(mid - dy) + 0.5);
        ctx.lineTo(cw, Math.round(mid - dy) + 0.5);
        ctx.moveTo(0, Math.round(mid + dy) + 0.5);
        ctx.lineTo(cw, Math.round(mid + dy) + 0.5);
        ctx.stroke();
      }
      const vCols = cw < 520 ? 4 : 8;
      for (let c = 1; c < vCols; c++) {
        const vx = Math.round((cw / vCols) * c) + 0.5;
        ctx.beginPath();
        ctx.moveTo(vx, 8);
        ctx.lineTo(vx, ch - 8);
        ctx.stroke();
      }

      // 中心基线
      ctx.strokeStyle = "rgba(255,255,255,0.18)";
      ctx.beginPath();
      ctx.moveTo(0, Math.round(mid) + 0.5);
      ctx.lineTo(cw, Math.round(mid) + 0.5);
      ctx.stroke();

      const maxH = mid - 18;
      const barCount = Math.max(56, Math.min(148, Math.floor(cw / 8)));
      const step = cw / barCount;
      const bw = Math.max(2, Math.min(3.2, step * 0.42));

      // CH-A 上方蓝色包络线 + 竖柱
      ctx.fillStyle = "rgba(41,151,255,0.88)";
      ctx.beginPath();
      for (let i = 0; i < barCount; i++) {
        const u = (i + 0.5) / barCount;
        const h = Math.max(1.2, sampleWave(u, t, 0) * maxH * gain);
        const x = i * step + (step - bw) / 2;
        ctx.rect(x, mid - 2 - h, bw, h);
      }
      ctx.fill();

      // CH-A 峰值细描边
      ctx.strokeStyle = "rgba(112,184,255,0.65)";
      ctx.lineWidth = 1.25;
      ctx.beginPath();
      for (let i = 0; i <= 180; i++) {
        const u = i / 180;
        const y = mid - 2 - sampleWave(u, t, 0) * maxH * gain;
        if (i === 0) ctx.moveTo(0, y);
        else ctx.lineTo(u * cw, y);
      }
      ctx.stroke();

      // CH-B 下方绿色包络线 + 竖柱
      ctx.fillStyle = "rgba(48,209,88,0.85)";
      ctx.beginPath();
      for (let i = 0; i < barCount; i++) {
        const u = (i + 0.5) / barCount;
        const h = Math.max(1.2, sampleWave(u, t, 1) * maxH * gain);
        const x = i * step + (step - bw) / 2;
        ctx.rect(x, mid + 2, bw, h);
      }
      ctx.fill();

      // CH-B 峰值细描边
      ctx.strokeStyle = "rgba(110,235,142,0.6)";
      ctx.lineWidth = 1.25;
      ctx.beginPath();
      for (let i = 0; i <= 180; i++) {
        const u = i / 180;
        const y = mid + 2 + sampleWave(u, t, 1) * maxH * gain;
        if (i === 0) ctx.moveTo(0, y);
        else ctx.lineTo(u * cw, y);
      }
      ctx.stroke();
    }

    function tick(now) {
      if (reducedMotion || document.hidden || !inView) {
        rafId = 0;
        lastTs = 0;
        return;
      }
      const dt = lastTs ? Math.min(0.05, (now - lastTs) * 0.001) : 0.016;
      lastTs = now;
      // 平滑从 0 拉升到 1
      amp += (1 - amp) * Math.min(1, dt * 3.2);
      draw(now * 0.001, amp);
      rafId = requestAnimationFrame(tick);
    }

    function sync() {
      resize();
      if (reducedMotion) {
        if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
        amp = 1;
        draw(3.4, 1); // 静止版：清晰展开的双路声纹
        return;
      }
      if (inView && !document.hidden) {
        if (!rafId) rafId = requestAnimationFrame(tick);
      } else {
        if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
        lastTs = 0;
        if (!inView) {
          amp = 0;
          draw(0, 0);
        }
      }
    }

    if (typeof IntersectionObserver === "function") {
      new IntersectionObserver(
        (entries) => {
          inView = entries.some((en) => en.isIntersecting);
          sync();
        },
        { threshold: 0.12 }
      ).observe(section);
    } else {
      inView = true;
    }

    if (typeof ResizeObserver === "function") {
      new ResizeObserver(() => {
        resize();
        draw(reducedMotion ? 3.4 : performance.now() * 0.001, reducedMotion ? 1 : amp);
      }).observe(canvas);
    }
    document.addEventListener("visibilitychange", sync);
    sync();
    return sync;
  }

  /* ---------- 四步胶囊轨道 + 顶部灵动岛步骤联动 ---------- */
  function initStepRail() {
    const how = $("#how");
    const rail = $("#rail");
    const hl = $("#railHl");
    const island = $("#island");
    const islandLabel = $("#islandLabel");
    if (!how || !rail || !hl) return;

    const links = $$("a[data-step]", rail);
    const steps = $$(".step[data-step]", how);
    if (!links.length || !steps.length) return;

    const STEP_NAMES = {
      "1": ["01", "收听"],
      "2": ["02", "转写"],
      "3": ["03", "分析"],
      "4": ["04", "成文"],
    };

    let activeStep = "1";
    let inHowBand = false;
    let scrollLockUntil = 0;

    function moveHighlight(stepId, instant) {
      const target = links.find((a) => a.dataset.step === stepId) || links[0];
      if (!target) return;
      const railRect = rail.getBoundingClientRect();
      const tRect = target.getBoundingClientRect();
      if (!tRect.width) return;

      const x = tRect.left - railRect.left - (rail.clientLeft || 0);
      if (instant) {
        const prev = hl.style.transition;
        hl.style.transition = "none";
        hl.style.setProperty("--x", x + "px");
        hl.style.setProperty("--w", tRect.width + "px");
        hl.offsetWidth; // flush
        hl.style.transition = prev;
      } else {
        hl.style.setProperty("--x", x + "px");
        hl.style.setProperty("--w", tRect.width + "px");
      }
    }

    function setStep(stepId, instant) {
      activeStep = stepId;
      links.forEach((a) => {
        if (a.dataset.step === stepId) a.setAttribute("aria-current", "step");
        else a.removeAttribute("aria-current");
      });
      moveHighlight(stepId, instant);
      updateIslandLabel();
    }

    function updateIslandLabel() {
      if (!island || !islandLabel) return;
      if (inHowBand) {
        const pair = STEP_NAMES[activeStep] || ["01", "收听"];
        islandLabel.innerHTML = `<span class="n">${pair[0]}</span>${pair[1]}`;
        island.classList.add("has-label");
      } else {
        island.classList.remove("has-label");
      }
    }

    let ticking = false;
    function onScroll() {
      if (ticking) return;
      ticking = true;
      requestAnimationFrame(() => {
        ticking = false;
        const vh = window.innerHeight || 800;
        const howRect = how.getBoundingClientRect();
        const nowInHow = howRect.top < vh * 0.42 && howRect.bottom > vh * 0.28;
        if (nowInHow !== inHowBand) {
          inHowBand = nowInHow;
          updateIslandLabel();
        }
        if (performance.now() < scrollLockUntil) return;

        // 选距离视口上 42% 锚点最近的步骤
        const anchor = vh * 0.42;
        let best = activeStep;
        let bestDist = Infinity;
        for (const el of steps) {
          const r = el.getBoundingClientRect();
          const center = r.top + r.height * 0.5;
          const dist = Math.abs(center - anchor);
          if (dist < bestDist) {
            bestDist = dist;
            best = el.dataset.step;
          }
        }
        if (best !== activeStep) setStep(best, false);
      });
    }

    links.forEach((a) => {
      a.addEventListener("click", (e) => {
        const id = a.dataset.step;
        const target = $(`#step-${id}`);
        if (!target) return;
        e.preventDefault();
        scrollLockUntil = performance.now() + 700;
        setStep(id, false);
        target.scrollIntoView({ behavior: reducedMotion ? "auto" : "smooth", block: "center" });
        if (history.replaceState) history.replaceState(null, "", `#step-${id}`);
      });
    });

    if (typeof ResizeObserver === "function") {
      new ResizeObserver(() => moveHighlight(activeStep, true)).observe(rail);
    } else {
      window.addEventListener("resize", () => moveHighlight(activeStep, true), { passive: true });
    }
    window.addEventListener("scroll", onScroll, { passive: true });

    // 首次定位（等待布局与字体稳定，无多余飞入）
    setStep("1", true);
    if (document.fonts && document.fonts.ready) {
      document.fonts.ready.then(() => moveHighlight(activeStep, true));
    }
    onScroll();
  }

  /* ---------- 导航栏明暗过渡 + 章节高亮 ---------- */
  function initNavThemeAndSpy() {
    const nav = $("#nav");
    if (!nav) return;
    const darkSecs = ["#privacy", "#contact"].map((s) => $(s)).filter(Boolean);
    const whiteSecs = ["#how", "#download"].map((s) => $(s)).filter(Boolean);
    const spyLinks = $$('.nav-links a[href^="#"]')
      .map((a) => ({ a, el: $(a.getAttribute("href")) }))
      .filter((x) => x.el && !x.a.classList.contains("pill"));

    let scheduled = false;
    function update() {
      scheduled = false;
      const probe = (nav.offsetHeight || 52) * 0.6;
      const onDark = darkSecs.some((s) => {
        const r = s.getBoundingClientRect();
        return r.top <= probe && r.bottom > probe;
      });
      let onWhite = false;
      if (!onDark) {
        for (const s of whiteSecs) {
          const r = s.getBoundingClientRect();
          if (r.top <= probe && r.bottom > probe) {
            onWhite = true;
            break;
          }
        }
      }
      nav.classList.toggle("on-dark", onDark);
      nav.classList.toggle("on-white", onWhite);

      const vh = window.innerHeight || 800;
      const focusY = vh * 0.38;
      let activeHref = "";
      const atBottom = vh + (window.scrollY || 0) >= document.documentElement.scrollHeight - 40;
      if (atBottom && spyLinks.some((x) => x.a.getAttribute("href") === "#contact")) {
        activeHref = "#contact";
      } else {
        for (const item of spyLinks) {
          const r = item.el.getBoundingClientRect();
          if (r.top <= focusY && r.bottom > focusY) {
            activeHref = item.a.getAttribute("href");
            break;
          }
        }
      }
      spyLinks.forEach(({ a }) => {
        if (a.getAttribute("href") === activeHref) a.setAttribute("aria-current", "location");
        else a.removeAttribute("aria-current");
      });
    }

    function requestUpdate() {
      if (scheduled) return;
      scheduled = true;
      requestAnimationFrame(update);
    }

    window.addEventListener("scroll", requestUpdate, { passive: true });
    window.addEventListener("resize", requestUpdate, { passive: true });
    update();
  }

  /* ---------- 数学辅助 ---------- */
  function clamp(v, lo, hi) {
    return v < lo ? lo : v > hi ? hi : v;
  }

  function smoothstep(edge0, edge1, x) {
    if (edge0 === edge1) return x < edge0 ? 0 : 1;
    const t = clamp((x - edge0) / (edge1 - edge0), 0, 1);
    return t * t * (3 - 2 * t);
  }

  /* ---------- 滚动画幅联动（阻尼插值，不劫持原生滚动，静止自动停帧） ---------- */
  function initScrollStage() {
    const heroWin = $(".hero-shot .window");
    const darkSec = $("#privacy");
    const scopeEl = $(".dark .scope");
    const steps = $$("#how .step");

    const state = {
      heroS: 1, heroY: 0, heroO: 1,
      insetX: 0, insetR: 0,
      scopeY: 0, scopeS: 1,
      steps: steps.map(() => ({ o: 1, my: 0, ms: 1, cy: 0 })),
    };

    let rafId = 0;
    let lastTs = 0;

    function clearInline() {
      if (heroWin) {
        heroWin.style.removeProperty("--hero-s");
        heroWin.style.removeProperty("--hero-y");
        heroWin.style.removeProperty("--hero-o");
      }
      if (darkSec) {
        darkSec.style.removeProperty("--inset-x");
        darkSec.style.removeProperty("--inset-r");
      }
      if (scopeEl) {
        scopeEl.style.removeProperty("--scope-y");
        scopeEl.style.removeProperty("--scope-s");
      }
      steps.forEach((el) => {
        el.style.removeProperty("--step-o");
        const m = $(".step-media", el);
        const c = $(".step-copy", el);
        if (m) {
          m.style.removeProperty("--media-y");
          m.style.removeProperty("--media-s");
        }
        if (c) c.style.removeProperty("--copy-y");
      });
    }

    function computeTargets() {
      const vw = window.innerWidth || 1280;
      const vh = window.innerHeight || 800;
      const mobile = vw <= 834;

      // 1. 首屏截图向黑色区块交接
      let heroS = 1, heroY = 0, heroO = 1;
      if (heroWin) {
        const hr = heroWin.getBoundingClientRect();
        const leave = smoothstep(vh * 0.72, vh * 0.04, hr.bottom);
        heroS = 1 - leave * (mobile ? 0.02 : 0.036);
        heroY = -leave * (mobile ? 8 : 16);
        heroO = 1 - leave * 0.3;
      }

      // 2. 黑色隐私区：圆角卡片 → 展开铺满 → 轻柔收拢露出白底
      let insetX = 0, insetR = 0;
      if (darkSec) {
        const dr = darkSec.getBoundingClientRect();
        const maxInset = Math.round(clamp(vw * 0.042, 12, 56));
        const maxRadius = vw <= 480 ? 22 : 36;
        const enter = smoothstep(vh * 0.98, vh * 0.16, dr.top);
        const exit = smoothstep(vh * 0.12, vh * 0.86, dr.bottom);
        const open = Math.min(enter, exit);
        insetX = (1 - open) * maxInset;
        insetR = (1 - open) * maxRadius;
      }

      // 3. 示波器卡片微幅抬升归位
      let scopeY = 0, scopeS = 1;
      if (scopeEl) {
        const sr = scopeEl.getBoundingClientRect();
        const sp = smoothstep(vh * 0.98, vh * 0.42, sr.top);
        scopeY = (1 - sp) * (mobile ? 12 : 24);
        scopeS = (mobile ? 0.986 : 0.972) + sp * (mobile ? 0.014 : 0.028);
      }

      // 4. 工作原理四步：连续移焦 + 图文微视差（双向可逆）
      const focusY = vh * 0.49;
      const span = vh * (mobile ? 0.82 : 0.72);
      const stepTargets = steps.map((el) => {
        const r = el.getBoundingClientRect();
        const center = r.top + r.height * 0.5;
        const signed = clamp((center - focusY) / span, -1, 1);
        const focus = 1 - smoothstep(0.24, 1.0, Math.abs(signed));
        if (mobile) {
          return {
            o: 0.7 + 0.3 * focus,
            my: signed * 9,
            ms: 0.982 + 0.018 * focus,
            cy: 0,
          };
        }
        return {
          o: 0.38 + 0.62 * focus,
          my: signed * 22,
          ms: 0.956 + 0.044 * focus,
          cy: signed * 8,
        };
      });

      return { heroS, heroY, heroO, insetX, insetR, scopeY, scopeS, steps: stepTargets };
    }

    function writeDOM() {
      if (heroWin) {
        heroWin.style.setProperty("--hero-s", state.heroS.toFixed(4));
        heroWin.style.setProperty("--hero-y", state.heroY.toFixed(2) + "px");
        heroWin.style.setProperty("--hero-o", state.heroO.toFixed(3));
      }
      if (darkSec) {
        darkSec.style.setProperty("--inset-x", state.insetX.toFixed(2) + "px");
        darkSec.style.setProperty("--inset-r", state.insetR.toFixed(2) + "px");
      }
      if (scopeEl) {
        scopeEl.style.setProperty("--scope-y", state.scopeY.toFixed(2) + "px");
        scopeEl.style.setProperty("--scope-s", state.scopeS.toFixed(4));
      }
      steps.forEach((el, i) => {
        const st = state.steps[i];
        el.style.setProperty("--step-o", st.o.toFixed(3));
        const m = $(".step-media", el);
        const c = $(".step-copy", el);
        if (m) {
          m.style.setProperty("--media-y", st.my.toFixed(2) + "px");
          m.style.setProperty("--media-s", st.ms.toFixed(4));
        }
        if (c) c.style.setProperty("--copy-y", st.cy.toFixed(2) + "px");
      });
    }

    function stepFrame(now) {
      if (reducedMotion || document.hidden) {
        rafId = 0;
        lastTs = 0;
        return;
      }
      const dt = lastTs ? Math.min(0.05, (now - lastTs) * 0.001) : 0.016;
      lastTs = now;
      // 帧率无关的柔和阻尼：即使 Windows 滚轮一格跳 100px，过渡也顺滑连贯
      const a = 1 - Math.exp(-12.5 * dt);
      const t = computeTargets();
      let maxDiff = 0;

      const lerpKey = (obj, target, k, eps) => {
        const d = target[k] - obj[k];
        if (Math.abs(d) <= eps) {
          obj[k] = target[k];
        } else {
          obj[k] += d * a;
          maxDiff = Math.max(maxDiff, Math.abs(d));
        }
      };

      lerpKey(state, t, "heroS", 0.0004);
      lerpKey(state, t, "heroY", 0.08);
      lerpKey(state, t, "heroO", 0.002);
      lerpKey(state, t, "insetX", 0.12);
      lerpKey(state, t, "insetR", 0.12);
      lerpKey(state, t, "scopeY", 0.08);
      lerpKey(state, t, "scopeS", 0.0004);

      for (let i = 0; i < state.steps.length; i++) {
        lerpKey(state.steps[i], t.steps[i], "o", 0.002);
        lerpKey(state.steps[i], t.steps[i], "my", 0.08);
        lerpKey(state.steps[i], t.steps[i], "ms", 0.0004);
        lerpKey(state.steps[i], t.steps[i], "cy", 0.08);
      }

      writeDOM();
      if (maxDiff > 0) {
        rafId = requestAnimationFrame(stepFrame);
      } else {
        rafId = 0;
        lastTs = 0;
      }
    }

    function snapImmediate() {
      if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
      lastTs = 0;
      if (reducedMotion) {
        clearInline();
        return;
      }
      const t = computeTargets();
      state.heroS = t.heroS; state.heroY = t.heroY; state.heroO = t.heroO;
      state.insetX = t.insetX; state.insetR = t.insetR;
      state.scopeY = t.scopeY; state.scopeS = t.scopeS;
      state.steps = t.steps.map((x) => Object.assign({}, x));
      writeDOM();
    }

    function poke() {
      if (reducedMotion || document.hidden) return;
      if (!rafId) rafId = requestAnimationFrame(stepFrame);
    }

    window.addEventListener("scroll", poke, { passive: true });
    window.addEventListener("resize", snapImmediate, { passive: true });
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) snapImmediate();
    });
    snapImmediate();
    return snapImmediate;
  }

  /* ---------- 渐进式区块入场（仅对视口下方元素预置，无闪烁、不隐藏已有内容） ---------- */
  function initRevealObserver() {
    const root = document.documentElement;
    let observer = null;
    const allTargets = [];

    function register(nodes, cls, delays) {
      nodes.forEach((el, i) => {
        if (!el) return;
        el.classList.add(cls);
        const d = Array.isArray(delays) ? (delays[i] || 0) : (i * (delays || 0));
        if (d) el.style.setProperty("--rv-d", d + "ms");
        allTargets.push(el);
      });
    }

    function teardown() {
      if (observer) { observer.disconnect(); observer = null; }
      root.classList.remove("has-motion");
      allTargets.forEach((el) => el.classList.add("is-in"));
    }

    function setup() {
      if (reducedMotion || typeof IntersectionObserver !== "function") {
        teardown();
        return;
      }
      if (!allTargets.length) {
        register(
          [
            $(".dark h2"),
            $(".dark-lead"),
            $("#how > .wrap .sec-title"),
            $("#features > .wrap .sec-title"),
            $("#download > .wrap .sec-title"),
            $(".dl-sub"),
            $(".smartscreen"),
            $(".req"),
            $(".qa"),
          ].filter(Boolean),
          "rv-soft",
          [0, 90, 0, 0, 0, 80, 120, 0, 90]
        );
        register($$(".facts > div"), "rv-fact", [0, 110, 220]);
        register($$(".bento .tile"), "rv-curtain", [0, 75, 140, 0, 95, 0, 95]);
        register($$(".dl-card"), "rv-card", [0, 85, 165]);
      }

      const vh = window.innerHeight || 800;
      allTargets.forEach((el) => {
        const r = el.getBoundingClientRect();
        if (r.top <= vh * 0.94) el.classList.add("is-in");
      });

      root.classList.add("has-motion");

      observer = new IntersectionObserver(
        (entries) => {
          entries.forEach((en) => {
            if (en.isIntersecting || en.boundingClientRect.top < 0) {
              en.target.classList.add("is-in");
              observer.unobserve(en.target);
            }
          });
        },
        { rootMargin: "0px 0px -6% 0px", threshold: 0.04 }
      );

      allTargets.forEach((el) => {
        if (!el.classList.contains("is-in")) observer.observe(el);
      });
    }

    setup();
    return setup;
  }

  /* ---------- 手风琴平滑展开/收起（SmartScreen 与常见问题） ---------- */
  function initSmoothDetails() {
    if (!Element.prototype.animate) return;
    $$(".smartscreen, .qa details").forEach((det) => {
      const summary = det.querySelector(":scope > summary");
      const content = summary ? summary.nextElementSibling : null;
      if (!summary || !content) return;

      let anim = null;
      let bodyAnim = null;
      let state = "idle"; // idle | opening | closing

      function finish(isOpen) {
        det.classList.remove("is-closing");
        det.open = isOpen;
        det.style.height = "";
        det.style.overflow = "";
        content.style.opacity = "";
        content.style.transform = "";
        anim = null;
        bodyAnim = null;
        state = "idle";
      }

      summary.addEventListener("click", (e) => {
        if (reducedMotion) return;
        e.preventDefault();
        const startH = det.getBoundingClientRect().height;
        const willOpen = state === "closing" || (state === "idle" && !det.open);

        if (anim) anim.cancel();
        if (bodyAnim) bodyAnim.cancel();

        det.style.overflow = "hidden";

        if (willOpen) {
          state = "opening";
          det.classList.remove("is-closing");
          det.open = true;
          det.style.height = "";
          const endH = det.getBoundingClientRect().height;
          det.style.height = startH + "px";

          anim = det.animate(
            [{ height: startH + "px" }, { height: endH + "px" }],
            { duration: 360, easing: "cubic-bezier(.22, 1, .36, 1)" }
          );
          bodyAnim = content.animate(
            [
              { opacity: 0, transform: "translate3d(0, -6px, 0)" },
              { opacity: 1, transform: "translate3d(0, 0, 0)" },
            ],
            { duration: 300, delay: 40, easing: "cubic-bezier(.22, 1, .36, 1)", fill: "backwards" }
          );
          anim.onfinish = () => finish(true);
          anim.oncancel = () => { anim = null; };
        } else {
          state = "closing";
          det.classList.add("is-closing");
          const cs = getComputedStyle(det);
          const padV = (parseFloat(cs.paddingTop) || 0) + (parseFloat(cs.paddingBottom) || 0);
          const brdV = (parseFloat(cs.borderTopWidth) || 0) + (parseFloat(cs.borderBottomWidth) || 0);
          const endH = summary.getBoundingClientRect().height + padV + brdV;
          det.style.height = startH + "px";

          anim = det.animate(
            [{ height: startH + "px" }, { height: endH + "px" }],
            { duration: 250, easing: "cubic-bezier(.4, 0, .2, 1)" }
          );
          bodyAnim = content.animate(
            [{ opacity: 1 }, { opacity: 0 }],
            { duration: 150, easing: "ease", fill: "forwards" }
          );
          anim.onfinish = () => finish(false);
          anim.oncancel = () => { anim = null; };
        }
      });
    });
  }

  /* ---------- 全页双路声学动态背景（CH-A 蓝 / CH-B 绿谐波丝带 + 同心声波弧 + 指针共振） ---------- */
  function initAmbientField() {
    const canvas = $("#ambientCanvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const FINE = window.matchMedia("(hover: hover) and (pointer: fine)").matches;
    const darkSec = $("#privacy");

    let W = 1440;
    let H = 900;
    let DPR = 1;
    let rafId = 0;
    let lastTs = 0;

    // 指针共振状态（仅桌面精细指针启用）
    const ptr = {
      active: false,
      tx: 0.5, ty: 0.42,
      x: 0.5, y: 0.42,
      energy: 0,
      lastMoveX: 0, lastMoveY: 0,
    };

    // 平滑滚动相位（避免 Windows 滚轮一格跳动导致波形突跳）
    let smoothScrollY = window.scrollY || 0;

    const RIBBONS = [
      // CH-A 会议声音（冷蓝）
      { ch: "a", amp: 1.00, freq: 1.85, speed: 0.58, phase: 0.0,  yOff: -18, w: 1.9, a: 0.34, fill: 0.068, rgb: "0,102,204" },
      { ch: "a", amp: 0.78, freq: 2.35, speed: 0.72, phase: 1.2,  yOff: -34, w: 1.4, a: 0.24, fill: 0,     rgb: "41,151,255" },
      { ch: "a", amp: 0.62, freq: 3.10, speed: 0.46, phase: 2.5,  yOff: -8,  w: 1.15, a: 0.19, fill: 0,    rgb: "10,132,255" },
      { ch: "a", amp: 0.48, freq: 1.45, speed: 0.36, phase: 3.9,  yOff: -50, w: 0.95, a: 0.13, fill: 0,    rgb: "0,102,204" },
      { ch: "a", amp: 0.36, freq: 3.80, speed: 0.84, phase: 4.7,  yOff: -24, w: 0.85, a: 0.11, fill: 0,    rgb: "41,151,255" },
      // CH-B 我的麦克风（清绿）
      { ch: "b", amp: 0.96, freq: 1.75, speed: -0.52, phase: 0.8, yOff: 18,  w: 1.85, a: 0.31, fill: 0.058, rgb: "22,163,74" },
      { ch: "b", amp: 0.74, freq: 2.45, speed: -0.68, phase: 2.1, yOff: 34,  w: 1.35, a: 0.22, fill: 0,     rgb: "48,209,88" },
      { ch: "b", amp: 0.58, freq: 3.05, speed: -0.44, phase: 3.4, yOff: 8,   w: 1.1, a: 0.17,  fill: 0,     rgb: "34,197,94" },
      { ch: "b", amp: 0.44, freq: 1.38, speed: -0.34, phase: 4.8, yOff: 50,  w: 0.9, a: 0.12,  fill: 0,     rgb: "22,163,74" },
      { ch: "b", amp: 0.34, freq: 3.70, speed: -0.78, phase: 5.6, yOff: 26,  w: 0.85, a: 0.10, fill: 0,     rgb: "48,209,88" },
      // 中性银灰泛音参考线
      { ch: "n", amp: 0.52, freq: 2.10, speed: 0.28,  phase: 1.7, yOff: 0,   w: 1.0, a: 0.14,  fill: 0,     rgb: "71,85,105" },
      { ch: "n", amp: 0.38, freq: 2.95, speed: -0.24, phase: 4.2, yOff: 0,   w: 0.85, a: 0.10, fill: 0,     rgb: "100,116,139" },
    ];

    function resize() {
      W = Math.max(320, window.innerWidth || 1280);
      H = Math.max(480, window.innerHeight || 800);
      DPR = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(W * DPR);
      canvas.height = Math.round(H * DPR);
      ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
    }

    function isCoveredByDark() {
      if (!darkSec) return false;
      const r = darkSec.getBoundingClientRect();
      const ix = parseFloat(darkSec.style.getPropertyValue("--inset-x") || "0");
      return r.top <= 0 && r.bottom >= H && ix < 0.5;
    }

    function ribbonY(rb, u, t, baseY, maxAmp, centerCalm, scrollPhase, ptrE, ptrX, ptrY) {
      // 双侧高斯包络：左右宽屏留白处起伏舒展，经过中间大标题自动收敛成近似文档横线
      const leftLobe = Math.exp(-Math.pow((u - 0.14) / 0.19, 2));
      const rightLobe = Math.exp(-Math.pow((u - 0.86) / 0.19, 2));
      const edgeTaper = smoothstep(0.0, 0.04, u) * smoothstep(1.0, 0.96, u);
      const flankBias = rb.ch === "a"
        ? (leftLobe * 1.14 + rightLobe * 0.72)
        : rb.ch === "b"
          ? (leftLobe * 0.70 + rightLobe * 1.16)
          : (leftLobe * 0.88 + rightLobe * 0.88);
      const env = (centerCalm + (1 - centerCalm) * flankBias) * (0.28 + 0.72 * edgeTaper);

      const xRad = u * Math.PI * 2 * rb.freq;
      const h1 = Math.sin(xRad + t * rb.speed + rb.phase + scrollPhase);
      const h2 = Math.sin(xRad * 2.13 - t * rb.speed * 1.37 + rb.phase * 1.6 - scrollPhase * 0.6) * 0.44;
      const h3 = Math.sin(xRad * 0.58 + t * rb.speed * 0.55 - rb.phase) * 0.28;
      let y = baseY + rb.yOff * (0.45 + 0.55 * flankBias) + (h1 + h2 + h3) * maxAmp * rb.amp * env;

      // 指针轻拨声膜共振（仅桌面精细指针）
      if (ptrE > 0.002) {
        const dx = u - ptrX;
        const prox = Math.exp(-(dx * dx) / 0.016);
        const pull = clamp((ptrY * H - baseY) / (H * 0.45), -1, 1);
        const ripple = Math.sin(dx * 34 - t * 6.5 + rb.phase) * 14 + pull * 22;
        y += prox * ptrE * ripple * (0.45 + 0.55 * rb.amp);
      }
      return y;
    }

    function draw(t) {
      ctx.clearRect(0, 0, W, H);
      const wide = W >= 1100;
      const compact = W <= 640;

      const docH = Math.max(H, document.documentElement.scrollHeight - H);
      const scrollP = clamp(smoothScrollY / docH, 0, 1);
      // 首屏最强，离开首屏后略微柔和，始终在两侧留白处优雅呼吸
      const heroWeight = 1 - smoothstep(H * 0.25, H * 1.15, smoothScrollY);
      const intensity = 0.64 + 0.36 * heroWeight;
      const scrollPhase = scrollP * Math.PI * 3.4;

      // 1. 缓慢呼吸的双通道工作室微光池（仅用产品自身的冷蓝与清绿，零紫色）
      const driftX1 = W * (0.14 + 0.04 * Math.sin(t * 0.21 + scrollP * 2.2));
      const driftY1 = H * (0.30 + 0.08 * Math.cos(t * 0.17) + scrollP * 0.18);
      const r1 = Math.max(W, H) * 0.46;
      const g1 = ctx.createRadialGradient(driftX1, driftY1, 0, driftX1, driftY1, r1);
      g1.addColorStop(0, `rgba(41, 151, 255, ${(0.145 * intensity).toFixed(4)})`);
      g1.addColorStop(0.5, `rgba(0, 102, 204, ${(0.048 * intensity).toFixed(4)})`);
      g1.addColorStop(1, "rgba(0, 102, 204, 0)");
      ctx.fillStyle = g1;
      ctx.fillRect(0, 0, W, H);

      const driftX2 = W * (0.86 + 0.04 * Math.cos(t * 0.19 - scrollP * 2.0));
      const driftY2 = H * (0.40 + 0.08 * Math.sin(t * 0.16 + 1.1) - scrollP * 0.12);
      const r2 = Math.max(W, H) * 0.44;
      const g2 = ctx.createRadialGradient(driftX2, driftY2, 0, driftX2, driftY2, r2);
      g2.addColorStop(0, `rgba(48, 209, 88, ${(0.125 * intensity).toFixed(4)})`);
      g2.addColorStop(0.52, `rgba(22, 163, 74, ${(0.038 * intensity).toFixed(4)})`);
      g2.addColorStop(1, "rgba(22, 163, 74, 0)");
      ctx.fillStyle = g2;
      ctx.fillRect(0, 0, W, H);

      // 2. 两侧同心声波扩散弧（宽屏/平板呈现，呼应双声源实时旁听）
      const baseY = H * (compact ? 0.34 : 0.40) + Math.sin(scrollP * Math.PI * 2.4) * H * 0.09 * (1 - heroWeight);
      if (!compact) {
        const emitters = [
          { x: W * 0.04, y: baseY - 22, rgb: "0,102,204", offset: 0.0 },
          { x: W * 0.96, y: baseY + 22, rgb: "22,163,74", offset: 0.5 },
        ];
        const maxR = Math.min(W * 0.34, 480);
        const rings = 4;
        ctx.lineWidth = 1;
        for (const em of emitters) {
          for (let k = 0; k < rings; k++) {
            const life = (t * 0.105 + em.offset + k / rings) % 1;
            const rad = 44 + life * maxR;
            const alpha = Math.sin(Math.PI * life) * 0.15 * intensity;
            if (alpha < 0.004) continue;
            ctx.strokeStyle = `rgba(${em.rgb}, ${alpha.toFixed(4)})`;
            ctx.beginPath();
            ctx.arc(em.x, em.y, rad, 0, Math.PI * 2);
            ctx.stroke();
          }
          // 中心声源小方点（呼应「听 析」Logo 蓝点）
          ctx.fillStyle = `rgba(${em.rgb}, ${(0.28 * intensity).toFixed(4)})`;
          ctx.fillRect(em.x - 2.5, em.y - 2.5, 5, 5);
        }
      }

      // 3. 水平声学基线（贯穿左右，连接双声道）
      const axisG = ctx.createLinearGradient(0, 0, W, 0);
      axisG.addColorStop(0, "rgba(0,102,204,0.04)");
      axisG.addColorStop(0.18, `rgba(0,102,204,${(0.16 * intensity).toFixed(3)})`);
      axisG.addColorStop(0.5, `rgba(71,85,105,${(0.06 * intensity).toFixed(3)})`);
      axisG.addColorStop(0.82, `rgba(22,163,74,${(0.16 * intensity).toFixed(3)})`);
      axisG.addColorStop(1, "rgba(22,163,74,0.04)");
      ctx.strokeStyle = axisG;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(0, Math.round(baseY) + 0.5);
      ctx.lineTo(W, Math.round(baseY) + 0.5);
      ctx.stroke();

      // 4. 12 条双路谐波丝带（左右舒展、居中收敛为秩序细线）
      const maxAmp = clamp(H * (compact ? 0.065 : wide ? 0.115 : 0.09), 38, 118);
      const centerCalm = compact ? 0.24 : (0.09 + 0.07 * heroWeight);
      const segs = compact ? 72 : 140;

      for (const rb of RIBBONS) {
        const strokeAlpha = rb.a * intensity * (compact ? 0.50 : 1);
        ctx.beginPath();
        for (let i = 0; i <= segs; i++) {
          const u = i / segs;
          const x = u * W;
          const y = ribbonY(rb, u, t, baseY, maxAmp, centerCalm, scrollPhase, ptr.energy, ptr.x, ptr.y);
          if (i === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }
        ctx.strokeStyle = `rgba(${rb.rgb}, ${strokeAlpha.toFixed(4)})`;
        ctx.lineWidth = rb.w;
        ctx.stroke();

        // 主丝带下方/上方铺一层极淡的丝绸填充带
        if (rb.fill > 0) {
          ctx.lineTo(W, baseY);
          ctx.lineTo(0, baseY);
          ctx.closePath();
          const fg = ctx.createLinearGradient(0, baseY - maxAmp * 1.4, 0, baseY + maxAmp * 1.4);
          const fa = rb.fill * intensity * (compact ? 0.6 : 1);
          fg.addColorStop(0, `rgba(${rb.rgb}, ${fa.toFixed(4)})`);
          fg.addColorStop(0.5, `rgba(${rb.rgb}, ${(fa * 0.22).toFixed(4)})`);
          fg.addColorStop(1, `rgba(${rb.rgb}, ${fa.toFixed(4)})`);
          ctx.fillStyle = fg;
          ctx.fill();
        }
      }

      // 5. 宽屏左右留白处的精密采样竖标与小方点（呼应 Logo 几何方点）
      if (W >= 1024) {
        const mainA = RIBBONS[0];
        const mainB = RIBBONS[5];
        const stepPx = W >= 1600 ? 34 : 30;
        const cols = Math.floor(W / stepPx);
        ctx.lineWidth = 1;
        for (let c = 1; c < cols; c++) {
          const x = c * stepPx;
          const u = x / W;
          // 仅在左右翼区呈现，彻底避开中间文字阅读区
          const flankMask = Math.max(
            smoothstep(0.28, 0.16, u) * smoothstep(0.015, 0.07, u),
            smoothstep(0.72, 0.84, u) * smoothstep(0.985, 0.93, u)
          );
          if (flankMask <= 0.01) continue;

          const ya = ribbonY(mainA, u, t, baseY, maxAmp, centerCalm, scrollPhase, ptr.energy, ptr.x, ptr.y);
          const yb = ribbonY(mainB, u, t, baseY, maxAmp, centerCalm, scrollPhase, ptr.energy, ptr.x, ptr.y);
          const isLeft = u < 0.5;
          const rgb = isLeft ? "0,102,204" : "22,163,74";
          const sa = flankMask * 0.24 * intensity;

          ctx.strokeStyle = `rgba(${rgb}, ${sa.toFixed(4)})`;
          ctx.beginPath();
          ctx.moveTo(Math.round(x) + 0.5, baseY);
          ctx.lineTo(Math.round(x) + 0.5, isLeft ? ya : yb);
          ctx.stroke();

          if (c % 2 === 0) {
            const py = isLeft ? ya : yb;
            ctx.fillStyle = `rgba(${rgb}, ${(sa * 2.1).toFixed(4)})`;
            ctx.fillRect(Math.round(x) - 1.5, Math.round(py) - 1.5, 3, 3);
          }
        }
      }

      // 6. 首屏文字正后方的柔和珠光护眼柔罩（保证深色大标题极高对比度）
      if (heroWeight > 0.02) {
        const cx = W * 0.5;
        const cy = H * (compact ? 0.34 : 0.39);
        const rx = Math.min(W * 0.42, 540);
        const ry = Math.min(H * 0.34, 300);
        ctx.save();
        ctx.translate(cx, cy);
        ctx.scale(1, ry / rx);
        const halo = ctx.createRadialGradient(0, 0, rx * 0.18, 0, 0, rx);
        const haloA = compact ? 0.72 : 0.58;
        halo.addColorStop(0, `rgba(241, 244, 249, ${(haloA * heroWeight).toFixed(3)})`);
        halo.addColorStop(0.65, `rgba(235, 240, 247, ${(0.28 * heroWeight).toFixed(3)})`);
        halo.addColorStop(1, "rgba(235, 240, 247, 0)");
        ctx.fillStyle = halo;
        ctx.beginPath();
        ctx.arc(0, 0, rx, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
      }
    }

    function tick(now) {
      if (reducedMotion || document.hidden) {
        rafId = 0;
        lastTs = 0;
        return;
      }
      const dt = lastTs ? Math.min(0.05, (now - lastTs) * 0.001) : 0.016;
      lastTs = now;

      // 处于全屏纯黑隐私区时跳过重绘，省电降负载
      if (!isCoveredByDark()) {
        const sy = window.scrollY || 0;
        smoothScrollY += (sy - smoothScrollY) * (1 - Math.exp(-10 * dt));
        if (FINE) {
          const pa = 1 - Math.exp(-8 * dt);
          ptr.x += (ptr.tx - ptr.x) * pa;
          ptr.y += (ptr.ty - ptr.y) * pa;
          const floor = ptr.active ? 0.22 : 0;
          ptr.energy += (floor - ptr.energy) * (1 - Math.exp(-3.4 * dt));
        }
        draw(now * 0.001);
      }
      rafId = requestAnimationFrame(tick);
    }

    function sync() {
      resize();
      smoothScrollY = window.scrollY || 0;
      if (reducedMotion) {
        if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
        lastTs = 0;
        ptr.energy = 0;
        draw(4.2); // 静止版：舒展平衡的一帧
      } else if (!document.hidden && !rafId) {
        rafId = requestAnimationFrame(tick);
      }
    }

    if (FINE) {
      window.addEventListener(
        "pointermove",
        (e) => {
          if (reducedMotion) return;
          const nx = clamp(e.clientX / Math.max(1, W), 0, 1);
          const ny = clamp(e.clientY / Math.max(1, H), 0, 1);
          const dist = Math.hypot(e.clientX - ptr.lastMoveX, e.clientY - ptr.lastMoveY);
          ptr.lastMoveX = e.clientX;
          ptr.lastMoveY = e.clientY;
          ptr.tx = nx;
          ptr.ty = ny;
          ptr.active = true;
          ptr.energy = Math.min(1, ptr.energy + Math.min(0.32, dist * 0.0045));
        },
        { passive: true }
      );
      window.addEventListener("pointerleave", () => { ptr.active = false; }, { passive: true });
      window.addEventListener("blur", () => { ptr.active = false; });
    }

    window.addEventListener("resize", () => {
      resize();
      if (reducedMotion) draw(4.2);
    }, { passive: true });
    document.addEventListener("visibilitychange", sync);
    sync();
    return sync;
  }

  /* ---------- 启动 ---------- */
  function boot() {
    if (FALLBACK) renderRelease(FALLBACK);
    else applyGitHubLinks("", "");

    initCopyButtons();
    initContactAndQR();
    const syncAmbient = initAmbientField();
    const syncIsland = initIslandWave();
    const syncScope = initScopeCanvas();
    initStepRail();
    initNavThemeAndSpy();
    const syncReveal = initRevealObserver();
    const syncStage = initScrollStage();
    initSmoothDetails();

    const onMotionChange = (ev) => {
      reducedMotion = ev.matches;
      if (syncAmbient) syncAmbient();
      if (syncIsland) syncIsland();
      if (syncScope) syncScope();
      if (syncReveal) syncReveal();
      if (syncStage) syncStage();
    };
    if (REDUCE_MQ.addEventListener) REDUCE_MQ.addEventListener("change", onMotionChange);
    else if (REDUCE_MQ.addListener) REDUCE_MQ.addListener(onMotionChange);

    refreshFromGitHub();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot, { once: true });
  } else {
    boot();
  }
})();
