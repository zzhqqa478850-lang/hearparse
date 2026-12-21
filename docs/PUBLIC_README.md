<div align="center">

<img src="assets/icons/hearparse-wordmark.png" alt="听析 HearParse" height="64" />

# 听析 · HearParse

### 开会听需求，实时查代码。

**免机器人、全离线的本地代码级会议副驾。**  
市面上大多数会议 AI 只当录音笔，听析边听研发评审对话，边以**严格只读**方式联查本地多仓库源码与跨会议历史拍板：  
**2–4 秒当场抓冲突、列 P0 追问，散会在审定台拍板改归属，并通过本地只读 MCP 一键直连本机 AI 编辑器开写代码。**

🎧 **免机器人进会** · 🔒 **本地离线零时长限制** · 📖 **多仓只读查冲突** · 🧭 **跨会历史记忆** · 🔌 **本地 MCP 一键直连写代码**

[产品官网 & 在线 10 秒体验 v1.4](https://zzhqqa478850-lang.github.io/hearparse/#sandboxStage) · [立即下载 v1.4.1](https://github.com/zzhqqa478850-lang/hearparse/releases/latest) · [核心特性](#核心特性) · [工作原理](#工作原理) · [隐私与安全](#隐私与安全) · [路线图与投票](#平台支持与路线图) · [联系反馈](#联系与反馈)

<p>
  <a href="https://github.com/zzhqqa478850-lang/hearparse/actions/workflows/ci.yml"><img alt="CI Quality Gates" src="https://github.com/zzhqqa478850-lang/hearparse/actions/workflows/ci.yml/badge.svg" /></a>
  <a href="https://github.com/zzhqqa478850-lang/hearparse/releases/tag/v1.4.1"><img alt="Release v1.4.1" src="https://img.shields.io/badge/release-v1.4.1-176C6B?style=flat" /></a>
  <a href="https://github.com/zzhqqa478850-lang/hearparse/releases"><img alt="Downloads" src="https://img.shields.io/github/downloads/zzhqqa478850-lang/hearparse/total?label=downloads&color=16181d&style=flat" /></a>
  <img alt="Platform" src="https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-16181d?style=flat" />
  <img alt="Offline ASR" src="https://img.shields.io/badge/ASR-SenseVoice%20%C2%B7%20Silero%20VAD-1A6E38?style=flat" />
  <img alt="AI Engines" src="https://img.shields.io/badge/AI-CLI%20%C2%B7%20API%20%C2%B7%20Ollama-16181d?style=flat" />
  <a href="LICENSE"><img alt="License: AGPL-3.0" src="https://img.shields.io/badge/license-AGPL--3.0-176C6B?style=flat" /></a>
  <a href="CONTRIBUTING.md"><img alt="PRs Welcome" src="https://img.shields.io/badge/PRs-welcome-1A6E38?style=flat" /></a>
</p>

<p>
  <a href="https://github.com/zzhqqa478850-lang/hearparse/releases/download/v1.4.1/HearParse-1.4.1-win-x64-Setup.exe"><img alt="下载 Windows 安装版 v1.4.1" src="https://img.shields.io/badge/Windows_%E5%AE%89%E8%A3%85%E7%89%88-v1.4.1_%C2%B7_216.76_MB-176C6B?style=for-the-badge&labelColor=141311" /></a>
  <a href="https://github.com/zzhqqa478850-lang/hearparse/releases/download/v1.4.1/HearParse-1.4.1-win-x64-portable.zip"><img alt="下载 Windows 便携版 v1.4.1" src="https://img.shields.io/badge/Windows_%E4%BE%BF%E6%90%BA%E7%89%88-v1.4.1_%C2%B7_240.13_MB-2D2B27?style=for-the-badge&labelColor=141311" /></a>
  <a href="https://zzhqqa478850-lang.github.io/hearparse/#sandboxStage"><img alt="在线体验 v1.4 交互工作台" src="https://img.shields.io/badge/%E5%AE%98%E7%BD%91%E5%9C%A8%E7%BA%BF%E4%BD%93%E9%AA%8C-v1.4_%E4%BA%A4%E4%BA%92%E6%B2%99%E7%9B%92-1A6E38?style=for-the-badge&labelColor=141311" /></a>
  <a href="#平台支持与路线图"><img alt="macOS 投票排期中" src="https://img.shields.io/badge/macOS-%E6%8A%95%E7%A5%A8%E6%8E%92%E6%9C%9F%E4%B8%AD-5C5851?style=for-the-badge&labelColor=141311" /></a>
</p>

<sub>AGPL-3.0 开源 · 免管理员安装 · 内置离线语音模型 · 无需 Python · 零前端构建链 · [全部版本](https://github.com/zzhqqa478850-lang/hearparse/releases) · [SHA256SUMS.txt](https://github.com/zzhqqa478850-lang/hearparse/releases/download/v1.4.1/SHA256SUMS.txt) · [更新日志](CHANGELOG.md)</sub>

</div>

<br />

> **不想先下载？** 直接打开 [产品官网交互沙盒](https://zzhqqa478850-lang.github.io/hearparse/#sandboxStage)，在浏览器里 10 秒点按体验 v1.4 的 **55/45 会中双栏、证据抽屉原地接管、快检 → 慢检行号滑入、审定台实时 PRD 联动、一键 MCP 接入与暖纸面/暖石墨换肤**。

**开源模式说明**：听析（HearParse）采用 **Open-Core（开源核心）** 模式。本公开仓库全部源码基于 **[GNU AGPL v3.0](LICENSE)** 开源（不含私有统计服务端与未来可选 `ee/` 商业扩展，双协议商业授权与商标边界详见 [LICENSING.md](LICENSING.md)）；欢迎提 Issue 与 PR（合并外部 PR 需同意 [CLA.md](CLA.md)）。

---

## 为什么不是又一个“会议纪要工具”？

传统会议工具对你的代码库一无所知，只能生成流水账；等你散会一查代码，发现“老接口不兼容、字段根本没存、改这里会推翻上个月财务对账拍板”，只能拉群反复扯皮。

| 对比维度 | 云端会议机器人 / 传统纪要工具 | 会后手动把纪要粘给 AI | **听析 HearParse (v1.4.1)** |
| :--- | :--- | :--- | :--- |
| **懂不懂你的代码** | ❌ 完全盲人，只能按原话总结 | ⚠️ 事后才查，会上已经糊涂答应 | **✅ 多仓库联合只读索引 + 快慢双通道查库 + 跨会议历史冲突预警** |
| **尴尬程度与隐私** | ❌ 机器人进会场；音频上传云端 | ⚠️ 依赖第三方录音转写上传 | **✅ 免机器人免虚拟声卡；WASAPI 双路本地采集，关联仓零写入** |
| **会中视觉与专注** | ⚠️ 信息杂乱或挡住共享屏幕 | ❌ 会中零帮助 | **✅ 暖纸面/暖石墨双主题 + 55/45 职责双栏 + 证据抽屉原地接管 + 窄屏贴边伴随** |
| **散会直接写代码** | ❌ 只能看纯文本纪要 | ⚠️ 需反复复制粘贴手动查行号 | **✅ 审定台人机分层拍板 + 本地只读 MCP 一键接入 6 大 AI 客户端 + 4 张快捷提示词** |
| **大模型与费用** | ❌ 绑定会员与每月转写时长 | ⚠️ 成本与数据不可控 | **✅ 开源免费无时长限制；直接复用本机 Claude / Codex / Gemini CLI 或 DeepSeek / Ollama** |

---

## 核心特性

### 1. v1.4 暖纸面 / 暖石墨双主题 Craft 工作台与动线重构（v1.4 新增）
* **1A 暖纸面亮色 + 1B 暖石墨暗色一键切换**：告别后台看板卡片套娃与满屏“药丸汤”，采用双层低明度差底色、1px 实体细线、AAA 级中文深墨阶梯与青黛主色，暗色模式靠表面明度微升与 1px 淡亮线分层，偏好本地持久化。
* **三步生命周期主航道 + 新手步进引导**：顶栏清晰收束为 **`1. 准备` → `2. 旁听` → `3. 审定`**，左侧配带短标签的精简工具轨。首次打开进入零技术黑话的 `01 选项目目录 → 02 连 AI 助手 → 03 开始旁听` 步进引导；老用户直达行动优先的极简起飞台（硬件/环境参数折叠为单行健康条）。
* **会中 55/45 职责双栏 + 证据抽屉原地接管**：宽屏会中左 55% 放「此刻行动（代码与历史冲突 + 待确认追问）」，右 45% 放「会议共识（已明确需求 + 可折叠已否决方案）」，各自独立滚动且永不挤成三栏；点击任意源码路径、历史冲突或原话锚点时，**右侧证据抽屉（实时转写 / 源码预览 / 历史溯源）直接原地接管右栏**并支持拖拽调宽与 `Esc` 秒回共识。
* **3C 极静文档优先 + 0ms `Ctrl+K` 动作面板**：默认隐藏滚动字幕减少分神，支持顶栏一键展开 32px 单行实时监听审计条；`<1024px` 自动退化单列、`<480px` 自动进入无左轨的贴边伴随态；全局 `Ctrl+K` 动作面板 0ms 即时呼出，覆盖主题切换、归档、MCP 与视图跳转。

### 2. 本地只读 MCP Server + 本机 6 大 AI 客户端一键接入（v1.3）
* **自动扫描 + 一键无损写入配置**：在「设置 → MCP 接入」自动扫描本机 **Antigravity、DeepSeek Harness、Cursor、Windsurf、Claude Desktop、Claude Code**，支持一键写入/更新/移除只读 MCP 配置（自动生成 `.hearparse.bak` 备份、保留原注释与其它插件），同时提供通用 JSON / `serverUrl` / YAML 手动模板。
* **4 张开箱即用快捷提示词卡片**：内置**联通自检、我的待办开工、冲突与追问排查、查历史拍板** 4 张一键复制提示词，接入后即可让本机 AI 直接读取会议 PRD、待办与冲突并开始改代码。
* **双通道 + 严格只读安全防线**：支持 Streamable HTTP（`POST /mcp`）与伴生 stdio 桥接 `hearparse-mcp.exe`（强制 UTF-8、绕过系统代理、自动从 `runtime.json` 追踪动态端口与 Token）；暴露 5 个只读工具与 5 个只读资源，内置本地回环限制、Host/Origin 防 DNS Rebinding 校验与可选 Bearer Token。

### 3. 多仓库联合只读索引（v1.3）
* **主从工作区模型（关联仓零写入）**：主工作区可同时挂载多个关联只读业务仓（如前端管理台、公共 Proto 契约仓），增量索引统一存入主仓 `.meeting-copilot/linked_indexes/`，绝不污染关联仓库；支持 `[alias]/path:line` 跨仓路径规范、跨仓热词融合、应用内源码预览与一键跳转本地 IDE，后端严格执行路径白名单与沙箱拦截（HTTP 403）。

### 4. 跨会议轻量记忆账本 + 连续时间戳证据链（v1.3）
* **纯 JSON 历史决策账本 + 防幻觉白名单**：无需向量数据库，规则提炼历史归档中的已拍板需求与已否决方案至 `memory_ledger.json`（归档/删除自动同步）。会上推翻往期拍板或重提否决方案时自动标红预警，并可点击直接打开历史溯源视图；后端按真实 `archive_id` 白名单强校验，杜绝模型编造历史来源。
* **连续录制时间戳溯源**：在 `session.json` 持久化累计录制偏移 `offset_sec`，实时转写、分析卡片、审定台与 `PRD_draft.md` 均附带 `#编号 · mm:ss` 可点击锚点，一键定位当场原话上下文。

### 5. 快慢双通道分析 + 会后交互式审定台 + 跳本地 IDE（v1.2）
* **亚秒级增量索引 + 快慢原地蜕变**：切换工作区自动在 `.meeting-copilot/repo_index.json` 构建符号、API 路由与数据表索引（500+ 文件二次增量刷新 `< 1s`）。API 模式下快通道 2–4 秒先抛初步预警，后台慢通道异步只读深查源码，无感补齐精确行号与静态审计回执；连续发言自动取消过期慢任务。
* **会后审定台与人机墨色分层**：停录即可进入降噪后的宽屏两栏审定台，支持修改归属人、追问一键转为「已明确需求」或「已否决方案」、行内编辑后升格 `edited_by_user` 实墨锁定永不被 AI 覆盖、一键复制单条发群、「复制为 AI 研发上下文」以及导出 `PRD_draft.md` 到 `docs/`。
* **一键跳转本地 IDE**：所有源码路径标签均支持应用内只读预览与一键跳转 VS Code、Cursor、Windsurf、IntelliJ IDEA、PyCharm 及自定义命令模板。

### 6. 离线双路采集 + AI 引擎零绑架
* 内置离线 `SenseVoice-Small`（~226 MB）与 `Silero VAD`（~1.7 MB），免机器人、免虚拟声卡，直接采集扬声器对方声音与麦克风，零时长限制；支持全局热键 `Ctrl+Alt+L`、深度热词自动提取与单条屏蔽。
* **兼容全部主流 AI 接入方式**：本机免 Key 编程 CLI（Antigravity `agy` / Claude Code / Codex / Gemini CLI）、任意 OpenAI 兼容 API（DeepSeek / 通义千问 / 智谱 GLM / 硅基流动 / OpenAI，支持独立快模型），以及免费本地 Ollama / LM Studio。

---

## 工作原理

| 层级 | 运行位置 | 核心职责 |
| :--- | :--- | :--- |
| **双路音频采集** | Windows 本机（WASAPI） | 独立采集电脑播放的对方声音（`CH-A`）与本地麦克风（`CH-B`），实时输出电平与声纹 |
| **离线断句与转写** | Windows 本机（`sherpa-onnx`） | 双通道独立 `Silero VAD` 端点检测 + 内置 `SenseVoice-Small` 离线识别，原始音频仅在内存中处理，默认不落盘 |
| **增量索引与跨会记忆** | 本机 `.meeting-copilot/` | 主仓增量符号索引 `repo_index.json` + 关联仓索引 `linked_indexes/`（关联仓零写入）+ 历史决策账本 `memory_ledger.json` |
| **快慢双通道分析** | 本机 CLI / BYOK API / 本地 Ollama | 严格只读检索与读取项目源码；API 模式快通道 2–4 秒初判 + 慢通道异步核验精确行号，原子落盘分析结果与 PRD |
| **原生桌面壳与 MCP 桥** | Edge WebView2 + 原生 Win32 托盘 | 零构建链原生 ES Modules 前端（1A/1B 双主题、55/45 双栏与证据抽屉接管）、本地只读 `POST /mcp` 与伴生 `hearparse-mcp.exe` |

<details>
<summary>查看仓库目录结构与 <code>.meeting-copilot/</code> 工作区文件说明</summary>

#### 1. 公开仓库目录结构
| 目录 / 文件 | 用途说明 |
| :--- | :--- |
| `backend/` | FastAPI 本地回环服务、WASAPI 双路采集、SenseVoice / Silero VAD 离线转写、多仓只读索引、跨会记忆账本、快慢双通道分析与本地只读 MCP Server（含 `extensions/` 扩展接口） |
| `desktop/` | 原生 Windows 桌面壳（Edge WebView2 + 纯 Win32 托盘，零 LGPL 依赖）与 `hearparse-mcp.exe` / `hearparse-wait.exe` 伴生入口 |
| `frontend/` | 零构建链原生前端（`index.html` + 3 个 CSS + 9 个严格无环 ES Modules，完整支持 1A 暖纸面 / 1B 暖石墨双主题与 55/45 双栏） |
| `website/` | 听析 v1.4 旗舰产品官网（GitHub Pages 零构建链静态站，内置可点击交互沙盒） |
| `installer/` & `scripts/` | PyInstaller 规格文件、Inno Setup 6 安装包脚本、CI 静态门禁与公开仓净库导出脚本 |
| `tests/` | 81 项后端逻辑、路径安全沙箱、跨仓索引、历史记忆、审定台与 MCP 单元测试 |

#### 2. <code>.meeting-copilot/</code> 本地工作区写入文件
听析默认**绝不修改**你的业务源码，也不向关联只读仓库写入任何文件，仅在主工作区的 `.meeting-copilot/` 下维护以下纯文本文件（建议加入个人全局或项目 `.gitignore`）：

* `repo_index.json` 与 `linked_indexes/` — 持久化增量代码符号、路由、数据表索引
* `memory_ledger.json` — 跨会议历史拍板结论与已否决方案轻量账本
* `live_transcript.md` — 实时双通道会议转写记录
* `session.json` — 当前会话元数据、累计录制时长与带 `offset_sec` 的发言条目
* `analysis.json` — 代码/历史冲突预警、待确认追问、已明确需求（含精确行号与 `edited_by_user` 锁定标记）、已否决方案与防复活记录
* `PRD_draft.md` — 随会中分析与审定台操作实时重渲染的 Markdown PRD 草稿（确认后可一键导出至 `docs/`）

</details>

---

## 快速开始与下载

### 1. 下载 Windows 发行包（v1.4.1 · x64）

| 版本 | 文件名 | 大小 | 说明 | 下载 |
| :--- | :--- | :--- | :--- | :--- |
| **安装版（推荐）** | `HearParse-1.4.1-win-x64-Setup.exe` | **216.76 MB** | 默认免管理员安装，内置离线 SenseVoice-Small、Silero VAD 与 `hearparse-mcp.exe`（旧版可直接覆盖升级，保留全部配置与归档） | [直接下载](https://github.com/zzhqqa478850-lang/hearparse/releases/download/v1.4.1/HearParse-1.4.1-win-x64-Setup.exe) |
| **便携版（免安装）** | `HearParse-1.4.1-win-x64-portable.zip` | **240.13 MB** | 解压后直接双击 `HearParse.exe` 运行，不写注册表 | [直接下载](https://github.com/zzhqqa478850-lang/hearparse/releases/download/v1.4.1/HearParse-1.4.1-win-x64-portable.zip) |
| **校验清单** | `SHA256SUMS.txt` | — | 官方安装包 SHA-256 摘要 | [查看 / 下载](https://github.com/zzhqqa478850-lang/hearparse/releases/download/v1.4.1/SHA256SUMS.txt) |

```text
2ebbf1c51a105faa572790b85f0bda0b87bdab6672a25d6caee22ce2b18bfcb3  HearParse-1.4.1-win-x64-Setup.exe
159a1e96a8de3f54f968f69a20c6b546b6d285d0a5dbe318f0536f72c603c269  HearParse-1.4.1-win-x64-portable.zip
```

在下载目录打开 PowerShell 校验文件完整性：

```powershell
Get-FileHash .\HearParse-1.4.1-win-x64-Setup.exe -Algorithm SHA256
```

<details>
<summary>Windows 首次打开提示「Windows 已保护你的电脑」怎么办？（SmartScreen 透明说明）</summary>

听析为个人独立维护的开源项目，暂未购置商业 EV 代码签名证书，因此 Windows SmartScreen 首次打开时会提示“未知发布者”。全部核心源码 100% 在本仓库基于 AGPL-3.0 公开可审计，确认文件来自本仓库 Releases 或产品官网且 SHA-256 与上方完全一致后：
1. 点击蓝色提示窗里的 **更多信息**；
2. 再点击 **仍要运行** 即可（也可按下方步骤直接从源码本地运行）。

</details>

### 2. 三步上手（首次打开即见步进引导）

1. **选择项目代码目录**：指定主工作区（全程严格只读，按需挂载多个关联只读仓）。
2. **连接你的 AI 助手**：一键扫描复用本机 CLI（免 Key），或填写 DeepSeek / Ollama 等兼容接口。
3. **开始实时旁听（或用一句话离线试跑）**：在 55/45 双栏中即时捕获代码与历史冲突，散会进审定台拍板并一键通过 MCP 交给本机 AI 写代码。

### 3. 系统要求

* **操作系统**：Windows 10 1809 及以上 / Windows 11（64 位）
* **内存与磁盘**：建议 8 GB 及以上内存，安装后约占 480 MB 磁盘空间
* **运行组件**：Microsoft Edge WebView2 Runtime（Windows 11 已自带，无需安装 Python）
* **音频设备**：任意扬声器或耳机 + 麦克风

### 4. 从源码运行、验证四重 CI 门禁与自行打包

环境要求：Windows 10 / 11（64 位）+ Python 3.12 + Node.js 20（仅用于前端 ES Modules 静态门禁，零构建链；打包 `.exe` 另需 [Inno Setup 6](https://jrsoftware.org/isinfo.php)）。

```powershell
git clone https://github.com/zzhqqa478850-lang/hearparse.git
cd hearparse

# 浏览器模式（默认 http://127.0.0.1:8765）
python -m pip install -r requirements.txt
python -m backend.server

# 原生桌面端模式（Edge WebView2 + 原生 Win32 托盘）
python -m pip install -r requirements-desktop.txt
python -m desktop.main

# 运行 GitHub Actions 同款四重质量门禁（81 项单元测试 + ES Modules 无环 + Spec 一致性 + 公开仓干跑）
python -m pip install -r requirements-dev.txt
python -m pytest -v
node scripts/check_frontend_modules.mjs
python scripts/check_spec_consistency.py

# 自行构建完整离线安装版 + 便携版 + SHA256SUMS.txt（输出到 release/）
powershell -ExecutionPolicy Bypass -File scripts/build_windows.ps1 -Clean
```

扩展接口预留在 [backend/extensions/](backend/extensions/README.md)（`ScenarioPack` / `Exporter` / `AIProvider` 与可选 `ee` 启动钩子）；参与贡献请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)。

---

## 隐私与安全

* **仅绑定 `127.0.0.1` 本地回环**：本地服务与 MCP 端点均拒绝外部网卡接入；MCP Server 内置 Host / Origin 防 DNS Rebinding 校验、总开关与可选 Bearer Token，且严格只读无任何写权限。
* **音频离线处理且不落盘**：语音断句与转写完全在本机内存运行，默认不写入任何音频文件，转写文本、项目源码、姓名与 API Key 均留在你的本机。
* **多仓路径沙箱保护**：源码检索、预览与一键跳 IDE 全部校验真实路径边界，拦截 `../`、外部绝对路径与符号链接逃逸，关联业务仓零写入。
* **透明的可选匿名统计（支持一键关闭）**：未配置统计端点或断网时 100% 零联网；启用时仅每日最多发送一次极简匿名心跳（仅含本地随机 UUIDv4、版本号、系统架构与引擎类型），绝不采集 IP、硬件序列号、录音、转写文本、路径、代码、姓名或 API Key，可在设置中查看示例并一键关闭。
* **轻量版本更新提醒**：启动后异步请求 GitHub Releases 公开接口比对最新正式版本号（4 秒超时、6 小时缓存、失败静默跳过，可通过 `HEARPARSE_DISABLE_UPDATE_CHECK=1` 禁用）。
* **安全漏洞报告**：请参阅 [SECURITY.md](SECURITY.md)。

---

## 平台支持与路线图

| 能力 | Windows 10/11 (x64) | macOS | Linux (x64) |
| :--- | :---: | :---: | :---: |
| 双路系统内录 + 麦克风采集 + 离线 SenseVoice / Silero VAD | ✅ 已支持 | 🗓 投票排期中 | 🗓 规划中 |
| v1.4 暖纸面/暖石墨双主题 + 55/45 会中双栏 + 证据抽屉原地接管 | ✅ 已支持 | 🗓 投票排期中 | 🗓 规划中 |
| 多仓库只读联查 + 跨会议历史记忆账本 + 时间戳证据链 | ✅ 已支持 | 🗓 投票排期中 | 🗓 规划中 |
| 本地只读 MCP Server + 本机 6 大 AI 客户端一键接入与快捷提示词 | ✅ 已支持 | 🗓 投票排期中 | 🗓 规划中 |
| 快慢双通道分析 + 会后交互式审定台 + 0ms `Ctrl+K` 动作面板 | ✅ 已支持 | 🗓 投票排期中 | 🗓 规划中 |

### 演进里程碑与下一站需求投票
* ✅ **v1.2.0**：快慢双通道分析、持久化增量索引、会后交互式 PRD 审定台与源码一键跳 IDE
* ✅ **v1.3.0**：多仓库联合只读索引、跨会议轻量历史记忆与时间戳证据链、本地只读 MCP Server + 6 大客户端一键接入
* ✅ **v1.4.1（当前）**：桌面端更新通知加固（官网 CDN `latest.json` → GitHub 302 重定向 → API 三级免限流检查链、6 小时自动复查、托盘与设置页手动检查入口及窄窗保留更新提示）；完整承接 v1.4.0 暖纸面 / 暖石墨双主题 Craft 重构、55/45 职责双栏、证据抽屉原地接管与 0ms `Ctrl+K` 动作面板
* 🗓 **下一站由你投票决定**（点击前往对应 Issue 点赞或留言催更，同时可点右上角 **Watch → Custom → Releases** 订阅新版本发布）：
  * 🍏 **[macOS 原生版等候与反馈入口](https://github.com/zzhqqa478850-lang/hearparse/issues?q=is%3Aissue+macOS)**（Apple 芯片 / Intel 原生系统音频内录与桌面壳）
  * 🐧 **[Linux (x64 · AppImage / deb) 适配规划与反馈](https://github.com/zzhqqa478850-lang/hearparse/issues?q=is%3Aissue+Linux)**（PipeWire / PulseAudio 环回采集与桌面包）
  * 🔗 **[飞书 · Notion · Jira 一键同步](https://github.com/zzhqqa478850-lang/hearparse/issues?q=is%3Aissue+Notion+OR+Jira+OR+%E9%A3%9E%E4%B9%A6)**
  * 🗂️ **[团队共享多仓知识库](https://github.com/zzhqqa478850-lang/hearparse/issues?q=is%3Aissue+%E5%9B%A2%E9%98%9F+%E7%9F%A5%E8%AF%86%E5%BA%93)**

---

## 联系与反馈

* **意见反馈邮箱（优先）**：[19824372747@163.com](mailto:19824372747@163.com?subject=%5B%E5%90%AC%E6%9E%90%20HearParse%20%E5%8F%8D%E9%A6%88%5D)
* **在线提交问题 / 功能建议**：[新建 GitHub Issue](https://github.com/zzhqqa478850-lang/hearparse/issues/new/choose)
* **产品官网与在线沙盒**：[https://zzhqqa478850-lang.github.io/hearparse/](https://zzhqqa478850-lang.github.io/hearparse/)

<table>
  <tr>
    <td align="center" width="190">
      <img src="website/assets/qr/xiaohongshu.webp" alt="小红书二维码：马克杯温水" width="136" /><br />
      <strong>小红书 · 马克杯温水</strong><br />
      <sub>小红书号：<code>801139436</code></sub>
    </td>
    <td align="center" width="190">
      <img src="website/assets/qr/wechat.webp" alt="微信二维码：张鱼小丸子" width="136" /><br />
      <strong>微信 · 张鱼小丸子</strong><br />
      <sub>扫码添加作者交流</sub>
    </td>
  </tr>
</table>

---

## 许可协议与第三方声明

* **社区版核心源码**：采用 **GNU Affero General Public License v3.0（AGPL-3.0）** 开源，完整正文见 [LICENSE](LICENSE)。Copyright © 2026 听析 HearParse（作者：马克杯温水）.
* **Open-Core、双协议商业授权与商标说明**：见 [LICENSING.md](LICENSING.md)（如需在闭源商业产品中集成或定制，请联系 `19824372747@163.com`）。
* **贡献与社区规范**：[CONTRIBUTING.md](CONTRIBUTING.md) · [CLA.md](CLA.md) · [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) · [SECURITY.md](SECURITY.md)。
* **版权与第三方组件声明**：见 [NOTICE](NOTICE) 与 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)（运行时无 GPL / LGPL 第三方依赖；离线语音模型权重遵循各自上游协议）。
* **版本变更记录**：见 [CHANGELOG.md](CHANGELOG.md)。
