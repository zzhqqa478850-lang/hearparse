<p align="center">
  <img src="assets/icons/hearparse-wordmark.png" alt="听析 HearParse" height="72" />
</p>

<h1 align="center">听析 · HearParse</h1>

<p align="center">
  <strong>开会的时候，需求自己落成文档。</strong><br />
  本地离线、免机器人的实时会议辅助桌面端。配合你正在使用的 AI 编程助手，边开会边核对项目代码，即时给出待追问问题、代码冲突预警与 PRD。
</p>

<p align="center">
  <img alt="Version" src="https://img.shields.io/badge/version-1.0.0-16181d.svg" />
  <img alt="Platform" src="https://img.shields.io/badge/platform-Windows%20x64-0066cc.svg" />
  <img alt="Offline ASR" src="https://img.shields.io/badge/ASR-SenseVoice--Small%20Offline-30d158.svg" />
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/badge/license-Freeware%20%C2%B7%20All%20Rights%20Reserved-565c69.svg" /></a>
</p>

<p align="center">
  <a href="https://zzhqqa478850-lang.github.io/hearparse/"><strong>产品官网</strong></a> ·
  <a href="https://github.com/zzhqqa478850-lang/hearparse/releases/latest"><strong>立即下载</strong></a> ·
  <a href="https://github.com/zzhqqa478850-lang/hearparse/issues"><strong>问题反馈</strong></a>
</p>

> 本仓库为 **听析（HearParse）官方发布页、官网托管与问题反馈仓库**（仅分发官方安装包与文档，不包含源代码）。

---

<p align="center">
  <img src="website/assets/shots/app-overview.webp" alt="听析 HearParse 桌面端主界面（演示数据）" width="100%" />
</p>

## 核心特点

1. **免机器人双路内录**：直接采集电脑播放的对方声音与本地麦克风，不依赖会议插件、无需虚拟声卡，也不往会议里拉机器人；支持 **飞书、钉钉、腾讯会议、微信 / 企业微信电脑端语音、Zoom、Teams** 等各类在电脑端出声的会议与通话（当前主要在飞书会议上做过充分实测）。
2. **全离线语音识别**：Windows 安装包已内置量化版 `SenseVoice-Small`（~226 MB），断网即可实时转写，默认录音不落盘、不上传。
3. **双引擎一键直连 AI**：支持免切窗口后台托管本机已登录的编程助手 CLI（`Antigravity`、`Claude Code`、`Codex`、`Gemini`，免 API Key），或直连兼容 OpenAI 的接口（DeepSeek、通义千问、智谱、硅基流动等）及本机免费 **Ollama / LM Studio**，同时保留手动复制指令接入方式；内置严格只读查库工具，默认不改动业务源码，也无需安装 Python。
4. **当下追问 + 冲突预警 + 导出 PRD**：边听会边列出高优先级待追问清单与代码冲突（精确到文件），已确认需求按「归我 / 他人 / 待认领」分类，一键导出 Markdown PRD 到项目 `docs/` 目录，支持旧会议一键归档与恢复回看。
5. **不打扰正在说话的人**：开始收听约 6 秒后，主声纹面板会自动收进顶部黑色灵动岛胶囊（上蓝为听、下绿为说）；支持按需开启全局热键 `Ctrl+Alt+L` 一键启停，并在会中独立开关对方声音、麦克风与自动分析。

## 下载与安装（Windows x64）

请访问 **Releases** 页面下载 `v1.0.0` 官方发行包：

- **安装版（推荐）**：`HearParse-1.0.0-win-x64-Setup.exe` — 默认免管理员安装，内置离线 `SenseVoice-Small` 模型。
- **便携版（免安装）**：`HearParse-1.0.0-win-x64-portable.zip` — 解压后直接双击 `HearParse.exe`。
- **校验清单**：`SHA256SUMS.txt`

校验安装包完整性（在下载目录打开 PowerShell）：

```powershell
Get-FileHash .\HearParse-1.0.0-win-x64-Setup.exe -Algorithm SHA256
```

> **Windows 首次打开提示「Windows 已保护你的电脑」怎么办？**  
> `v1.0.0` 暂未购买商业代码签名证书，所以 Windows 会提示“未知发布者”。确认文件来自本官方发布页且 SHA-256 一致后，点击 **更多信息 → 仍要运行** 即可。

### 系统要求
- Windows 10 1809 及以上 / Windows 11（64 位）
- 建议 8 GB 及以上内存，安装后约占 480 MB 磁盘空间
- Microsoft Edge WebView2 Runtime（Windows 11 已自带）
- 任意扬声器/耳机 + 麦克风

## 隐私说明

- **会议内容默认零上传**：语音识别完全在本机离线运行，原始录音不保存为音频文件，转写文本与项目源码均保留在你的本地目录中。
- **可选匿名活跃统计（可一键关闭）**：正式版配置统计端点后，会在启动时异步发送每日最多 1 次的极简匿名心跳，仅用于统计装机量、活跃度与版本分布。上报内容仅包含本地随机生成的 `UUIDv4`、版本号、操作系统、架构及所选引擎/模型类型，**绝不收集 IP、硬件序列号、录音、转写文本、工作区路径、代码、姓名或 API Key**。你可在「设置 → AI 与偏好」中查看完整 JSON 示例、随时关闭统计或重置匿名 ID（未配置端点或断网时完全零联网，超时 3 秒静默跳过）。
- **可选云端识别**：设置中提供可选的 Gemini 识别，仅在你主动填写自己的密钥并切换时才会发送音频。
- **AI 分析归属**：需求分析由你自己接入的本机 AI CLI（`agy` / `claude` / `codex` / `gemini`）、自填 API（BYOK / 本机 Ollama）或桌面端助手完成；数据是否联网取决于你所选用的助手或接口。

## 后续计划

- **多平台**：macOS 与 Linux 客户端（规划中，可点击右上角 **Watch → Releases** 订阅发布通知）。
- **多场景**：在研发需求评审之外，逐步支持**面试辅助**、**法律咨询**等实时旁听与资料核对场景。

## 更新日志与联系反馈

- 完整版本记录见 [CHANGELOG.md](CHANGELOG.md)。
- **意见反馈邮箱（优先）**：`19824372747@163.com`
- **小红书**：马克杯温水（小红书号：`801139436`）
- **扫码交流**：访问产品官网页脚可扫码添加小红书或微信（张鱼小丸子），也可在 **Issues** 中提交反馈。

## 许可与声明

- 听析（HearParse）为**免费使用的专有闭源软件**，保留所有权利，详见 [LICENSE](LICENSE) 与 [NOTICE](NOTICE)。
- 安装包内使用的第三方开源组件与离线语音模型权重遵循各自上游协议，详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
