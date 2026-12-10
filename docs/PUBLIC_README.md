<div align="center">

<img src="assets/icons/hearparse-wordmark.png" alt="听析 HearParse" height="64" />

<h1>听析 · HearParse</h1>

<p><strong>开会的时候，需求自己落成文档。</strong></p>

<p>
  <a href="https://zzhqqa478850-lang.github.io/hearparse/">产品官网</a> ·
  <a href="https://github.com/zzhqqa478850-lang/hearparse/releases/latest">立即下载</a> ·
  <a href="#核心功能">核心功能</a> ·
  <a href="#工作原理">工作原理</a> ·
  <a href="#平台支持与路线图">路线图</a> ·
  <a href="#隐私与安全">隐私与安全</a> ·
  <a href="#联系与反馈">联系反馈</a>
</p>

<p>
  <sub>本地离线、免机器人的实时会议需求助手 · 支持飞书、钉钉、腾讯会议、微信 / 企业微信电脑端、Zoom、Teams 等所有电脑出声的会议与通话</sub>
</p>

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
  <a href="https://github.com/zzhqqa478850-lang/hearparse/releases/latest/download/HearParse-1.1.0-win-x64-Setup.exe"><img alt="下载 Windows 安装版" src="https://img.shields.io/badge/Windows_%E5%AE%89%E8%A3%85%E7%89%88-.exe_%C2%B7_213_MB-0066cc?style=for-the-badge&labelColor=0b0c10" /></a>
  <a href="https://github.com/zzhqqa478850-lang/hearparse/releases/latest/download/HearParse-1.1.0-win-x64-portable.zip"><img alt="下载 Windows 便携版" src="https://img.shields.io/badge/Windows_%E4%BE%BF%E6%90%BA%E7%89%88-.zip_%C2%B7_236_MB-1f2430?style=for-the-badge&labelColor=0b0c10" /></a>
  <a href="https://zzhqqa478850-lang.github.io/hearparse/"><img alt="访问产品官网" src="https://img.shields.io/badge/%E4%BA%A7%E5%93%81%E5%AE%98%E7%BD%91-hearparse-16a34a?style=for-the-badge&labelColor=0b0c10" /></a>
  <a href="#平台支持与路线图"><img alt="macOS 规划中" src="https://img.shields.io/badge/macOS-%E8%A7%84%E5%88%92%E4%B8%AD-4b5262?style=for-the-badge&labelColor=1b1f27" /></a>
  <a href="#平台支持与路线图"><img alt="Linux 规划中" src="https://img.shields.io/badge/Linux-%E8%A7%84%E5%88%92%E4%B8%AD-4b5262?style=for-the-badge&labelColor=1b1f27" /></a>
</p>

<p>
  <sub>
    AGPL-3.0 开源 · 免管理员安装 · 内置离线语音模型 · 无需 Python ·
    <a href="https://github.com/zzhqqa478850-lang/hearparse/releases">全部版本</a> ·
    <a href="https://github.com/zzhqqa478850-lang/hearparse/releases/latest/download/SHA256SUMS.txt">SHA256SUMS.txt</a> ·
    <a href="CHANGELOG.md">更新日志</a>
  </sub>
</p>

<br />

<img src="website/assets/shots/app-overview.webp" alt="听析 HearParse 桌面端主界面（演示数据）" width="960" />

<p><sub>界面使用脱敏演示会议数据。左侧为双通道实时转写流，中间为高优先级待追问清单，右侧为代码冲突预警、已明确需求与默认折叠的已否决方案分组。</sub></p>

</div>

> **开源模式说明**：听析（HearParse）采用 **Open-Core（开源核心）** 模式。本公开仓库全部源码基于 **[GNU AGPL v3.0](LICENSE)** 开源（不含私有的统计服务端与未来可选 `ee/` 商业扩展，双协议商业授权与商标边界详见 [LICENSING.md](LICENSING.md)）；欢迎提 Issue 与 PR（合并外部 PR 需同意 [CLA.md](CLA.md)）。

---

## 为什么用听析

- **声音不出电脑** — Windows 安装包内置量化版 `SenseVoice-Small`（~226 MB）与 `Silero VAD` 端点检测模型（~1.7 MB），双通道独立状态精准断句，断网即可实时转写；原始录音不落盘、默认不上传。
- **边听边查真实代码** — 普通会议纪要只在会后总结“说了什么”；听析在会议**进行中**借助内存 **Repo Map 缓存**与**项目热词表**，以只读方式快速核对你的本地项目源码，提前揪出字段缺口、性能隐患和口径冲突，点击文件名标签即可在应用内只读预览代码片段。
- **复用你已有的 AI** — 不必为“套壳纪要订阅”重复付费。支持免 API Key 托管本机已登录的编程助手 CLI（Antigravity、Claude Code、Codex、Gemini），也支持直连兼容 OpenAI 的 API 或免费本地 Ollama / LM Studio。
- **免机器人、不挑会议软件** — 直接内录电脑播放的对方声音与本地麦克风，不往会议室里拉机器人，也不必折腾虚拟声卡。

| 常见做法 | 典型痛点 | 听析 HearParse 的区别 |
| --- | --- | --- |
| **云端会议机器人** | 机器人进会尴尬、录音必须上传第三方服务器 | **零机器人、本地内录**，默认离线识别，音频不离开本机 |
| **纯录音转文字工具** | 只吐出一大段流水账，不理解你的真实项目代码 | **对照本地源码实时核查**，直接标出冲突文件与高优先级追问 |
| **会后复制纪要问 AI** | 发现需求漏洞时会议早就散了，还要反复拉人对齐 | **会中即时预警**，散会时已明确需求已按归属分好并可导出 PRD |
| **订阅制 AI 纪要软件** | 绑定时长套餐或云端模型，数据与成本不可控 | **软件本身免费、无转写时长限制**，自由选择本机 CLI / 自填 API / 本地模型 |

---

## 核心功能

<table width="100%">
  <tr>
    <td width="50%" valign="top">
      <h3>双引擎一键直连 AI</h3>
      <p>在听析内扫描并后台托管本机已登录的 <code>Antigravity</code>、<code>Claude Code</code>、<code>Codex</code>、<code>Gemini</code> CLI（免 API Key、自动续接上下文），或直连 DeepSeek、通义千问、智谱、硅基流动及免费本地 <strong>Ollama / LM Studio</strong>；也保留手动复制指令模式。</p>
      <img src="website/assets/shots/app-ai-connect.webp" alt="接入 AI 助手弹窗" width="100%" />
    </td>
    <td width="50%" valign="top">
      <h3>灵动岛自动收起，不遮挡内容</h3>
      <p>开始收听约 6 秒后，主声纹面板会自动收进顶部黑色胶囊，把大块阅读区让给会议内容；胶囊内实时呈现上蓝（对方）下绿（我）的双路声音律动，点一下即可展开完整示波器、触发分析或停录。</p>
      <img src="website/assets/shots/app-live-island.webp" alt="收听中自动收进顶部灵动岛胶囊" width="100%" />
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>双通道聊天气泡，分清谁在说话</h3>
      <p>系统内录的「对方发言」居左灰气泡，本地麦克风的「我」居右蓝气泡，底部还可随时切换角色插入居中备注或模拟发言；填好姓名、别名与岗位后支持同音字兜底归属识别。</p>
      <img src="website/assets/shots/app-transcript.webp" alt="双通道实时语音流气泡" width="100%" />
    </td>
    <td width="50%" valign="top">
      <h3>对照真实代码，即时冲突预警</h3>
      <p>切换工作区后后台静默缓存轻量 <strong>Repo Map</strong> 索引，并配合触发前意图降噪守门减少无效刷新；冲突数为 0 时自动折叠为单行绿条，出现风险立即展开标红，点击卡片内任意文件名标签可弹出<strong>只读源码预览抽屉</strong>（支持 <code>:行号</code> 高亮与翻页）。</p>
      <img src="website/assets/shots/app-conflicts.webp" alt="代码冲突预警卡片" width="100%" />
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>需求自动归属、已否决沉淀与 PRD 导出</h3>
      <p>会上敲定的需求自动划分为「归我」「他人」「待认领」，附带关联代码路径与原话 <code>#ID</code> 跳转；讨论后被推翻的方案单独归入右栏默认折叠的<strong>「已否决方案」</strong>分组，支持侧边抽屉预览 / 复制 Markdown 并一键导出 PRD 到项目 <code>docs/</code> 目录。</p>
      <img src="website/assets/shots/app-reqs.webp" alt="已明确需求与导出 PRD" width="100%" />
    </td>
    <td width="50%" valign="top">
      <h3>离线模型内置，支持项目级热词纠偏</h3>
      <p>默认内置 <code>SenseVoice-Small</code> 与 <code>Silero VAD</code>（缺失时自动回退 RMS 门限），断网即用；可在「设置 → 项目工作区」维护项目级术语/人名热词（仅存本机 <code>config.json</code>，自动扫描目录名与 <code>README</code> 标题作为候选词），也可按需下载 <code>FireRedASR-AED-L</code>。</p>
      <img src="website/assets/shots/app-settings.webp" alt="控制台设置面板" width="100%" />
    </td>
  </tr>
</table>

<div align="center">
  <br />
  <img src="website/assets/shots/app-island-pill.webp" alt="顶部灵动岛收听胶囊" width="440" />
  <p><sub>此外还支持：<strong>窄屏贴边伴随模式（&lt; 480px 单栏 4 Tab，新 P0 / 高危冲突高亮提示）与窗口置顶</strong> · <strong>Win11 无边框集成标题栏</strong> · <strong>可选全局热键 <code>Ctrl+Alt+L</code></strong> 一键应急启停 · 历史会议<strong>一键归档、恢复与开新会</strong> · 轻量异步版本更新提醒</sub></p>
</div>

---

## 工作原理

听析只负责把会议双路语音转成结构化本地记录，并通过隔离协议交给你选用的 AI 进行**只读核对**：

| 层级 | 运行位置 | 核心职责 |
| --- | --- | --- |
| **双路音频采集** | Windows 本机（WASAPI） | 独立采集电脑播放的对方声音（`CH-A`）与本地麦克风（`CH-B`），实时输出电平与声纹 |
| **离线断句与转写** | Windows 本机（`sherpa-onnx`） | 双通道独立 `Silero VAD` 端点检测（最长 12s，缺模型自动回退 RMS 门限）+ 内置 `SenseVoice-Small` 识别，原始音频仅在内存中处理，默认不落盘 |
| **降噪与工作区索引** | Windows 本机内存 / `.meeting-copilot/` | 触发前过滤纯语气词与试麦短句（仍正常上屏落盘，保留决策/否决短句）；后台静默缓存轻量 Repo Map；项目级热词按路径保存在用户目录 `config.json`，不污染业务仓库 |
| **双引擎只读分析** | 本机 CLI / BYOK API / 本地 Ollama / 手动 | 仅允许只读浏览、检索、读取项目代码，由听析主程序原子写入分析结果与 PRD 草稿 |
| **桌面端外壳** | Edge WebView2 + 原生 Win32 托盘 | Win11 无边框集成标题栏、贴边伴随模式与窗口置顶、关闭最小化到托盘、单实例唤醒与自动端口顺延（默认 `8765`） |

<details>
<summary>查看 <code>.meeting-copilot/</code> 目录写入的文件</summary>

听析默认**绝不修改**你的业务源码，仅在所选工作区的 `.meeting-copilot/` 下维护以下文本文件（建议加入个人全局或项目 `.gitignore`）：
- `live_transcript.md` — 实时双通道会议转写记录
- `session.json` — 当前会话元数据与结构化发言条目
- `analysis.json` — 待追问清单、代码冲突预警、已明确需求（含 `related_files` / `source_entry_ids`）与已否决方案（`rejected_decisions`）
- `PRD_draft.md` — 持续更新的 Markdown 格式 PRD 草稿（确认后可一键导出到项目 `docs/`）

</details>

---

## 快速开始与下载

### 1. 下载 Windows 发行包（v1.1.0 · x64）

| 版本 | 文件名 | 大小 | 说明 | 下载 |
| --- | --- | --- | --- | --- |
| **安装版（推荐）** | `HearParse-1.1.0-win-x64-Setup.exe` | 213.15 MB | 默认免管理员安装，内置离线 `SenseVoice-Small` 与 `Silero VAD` 模型（`v1.0.0` 可直接覆盖升级，保留配置） | [直接下载](https://github.com/zzhqqa478850-lang/hearparse/releases/latest/download/HearParse-1.1.0-win-x64-Setup.exe) |
| **便携版（免安装）** | `HearParse-1.1.0-win-x64-portable.zip` | 236.49 MB | 解压后直接双击 `HearParse.exe` 运行 | [直接下载](https://github.com/zzhqqa478850-lang/hearparse/releases/latest/download/HearParse-1.1.0-win-x64-portable.zip) |
| **校验清单** | `SHA256SUMS.txt` | 203 B | 官方安装包 SHA-256 摘要 | [查看 / 下载](https://github.com/zzhqqa478850-lang/hearparse/releases/latest/download/SHA256SUMS.txt) |

```text
0dce4d52267abc44a6222d0ac6456bc19344347b8c0445882dcd9ae72fe29d80  HearParse-1.1.0-win-x64-Setup.exe
50f69a238c3f2f63db834c3521f2678264ff5f9660a550a513dd28255df1bcfc  HearParse-1.1.0-win-x64-portable.zip
```

在下载目录打开 PowerShell 校验文件完整性：

```powershell
Get-FileHash .\HearParse-1.1.0-win-x64-Setup.exe -Algorithm SHA256
```

<details>
<summary>Windows 首次打开提示「Windows 已保护你的电脑」怎么办？</summary>

当前版本暂未购买商业代码签名证书，因此 Windows SmartScreen 会提示“未知发布者”。确认文件来自本仓库 Releases 或产品官网且 SHA-256 一致后：
1. 点击提示窗里的 **更多信息**；
2. 再点击 **仍要运行** 即可。

</details>

### 2. 三步开始旁听
1. **选择项目工作区**：指定你需要对照核查的代码目录（AI 默认严格只读）。
2. **接入 AI 助手**：选择「本机 CLI 免 Key 托管」「直连 API / Ollama」或「手动复制指令」。
3. **开始收听**：正常打开你的会议软件通话，听析实时转写并刷新追问/冲突；会后一键导出 PRD 到 `docs/`。

### 3. 系统要求
- **操作系统**：Windows 10 1809 及以上 / Windows 11（64 位）
- **内存与磁盘**：建议 8 GB 及以上内存，安装后约占 480 MB 磁盘空间
- **运行组件**：Microsoft Edge WebView2 Runtime（Windows 11 已自带）
- **音频设备**：任意扬声器或耳机 + 一个麦克风（无需安装 Python）

### 4. 从源码运行与自行打包（开发者）

环境要求：Windows 10 / 11（64 位）+ Python 3.12（打包安装版另需 [Inno Setup 6](https://jrsoftware.org/isinfo.php)）。

```powershell
git clone https://github.com/zzhqqa478850-lang/hearparse.git
cd hearparse

# 浏览器模式（默认 http://127.0.0.1:8765）
python -m pip install -r requirements.txt
python -m backend.server

# 原生桌面端模式（Edge WebView2 + 原生 Win32 托盘）
python -m pip install -r requirements-desktop.txt
python -m desktop.main

# 自行构建完整离线安装版 + 便携版（输出到 release/）
powershell -ExecutionPolicy Bypass -File scripts/build_windows.ps1
```

> 扩展接口预留在 [`backend/extensions/`](backend/extensions/README.md)（`ScenarioPack` / `Exporter` / `AIProvider` 与可选 `ee` 启动钩子）；参与贡献请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)。

<sub>* 注：`v1.1.0` 安装包与便携包随附的 `LICENSE` 文本已与本仓库根目录 `AGPL-3.0` [LICENSE](LICENSE) 同步一致，第三方组件与模型许可（含 `Silero VAD` MIT）详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。</sub>

---

## 支持的会议软件与 AI 引擎

| 类别 | 支持范围 |
| --- | --- |
| **会议 / 语音软件** | 飞书、钉钉、腾讯会议、微信 / 企业微信电脑端语音、Zoom、Teams 等所有通过电脑出声的应用（当前主要在飞书会议上做过充分实测） |
| **托管本机 CLI（免 Key）** | Antigravity CLI（`agy`）、Claude Code CLI（`claude`）、Codex CLI（`codex`）、Gemini CLI（`gemini`）及自定义命令 |
| **兼容 OpenAI 直连 API** | DeepSeek、OpenAI、Gemini、通义千问（Qwen）、智谱 GLM、硅基流动（SiliconFlow）及自定义兼容接口 |
| **本地免费大模型** | Ollama、LM Studio（可配合离线语音识别实现全链路本地运行） |
| **手动粘贴接入** | Antigravity、Claude Code、Codex、Cursor 等桌面端编程助手（随包附带 `hearparse-wait.exe`） |

---

## 平台支持与路线图

| 能力 | Windows 10/11 (x64) | macOS | Linux (x64) |
| --- | :---: | :---: | :---: |
| 双路系统内录 + 麦克风采集 | ✅ 已支持 | 🗓️ 规划中 | 🗓️ 规划中 |
| 内置离线 `SenseVoice-Small` 转写 + `Silero VAD` 断句 | ✅ 已支持 | 🗓️ 规划中 | 🗓️ 规划中 |
| 项目热词 / Repo Map 缓存 / 意图降噪守门 | ✅ 已支持 | 🗓️ 规划中 | 🗓️ 规划中 |
| 双引擎直连 AI（CLI / API / Ollama） | ✅ 已支持 | 🗓️ 规划中 | 🗓️ 规划中 |
| 窄屏贴边伴随 / 窗口置顶 / 只读源码预览 | ✅ 已支持 | 🗓️ 规划中 | 🗓️ 规划中 |
| 灵动岛胶囊 / 已否决方案 / 归档 / PRD 导出 | ✅ 已支持 | 🗓️ 规划中 | 🗓️ 规划中 |
| 全局热键一键启停（`Ctrl+Alt+L`） | ✅ 已支持 | 🗓️ 规划中 | 🗓️ 规划中 |

> 想第一时间收到 macOS / Linux 新版本通知，可点击仓库右上角 **Watch → Custom → Releases**。

**应用场景规划**：
- ✅ **研发需求评审**（`v1.1.0` 已可用，详见 [真机回归清单](docs/V1_1_REGRESSION_CHECKLIST.md)）
- 🗓️ **面试辅助**（实时转写问答、结合简历与资料提示追问要点）
- 🗓️ **法律咨询**（通话旁听、关键条款核对与纪要沉淀）

---

## 隐私与安全

- **会议内容默认零上传**：语音识别完全在本机离线运行，原始录音不保存为音频文件，转写文本、项目源码、姓名与 API Key 均留在你的本地设备中。
- **可选匿名活跃统计（可一键关闭）**：未配置统计端点或断网时 **100% 零联网**；若正式版配置统计端点，仅在启动时异步发送每日最多 1 次的极简匿名心跳（仅含本地随机 `UUIDv4`、版本号、操作系统、架构与所选引擎/模型类型），**绝不收集 IP、硬件序列号、录音、转写文本、工作区路径、代码、姓名或 API Key**。可在「设置 → AI 与偏好」查看完整 JSON 示例、随时关闭或重置匿名 ID。
- **可选云端识别**：设置中提供可选的 Gemini 识别，仅在你主动填写自己的密钥并切换时才会发送音频。
- **AI 分析数据流向**：需求分析由你自己接入的本机 CLI、自填 API、本地 Ollama 或桌面端助手完成，是否联网取决于你选用的模型或助手。
- **轻量版本更新提醒**：自 `v1.1.0` 起，启动后异步请求 GitHub Releases 公开接口比对最新正式版本号（4 秒超时、6 小时缓存、失败静默忽略，不上传任何个人或项目信息；支持忽略指定版本，也可通过 `HEARPARSE_DISABLE_UPDATE_CHECK=1` 禁用）。
- **安全漏洞反馈**：请参阅 [SECURITY.md](SECURITY.md)。

---

## 联系与反馈

- **意见反馈邮箱（优先）**：[`19824372747@163.com`](mailto:19824372747@163.com?subject=%5B%E5%90%AC%E6%9E%90%20HearParse%20%E5%8F%8D%E9%A6%88%5D)
- **在线提交问题 / 场景建议**：[新建 GitHub Issue](https://github.com/zzhqqa478850-lang/hearparse/issues/new/choose)
- **产品官网**：https://zzhqqa478850-lang.github.io/hearparse/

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

- **社区版核心源码**：采用 **GNU Affero General Public License v3.0（`AGPL-3.0`）** 开源，完整正文见 [LICENSE](LICENSE)。`Copyright © 2026 听析 HearParse（作者：马克杯温水）.`
- **Open-Core、双协议商业授权与商标说明**：见 [LICENSING.md](LICENSING.md)（如需在闭源商业产品中集成或定制，请联系 `19824372747@163.com`）。
- **贡献与社区规范**：[CONTRIBUTING.md](CONTRIBUTING.md) · [CLA.md](CLA.md) · [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) · [SECURITY.md](SECURITY.md)。
- **版权与第三方组件声明**：见 [NOTICE](NOTICE) 与 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)（运行时无 GPL / LGPL 第三方依赖；离线语音模型权重遵循各自上游协议）。
- **版本变更记录**：见 [CHANGELOG.md](CHANGELOG.md)。
