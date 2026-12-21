/* 听析 HearParse v1.4.0 官网交互与动图式产品演进引擎
 * 零外部依赖 · Resend 风格 DOM 实时演进 + 随时点击接管 · 严守 prefers-reduced-motion
 */
(function () {
  "use strict";

  const SITE = Object.assign(
    { githubOwner: "zzhqqa478850-lang", githubRepo: "hearparse", releaseTimeoutMs: 4500 },
    window.HEARPARSE_SITE || {}
  );
  const FALLBACK = window.HEARPARSE_RELEASE && window.HEARPARSE_RELEASE.latest
    ? window.HEARPARSE_RELEASE.latest
    : null;

  const REDUCE_MQ = window.matchMedia("(prefers-reduced-motion: reduce)");
  const FINE_MQ = window.matchMedia("(hover: hover) and (pointer: fine)");
  const REDUCE = REDUCE_MQ.matches;
  const FINE = FINE_MQ.matches;
  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  const esc = (s) =>
    String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");

  function clamp01(v) {
    return v < 0 ? 0 : v > 1 ? 1 : v;
  }

  /* ========================================================================
     1. Toast & Clipboard Helpers
     ======================================================================== */
  let toastTimer = 0;
  function showToast(msg) {
    const el = $("#siteToast");
    if (!el) return;
    el.textContent = msg;
    el.classList.add("is-show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("is-show"), 2600);
  }

  function copyText(text) {
    if (!text) return Promise.resolve(false);
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text).then(() => true).catch(() => fallbackCopy(text));
    }
    return Promise.resolve(fallbackCopy(text));
  }

  function fallbackCopy(text) {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.cssText = "position:fixed;left:-9999px;top:0;opacity:0;";
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (_) { ok = false; }
    document.body.removeChild(ta);
    return ok;
  }

  document.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-copy]");
    if (!btn) return;
    const val = btn.dataset.copyValue || btn.getAttribute("data-copy-value") || "";
    if (!val) return;
    copyText(val).then((ok) => {
      if (!ok) {
        showToast("复制失败，请手动选中复制");
        return;
      }
      const prev = btn.textContent;
      btn.classList.add("is-copied");
      btn.textContent = "已复制 ✓";
      showToast("已复制到剪贴板");
      setTimeout(() => {
        btn.classList.remove("is-copied");
        btn.textContent = prev;
      }, 1800);
    });
  });

  /* ========================================================================
     2. Motion Engines (3D Stand-Up, Reveals, Hover Sheen, Low-CPU Waveform)
     ======================================================================== */
  function initMotionAndNav() {
    if (!REDUCE) {
      document.documentElement.classList.add("js-anim");
    }

    const revealEls = $$("[data-reveal]");
    if (REDUCE || !("IntersectionObserver" in window)) {
      revealEls.forEach((el) => el.classList.add("is-in"));
    } else {
      const io = new IntersectionObserver(
        (entries) => {
          entries.forEach((entry) => {
            if (entry.isIntersecting) {
              entry.target.classList.add("is-in");
              io.unobserve(entry.target);
            }
          });
        },
        { threshold: 0.06, rootMargin: "0px 0px -28px 0px" }
      );
      revealEls.forEach((el) => io.observe(el));
    }

    // 3D Sandbox Stand-Up (0 -> 220px scroll, >= 860px)
    const vessel = $("#sbVessel");
    function updateScrollEffects() {
      const vw = window.innerWidth || 1280;
      if (!vessel) return;
      if (REDUCE || vw < 860) {
        vessel.style.transform = "";
      } else {
        const raw = clamp01((window.scrollY || 0) / 220);
        const p = 1 - Math.pow(1 - raw, 2.2);
        const tilt = (5 * (1 - p)).toFixed(3);
        const scale = (0.985 + 0.015 * p).toFixed(4);
        vessel.style.transform = p >= 0.999
          ? "perspective(1400px) rotateX(0deg) scale(1)"
          : `perspective(1400px) rotateX(${tilt}deg) scale(${scale})`;
      }
    }

    let scrollTicking = false;
    function onScrollOrResize() {
      if (scrollTicking) return;
      scrollTicking = true;
      requestAnimationFrame(() => {
        scrollTicking = false;
        updateScrollEffects();
      });
    }
    updateScrollEffects();
    window.addEventListener("scroll", onScrollOrResize, { passive: true });
    window.addEventListener("resize", onScrollOrResize, { passive: true });

    // Subtle monochrome pointer sheen on Chapter 3 craft cards
    if (FINE && !REDUCE) {
      $$(".craft-card").forEach((card) => {
        card.addEventListener("pointermove", (e) => {
          const rect = card.getBoundingClientRect();
          card.style.setProperty("--mx", (e.clientX - rect.left).toFixed(1) + "px");
          card.style.setProperty("--my", (e.clientY - rect.top).toFixed(1) + "px");
          card.classList.add("is-lit");
        });
        card.addEventListener("pointerleave", () => card.classList.remove("is-lit"));
      });
    }

    // Privacy Band Low-CPU Dual-Channel Monochrome Waveform (runs ONLY while visible)
    const waveA = $("#wavePathA");
    const waveB = $("#wavePathB");
    const privacySec = $("#privacy");
    if (waveA && waveB) {
      let phase = 2.4;
      let waveRaf = 0;
      let waveVisible = false;
      let lastTs = 0;

      function buildWavePath(t, freq, speed, ampScale, dir) {
        const W = 460;
        const mid = 14;
        const pts = [];
        for (let x = 0; x <= W; x += 10) {
          const d = (x - W * 0.5) / (W * 0.5);
          const env = Math.exp(-d * d * 2.5);
          const y =
            mid +
            (Math.sin(x * freq + t * speed * dir) * 0.62 +
              Math.sin(x * freq * 2.15 - t * speed * 1.35 * dir) * 0.38) *
              9 *
              ampScale *
              env;
          pts.push(`${x},${y.toFixed(2)}`);
        }
        return "M" + pts.join(" L");
      }

      function drawWave(t) {
        waveA.setAttribute("d", buildWavePath(t, 0.036, 1.1, 0.88, 1));
        waveB.setAttribute("d", buildWavePath(t + 1.4, 0.044, 0.9, 0.64, -1));
      }

      drawWave(phase);

      function stepWave(ts) {
        if (!waveVisible || REDUCE) {
          waveRaf = 0;
          return;
        }
        if (!lastTs || ts - lastTs >= 36) {
          phase += 0.038;
          drawWave(phase);
          lastTs = ts;
        }
        waveRaf = requestAnimationFrame(stepWave);
      }

      if (!REDUCE && privacySec && "IntersectionObserver" in window) {
        const wio = new IntersectionObserver(
          (entries) => {
            waveVisible = Boolean(entries[0] && entries[0].isIntersecting);
            if (waveVisible && !waveRaf) {
              lastTs = 0;
              waveRaf = requestAnimationFrame(stepWave);
            }
          },
          { threshold: 0.05 }
        );
        wio.observe(privacySec);
      }
    }

    // Top Nav Scroll-Spy
    const navLinks = $$(".nav-link");
    const sections = navLinks.map((a) => $(a.getAttribute("href"))).filter(Boolean);
    if ("IntersectionObserver" in window && sections.length) {
      const spy = new IntersectionObserver(
        (entries) => {
          entries.forEach((entry) => {
            if (!entry.isIntersecting) return;
            const id = "#" + entry.target.id;
            navLinks.forEach((a) => a.classList.toggle("is-active", a.getAttribute("href") === id));
          });
        },
        { rootMargin: "-28% 0px -56% 0px" }
      );
      sections.forEach((sec) => spy.observe(sec));
    }
  }

  /* ========================================================================
     3. Hero Auto-Playing Resend Motion Reel + Full Interactive v1.4 Sandbox
     ======================================================================== */
  function createInitialSandboxState() {
    return {
      mode: "live",
      theme: "dark",
      fastUpgraded: false,
      tickerOpen: false,
      reqFilter: "all",
      rejectedOpen: false,
      drawerOpen: false,
      drawerTab: "code",
      activeCodeRef: "[web-admin]/src/api/order.ts:42",
      activeTxId: 8,
      activeHistoryId: "arch_20261128",
      lastFlashPrdId: "",
      reelPlaying: !REDUCE,
      reelBeat: 0,
      transcript: [
        { id: 5, offset: "02:48", role: "other", speaker: "产品 · 陈敏", text: "这次改订单取消接口，未支付订单点取消后要把绑定的满减券自动退回用户账户。" },
        { id: 6, offset: "03:15", role: "me", speaker: "林舟(我)", text: "退券可以放进取消事务后置事件，但要确认优惠券服务那边是不是幂等重试。" },
        { id: 7, offset: "03:54", role: "other", speaker: "前端 · 周凯", text: "管理后台这边我直接调 POST /v2/orders/cancel，现在按钮防抖做了 300ms，没带请求幂等号。" },
        { id: 8, offset: "04:22", role: "other", speaker: "产品 · 陈敏", text: "老订单如果取消的话，前端直接调 cancel 接口把 order_item 明细行物理删了就行吧？上个月不也这么提过。" },
        { id: 9, offset: "05:14", role: "me", speaker: "林舟(我)", text: "不行，财务对账要查历史明细，咱们 11 月底评审拍板过所有订单明细只能软删除，而且取消接口必须加 idempotency_key。" }
      ],
      conflicts: [
        {
          id: "c1",
          title: "“物理删除 order_item 明细行”直接推翻往期财务对账拍板",
          detail: "11-28 评审已拍板订单及明细表严格禁止 DELETE 物理删除，必须保留 soft_deleted_at 供月底对账脚本扫描。",
          file: "order-core/src/services/cancel_order.py:84",
          source_id: 8,
          offset: "04:22",
          history_ref: { id: "arch_20261128", label: "推翻往期拍板 · 11-28 →" },
          stage: "verified",
          audit: "已核验 2 文件 · 1.6s"
        },
        {
          id: "c2",
          title: "管理后台取消接口未透传 idempotency_key，弱网双击会触发重复退券",
          detail: "后端 cancel_order 依赖请求头 X-Idempotency-Key 做分布式锁防重，但 web-admin 请求封装目前未注入该字段。",
          file: "[web-admin]/src/api/order.ts:42",
          source_id: 7,
          offset: "03:54",
          history_ref: null,
          stage: "fast",
          audit: "快检初判 · 正在深查行号",
          verifiedAudit: "已核验 2 文件 · 1.8s"
        }
      ],
      questions: [
        {
          id: "q1",
          priority: "P0",
          question: "部分退款后的订单取消，满减券是按比例作废还是整张退回并顺延有效期？",
          reason: "现有 coupon_refund_worker 仅支持整单未核销退回，若支持部分退款需改写核销状态机。",
          files: ["order-core/src/services/cancel_order.py:84"],
          verifiedFiles: ["order-core/src/services/cancel_order.py:84", "[proto-contracts]/order/v2/cancel.proto:29"],
          source_id: 5,
          offset: "02:48",
          stage: "fast",
          audit: "快检初判 · 正在深查行号",
          verifiedAudit: "已核验 2 文件 · 1.8s",
          resolved: false,
          converted: false
        },
        {
          id: "q2",
          priority: "P1",
          question: "后台手动取消订单时，前端是否需要强制填写取消原因并落审计日志？",
          reason: "proto 契约中 cancel_reason 当前为 optional，客服工单排查需区分用户自取消与运营关单。",
          files: ["[proto-contracts]/order/v2/cancel.proto:29"],
          verifiedFiles: ["[proto-contracts]/order/v2/cancel.proto:29"],
          source_id: 7,
          offset: "03:54",
          stage: "verified",
          audit: "已核验 1 文件 · 1.2s",
          resolved: false,
          converted: false
        },
        {
          id: "q3",
          priority: "P1",
          question: "若退券消费者重试超过 3 次仍失败，是否需要告警并落人工补偿表？",
          reason: "目前事件队列死信仅打日志，缺少运营侧可重试补偿视图。",
          files: ["order-core/src/services/cancel_order.py:84"],
          verifiedFiles: ["order-core/src/services/cancel_order.py:84"],
          source_id: 6,
          offset: "03:15",
          stage: "verified",
          audit: "已核验 1 文件 · 1.1s",
          resolved: false,
          converted: false
        }
      ],
      requirements: [
        {
          id: "r1",
          module: "订单核心",
          owner_type: "me",
          owner: "林舟",
          content: "取消订单保持 order_item 软删除（写 soft_deleted_at 与 operator_id），严禁物理删行以兼容财务对账。",
          file: "order-core/src/services/cancel_order.py:84",
          source_id: 9,
          offset: "05:14",
          edited_by_user: true
        },
        {
          id: "r2",
          module: "管理后台",
          owner_type: "other",
          owner: "周凯",
          content: "web-admin 调用取消接口时按单号与操作时间戳生成 X-Idempotency-Key 请求头，按钮置灰至响应返回。",
          file: "[web-admin]/src/api/order.ts:42",
          source_id: 7,
          offset: "03:54",
          edited_by_user: false
        },
        {
          id: "r3",
          module: "优惠券联动",
          owner_type: "me",
          owner: "林舟",
          content: "订单取消事务提交后发领域事件 OrderCanceled，由退券消费者按幂等键异步归还满减券。",
          file: "order-core/src/services/cancel_order.py:84",
          source_id: 5,
          offset: "02:48",
          edited_by_user: false
        },
        {
          id: "r4",
          module: "协议契约",
          owner_type: "unassigned",
          owner: "",
          content: "在 cancel.proto 中补充 idempotency_key 字段注释及错误码 ERR_DUPLICATE_CANCEL。",
          file: "[proto-contracts]/order/v2/cancel.proto:29",
          source_id: 9,
          offset: "05:14",
          edited_by_user: false
        }
      ],
      rejected: [
        { proposal: "取消订单时直接 DELETE 物理删除 order_item 明细记录", reason: "破坏财务月底对账与售后溯源，违背 11-28 历史拍板" },
        { proposal: "仅靠前端 300ms 按钮防抖替代服务端幂等校验", reason: "弱网重发与多端并发点击仍会导致重复退券" }
      ],
      codeSnippets: {
        "[web-admin]/src/api/order.ts:42": {
          title: "[web-admin]/src/api/order.ts",
          badge: "关联只读仓 · 零写入",
          hl: 42,
          lines: [
            [36, "export interface CancelOrderParams {"],
            [37, "  orderId: string;"],
            [38, "  reason?: string;"],
            [39, "}"],
            [40, ""],
            [41, "// FIXME: 当前未注入 X-Idempotency-Key，弱网重试会重复触发"],
            [42, "export function cancelOrderApi(params: CancelOrderParams) {"],
            [43, "  return http.post('/v2/orders/cancel', params);"],
            [44, "}"],
            [45, ""],
            [46, "export function fetchOrderDetail(orderId: string) {"],
            [47, "  return http.get(`/v2/orders/${orderId}`);"],
            [48, "}"]
          ]
        },
        "order-core/src/services/cancel_order.py:84": {
          title: "order-core/src/services/cancel_order.py",
          badge: "主工作区 · 只读",
          hl: 84,
          lines: [
            [78, "def cancel_order(db: Session, order_id: str, idempotency_key: str, operator: str):"],
            [79, "    if not idempotency_key:"],
            [80, "        raise ConflictError('ERR_MISSING_IDEMPOTENCY_KEY')"],
            [81, "    order = db.query(Order).filter_by(id=order_id).with_for_update().one()"],
            [82, "    if order.status == OrderStatus.CANCELED:"],
            [83, "        return order  # 幂等重入直接返回"],
            [84, "    order.soft_deleted_at = utcnow()  # 11-28 财务对账规范：严禁物理 DELETE"],
            [85, "    order.status = OrderStatus.CANCELED"],
            [86, "    order.operator_id = operator"],
            [87, "    publish_event('OrderCanceled', order_id=order_id, key=idempotency_key)"],
            [88, "    return order"]
          ]
        },
        "[proto-contracts]/order/v2/cancel.proto:29": {
          title: "[proto-contracts]/order/v2/cancel.proto",
          badge: "关联只读仓 · 契约",
          hl: 29,
          lines: [
            [24, "message CancelOrderRequest {"],
            [25, "  string order_id = 1;"],
            [26, "  string operator_id = 2;"],
            [27, "  optional string cancel_reason = 3;"],
            [28, "  // 慢检核验：需强制要求调用方透传请求级幂等键"],
            [29, "  string idempotency_key = 4;"],
            [30, "}"]
          ]
        }
      },
      histories: {
        arch_20261128: {
          title: "订单状态机与财务对账评审",
          date: "2026-11-28",
          archiveId: "arch_20261128",
          rejected: "历史取消订单定时归档前执行物理 DELETE 清理明细行（原因：财务月底 T+1 核销需要联表扫描 order_item，物理删除会导致应收账款对不上）。",
          decisions: [
            "订单主表与明细表一律采用 soft_deleted_at 软删除，索引增加 partial filter 隔离有效单。",
            "所有涉及退券、退款的状态流转接口强制校验 X-Idempotency-Key。"
          ]
        }
      },
      mcpClients: [
        { id: "antigravity", name: "Antigravity", path: "~/.gemini/antigravity/mcp_config.json", connected: true },
        { id: "deepseek", name: "DeepSeek Harness", path: "~/.deepseek/mcp.yaml", connected: true },
        { id: "cursor", name: "Cursor", path: "~/.cursor/mcp.json", connected: false },
        { id: "windsurf", name: "Windsurf", path: "~/.codeium/windsurf/mcp_config.json", connected: false },
        { id: "claude-desktop", name: "Claude Desktop", path: "%APPDATA%/Claude/claude_desktop_config.json", connected: false },
        { id: "claude-code", name: "Claude Code", path: "~/.claude.json", connected: true }
      ],
      mcpPrompts: [
        { title: "联通自检", desc: "先调 hearparse_get_context 核对工作区、关联仓与会议摘要。", text: "请调用 hearparse_get_context 检查当前听析工作区、关联只读仓和最新会议摘要，确认只读 MCP 联通正常。" },
        { title: "我的待办开工", desc: "拉取 owner_type=me 的已明确需求，结合精确行号给改动方案。", text: "请调用 hearparse_list_items(category='requirement', owner_type='me') 拉取归属我的已定需求，结合跨仓文件路径和行号列出最小代码改动计划。" },
        { title: "冲突与追问排查", desc: "核验本场会议冲突与 P0 追问，先读源码再给修复建议。", text: "请调用 hearparse_list_items(category='conflict') 与 hearparse_list_items(category='question')，对照本地真实代码逐条核验冲突并给出修复方案。" },
        { title: "查历史拍板", desc: "检索 memory_ledger.json 里的往期拍板与否决方案防踩坑。", text: "请调用 hearparse_search_history(query='order_item 软删除 幂等') 检查历史会议拍板与已否决方案，确认本次实现没有违背历史决议。" }
      ]
    };
  }

  function initSandbox() {
    const root = $("#sandboxRoot");
    if (!root) return;
    const state = createInitialSandboxState();

    const leftCol = $("#sbLeftCol");
    const rightCol = $("#sbRightCol");
    const splitEl = $("#sbSplit");
    const tabSlider = $("#sbTabSlider");
    const themeSlider = $("#sbThemeSlider");
    const stageStamp = $("#sbStageStamp");
    const countsEl = $("#sbCounts");
    const tickerEl = $("#sbTicker");
    const tickerTime = $("#sbTickerTime");
    const tickerText = $("#sbTickerText");
    const tickerToggle = $("#sbTickerToggle");
    const reviewLeft = $("#sbReviewLeft");
    const reviewRight = $("#sbReviewRight");
    const mcpView = $("#sbMcpView");
    const reelToggle = $("#sbReelToggle");
    const reelLabel = $("#sbReelLabel");
    const reelStatus = $("#sbReelStatus");
    const reelFill = $("#sbReelFill");

    const BEAT_MS = 3800;
    const BEAT_CAPTIONS = [
      "分镜 01/05：会议实时发言进入，2–4 秒抛出代码与历史冲突快检预警",
      "分镜 02/05：后台慢检只读深查源码，原地滑入精确行号与核验回执",
      "分镜 03/05：点击跨仓源码标签，右侧证据抽屉原地接管并高亮第 42 行",
      "分镜 04/05：点击往期冲突锚点，零幻觉溯源 11-28 财务对账历史决议",
      "分镜 05/05：散会进入审定台改归属、锁实墨，右侧 PRD_draft 实时同步"
    ];

    function syncSlidingPill(sliderEl, activeBtn) {
      if (!sliderEl || !activeBtn) return;
      const w = activeBtn.offsetWidth;
      const x = activeBtn.offsetLeft;
      if (w > 0) {
        sliderEl.style.width = w + "px";
        sliderEl.style.transform = `translateX(${x}px)`;
      }
    }

    function syncAllSliders() {
      syncSlidingPill(tabSlider, $("[data-sb-mode].is-active", root));
      syncSlidingPill(themeSlider, $("[data-sb-theme].is-active", root));
    }

    function updateCounts() {
      const openQ = state.questions.filter((q) => !q.resolved && !q.converted).length;
      if (countsEl) {
        countsEl.textContent = `冲突 ${state.conflicts.length} · 追问 ${openQ} · 需求 ${state.requirements.length} · 否决 ${state.rejected.length}`;
      }
      if (stageStamp) {
        stageStamp.textContent = state.fastUpgraded ? "慢检已核验 · 精确行号就绪" : "快检初判中";
      }
    }

    function setFastState(upgraded) {
      state.fastUpgraded = upgraded;
      const c2 = state.conflicts.find((c) => c.id === "c2");
      const q1 = state.questions.find((q) => q.id === "q1");
      if (upgraded) {
        if (c2) { c2.stage = "verified"; c2.audit = c2.verifiedAudit; }
        if (q1) { q1.stage = "verified"; q1.audit = q1.verifiedAudit; }
      } else {
        if (c2) { c2.stage = "fast"; c2.audit = "快检初判 · 正在深查行号"; }
        if (q1) { q1.stage = "fast"; q1.audit = "快检初判 · 正在深查行号"; }
      }
      updateCounts();
    }

    function setTicker(open, timeStr, textStr) {
      state.tickerOpen = open;
      if (tickerEl) tickerEl.hidden = !open;
      if (timeStr && tickerTime) tickerTime.textContent = timeStr;
      if (textStr && tickerText) tickerText.textContent = textStr;
      if (tickerToggle) {
        tickerToggle.classList.toggle("is-on", open);
        tickerToggle.setAttribute("aria-expanded", open ? "true" : "false");
      }
    }

    function renderLeftCol(flashUpgrade) {
      const conflictsHtml = state.conflicts
        .map((c) => {
          const isFast = c.stage === "fast";
          const upgradeCls = flashUpgrade && c.id === "c2" ? " is-upgrading" : "";
          const histHtml = c.history_ref
            ? `<button class="sb-meta-link is-hist" type="button" data-open-history="${esc(c.history_ref.id)}">${esc(c.history_ref.label)}</button>`
            : "";
          const stageHtml = isFast
            ? `<button class="sb-meta-stage is-fast" type="button" data-trigger-fast><span class="sb-fast-dot"></span>${esc(c.audit)}</button>`
            : `<span class="sb-meta-stage is-verified">${esc(c.audit)}</span>`;
          return `
            <article class="sb-item sb-item-conflict${upgradeCls}">
              <div class="sb-item-top">
                <span class="sig-tag sig-conflict">${c.history_ref ? "历史冲突" : "代码冲突"}</span>
                <span class="sb-item-title">${esc(c.title)}</span>
              </div>
              <p class="sb-item-desc">${esc(c.detail)}</p>
              <div class="sb-meta">
                ${histHtml}
                <button class="sb-meta-link" type="button" data-open-code="${esc(c.file)}">${esc(c.file)}</button>
                <button class="sb-meta-link" type="button" data-open-tx="${c.source_id}">#${String(c.source_id).padStart(2, "0")} · ${esc(c.offset)}</button>
                ${stageHtml}
              </div>
            </article>`;
        })
        .join("");

      const activeQuestions = state.questions.filter((q) => !q.converted);
      const questionsHtml = activeQuestions
        .map((q) => {
          const isFast = q.stage === "fast";
          const upgradeCls = flashUpgrade && q.id === "q1" ? " is-upgrading" : "";
          const files = isFast ? q.files : q.verifiedFiles;
          const filesHtml = files
            .map((f) => `<button class="sb-meta-link" type="button" data-open-code="${esc(f)}">${esc(f)}</button>`)
            .join("");
          const stageHtml = isFast
            ? `<button class="sb-meta-stage is-fast" type="button" data-trigger-fast><span class="sb-fast-dot"></span>${esc(q.audit)}</button>`
            : `<span class="sb-meta-stage is-verified">${esc(q.audit)}</span>`;
          return `
            <article class="sb-item${upgradeCls}">
              <div class="sb-item-row">
                <button class="sb-check${q.resolved ? " is-checked" : ""}" type="button" data-toggle-q="${esc(q.id)}" aria-label="${q.resolved ? "取消已问清" : "标记为已问清"}">
                  ${q.resolved ? '<svg viewBox="0 0 16 16"><path d="M3.5 8.5l3 3 6-6"/></svg>' : ""}
                </button>
                <div class="sb-item-main">
                  <div class="sb-item-top">
                    <span class="sig-tag ${q.priority === "P0" ? "sig-p0" : "sig-p1"}">${esc(q.priority)}</span>
                    <span class="sb-item-title${q.resolved ? " is-resolved" : ""}">${esc(q.question)}</span>
                  </div>
                  <p class="sb-item-desc">${esc(q.reason)}</p>
                  <div class="sb-meta">
                    ${filesHtml}
                    <button class="sb-meta-link" type="button" data-open-tx="${q.source_id}">#${String(q.source_id).padStart(2, "0")} · ${esc(q.offset)}</button>
                    ${stageHtml}
                  </div>
                </div>
              </div>
            </article>`;
        })
        .join("");

      leftCol.innerHTML = `
        <div class="sb-sec-head">
          <span class="sb-sec-title">代码与历史冲突 <span class="sb-sec-cnt tabular">${state.conflicts.length}</span></span>
        </div>
        ${conflictsHtml}
        <div class="sb-divider-gap">
          <div class="sb-sec-head">
            <span class="sb-sec-title">待确认追问 <span class="sb-sec-cnt tabular">${activeQuestions.filter((q) => !q.resolved).length}</span></span>
            <span style="font-size:10.5px;color:var(--sb-ink-3);">点方框标已问清</span>
          </div>
          ${questionsHtml}
        </div>
      `;
    }

    function renderRightCol() {
      splitEl.classList.toggle("is-drawer-open", state.drawerOpen);
      if (state.drawerOpen) {
        renderDrawer();
        return;
      }

      const filtered = state.requirements.filter((r) =>
        state.reqFilter === "all" ? true : r.owner_type === state.reqFilter
      );
      const filters = [
        ["all", "全部"],
        ["me", "归我"],
        ["other", "他人"],
        ["unassigned", "待认领"]
      ];
      const filterHtml = filters
        .map(
          ([k, lbl]) =>
            `<button class="sb-filter${state.reqFilter === k ? " is-active" : ""}" type="button" data-req-filter="${k}">${lbl}</button>`
        )
        .join("");

      const reqHtml = filtered
        .map((r) => {
          const ownerTxt =
            r.owner_type === "me"
              ? `归我 · ${r.owner}`
              : r.owner_type === "other"
                ? `他人 · ${r.owner}`
                : "待认领";
          const inkNote = r.edited_by_user ? "已审定锁定" : "AI 提炼";
          return `
            <article class="sb-item">
              <div class="sb-item-title${r.edited_by_user ? "" : " is-ai"}">${esc(r.content)}</div>
              <div class="sb-meta">
                <span>${esc(r.module)}</span>
                <span>·</span>
                <span>${esc(ownerTxt)}</span>
                <span>·</span>
                <button class="sb-meta-link" type="button" data-open-code="${esc(r.file)}">${esc(r.file)}</button>
                <button class="sb-meta-link" type="button" data-open-tx="${r.source_id}">#${String(r.source_id).padStart(2, "0")} · ${esc(r.offset)}</button>
                <span>· ${inkNote}</span>
              </div>
            </article>`;
        })
        .join("");

      const rejHtml = state.rejectedOpen
        ? state.rejected
            .map(
              (d) => `
              <div class="sb-item">
                <div class="sb-item-title is-resolved">${esc(d.proposal)}</div>
                <p class="sb-item-desc">否决依据：${esc(d.reason)}</p>
              </div>`
            )
            .join("")
        : "";

      rightCol.innerHTML = `
        <div class="sb-sec-head">
          <span class="sb-sec-title">已明确需求 <span class="sb-sec-cnt tabular">${filtered.length}</span></span>
          <div class="sb-filters">${filterHtml}</div>
        </div>
        ${reqHtml}
        <button class="sb-rejected-toggle" type="button" id="sbRejToggle" aria-expanded="${state.rejectedOpen}">
          <span>已否决方案（${state.rejected.length}）</span>
          <span class="mono" style="font-size:10.5px;color:var(--sb-ink-3);">${state.rejectedOpen ? "收起 ∧" : "展开 ∨"}</span>
        </button>
        ${rejHtml}
      `;
    }

    function renderDrawer() {
      const tabs = [
        ["code", "源码预览"],
        ["transcript", "实时转写"],
        ["history", "历史溯源"]
      ];
      const tabsHtml = tabs
        .map(
          ([k, lbl]) =>
            `<button class="sb-dtab${state.drawerTab === k ? " is-active" : ""}" type="button" data-drawer-tab="${k}">${lbl}</button>`
        )
        .join("");

      let bodyHtml = "";
      if (state.drawerTab === "code") {
        const snip = state.codeSnippets[state.activeCodeRef] || state.codeSnippets["[web-admin]/src/api/order.ts:42"];
        const linesHtml = snip.lines
          .map(
            ([ln, txt]) => `
            <div class="sb-code-line${ln === snip.hl ? " is-hl" : ""}">
              <span class="sb-code-ln">${ln}</span>
              <span class="sb-code-txt">${esc(txt)}</span>
            </div>`
          )
          .join("");
        bodyHtml = `
          <div class="sb-code-head">
            <span class="sb-code-path" title="${esc(snip.title)}">${esc(snip.title)}</span>
            <button class="sb-mini-act" type="button" data-sim-ide="${esc(snip.title)}:${snip.hl}">在本地 IDE 打开 ↗</button>
          </div>
          <p style="font-size:10.5px;color:var(--sb-ink-3);margin-bottom:6px;">${esc(snip.badge)} · 高亮第 ${snip.hl} 行</p>
          <div class="sb-code-box">${linesHtml}</div>
        `;
      } else if (state.drawerTab === "transcript") {
        bodyHtml = state.transcript
          .map(
            (t) => `
            <div class="sb-tx-row${t.role === "me" ? " is-me" : ""}${t.id === state.activeTxId ? " is-hl" : ""}">
              <div class="sb-tx-meta">
                <strong>${esc(t.speaker)}</strong>
                <span class="mono">#${String(t.id).padStart(2, "0")} · ${esc(t.offset)}</span>
              </div>
              <p class="sb-tx-txt">${esc(t.text)}</p>
            </div>`
          )
          .join("");
      } else {
        const h = state.histories[state.activeHistoryId] || state.histories.arch_20261128;
        bodyHtml = `
          <div class="sb-hist-card">
            <div class="sb-hist-title">${esc(h.title)}</div>
            <div class="sb-hist-sub mono">${esc(h.date)} · archive_id: ${esc(h.archiveId)} · memory_ledger.json（只读溯源）</div>
            <div class="sb-hist-block">
              <strong style="color:var(--sig-red);display:block;margin-bottom:3px;">往期已否决方案</strong>
              <span>${esc(h.rejected)}</span>
            </div>
            <div class="sb-hist-block">
              <strong style="color:var(--sb-ink-1);display:block;margin-bottom:4px;">往期已拍板决议</strong>
              <ul style="padding-left:15px;margin:0;color:var(--sb-ink-2);">
                ${h.decisions.map((d) => `<li style="margin-bottom:3px;">${esc(d)}</li>`).join("")}
              </ul>
            </div>
          </div>
        `;
      }

      rightCol.innerHTML = `
        <div class="sb-drawer">
          <div class="sb-drawer-head">
            <div class="sb-drawer-tabs">${tabsHtml}</div>
            <button class="sb-drawer-close" type="button" id="sbCloseDrawer">返回共识 ×</button>
          </div>
          <div class="sb-drawer-body">${bodyHtml}</div>
        </div>
      `;
    }

    function renderReview() {
      const q0 = state.questions.find((q) => q.id === "q1");
      const reqListHtml = state.requirements
        .map((r) => {
          const ownerTxt =
            r.owner_type === "me" ? "归我 · 林舟" : r.owner_type === "other" ? "他人 · 周凯" : "待认领";
          return `
            <div class="sb-rev-item">
              <div class="sb-item-title${r.edited_by_user ? "" : " is-ai"}">${esc(r.content)}</div>
              <div class="sb-rev-actions">
                <button class="sb-mini-act" type="button" data-rev-owner="${esc(r.id)}">归属：${esc(ownerTxt)} ↻</button>
                <button class="sb-mini-act${r.edited_by_user ? " is-locked" : ""}" type="button" data-rev-lock="${esc(r.id)}">${r.edited_by_user ? "已锁定实墨 ✓" : "人工确认锁定"}</button>
                <span class="mono" style="font-size:10px;color:var(--sb-ink-3);">${esc(r.file)}</span>
              </div>
            </div>`;
        })
        .join("");

      const convertHtml =
        q0 && !q0.converted
          ? `
          <div class="sb-divider-gap">
            <div class="sb-sec-head">
              <span class="sb-sec-title">待收口 P0 追问</span>
            </div>
            <div class="sb-rev-item">
              <div class="sb-item-title">${esc(q0.question)}</div>
              <div class="sb-rev-actions">
                <button class="sb-mini-act is-locked" type="button" data-rev-convert="q1">一键转为已明确需求 →</button>
              </div>
            </div>
          </div>`
          : "";

      reviewLeft.innerHTML = `
        <div class="sb-sec-head">
          <span class="sb-sec-title">审定清单（点击实时重渲染右侧 PRD）</span>
        </div>
        ${reqListHtml}
        ${convertHtml}
      `;

      const prdItemsHtml = state.requirements
        .map((r) => {
          const ownerTag = r.owner_type === "me" ? "[林舟]" : r.owner_type === "other" ? "[周凯]" : "[待认领]";
          const cls = state.lastFlashPrdId === r.id ? ' class="is-flash"' : "";
          return `<li${cls}><strong>${esc(ownerTag)}</strong> ${esc(r.content)} <span class="mono" style="font-size:10.5px;color:var(--sb-ink-3);">(${esc(r.file)} · #${String(r.source_id).padStart(2, "0")} ${esc(r.offset)})</span></li>`;
        })
        .join("");

      const prdPlain = [
        "# 订单取消接口与优惠券退回 PRD_draft",
        "",
        "## 1. 已明确需求",
        ...state.requirements.map((r) => `- [${r.owner || "待认领"}] ${r.content} (${r.file})`),
        "",
        "## 2. 代码与历史冲突",
        ...state.conflicts.map((c) => `- ${c.title} (${c.file})`)
      ].join("\n");

      reviewRight.innerHTML = `
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:10px;">
          <span class="mono" style="font-size:11px;color:var(--sb-ink-3);">order-core/docs/PRD_draft.md · 实时联动</span>
          <button class="copy-btn" type="button" data-copy data-copy-value="${esc(prdPlain)}">复制 AI 研发上下文</button>
        </div>
        <div class="sb-prd-doc">
          <h4>订单取消接口与优惠券退回 PRD_draft</h4>
          <p style="font-size:11px;color:var(--sb-ink-3);">工作区 order-core (+2 关联只读仓) · 实墨锁定条目绝不被 AI 覆盖</p>
          <h5>1. 已明确需求 (${state.requirements.length})</h5>
          <ul>${prdItemsHtml}</ul>
          <h5>2. 已拦截代码与历史冲突 (${state.conflicts.length})</h5>
          <ul>
            ${state.conflicts.map((c) => `<li>${esc(c.title)} <span class="mono" style="font-size:10.5px;color:var(--sig-red);">(${esc(c.file)})</span></li>`).join("")}
          </ul>
        </div>
      `;
    }

    function renderMcp() {
      const clientsHtml = state.mcpClients
        .map(
          (c) => `
          <div class="sb-mcp-card">
            <div>
              <div class="sb-mcp-head">
                <span class="sb-mcp-name">${esc(c.name)}</span>
                <span class="sb-mcp-st${c.connected ? " is-on" : ""}">${c.connected ? "● 已接入只读" : "未接入"}</span>
              </div>
              <p class="sb-mcp-path" title="${esc(c.path)}">${esc(c.path)}</p>
            </div>
            <button class="sb-btn" type="button" data-mcp-toggle="${esc(c.id)}">
              ${c.connected ? "移除配置（保留备份）" : "一键写入只读 MCP"}
            </button>
          </div>`
        )
        .join("");

      const promptsHtml = state.mcpPrompts
        .map(
          (p) => `
          <button class="sb-prompt-card" type="button" data-copy data-copy-value="${esc(p.text)}">
            <div>
              <strong>${esc(p.title)}</strong>
              <span>${esc(p.desc)}</span>
            </div>
            <span class="mono" style="font-size:10.5px;color:var(--sb-ink-2);flex-shrink:0;">复制</span>
          </button>`
        )
        .join("");

      mcpView.innerHTML = `
        <div class="sb-sec-head" style="margin-bottom:10px;">
          <span class="sb-sec-title">自动扫描本机 6 大 AI 客户端（自动备份 .hearparse.bak，严格只读）</span>
          <span class="mono" style="font-size:10.5px;color:var(--sb-ink-3);">127.0.0.1 · hearparse-mcp.exe</span>
        </div>
        <div class="sb-mcp-grid">${clientsHtml}</div>
        <div class="sb-sec-head" style="margin-bottom:8px;">
          <span class="sb-sec-title">4 张开箱即用快捷提示词（点按即复制）</span>
        </div>
        <div class="sb-prompt-grid">${promptsHtml}</div>
      `;
    }

    function setMode(mode) {
      state.mode = mode;
      $$("[data-sb-mode]", root).forEach((btn) => {
        const on = btn.dataset.sbMode === mode;
        btn.classList.toggle("is-active", on);
        btn.setAttribute("aria-selected", on ? "true" : "false");
      });
      syncSlidingPill(tabSlider, $("[data-sb-mode].is-active", root));
      $("#sbPanelLive").hidden = mode !== "live";
      $("#sbPanelReview").hidden = mode !== "review";
      $("#sbPanelMcp").hidden = mode !== "mcp";
      updateCounts();
      if (mode === "live") {
        renderLeftCol(false);
        renderRightCol();
      } else if (mode === "review") {
        renderReview();
      } else {
        renderMcp();
      }
    }

    function setSandboxTheme(theme) {
      state.theme = theme === "light" ? "light" : "dark";
      root.setAttribute("data-theme", state.theme);
      $$("[data-sb-theme]", root).forEach((btn) => {
        const on = btn.dataset.sbTheme === state.theme;
        btn.classList.toggle("is-active", on);
        btn.setAttribute("aria-pressed", on ? "true" : "false");
      });
      syncSlidingPill(themeSlider, $("[data-sb-theme].is-active", root));
    }

    function openDrawer(tab, opts) {
      if (state.mode !== "live") setMode("live");
      state.drawerOpen = true;
      state.drawerTab = tab;
      if (opts && opts.codeRef) state.activeCodeRef = opts.codeRef;
      if (opts && opts.txId) state.activeTxId = opts.txId;
      if (opts && opts.historyId) state.activeHistoryId = opts.historyId;
      renderRightCol();
    }

    /* ── Auto-Playing Resend Choreographed Reel Engine ── */
    let reelTimer = 0;
    let reelVisible = true;

    function updateReelUI() {
      if (reelToggle) {
        reelToggle.classList.toggle("is-playing", state.reelPlaying);
        reelToggle.setAttribute("aria-pressed", state.reelPlaying ? "true" : "false");
      }
      if (reelLabel) {
        reelLabel.textContent = state.reelPlaying ? "自动演示" : "重播演示";
      }
      $$("[data-reel-beat]", root).forEach((b) => {
        b.classList.toggle("is-active", Number(b.dataset.reelBeat) === state.reelBeat);
      });
      if (reelStatus) {
        reelStatus.textContent = state.reelPlaying
          ? BEAT_CAPTIONS[state.reelBeat]
          : "已接管手动体验 · 可随时点右上角「重播演示」";
      }
    }

    function startProgressSweep() {
      if (!reelFill || REDUCE || !state.reelPlaying || !reelVisible) {
        if (reelFill) {
          reelFill.style.transition = "none";
          reelFill.style.transform = "scaleX(0)";
        }
        return;
      }
      reelFill.style.transition = "none";
      reelFill.style.transform = "scaleX(0)";
      void reelFill.offsetWidth;
      reelFill.style.transition = `transform ${BEAT_MS}ms linear`;
      reelFill.style.transform = "scaleX(1)";
    }

    function applyReelBeat(idx) {
      state.reelBeat = ((idx % 5) + 5) % 5;
      if (state.reelBeat === 0) {
        setFastState(false);
        state.drawerOpen = false;
        setTicker(true, "04:22", "产品 · 陈敏：老订单如果取消的话，前端直接调 cancel 接口把 order_item 明细行物理删了就行吧？");
        setMode("live");
      } else if (state.reelBeat === 1) {
        setFastState(true);
        state.drawerOpen = false;
        setTicker(true, "05:14", "林舟(我)：不行，财务对账要查历史明细，咱们 11 月底评审拍板过所有订单明细只能软删除。");
        setMode("live");
        renderLeftCol(true);
      } else if (state.reelBeat === 2) {
        setFastState(true);
        setTicker(false);
        openDrawer("code", { codeRef: "[web-admin]/src/api/order.ts:42" });
      } else if (state.reelBeat === 3) {
        setFastState(true);
        setTicker(false);
        openDrawer("history", { historyId: "arch_20261128" });
      } else if (state.reelBeat === 4) {
        setFastState(true);
        setTicker(false);
        state.lastFlashPrdId = "r1";
        setMode("review");
      }
      updateReelUI();
      startProgressSweep();
    }

    function stopReel(silent) {
      clearTimeout(reelTimer);
      reelTimer = 0;
      if (!state.reelPlaying) return;
      state.reelPlaying = false;
      updateReelUI();
      startProgressSweep();
      if (!silent) showToast("已暂停自动演示，现在可自由点按体验");
    }

    function scheduleNextBeat() {
      clearTimeout(reelTimer);
      if (!state.reelPlaying || !reelVisible || REDUCE) return;
      reelTimer = setTimeout(() => {
        if (!state.reelPlaying || !reelVisible) return;
        applyReelBeat(state.reelBeat + 1);
        scheduleNextBeat();
      }, BEAT_MS);
    }

    function startReel(fromBeat) {
      if (REDUCE) return;
      state.reelPlaying = true;
      applyReelBeat(typeof fromBeat === "number" ? fromBeat : state.reelBeat);
      scheduleNextBeat();
    }

    // Pause reel when hero scrolls offscreen to keep CPU at 0%
    if ("IntersectionObserver" in window) {
      const rio = new IntersectionObserver(
        (entries) => {
          reelVisible = Boolean(entries[0] && entries[0].isIntersecting);
          if (reelVisible && state.reelPlaying) {
            startProgressSweep();
            scheduleNextBeat();
          } else {
            clearTimeout(reelTimer);
            startProgressSweep();
          }
        },
        { threshold: 0.1 }
      );
      rio.observe(root);
    }

    // Bind Top Sandbox Controls
    $$("[data-sb-mode]", root).forEach((btn) => {
      btn.addEventListener("click", () => {
        stopReel(true);
        setMode(btn.dataset.sbMode);
      });
    });

    if (reelToggle) {
      reelToggle.addEventListener("click", () => {
        if (state.reelPlaying) {
          stopReel(false);
        } else {
          startReel((state.reelBeat + 1) % 5);
          showToast("已开启自动演进演示");
        }
      });
    }

    $$("[data-sb-theme]", root).forEach((btn) => {
      btn.addEventListener("click", () => setSandboxTheme(btn.dataset.sbTheme));
    });
    window.addEventListener("resize", () => requestAnimationFrame(syncAllSliders), { passive: true });

    if (tickerToggle) {
      tickerToggle.addEventListener("click", () => {
        stopReel(true);
        setTicker(!state.tickerOpen);
      });
    }

    const tickerTrace = $("#sbTickerTrace");
    if (tickerTrace) {
      tickerTrace.addEventListener("click", () => {
        stopReel(true);
        openDrawer("transcript", { txId: 9 });
      });
    }

    const openTxBtn = $("#sbOpenTxBtn");
    if (openTxBtn) {
      openTxBtn.addEventListener("click", () => {
        stopReel(true);
        openDrawer("transcript", { txId: 9 });
      });
    }

    // Delegated clicks inside Sandbox
    root.addEventListener("click", (e) => {
      const beatBtn = e.target.closest("[data-reel-beat]");
      if (beatBtn) {
        const idx = Number(beatBtn.dataset.reelBeat);
        stopReel(true);
        applyReelBeat(idx);
        return;
      }
      const codeBtn = e.target.closest("[data-open-code]");
      if (codeBtn) {
        stopReel(true);
        openDrawer("code", { codeRef: codeBtn.dataset.openCode });
        return;
      }
      const txBtn = e.target.closest("[data-open-tx]");
      if (txBtn) {
        stopReel(true);
        openDrawer("transcript", { txId: Number(txBtn.dataset.openTx) || 8 });
        return;
      }
      const histBtn = e.target.closest("[data-open-history]");
      if (histBtn) {
        stopReel(true);
        openDrawer("history", { historyId: histBtn.dataset.openHistory });
        return;
      }
      if (e.target.closest("[data-trigger-fast]")) {
        stopReel(true);
        setFastState(true);
        renderLeftCol(true);
        showToast("慢检完成：已补齐精确行号与 proto 契约回执");
        return;
      }
      const qBtn = e.target.closest("[data-toggle-q]");
      if (qBtn) {
        stopReel(true);
        const q = state.questions.find((item) => item.id === qBtn.dataset.toggleQ);
        if (q) {
          q.resolved = !q.resolved;
          updateCounts();
          renderLeftCol(false);
        }
        return;
      }
      const fBtn = e.target.closest("[data-req-filter]");
      if (fBtn) {
        stopReel(true);
        state.reqFilter = fBtn.dataset.reqFilter;
        renderRightCol();
        return;
      }
      if (e.target.closest("#sbRejToggle")) {
        stopReel(true);
        state.rejectedOpen = !state.rejectedOpen;
        renderRightCol();
        return;
      }
      const dTab = e.target.closest("[data-drawer-tab]");
      if (dTab) {
        stopReel(true);
        state.drawerTab = dTab.dataset.drawerTab;
        renderDrawer();
        return;
      }
      if (e.target.closest("#sbCloseDrawer")) {
        stopReel(true);
        state.drawerOpen = false;
        renderRightCol();
        return;
      }
      const ideBtn = e.target.closest("[data-sim-ide]");
      if (ideBtn) {
        showToast("桌面端将直接唤起本地 IDE 定位到 " + ideBtn.dataset.simIde);
        return;
      }
      const revOwner = e.target.closest("[data-rev-owner]");
      if (revOwner) {
        stopReel(true);
        const r = state.requirements.find((x) => x.id === revOwner.dataset.revOwner);
        if (r) {
          if (r.owner_type === "me") { r.owner_type = "other"; r.owner = "周凯"; }
          else if (r.owner_type === "other") { r.owner_type = "unassigned"; r.owner = ""; }
          else { r.owner_type = "me"; r.owner = "林舟"; }
          state.lastFlashPrdId = r.id;
          renderReview();
        }
        return;
      }
      const revLock = e.target.closest("[data-rev-lock]");
      if (revLock) {
        stopReel(true);
        const r = state.requirements.find((x) => x.id === revLock.dataset.revLock);
        if (r) {
          r.edited_by_user = !r.edited_by_user;
          state.lastFlashPrdId = r.id;
          renderReview();
          showToast(r.edited_by_user ? "已升格实墨锁定，AI 后续不会覆盖此条" : "已恢复为 AI 协同更新态");
        }
        return;
      }
      const revConv = e.target.closest("[data-rev-convert]");
      if (revConv) {
        stopReel(true);
        const q = state.questions.find((x) => x.id === revConv.dataset.revConvert);
        if (q && !q.converted) {
          q.converted = true;
          const newId = "r" + (state.requirements.length + 1);
          state.requirements.push({
            id: newId,
            module: "优惠券联动",
            owner_type: "me",
            owner: "林舟",
            content: "部分退款订单取消时整张退回满减券并顺延有效期 7 天（审定台由 P0 追问拍板转入）。",
            file: "[proto-contracts]/order/v2/cancel.proto:29",
            source_id: 5,
            offset: "02:48",
            edited_by_user: true
          });
          state.lastFlashPrdId = newId;
          updateCounts();
          renderReview();
          showToast("已将 P0 追问拍板转为已明确需求并同步至 PRD");
        }
        return;
      }
      const mcpBtn = e.target.closest("[data-mcp-toggle]");
      if (mcpBtn) {
        stopReel(true);
        const c = state.mcpClients.find((x) => x.id === mcpBtn.dataset.mcpToggle);
        if (c) {
          c.connected = !c.connected;
          renderMcp();
          showToast(
            c.connected
              ? `已自动备份 .hearparse.bak 并为 ${c.name} 写入只读 MCP 配置`
              : `已安全移除 ${c.name} 中的听析 MCP 配置`
          );
        }
      }
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && state.drawerOpen) {
        stopReel(true);
        state.drawerOpen = false;
        renderRightCol();
      }
    });

    // Boot: composed beat 0 (or verified beat 1 if reduced motion)
    if (REDUCE) {
      state.reelPlaying = false;
      applyReelBeat(1);
    } else {
      startReel(0);
    }
    requestAnimationFrame(syncAllSliders);
  }

  /* ========================================================================
     4. Chapter 1: Resend Auto-Streaming Bottom-Fading Live Feeds
     ======================================================================== */
  function initLiveFeeds() {
    const repoEl = $("#repoFeedList");
    const ledgerEl = $("#ledgerFeedList");
    const ch1 = $("#ch-live");
    if (!repoEl || !ledgerEl) return;

    const repoEvents = [
      { cls: "feed-pill-ok", tag: "已核验", code: "order-core/src/services/cancel_order.py:84", meta: "1.6s" },
      { cls: "feed-pill-red", tag: "缺幂等键", code: "[web-admin]/src/api/order.ts:42", meta: "关联只读仓" },
      { cls: "feed-pill-ok", tag: "契约补齐", code: "[proto-contracts]/order/v2/cancel.proto:29", meta: "慢检 1.8s" },
      { cls: "feed-pill-amber", tag: "快检初判", code: "order-core/src/workers/coupon_refund.py:118", meta: "2.3s" },
      { cls: "feed-pill-ok", tag: "增量索引", code: "order-core/.meeting-copilot/repo_index.json", meta: "0.4s" }
    ];

    const ledgerEvents = [
      { cls: "feed-pill-red", tag: "推翻拍板", code: "11-28 禁止 DELETE 物理删除 order_item", meta: "arch_20261128" },
      { cls: "feed-pill-ok", tag: "白名单通过", code: "archive_id 校验一致 · 零模型幻觉", meta: "Verified" },
      { cls: "feed-pill-amber", tag: "否决重提", code: "11-19 取消请求内禁止同步 RPC 退券", meta: "arch_20261119" },
      { cls: "feed-pill-ok", tag: "原话锚点", code: "#08 · 04:22 陈敏：物理删了就行吧", meta: "offset_sec" },
      { cls: "feed-pill-ok", tag: "账本同步", code: "memory_ledger.json · 15 场可溯源", meta: "纯 JSON" }
    ];

    function makeFeedRow(ev) {
      const div = document.createElement("div");
      div.className = "feed-row";
      div.innerHTML = `
        <div class="feed-left">
          <span class="feed-pill ${ev.cls}">${esc(ev.tag)}</span>
          <span class="feed-code">${esc(ev.code)}</span>
        </div>
        <span class="feed-time">${esc(ev.meta)}</span>
      `;
      return div;
    }

    // Seed initial 4 rows each
    for (let i = 0; i < 4; i++) {
      repoEl.appendChild(makeFeedRow(repoEvents[i]));
      ledgerEl.appendChild(makeFeedRow(ledgerEvents[i]));
    }

    if (REDUCE || !ch1 || !("IntersectionObserver" in window)) return;

    let repoIdx = 4;
    let ledgerIdx = 4;
    let timer = 0;
    let inView = false;

    function tickFeeds() {
      if (!inView) return;
      repoEl.insertBefore(makeFeedRow(repoEvents[repoIdx % repoEvents.length]), repoEl.firstChild);
      if (repoEl.children.length > 5) repoEl.removeChild(repoEl.lastChild);
      repoIdx++;

      setTimeout(() => {
        if (!inView) return;
        ledgerEl.insertBefore(makeFeedRow(ledgerEvents[ledgerIdx % ledgerEvents.length]), ledgerEl.firstChild);
        if (ledgerEl.children.length > 5) ledgerEl.removeChild(ledgerEl.lastChild);
        ledgerIdx++;
      }, 1100);
    }

    const io = new IntersectionObserver(
      (entries) => {
        inView = Boolean(entries[0] && entries[0].isIntersecting);
        clearInterval(timer);
        if (inView) timer = setInterval(tickFeeds, 3000);
      },
      { threshold: 0.1 }
    );
    io.observe(ch1);
  }

  /* ========================================================================
     5. Chapter 2: Resend Dual-Pane MCP Auto-Loop
     ======================================================================== */
  function initMcpLoop() {
    const leftBody = $("#mcpLeftBody");
    const rightBody = $("#mcpRightBody");
    const stage = $("#mcpLoopStage");
    const clientBadge = $("#mcpClientBadge");
    if (!leftBody || !rightBody || !stage) return;

    const scenarios = [
      {
        client: "Cursor · MCP Stdio",
        prompt: "拉取今天评审归我负责的已定需求，结合代码行号给出改动清单。",
        tool: "hearparse_list_items(category='requirement', owner_type='me')",
        note: "直接读取审定台实墨锁定结论，跳过整篇会议流水账。",
        rows: [
          { title: "[林舟] 保持 order_item 软删除（soft_deleted_at）", meta: "cancel_order.py:84 · 已锁定" },
          { title: "[林舟] 事务提交后发 OrderCanceled 异步退券", meta: "cancel_order.py:87 · #05 02:48" },
          { title: "关联只读仓：web-admin / proto-contracts", meta: "零写入 · 2 条已就绪" }
        ]
      },
      {
        client: "Claude Code · MCP Stdio",
        prompt: "核验本场会议拦截的代码冲突，先定位 web-admin 缺失的幂等头。",
        tool: "hearparse_list_items(category='conflict')",
        note: "跨仓路径 [web-admin]/src/api/order.ts:42 直接交给编辑器精确定位。",
        rows: [
          { title: "管理后台取消接口未透传 X-Idempotency-Key", meta: "[web-admin]/order.ts:42" },
          { title: "弱网双击会绕过 300ms 前端防抖触发重复退券", meta: "#07 · 03:54 · 已核验" },
          { title: "建议：生成请求级幂等键并置灰提交按钮", meta: "只读证据完整" }
        ]
      },
      {
        client: "Antigravity · MCP HTTP",
        prompt: "检查之前会议有没有对 order_item 删除策略拍过板，避免改出返工。",
        tool: "hearparse_search_history(query='order_item 软删除')",
        note: "命中本地 memory_ledger.json，返回经 archive_id 白名单校验的往期结论。",
        rows: [
          { title: "2026-11-28 · 订单状态机与财务对账评审", meta: "arch_20261128" },
          { title: "已否决：定时归档前执行物理 DELETE 清理明细", meta: "影响月底 T+1 核销" },
          { title: "已拍板：全表一律 soft_deleted_at 软删除", meta: "历史决议有效" }
        ]
      }
    ];

    let cur = 0;
    let auto = !REDUCE;
    let timer = 0;
    let visible = false;

    function renderScenario(idx) {
      cur = ((idx % scenarios.length) + scenarios.length) % scenarios.length;
      const sc = scenarios[cur];
      if (clientBadge) clientBadge.textContent = sc.client;
      $$("[data-mcp-sc]").forEach((btn) => {
        btn.classList.toggle("is-active", Number(btn.dataset.mcpSc) === cur);
      });

      leftBody.classList.remove("mcp-anim-body");
      rightBody.classList.remove("mcp-anim-body");
      void leftBody.offsetWidth;
      leftBody.classList.add("mcp-anim-body");
      rightBody.classList.add("mcp-anim-body");

      leftBody.innerHTML = `
        <div class="mcp-cmd-line"><span class="mcp-cmd-prompt">$</span>${esc(sc.prompt)}</div>
        <div class="mcp-tool-call"><span class="mcp-tool-dot"></span><span>${esc(sc.tool)}</span></div>
        <p class="mcp-note">${esc(sc.note)}</p>
      `;

      rightBody.innerHTML = sc.rows
        .map(
          (r) => `
          <div class="mcp-out-row">
            <strong>${esc(r.title)}</strong>
            <span class="mono" style="font-size:10.5px;color:var(--ink-meta);white-space:nowrap;flex-shrink:0;">${esc(r.meta)}</span>
          </div>`
        )
        .join("");
    }

    $$("[data-mcp-sc]").forEach((btn) => {
      btn.addEventListener("click", () => {
        auto = false;
        clearInterval(timer);
        renderScenario(Number(btn.dataset.mcpSc));
      });
    });

    renderScenario(0);

    if (!REDUCE && "IntersectionObserver" in window) {
      const mio = new IntersectionObserver(
        (entries) => {
          visible = Boolean(entries[0] && entries[0].isIntersecting);
          clearInterval(timer);
          if (visible && auto) {
            timer = setInterval(() => {
              if (visible && auto) renderScenario(cur + 1);
            }, 4200);
          }
        },
        { threshold: 0.15 }
      );
      mio.observe(stage);
    }
  }

  /* ========================================================================
     6. Release Metadata, GitHub Links, OS Hint & QR Lightbox
     ======================================================================== */
  function formatSizeMB(bytes) {
    if (!bytes || !Number.isFinite(bytes)) return "";
    return (bytes / (1024 * 1024)).toFixed(2) + " MB";
  }

  function shortVersion(ver) {
    const clean = String(ver || "1.4.0").replace(/^v/i, "");
    const parts = clean.split(".");
    if (parts.length >= 3 && parts[2] === "0") return "v" + parts[0] + "." + parts[1];
    return "v" + clean;
  }

  function detectOS() {
    const ua = (navigator.userAgent || "").toLowerCase();
    if (/iphone|ipad|ipod|android|mobile/.test(ua)) return "mobile";
    if (ua.includes("win")) return "win";
    if (ua.includes("mac")) return "mac";
    if (ua.includes("linux")) return "linux";
    return "unknown";
  }

  function bindGitHubLinks(releaseUrl, versionTag) {
    const owner = (SITE.githubOwner || "").trim();
    const repo = (SITE.githubRepo || "hearparse").trim() || "hearparse";
    if (!owner) return;
    const base = `https://github.com/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}`;
    $$("[data-gh-link]").forEach((a) => {
      const kind = a.getAttribute("data-gh-link");
      let url = base;
      if (kind === "releases") url = `${base}/releases`;
      else if (kind === "issues") url = `${base}/issues`;
      else if (kind === "license") url = `${base}/blob/main/LICENSE`;
      else if (kind === "licensing") url = `${base}/blob/main/LICENSING.md`;
      else if (kind === "cla") url = `${base}/blob/main/CLA.md`;
      else if (kind === "security") url = `${base}/blob/main/SECURITY.md`;
      else if (kind === "notices") url = `${base}/blob/main/THIRD_PARTY_NOTICES.md`;
      else if (kind === "sha256sums") url = `${base}/releases/download/${encodeURIComponent(versionTag || "v1.4.0")}/SHA256SUMS.txt`;
      else if (kind === "release") url = releaseUrl || `${base}/releases/tag/${encodeURIComponent(versionTag)}`;
      a.href = url;
    });
  }

  function applyRelease(rel) {
    if (!rel) return;
    const ver = String(rel.version || "1.4.0").replace(/^v/i, "");
    const verFull = "v" + ver;
    const tag = rel.tag || verFull;

    $$('[data-rel="version-full"]').forEach((el) => { el.textContent = verFull; });
    $$('[data-rel="version-short"]').forEach((el) => { el.textContent = shortVersion(ver); });

    const win = rel.platforms && rel.platforms.win ? rel.platforms.win : {};
    const assets = Array.isArray(win.assets) ? win.assets : [];
    const setup = assets.find((a) => a.kind === "setup") || assets[0];
    const portable = assets.find((a) => a.kind === "portable");

    const owner = (SITE.githubOwner || "").trim();
    const repo = (SITE.githubRepo || "hearparse").trim() || "hearparse";

    const resolveUrl = (asset) => {
      if (!asset) return "#download";
      const raw = asset.url || "";
      if (owner && asset.name && (!raw || raw.startsWith("../release/"))) {
        return `https://github.com/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/releases/download/${encodeURIComponent(tag)}/${encodeURIComponent(asset.name)}`;
      }
      return raw || "#download";
    };

    const bindAsset = (kind, asset) => {
      if (!asset) return;
      const url = resolveUrl(asset);
      const link = $(`[data-asset="${kind}"]`);
      const nameEl = $(`[data-asset-name="${kind}"]`);
      const metaEl = $(`[data-asset-meta="${kind}"]`);
      const hashWrap = $(`[data-hash="${kind}"]`);
      if (link) {
        link.href = url;
        if (asset.name) link.setAttribute("download", asset.name);
      }
      if (nameEl && asset.name) nameEl.textContent = asset.name;
      if (metaEl && asset.size) metaEl.textContent = formatSizeMB(asset.size);
      if (hashWrap && asset.sha256) {
        const valEl = $("[data-hash-val]", hashWrap);
        const copyBtn = $("[data-copy]", hashWrap);
        if (valEl) valEl.textContent = asset.sha256;
        if (copyBtn) copyBtn.dataset.copyValue = asset.sha256;
      }
    };

    bindAsset("setup", setup);
    bindAsset("portable", portable);

    const heroBtn = $("#heroDownloadBtn");
    if (heroBtn && setup) {
      heroBtn.href = resolveUrl(setup);
      if (setup.name) heroBtn.setAttribute("download", setup.name);
    }

    if (setup && setup.name) {
      const cmd = `Get-FileHash .\\${setup.name} -Algorithm SHA256`;
      const cmdEl = $("#hashCmd");
      const cmdCopy = $("#hashCmdCopy");
      if (cmdEl) cmdEl.textContent = cmd;
      if (cmdCopy) cmdCopy.dataset.copyValue = cmd;
    }

    bindGitHubLinks(rel.htmlUrl, tag);
  }

  function applyOSHint() {
    const os = detectOS();
    const hint = $("#osHint");
    if (!hint || os === "win" || os === "unknown") return;
    hint.hidden = false;
    if (os === "mac") {
      hint.textContent = "检测到你正在使用 macOS。当前 v1.4.0 正式包支持 Windows 10/11 (x64)，欢迎在下方为 macOS 原生音频版投票催更。";
    } else if (os === "mobile") {
      hint.textContent = "你正在手机端浏览：听析为 Windows 桌面应用，可以先在上方实时演示里查看交互，回到电脑再下载安装包。";
    } else if (os === "linux") {
      hint.textContent = "检测到 Linux 环境：当前官方安装包支持 Windows 10/11 (x64)，Linux 适配正在规划中，欢迎在下方投票反馈。";
    }
  }

  function compareVer(a, b) {
    const pa = String(a).split(".").map((n) => parseInt(n, 10) || 0);
    const pb = String(b).split(".").map((n) => parseInt(n, 10) || 0);
    for (let i = 0; i < 3; i++) {
      if ((pa[i] || 0) !== (pb[i] || 0)) return (pa[i] || 0) - (pb[i] || 0);
    }
    return 0;
  }

  function fetchLatestRelease() {
    const owner = (SITE.githubOwner || "").trim();
    const repo = (SITE.githubRepo || "hearparse").trim() || "hearparse";
    if (!owner || !window.fetch || (window.location && window.location.protocol === "file:")) return;

    const ctrl = typeof AbortController === "function" ? new AbortController() : null;
    const timer = ctrl ? setTimeout(() => ctrl.abort(), SITE.releaseTimeoutMs || 4500) : null;

    fetch(`https://api.github.com/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/releases/latest`, {
      headers: { Accept: "application/vnd.github+json" },
      signal: ctrl ? ctrl.signal : undefined
    })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!data || !data.tag_name || !Array.isArray(data.assets)) return;
        const ver = String(data.tag_name).replace(/^v/i, "");
        if (FALLBACK && FALLBACK.version && compareVer(ver, FALLBACK.version) < 0) return;

        const setup = data.assets.find((a) => /-win-x64-Setup\.exe$/i.test(a.name));
        const portable = data.assets.find((a) => /-win-x64-portable\.zip$/i.test(a.name));
        if (!setup && !portable) return;

        const fbWin = (FALLBACK && FALLBACK.platforms && FALLBACK.platforms.win && FALLBACK.platforms.win.assets) || [];
        const shaOf = (name) => {
          const hit = fbWin.find((a) => a.name === name);
          return hit ? hit.sha256 : "";
        };

        const winAssets = [];
        if (setup) winAssets.push({ kind: "setup", name: setup.name, size: setup.size, sha256: shaOf(setup.name), url: setup.browser_download_url });
        if (portable) winAssets.push({ kind: "portable", name: portable.name, size: portable.size, sha256: shaOf(portable.name), url: portable.browser_download_url });

        applyRelease({
          version: ver,
          tag: data.tag_name,
          htmlUrl: data.html_url,
          platforms: { win: { status: "available", assets: winAssets } }
        });
      })
      .catch(() => {})
      .finally(() => { if (timer) clearTimeout(timer); });
  }

  function initContactAndQR() {
    const contact = SITE.contact || {};
    if (contact.email) {
      const mailto = `mailto:${contact.email}` + (contact.emailSubject ? `?subject=${encodeURIComponent(contact.emailSubject)}` : "");
      $$("[data-contact-mailto]").forEach((a) => { a.href = mailto; });
      $$("[data-contact-email]").forEach((el) => { el.textContent = contact.email; });
      $$("[data-contact-copy]").forEach((btn) => { btn.dataset.copyValue = contact.email; });
    }

    const qrs = Array.isArray(contact.qrs) ? contact.qrs : [];
    const dialog = $("#qrDialog");
    if (!dialog) return;

    const closeBtn = $("#qrDialogClose");
    const openQR = (id) => {
      const item = qrs.find((q) => q.id === id) || qrs[0];
      if (!item) return;
      $("#qrDialogLabel").textContent = item.label || "";
      $("#qrDialogTitle").textContent = item.name || "";
      const img = $("#qrDialogImg");
      img.src = item.image;
      img.alt = item.alt || item.name || "二维码";
      const hRow = $("#qrDialogHandleRow");
      if (item.handle) {
        hRow.hidden = false;
        $("#qrDialogHandleText").textContent = `${item.handleLabel ? item.handleLabel + " " : ""}${item.handle}`;
        $("#qrDialogCopy").dataset.copyValue = item.handle;
      } else {
        hRow.hidden = true;
      }
      $("#qrDialogHint").textContent = item.hint || "";
      if (typeof dialog.showModal === "function") dialog.showModal();
      else dialog.setAttribute("open", "");
    };

    document.addEventListener("click", (e) => {
      const trigger = e.target.closest("[data-open-qr]");
      if (trigger) openQR(trigger.dataset.openQr);
    });

    if (closeBtn) {
      closeBtn.addEventListener("click", () => {
        if (typeof dialog.close === "function") dialog.close();
        else dialog.removeAttribute("open");
      });
    }
    dialog.addEventListener("click", (e) => {
      if (e.target === dialog && typeof dialog.close === "function") dialog.close();
    });
  }

  /* ========================================================================
     7. Boot
     ======================================================================== */
  initMotionAndNav();
  initSandbox();
  initLiveFeeds();
  initMcpLoop();
  if (FALLBACK) applyRelease(FALLBACK);
  applyOSHint();
  fetchLatestRelease();
  initContactAndQR();
})();
