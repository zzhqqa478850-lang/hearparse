# 更新日志（Changelog）

本项目版本遵循 [Semantic Versioning](https://semver.org/) 规范。

## [1.3.0] - 2026-12-16

### 新增
- **多仓库联合只读索引（Multi-Repo Joint Context）**：引入主从工作区模型（`workspace_linked_repos` 复用主仓路径归一化口径并防主仓自引用、重复路径、非法字符及重名别名），所有关联只读仓保持**零文件写入**，其增量索引统一持久化在主工作区 `.meeting-copilot/linked_indexes/` 下；支持 `[alias]/path:line` 跨仓路径规范、`repo="*"` 跨仓检索与严格白名单沙箱（非法别名、停用仓、越界路径与符号链接逃逸一律 HTTP 403）；动态按规模分配 Index Summary 字符预算（≤ 12,000 字符）并跨仓加权融合深度自动热词（上限 50 条，受主仓屏蔽表统一控制）；前端设置页新增轻量关联仓列表，实时卡片、审定台芯片与代码预览抽屉同步叠加仓库前缀徽标并支持一键跳转对应仓库本地 IDE。
- **跨会议轻量历史记忆账本与防幻觉预警**：新增纯 JSON 规则提炼的 `backend/memory_ledger.py`（零向量库、零 Embedding、零额外模型调用），自动从最近 15 场历史归档增量同步已拍板需求与已否决方案至 `.meeting-copilot/memory_ledger.json`，归档与删除归档均实时同步账本；会前按中文二元组、技术标识符、模块名与源码路径词干加权召回 Top 15 条历史结论（≤ 2,000 字符）注入 Fast / Slow / CLI 通道；`normalize_and_merge_analysis` 对模型输出的 `history_ref.archive_id` 执行权威白名单校验与真实日期/标题回填，自动拦截历史引用幻觉；前端冲突卡片叠加「推翻往期拍板 / 否决方案重提」语义微标与只读原结论回溯弹窗。
- **连续录制时间戳证据链（`offset_sec`）**：结合 `session.json` 持久化累计录制时长 `recorded_duration_sec` 计算相对录制偏移，暂停/恢复或重启续录均连续递增不归零；实时转写流、分析卡片、审定台与 `PRD_draft.md` 统一渲染 `#编号 · mm:ss` 可点击锚点并平滑跳转定位；模拟发言与 v1.2 旧档（`offset_sec` 为 `null`/缺省）无损降级为原 `#编号`，不显示伪造 `00:00`。
- **本地只读 MCP Server 与 `hearparse-mcp.exe` 伴生桥接**：新增零重依赖 `backend/mcp_server.py`（挂载标准 Streamable HTTP `POST /mcp`）及 `console=True` 控制台伴生程序 `hearparse-mcp.exe`（强制 UTF-8 管道、零非协议 stdout 日志、自动读取 `runtime.json` 发现动态端口、stdin EOF 即刻退出、主程序未运行时返回清晰 JSON-RPC 提示），暴露 5 个只读 MCP Tool（`hearparse_get_context`、`hearparse_get_prd`、`hearparse_list_items`、`hearparse_get_transcript`、`hearparse_search_history`，完整透传关联仓、`[alias]/path:line`、`history_ref` 与 `offset_sec`）及 5 个只读 Resource；内置本地回环限制、`Host`/`Origin` 防 DNS Rebinding 校验、`mcp_enabled` 开关与可选 Bearer Token 鉴权。
- **本机 AI 客户端一键 MCP 接入与高级手动配置**：新增 `backend/mcp_installer.py` 与 `/api/mcp/clients` 系列管理接口，自动扫描本机已安装的 6 类客户端（Antigravity、DeepSeek Harness、Cursor、Windsurf、Claude Desktop、Claude Code），支持一键无损写入/切换传输/移除接入与打开配置目录定位；打包态默认优先写 Stdio（`hearparse-mcp.exe`，自动适配动态端口与 Token），支持切换 Streamable HTTP，写入前自动备份 `*.hearparse.bak` 并原子替换，遇到损坏 JSON 拒绝强写；针对 DeepSeek Harness `cordis.patch.yml` 采用起止注释标记块无损追加/移除，保留原有注释、`!!js` 表达式与其他插件；手动复制区（通用 JSON / Antigravity `serverUrl` / DeepSeek Harness YAML / Claude Code 命令 / 明文参数卡）收纳至折叠区，并在会后 PRD 审定台工具栏新增「复制为 AI 研发上下文」按钮，服务网页版及无 MCP 客户端。
- **匿名统计 UI 按需极简收敛**：未配置统计端点（离线版）时设置页自动隐藏统计区域；配置端点后以底部极简小字行呈现开关、重置 ID 与折叠报文示例。
- **GitHub Actions 自动化 CI 质量门禁**：新增 `.github/workflows/ci.yml`、`scripts/check_frontend_modules.mjs` 与 `scripts/check_spec_consistency.py`，在无声卡/无 GUI 环境下自动执行全量 `pytest`、原生 ES Modules 无环 DAG 静态检查、PyInstaller Spec / Inno Setup / VERSION 一致性校验及公开仓脱敏干跑检查。

## [1.2.0] - 2026-12-12

### 新增
- **前端原生 ES Modules 模块化架构与核心 `pytest` 测试基线**：将原单文件 `frontend/index.html` 零构建拆分为 `frontend/css/`（`base.css`、`components.css`、`layout.css`）与 `frontend/js/`（9 个单向无环 ES 模块），服务端显式注册 Windows MIME 类型并启用防缓存静态分发；同步建立 `pytest` + `pytest-asyncio` 自动化测试基线（覆盖路径安全、合并逻辑、增量索引、双通道并发、审定台接口与 IDE 启动器）。
- **持久化增量代码索引（`repo_index.json`）**：新增 `backend/repo_indexer.py`，在 `.meeting-copilot/repo_index.json` 中按文件 `(mtime_ns, size)` 持久化缓存增量索引，严格遵循 `.gitignore` 与敏感文件屏蔽规则，自动提取 Python / TypeScript / JavaScript / Go / Java / Kotlin / SQL / Prisma / Proto / GraphQL 等语言的核心类、方法、路由接口与数据表符号；500+ 文件仓库二次增量刷新可在 1 秒内完成，支持在设置中查看索引规模并一键重建。
- **深度自动热词提取与按词屏蔽**：基于增量索引的符号频次与结构权重自动提炼领域类名、核心路由、表名及接口术语作为项目热词，支持在「设置 → 项目工作区」中一键点击 `×` 屏蔽误提取词条或折叠恢复已屏蔽词。
- **Fast-Slow 双通道异步分析引擎**：API 直连模式下新增双通道流水线——快通道（关闭 Tools、默认复用主模型并支持在高级折叠区配置轻量模型）在 2～4 秒内先推初步预警卡片并标示「快检中…」；慢通道后台并行深度核查真实源码与精确行号，按快检卡片 ID 精准升级为已核验结论。内建 `turn_id` 过时慢任务取消、推理模型 `temperature` 容错、慢任务异常/停录状态收口与用户编辑保护；CLI 模式自动走单段深度核查并显示「CLI 深度核查中」状态提示。
- **会后交互式 PRD 审定台**：新增宽屏两栏审定台（左侧审定卡片清单 + 右侧实时所见即所得 PRD 预览），支持从停录弹窗主按钮或顶栏随时切换（从窄屏伴随态切入时自动退出窄屏并取消置顶）；支持会议摘要编辑、需求归属人快捷切换（`归我 / 他人 / 待认领`）、追问一键转「已明确需求」或「已否决方案」（已转化追问自动从 PRD 待确认清单去重）、行内编辑（编辑期间不受后台分析推送重绘打断）、二次确认防误删（带 `deleted_fingerprints` 防 AI 复活机制，归档或开新会时自动重置）及单条结论一键复制发群。
- **一键跳转本地 IDE 精确行号**：新增 `backend/ide_launcher.py` 与 `POST /api/workspace/open-in-ide`，严格限制仅允许打开当前工作区内合法文件（越界路径与符号链接逃逸返回 HTTP 403）；Windows 端优先直调编辑器原生 `.exe`（规避 `cmd.exe` 对空格与中文路径的引号问题），支持自动检测 VS Code / Cursor / Windsurf / PyCharm / IntelliJ IDEA、协议兜底及自定义命令模板；源码标签升级为「预览 + 跳转 IDE」双动作，代码预览抽屉同步新增「在 IDE 中打开」按钮。

## [1.1.0] - 2026-12-10

### 新增
- **离线 `Silero VAD` 语音端点检测**：集成基于 `sherpa-onnx` 的轻量 ONNX 版 `Silero VAD`（`1.72 MB`，完整版与轻量版均默认内置），双通道独立状态、单段最长放宽至 `12s`，并对 Windows WASAPI 环回静音回调暂停做补零推进；缺失模型时自动无感降级回 RMS 能量门限。
- **项目级热词 / 术语表**：在「设置 → 项目工作区」新增自定义热词配置（按工作区路径映射保存于本机用户目录 `config.json`，不向业务仓库写入额外文件），打开工作区时自动扫描非通用顶级目录名与 `README` 标题作为候选词，并注入 AI 分析 Prompt（CLI 续聊途中修改热词时下一轮自动补发更新块；Gemini 云端识别同步支持）。
- **轻量 Repo Map 内存缓存**：切换工作区后在后台静默构建紧凑项目结构摘要（广度优先目录树 + 关键配置 / 入口 / 路由接口 / 数据模型索引，上限 3600 字符、TTL 5 分钟），支持在设置中手动刷新；CLI 首轮与 API 模式直接附带以减少盲目扫目录延迟，CLI 续聊不重复塞入。
- **PRD 共识结构补全「已否决方案」与溯源**：`analysis.json` 新增 `rejected_decisions[]`（含方案、否决原因、原话编号），`confirmed_requirements[]` 新增 `related_files` 与 `source_entry_ids`；同步统一 `PRD_draft.md` 与兜底导出模板，并在主界面右栏「已明确需求」下方新增默认折叠的「已否决方案」紧凑分组及 `#ID` 原话跳转标签。
- **窄屏贴边伴随模式与窗口置顶**：新增 `< 480px` 响应式与顶栏手动切换的贴边伴随模式（`追问 / 冲突 / 需求 / 语音` 单栏 Tab + 顶部精简控制条，收到新 P0 追问或高危/新增冲突时 Tab 高亮提示）；Windows 桌面端支持 DPI 适配贴靠屏幕右边缘满高（临时放宽最小宽至 `340px` 并记忆还原 `RestoreBounds`）及独立窗口置顶开关（托盘/热键唤醒后保持置顶状态）。
- **应用内只读源码预览抽屉**：新增受控 `GET /api/workspace/file` 接口（复用路径越界与二进制防护，扩展屏蔽 `.pem` / `.key` / `.npmrc` / `id_rsa` 等敏感文件，支持 `:行号` 与 `#L行号` 居中高亮与 140 行分页）；点击中栏/右栏任意文件名标签即可就地查看源码并复制路径或片段。
- **轻量异步版本更新提醒**：启动 2.5 秒后静默检查 GitHub Releases 最新正式版本（4 秒超时、6 小时缓存、失败静默忽略、链接前缀校验），有新版本时在顶栏低调提示并支持持久化“忽略此版本”。
- **真机回归清单**：新增 [docs/V1_1_REGRESSION_CHECKLIST.md](docs/V1_1_REGRESSION_CHECKLIST.md)，覆盖多会议软件双路采集、蓝牙 A2DP/HFP 通道、Silero VAD、伴随模式 DPI 与 `LICENSE` 校验。

### 优化与修复
- **轻量意图降噪守门**：在 `3 条 / 25 秒` 自动分析触发规则前过滤纯语气词、寒暄与试麦短句（如“嗯嗯”“好的”“能听到吗”），发言仍正常落盘上屏；刻意保留拍板、否决、认领与技术信号短句，避免漏记决策。
- **右栏冲突区零报警自动折叠**：代码冲突数为 `0` 时折叠为单行紧凑绿条，将主要高度让给「已明确需求」；检测到新冲突时立即展开标红并脉冲提示。
- **状态文案与引导细节**：待机态顶栏由 `分析 已离线` 调整为 `分析 待命`（仅在异常断连或 runner 报错时显示 `已离线`）；工作区与 AI 就绪后左栏空态自动收起重复操作按钮；修复 PRD 预览抽屉中 `_斜体_` 显示为字面下划线的问题（单遍正则保护行内代码下划线）；切换工作区时自动重置「已否决方案」为折叠态。
- **Win11 无边框集成标题栏**：桌面端采用统一单行集成标题栏、Win11 圆角与 8 向边缘拖拽缩放。
- **协议与第三方声明同步**：构建脚本确保安装包与便携包内 `LICENSE` 与仓库根目录 `AGPL-3.0` 一致，并在 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 补充 `Silero VAD`（MIT License）声明。

## [1.0.0] - 2026-12-08

### 新增
- **Windows 原生桌面端（`HearParse.exe`）**：基于 Edge WebView2 与纯 Windows 原生系统托盘，支持关闭窗口最小化到托盘、单实例唤醒、自动端口顺延（默认 `8765`）与独立用户数据目录（`%LOCALAPPDATA%\HearParse`）。
- **开箱即用全离线语音识别**：安装版（`HearParse-1.0.0-win-x64-Setup.exe`）与便携版（`HearParse-1.0.0-win-x64-portable.zip`）均内置量化版 `SenseVoice-Small`（~226 MB），断网可直接转写；另支持在设置中按需下载高精度 `FireRedASR-AED-L`。
- **双路免机器人内录**：基于 Windows WASAPI 同时采集系统扬声器（对方）与本地麦克风（我），无需安装虚拟声卡或拉机器人入会。
- **零 Python AI 助手接入**：随附控制台等待工具 `hearparse-wait.exe` 与工作区 `.meeting-copilot/` 文件协议，默认只读业务源码，可直接配合 Antigravity、Claude Code、Codex、Cursor 等助手实时查代码、列待追问问题、标出代码冲突并导出 `docs/` PRD。
- **桌面端交互体验**：纯黑双路实时声纹示波器（收听 6 秒后自动收进顶部黑色灵动岛胶囊，上蓝下绿双路律动）、对话气泡式实时转写流、自定义毛玻璃角色选择器、可展开代码冲突卡片、按「归我 / 他人 / 待认领」分类的需求清单。
- **产品下载官网**：支持自动识别访客系统、一键复制 SHA-256 校验值与 PowerShell 校验命令、Windows SmartScreen 首次运行指引，以及自动读取 GitHub Releases 最新版本。
