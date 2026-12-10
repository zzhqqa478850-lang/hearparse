# 贡献指南（Contributing to HearParse）

欢迎向 **听析（HearParse）** 反馈问题、完善文档或提交 Pull Request！

## 1. 仓库结构与扩展边界

```text
hearparse/
├── backend/                # FastAPI 本地服务、WASAPI 双路采集、离线 ASR、只读工作区工具与双引擎 AI
│   └── extensions/         # Open-Core 轻量扩展接口（ScenarioPack / Exporter / AIProvider）与可选 ee 加载钩子
├── desktop/                # Edge WebView2 桌面端外壳与纯 Win32 原生托盘（无 GPL/LGPL 依赖）
├── frontend/               # 单文件桌面端交互界面（index.html）
├── installer/              # PyInstaller 打包配置与 Inno Setup 6 安装脚本
├── scripts/                # 图标生成、模型暂存、Windows 构建与版本清单更新脚本
├── website/                # 静态产品官网（零框架依赖，部署于 GitHub Pages）
└── docs/                   # 公开说明文档模板
```

- 核心代码遵循 **`AGPL-3.0`**，详见 [LICENSE](LICENSE) 与 [LICENSING.md](LICENSING.md)。
- 未来商业/企业级扩展（`ee/`）通过 `backend/extensions/` 的注册机制挂载，不包含在本公开仓库中。
- 请勿在运行时依赖中引入未经过兼容性审查的专有库；如需新增 Python 依赖，请在 PR 中同步说明协议并更新 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 2. 本地开发环境（Windows 10 / 11 · Python 3.12）

```powershell
# 克隆仓库
git clone https://github.com/zzhqqa478850-lang/hearparse.git
cd hearparse

# 安装运行依赖并启动浏览器模式（默认 http://127.0.0.1:8765）
python -m pip install -r requirements.txt
python -m backend.server

# 或安装桌面端依赖并启动原生 WebView2 窗口 + 系统托盘
python -m pip install -r requirements-desktop.txt
python -m desktop.main
```

### 构建 Windows 安装包（可选）

需安装 [Inno Setup 6](https://jrsoftware.org/isinfo.php)：

```powershell
# 完整离线版（首次运行会自动下载并缓存量化版 SenseVoice-Small ~226 MB）
powershell -ExecutionPolicy Bypass -File scripts/build_windows.ps1

# 轻量版（跳过离线模型打包）
powershell -ExecutionPolicy Bypass -File scripts/build_windows.ps1 -Lite -SkipZip
```

## 3. 提交 Pull Request 前的检查

1. **小步提交**：每个 PR 尽量聚焦单一 Bug 修复或小功能；若计划做大范围重构（例如拆分前端或新增平台录音后端），建议先开 [Issue](https://github.com/zzhqqa478850-lang/hearparse/issues) 讨论设计方案。
2. **保护只读边界**：涉及 `backend/workspace_tools.py` 或 AI 接入的改动，必须保持对用户业务源码**严格只读**，写操作限定于 `<workspace>/.meeting-copilot/`。
3. **无隐私与密钥残留**：切勿提交 `data/`、`.env`、API Key、真实会议转写文本或包含个人用户名的本机路径。
4. **保持 BOM 编码**：Windows 下的 `installer/hearparse.iss` 与 `scripts/build_windows.ps1` 请保留 UTF-8 BOM，避免 Inno Setup / PowerShell 5.1 中文乱码。
5. **签署 CLA**：合并外部 PR 前需阅读并勾选 [CLA.md](CLA.md) 确认项。

## 4. 行为准则与安全反馈

- 参与讨论请遵守 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
- 发现安全漏洞请**不要**公开发布到 Issues，请按 [SECURITY.md](SECURITY.md) 指引私下发邮件至 `19824372747@163.com`。
