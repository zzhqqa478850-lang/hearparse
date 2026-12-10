# `backend/extensions/`

本目录定义 **听析（HearParse）Open-Core 扩展契约**，用于把未来可选或商业扩展（如私有 `ee/` 目录）与 `AGPL-3.0` 核心链路物理隔离：

| 接口 | 用途 | 社区版内置能力 | 未来可选 `ee/` 扩展方向 |
| --- | --- | --- | --- |
| `ScenarioPack` | 垂直会议/通话场景包 | 研发需求评审 | 面试辅助、法律咨询、销售复盘 |
| `Exporter` | 结果导出与外部同步 | 本地 Markdown（`docs/`） | 飞书文档、钉钉文档、Notion、Jira / Linear |
| `AIProvider` | 分析后端 / 网关适配 | 本机 CLI 托管、BYOK API、Ollama | 托管模型网关、配额与团队路由 |

## 挂载约定

当仓库根目录存在可选 `ee/` 包并导出 `register(registry, ctx)` 函数时，`backend/server.py` 在启动阶段会自动调用该函数完成注册（纯社区版构建中无 `ee/` 目录，启动时静默跳过，零额外开销）。

```python
# ee/__init__.py（位于私有扩展目录，受独立商业许可约束）
def register(registry, ctx):
    # registry.register_scenario(...)
    # registry.register_exporter(...)
    # registry.register_ai_provider(...)
    pass
```

详见根目录 [LICENSING.md](../../LICENSING.md)。
