# 更新日志（Changelog）

本项目版本遵循 [Semantic Versioning](https://semver.org/) 规范。

## [1.0.0] - 2026-12-08

### 新增
- **Windows 原生桌面端（`HearParse.exe`）**：基于 Edge WebView2 与纯 Windows 原生系统托盘，支持关闭窗口最小化到托盘、单实例唤醒、自动端口顺延（默认 `8765`）与独立用户数据目录（`%LOCALAPPDATA%\HearParse`）。
- **开箱即用全离线语音识别**：安装版（`HearParse-1.0.0-win-x64-Setup.exe`）与便携版（`HearParse-1.0.0-win-x64-portable.zip`）均内置量化版 `SenseVoice-Small`（~226 MB），断网可直接转写；另支持在设置中按需下载高精度 `FireRedASR-AED-L`。
- **双路免机器人内录**：基于 Windows WASAPI 同时采集系统扬声器（对方）与本地麦克风（我），无需安装虚拟声卡或拉机器人入会。
- **零 Python AI 助手接入**：随附控制台等待工具 `hearparse-wait.exe` 与工作区 `.meeting-copilot/` 文件协议，默认只读业务源码，可直接配合 Antigravity、Claude Code、Codex、Cursor 等助手实时查代码、列待追问问题、标出代码冲突并导出 `docs/` PRD。
- **桌面端交互体验**：纯黑双路实时声纹示波器（收听 6 秒后自动收进顶部黑色灵动岛胶囊，上蓝下绿双路律动）、对话气泡式实时转写流、自定义毛玻璃角色选择器、可展开代码冲突卡片、按「归我 / 他人 / 待认领」分类的需求清单。
- **产品下载官网**：支持自动识别访客系统、一键复制 SHA-256 校验值与 PowerShell 校验命令、Windows SmartScreen 首次运行指引，以及自动读取 GitHub Releases 最新版本。
