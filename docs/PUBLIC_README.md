<div align="center">

<img src="assets/icons/hearparse-wordmark.png" alt="听析 HearParse" height="64" />

# 听析 · HearParse

### 开会听需求，实时查代码。

**免机器人、全离线的本地代码级会议副驾。**  
市面上大多数会议 AI 只当“录音笔”，听析边听评审对话，边以**严格只读**方式查阅你的本地项目源码——  
**2–4 秒预警表结构/逻辑冲突、置顶 P0 追问，停录后在交互式审定台拍板改归属，直接交付带精确行号的 PRD。**

🎧 **免机器人进会** · 🔒 **音频本地离线不落盘** · 📖 **代码严格只读** · ⚡ **复用本机 AI CLI / Ollama**

[产品官网](https://zzhqqa478850-lang.github.io/hearparse/) · [立即下载 v1.3.0](https://github.com/zzhqqa478850-lang/hearparse/releases/latest) · [核心亮点](#核心亮点) · [工作原理](#工作原理) · [平台与路线图](#平台支持与路线图) · [隐私与安全](#隐私与安全) · [联系反馈](#联系与反馈)

<p>
  <a href="https://github.com/zzhqqa478850-lang/hearparse/releases/latest"><img alt="Latest Release" src="https://img.shields.io/github/v/release/zzhqqa478850-lang/hearparse?label=release&color=0066cc&style=flat" /></a>
  <a href="https://github.com/zzhqqa478850-lang/hearparse/releases"><img alt="Downloads" src="https://img.shields.io/github/downloads/zzhqqa478850-lang/hearparse/total?label=downloads&color=16181d&style=flat" /></a>
  <img alt="Platform" src="https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-16181d?style=flat" />
  <img alt="Offline ASR" src="https://img.shields.io/badge/ASR-SenseVoice%20%C2%B7%20Silero%20VAD-16a34a?style=flat" />
  <img alt="AI Engines" src="https://img.shields.io/badge/AI-CLI%20%C2%B7%20API%20%C2%B7%20Ollama-16181d?style=flat" />
  <a href="LICENSE"><img alt="License: AGPL-3.0" src="https://img.shields.io/badge/license-AGPL--3.0-0066cc?style=flat" /></a>
  <a href="CONTRIBUTING.md"><img alt="PRs Welcome" src="https://img.shields.io/badge/PRs-welcome-16a34a?style=flat" /></a>
</p>

<p>
  <a href="https://github.com/zzhqqa478850-lang/hearparse/releases/latest/download/HearParse-1.3.0-win-x64-Setup.exe"><img alt="下载 Windows 安装版" src="https://img.shields.io/badge/Windows_%E5%AE%89%E8%A3%85%E7%89%88-.exe_%C2%B7_217_MB-0066cc?style=for-the-badge&labelColor=0b0c10" /></a>
  <a href="https://github.com/zzhqqa478850-lang/hearparse/releases/latest/download/HearParse-1.3.0-win-x64-portable.zip"><img alt="下载 Windows 便携版" src="https://img.shields.io/badge/Windows_%E4%BE%BF%E6%90%BA%E7%89%88-.zip_%C2%B7_240_MB-1f2430?style=for-the-badge&labelColor=0b0c10" /></a>
  <a href="https://zzhqqa478850-lang.github.io/hearparse/"><img alt="访问产品官网" src="https://img.shields.io/badge/%E4%BA%A7%E5%93%81%E5%AE%98%E7%BD%91-hearparse-16a34a?style=for-the-badge&labelColor=0b0c10" /></a>
  <a href="#平台支持与路线图"><img alt="macOS 规划中" src="https://img.shields.io/badge/macOS-%E5%90%8E%E7%BB%AD%E8%A7%84%E5%88%92%E4%B8%AD-4b5262?style=for-the-badge&labelColor=1b1f27" /></a>
  <a href="#平台支持与路线图"><img alt="Linux 规划中" src="https://img.shields.io/badge/Linux-%E8%A7%84%E5%88%92%E4%B8%AD-4b5262?style=for-the-badge&labelColor=1b1f27" /></a>
</p>

<sub>AGPL-3.0 开源 · 免管理员安装 · 内置离线语音模型 · 无需 Python · [全部版本](https://github.com/zzhqqa478850-lang/hearparse/releases) · [SHA256SUMS.txt](https://github.com/zzhqqa478850-lang/hearparse/releases/latest/download/SHA256SUMS.txt) · [更新日志](CHANGELOG.md)</sub>

<br /><br />

<img src="website/assets/shots/app-overview.webp" alt="听析 HearParse 实战界面（演示数据）" width="960" />

</div>

> 界面使用脱敏演示会议数据。支持「会前就绪 → 会中三栏/窄屏伴随 → 会后宽屏 PRD 审定台」三态流转。

**开源模式说明**：听析（HearParse）采用 **Open-Core（开源核心）** 模式。本公开仓库全部源码基于 **[GNU AGPL v3.0](LICENSE)** 开源（不含私有的统计服务端与未来可选 `ee/` 商业扩展，双协议商业授权与商标边界详见 [LICENSING.md](LICENSING.md)）；欢迎提 Issue 与 PR（合并外部 PR 需同意 [CLA.md](CLA.md)）。

---

## 为什么不是又一个“会议纪要工具”？

传统会议工具对你的代码库一无所知，只能生成流水账；等你散会一查代码，发现“老接口不兼容、字段根本没存、改这里会炸旧逻辑”，只能拉群反复扯皮。

**听析直接把 AI 请到你的代码目录旁听会议：**

* **2–4 秒当场抓冲突，后台补全精确行号** — 打开工作区即构建持久化增量索引（`.meeting-copilot/repo_index.json`，500+ 文件二次增量刷新 `< 1s`）。API 模式下先由快通道秒推初步预警，后台慢通道异步深查代码无感刷新至精确行号，点击标签可**应用内只读预览**或**一键跳转本地 IDE 对应行**。
* **漏掉的边界，会上立刻追问** — 结合自动提取的项目表名/模块热词与意图降噪守门，实时生成带 `P0 / P1` 优先级的追问卡片；支持 `< 480px` 窄屏贴边伴随与置顶，不挡共享屏幕和 IDE。
* **会后审定台直接拍板，绝不覆盖人工结论** — 停录即可切入宽屏两栏审定台：快捷修改需求归属、将追问一键转为「已明确需求」或「已否决方案」、行内编辑与二次确认删除，左侧修改实时重渲染右侧 `PRD_draft.md`；任意卡片支持**一键复制发群**。
* **真本地、零绑架、免机器人** — 内置离线 `SenseVoice-Small` + `Silero VAD`，直接内录系统音频与麦克风，零转写时长限制；复用你电脑里已登录的编程 CLI、自填 API 或免费本地 Ollama，绝不修改业务源码。

## 听析 vs. 常见会议工具

| 对比维度 | 云端会议机器人 / 传统纪要工具 | 会后手动把纪要粘给 AI | **听析 HearParse (v1.3)** |
| :--- | :--- | :--- | :--- |
| **懂不懂你的代码** | ❌ 完全盲人，只能按原话总结 | ⚠️ 事后才查，会上已经糊涂答应 | **✅ 多仓库联合只读索引 + 快慢双通道查库 + 跨会议历史冲突预警** |
| **尴尬程度与隐私** | ❌ 机器人进会场；音频上传云端 | ⚠️ 依赖第三方录音转写上传 | **✅ 免机器人免虚拟声卡；WASAPI 双路本地采集，关联仓零写入** |
| **会中联动与打扰** | ⚠️ 需切窗查看或等散会 | ❌ 会中零帮助 | **✅ 贴边窄窗置顶 + 灵动岛自动收起；点击 `[alias]/path:line` 预览或跳 IDE** |
| **散会直接写代码** | ❌ 只能看纯文本纪要 | ⚠️ 需反复复制粘贴手动改稿 | **✅ 审定台拍板 + 本地只读 MCP 一键接入 6 大 AI 客户端 + 快捷提示词** |
| **大模型与费用** | ❌ 绑定会员与每月转写时长 | ⚠️ 成本与数据不可控 | **✅ 开源免费无时长限制；直接复用本机 Claude / Codex / Gemini CLI 或 DeepSeek / Ollama** |

---

## 核心亮点

### 1. 本地只读 MCP Server + 本机 AI 客户端一键接入（v1.3 新增）
* **自动扫描 + 一键写入配置**：在「设置 → AI 与偏好」自动扫描本机 **Antigravity、DeepSeek Harness、Cursor、Windsurf、Claude Desktop、Claude Code**，支持一键无损写入/更新/移除配置（自动备份 `.hearparse.bak`、保留原注释与插件），折叠区保留通用 JSON / `serverUrl` / DeepSeek Harness YAML 手动模板。
* **开箱即用的快捷提示词卡片**：内置**联通自检、我的待办开工、冲突与追问排查、查历史拍板** 4 张一键复制提示词，接入后重启客户端即可直接让 AI 拉取会议 PRD、待办与冲突开工。
* **双通道 + 严格只读安全防线**：支持 Streamable HTTP（`POST /mcp`）与 `console=True` 伴生桥接 `hearparse-mcp.exe`（强制 UTF-8、绕过系统代理、自动追踪动态端口与 Token）；暴露 5 个只读工具 + 5 个只读资源，内置本地回环限制、Host/Origin 防 DNS Rebinding 校验与可选 Bearer Token；审定台同步提供「复制为 AI 研发上下文」照顾网页版 AI。

### 2. 多仓库联合只读索引（v1.3 新增）
* **主从工作区模型（关联仓零写入）**：可在主工作区旁挂载多个关联只读业务仓，增量索引统一存入主仓 `.meeting-copilot/linked_indexes/`，绝不污染关联仓库；支持 `[alias]/path:line` 跨仓路径规范、跨仓热词融合、跨仓源码预览与一键跳转本地 IDE，后端严格执行白名单与沙箱拦截（HTTP 403）。

### 3. 跨会议轻量记忆 + 原话时间戳证据链（v1.3 新增）
* **零向量库历史决策账本**：纯 JSON 规则提炼最近历史归档的已拍板需求与已否决方案至 `memory_ledger.json`（归档/删除自动同步），会中按相关性召回注入分析；推翻往期拍板或重提已否决方案时自动标红并支持点击回溯原会议结论，后端白名单校验 `archive_id` 杜绝模型编造历史来源。
* **连续录制时间戳溯源**：在 `session.json` 持久化累计录制时长，实时转写、分析卡片、审定台与 `PRD_draft.md` 均展示 `#编号 · mm:ss` 可点击锚点（向下兼容 v1.2 旧档与模拟发言）。

### 4. 快慢双通道分析 + 持久化增量代码索引
* **亚秒级增量索引**：切换工作区后在 `.meeting-copilot/repo_index.json` 维护轻量代码符号、API 路由与数据表索引（遵循 `.gitignore`，覆盖 Python / TS / JS / Go / Java / Kotlin / SQL / Prisma / Proto / GraphQL），不污染业务源码，500+ 文件项目二次增量刷新 `< 1s`。
* **快慢两段式响应**：API 模式下快通道结合索引 2–4 秒先吐出预警卡片（带「快检中…」微标），后台慢通道异步调用只读工具核验精确行号并无感刷新原卡片；连续发言自动取消过时慢任务，AI 高级设置中可选配「快通道轻量模型」。CLI 模式直走单段深度核查并在状态栏清晰提示。

### 5. 会后交互式 PRD 审定台与源码一键跳 IDE
* **无缝三态流转**：停录即可一键进入宽屏两栏审定台，支持修改归属人、追问一键转为「已明确需求」或「已否决方案」、行内编辑、防覆盖/防复活保护、单条复制发群与一键导出 `PRD_draft.md` 到 `docs/`。
* **源码预览 + 跳本地 IDE**：所有卡片关联源码标签均支持应用内只读预览与一键跳转 VS Code、Cursor、Windsurf、IntelliJ IDEA、PyCharm 及自定义命令。

### 6. 离线双路识别 + 贴边伴随与灵动岛
* 内置 `SenseVoice-Small`（~226 MB）与 `Silero VAD`（~1.7 MB），断网即用；支持深度自动热词提取与单条屏蔽、收听 6 秒自动收进灵动岛、`< 480px` 窄屏贴边伴随与置顶、全局热键 `Ctrl+Alt+L` 与历史会议归档恢复。

<table width="100%">
  <tr>
    <td width="50%" valign="top">
      <img src="website/assets/shots/app-conflicts.webp" alt="代码冲突预警卡片" width="100%" />
      <p align="center"><sub>对照真实代码，即时冲突预警与源码预览</sub></p>
    </td>
    <td width="50%" valign="top">
      <img src="website/assets/shots/app-live-island.webp" alt="收听中自动收进顶部灵动岛胶囊" width="100%" />
      <p align="center"><sub>灵动岛自动收起 + 窄屏贴边伴随，开会不抢屏</sub></p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="website/assets/shots/app-ai-connect.webp" alt="双引擎一键直连 AI" width="100%" />
      <p align="center"><sub>免 Key 托管本机 CLI / 直连 API 与 Ollama</sub></p>
    </td>
    <td width="50%" valign="top">
      <img src="website/assets/shots/app-reqs.webp" alt="已明确需求与导出 PRD" width="100%" />
      <p align="center"><sub>需求自动归属、已否决沉淀与一键导出 PRD</sub></p>
    </td>
  </tr>
</table>

---

## 工作原理

听析只负责把会议双路语音转成结构化本地记录，并通过隔离协议交给你选用的 AI 进行**严格只读核对**：

| 层级 | 运行位置 | 核心职责 |
| :--- | :--- | :--- |
| **双路音频采集** | Windows 本机（WASAPI） | 独立采集电脑播放的对方声音（`CH-A`）与本地麦克风（`CH-B`），实时输出电平与声纹 |
| **离线断句与转写** | Windows 本机（`sherpa-onnx`） | 双通道独立 `Silero VAD` 端点检测（最长 12s，缺模型回退 RMS 门限）+ 内置 `SenseVoice-Small` 识别，原始音频仅在内存中处理，默认不落盘 |
| **增量索引与降噪** | Windows 本机 / `.meeting-copilot/` | 持久化增量符号索引 `repo_index.json`（自动提取深度热词）+ 触发前意图守门过滤寒暄与试麦短句；热词及屏蔽列表保存在用户目录 `config.json`，不污染业务仓 |
| **快慢双通道分析** | 本机 CLI / BYOK API / 本地 Ollama / 手动 | 严格只读浏览、检索、读取项目代码；API 模式支持快通道秒出预警 + 慢通道异步深查补齐精确行号，由主程序原子写入分析结果与 PRD |
| **桌面壳与 IDE 联动** | Edge WebView2 + 原生 Win32 托盘 | 原生 ES Modules 前端（三栏 / 窄屏伴随 / 宽屏审定台三态切换）、本地 IDE 路径安全跳转、单实例唤醒与自动端口顺延（默认 `8765`） |

<details>
<summary>查看 <code>.meeting-copilot/</code> 目录写入的文件</summary>

听析默认**绝不修改**你的业务源码，仅在所选工作区的 `.meeting-copilot/` 下维护以下文本文件（建议加入个人全局或项目 `.gitignore`）：

* `repo_index.json` — 持久化增量代码符号、路由、数据表与目录摘要索引
* `live_transcript.md` — 实时双通道会议转写记录
* `session.json` — 当前会话元数据与结构化发言条目
* `analysis.json` — 待追问清单、代码冲突预警、已明确需求（含精确行号与人工编辑保护标记）、已否决方案与删除防复活记录
* `PRD_draft.md` — 随会中分析与会后审定台实时重渲染的 Markdown PRD 草稿（确认后可一键导出到项目 `docs/`）

</details>

---

## 快速开始与下载

### 1. 下载 Windows 发行包（v1.3.0 · x64）

| 版本 | 文件名 | 大小 | 说明 | 下载 |
| :--- | :--- | :--- | :--- | :--- |
| **安装版（推荐）** | `HearParse-1.3.0-win-x64-Setup.exe` | 216.73 MB | 默认免管理员安装，内置离线 SenseVoice-Small、Silero VAD 与 `hearparse-mcp.exe`（旧版可直接覆盖升级，保留全部配置） | [直接下载](https://github.com/zzhqqa478850-lang/hearparse/releases/latest/download/HearParse-1.3.0-win-x64-Setup.exe) |
| **便携版（免安装）** | `HearParse-1.3.0-win-x64-portable.zip` | 240.10 MB | 解压后直接双击 `HearParse.exe` 运行，不写注册表 | [直接下载](https://github.com/zzhqqa478850-lang/hearparse/releases/latest/download/HearParse-1.3.0-win-x64-portable.zip) |
| **校验清单** | `SHA256SUMS.txt` | — | 官方安装包 SHA-256 摘要 | [查看 / 下载](https://github.com/zzhqqa478850-lang/hearparse/releases/latest/download/SHA256SUMS.txt) |

```text
506be44107afa996bdb8921524f6c35aece98241dd6ae43b743b4fb0d08f978d  HearParse-1.3.0-win-x64-Setup.exe
47d545e89f1ed54b5ab2dfc7d29fba2ac1f7c706c8f3d41b5122d426ac74884c  HearParse-1.3.0-win-x64-portable.zip
```

在下载目录打开 PowerShell 校验文件完整性：

```powershell
Get-FileHash .\HearParse-1.3.0-win-x64-Setup.exe -Algorithm SHA256
```

<details>
<summary>Windows 首次打开提示「Windows 已保护你的电脑」怎么办？</summary>

听析为个人独立开源项目，暂未购置商业 EV 代码签名证书，因此 Windows SmartScreen 会提示“未知发布者”。所有核心源码 100% 在本仓库公开可审计，确认文件来自本仓库 Releases 或产品官网且 SHA-256 一致后：
1. 点击提示窗里的 **更多信息**；
2. 再点击 **仍要运行** 即可（也可直接按下方步骤从源码运行）。

</details>

### 2. 三步上手（不开会也能 10 秒体验）

1. **选择项目工作区**：指定你需要对照核查的本地代码目录（后台自动完成增量索引与深度热词提取，AI 严格只读）。
2. **接入 AI 助手**：选择「本机 CLI 免 Key 托管」「直连 API / Ollama」或「手动复制指令」。
3. **开始收听（或底部模拟发言）**：正常开会实时预警冲突与追问，点击源码标签直接预览或跳 IDE；散会停录进入**审定台**拍板并一键导出 PRD 至 `docs/`。

### 3. 系统要求

* **操作系统**：Windows 10 1809 及以上 / Windows 11（64 位）
* **内存与磁盘**：建议 8 GB 及以上内存，安装后约占 480 MB 磁盘空间
* **运行组件**：Microsoft Edge WebView2 Runtime（Windows 11 已自带）
* **音频设备**：任意扬声器或耳机 + 一个麦克风（无需安装 Python）

### 4. 从源码运行、测试与自行打包（开发者）

环境要求：Windows 10 / 11（64 位）+ Python 3.12（零 Node.js 构建链；打包安装版另需 [Inno Setup 6](https://jrsoftware.org/isinfo.php)）。

```powershell
git clone https://github.com/zzhqqa478850-lang/hearparse.git
cd hearparse

# 浏览器模式（默认 http://127.0.0.1:8765）
python -m pip install -r requirements.txt
python -m backend.server

# 原生桌面端模式（Edge WebView2 + 原生 Win32 托盘）
python -m pip install -r requirements-desktop.txt
python -m desktop.main

# 运行自动化单测与四重 CI 门禁（81 项核心测试）
python -m pip install -r requirements-dev.txt
python -m pytest -v
node scripts/check_frontend_modules.mjs
python scripts/check_spec_consistency.py

# 自行构建完整离线安装版 + 便携版（输出到 release/）
powershell -ExecutionPolicy Bypass -File scripts/build_windows.ps1
```

扩展接口预留在 [backend/extensions/](backend/extensions/README.md)（`ScenarioPack` / `Exporter` / `AIProvider` 与可选 `ee` 启动钩子）；参与贡献请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)。  
*注：安装包与便携包随附的 `LICENSE` 文本与本仓库根目录 AGPL-3.0 [LICENSE](LICENSE) 保持一致，第三方组件与模型许可详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。*

---

## 支持的会议软件与 AI 引擎

| 类别 | 支持范围 |
| :--- | :--- |
| **会议 / 语音软件** | 飞书、钉钉、腾讯会议、微信 / 企业微信电脑端语音、Zoom、Teams 等所有电脑出声应用（当前主要在飞书会议上做过充分实测） |
| **托管本机 CLI（免 Key）** | Antigravity CLI（`agy`）、Claude Code CLI（`claude`）、Codex CLI（`codex`）、Gemini CLI（`gemini`）及自定义命令 |
| **兼容 OpenAI 直连 API** | DeepSeek、OpenAI、Gemini、通义千问（Qwen）、智谱 GLM、硅基流动（SiliconFlow）及自定义兼容接口（支持快慢双通道与可选快模型） |
| **本地免费大模型** | Ollama、LM Studio（可配合离线语音识别实现全链路断网本地运行） |
| **本地 IDE 一键跳转** | VS Code、Cursor、Windsurf、IntelliJ IDEA、PyCharm、自动检测及自定义命令模板 |
| **手动粘贴接入** | Antigravity、Claude Code、Codex、Cursor 等桌面端编程助手（随包附带 `hearparse-wait.exe`） |

---

## 平台支持与路线图

| 能力 | Windows 10/11 (x64) | macOS | Linux (x64) |
| :--- | :---: | :---: | :---: |
| 双路系统内录 + 麦克风采集 + 离线 SenseVoice / Silero VAD | ✅ 已支持 | 🗓 后续规划中 | 🗓 规划中 |
| 多仓库联合只读索引 + 深度热词自动提取与单条屏蔽 | ✅ 已支持 | 🗓 规划中 | 🗓 规划中 |
| 跨会议轻量历史记忆账本 + 冲突防幻觉预警 + 时间戳溯源 | ✅ 已支持 | 🗓 规划中 | 🗓 规划中 |
| 本地只读 MCP Server + 6 大客户端一键接入与快捷提示词 | ✅ 已支持 | 🗓 规划中 | 🗓 规划中 |
| 快慢双通道分析（2–4 秒预警 + 后台精确行号核验） | ✅ 已支持 | 🗓 规划中 | 🗓 规划中 |
| 双引擎直连 AI（本机 CLI / API / Ollama） | ✅ 已支持 | 🗓 规划中 | 🗓 规划中 |
| 窄屏贴边伴随 / 窗口置顶 / 只读源码预览 / 一键跳本地 IDE | ✅ 已支持 | 🗓 规划中 | 🗓 规划中 |
| 会后交互式 PRD 审定台 / 研发上下文导出 / 归档与导出 | ✅ 已支持 | 🗓 规划中 | 🗓 规划中 |
| 全局热键一键启停（`Ctrl+Alt+L`） | ✅ 已支持 | 🗓 规划中 | 🗓 规划中 |

想第一时间收到 **macOS / Linux 原生版、远端多说话人声纹区分与协作平台同步** 等后续大版本通知，可点击仓库右上角 **Watch → Custom → Releases**。

**演进方向**：
* ✅ **v1.3.0（当前）**：多仓库联合只读索引、跨会议轻量历史记忆与时间戳证据链、本地只读 MCP Server + 本机 6 大 AI 客户端一键接入与快捷提示词、GitHub Actions 四重 CI 门禁
* 🗓 **v1.4**：macOS 原生音频支持、远端多说话人声纹区分与软件级回声抑制
* 🗓 **v2.0**：外部协作平台同步（飞书文档 / Notion / Jira 等）与团队级扩展能力

---

## 隐私与安全

* **会议内容默认零上传**：语音识别完全在本机离线运行，原始录音不保存为音频文件，转写文本、项目源码、姓名与 API Key 均留在你的本地设备中。
* **代码严格只读与路径沙箱**：本地查库与一键跳 IDE 均强制校验路径边界，严格限制在当前工作区内，拦截 `../`、外部绝对路径与符号链接逃逸，绝不修改业务源码。
* **可选匿名活跃统计（可一键关闭）**：未配置统计端点或断网时 **100% 零联网**；若正式版配置统计端点，仅在启动时异步发送每日最多 1 次的极简匿名心跳（仅含本地随机 UUIDv4、版本号、操作系统、架构与所选引擎/模型类型），**绝不收集 IP、硬件序列号、录音、转写文本、工作区路径、代码、姓名或 API Key**。可在「设置 → AI 与偏好」查看完整 JSON 示例、随时关闭或重置匿名 ID。
* **可选云端识别**：设置中提供可选的 Gemini 识别，仅在你主动填写自己的密钥并切换时才会发送音频。
* **AI 分析数据流向**：需求分析由你自己接入的本机 CLI、自填 API、本地 Ollama 或桌面端助手完成，是否联网取决于你选用的模型或助手。
* **轻量版本更新提醒**：启动后异步请求 GitHub Releases 公开接口比对最新正式版本号（4 秒超时、6 小时缓存、失败静默忽略，不上传任何个人或项目信息；支持忽略指定版本，也可通过 `HEARPARSE_DISABLE_UPDATE_CHECK=1` 禁用）。
* **安全漏洞反馈**：请参阅 [SECURITY.md](SECURITY.md)。

---

## 联系与反馈

* **意见反馈邮箱（优先）**：[19824372747@163.com](mailto:19824372747@163.com?subject=%5B%E5%90%AC%E6%9E%90%20HearParse%20%E5%8F%8D%E9%A6%88%5D)
* **在线提交问题 / 功能建议**：[新建 GitHub Issue](https://github.com/zzhqqa478850-lang/hearparse/issues/new/choose)
* **产品官网**：[https://zzhqqa478850-lang.github.io/hearparse/](https://zzhqqa478850-lang.github.io/hearparse/)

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
