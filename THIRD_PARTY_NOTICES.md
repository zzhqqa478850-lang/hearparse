# Third-Party Notices（第三方开源组件与模型声明）

**听析 (HearParse)** 社区版核心源码采用 **GNU Affero General Public License v3.0（AGPL-3.0）** 开源（见 [LICENSE](LICENSE) 与 [LICENSING.md](LICENSING.md)）。  
桌面端二进制发行包内置或按需使用的第三方软件库与离线语音识别模型权重均保留其各自版权，并遵循其上游许可协议。运行时**不包含**任何 GPL / LGPL 依赖（Windows 系统托盘采用原生 Win32 `Shell_NotifyIconW` API 实现）。

---

## 1. 离线语音识别与端点检测模型权重

| 模型 | 分发方式 | 上游权重仓库 | 上游来源与协议 |
| --- | --- | --- | --- |
| **SenseVoice-Small**（int8 ONNX） | 默认内置于 Windows 完整安装包 | `csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09` | 源自 Alibaba FunAudioLLM / `FunAudioLLM/SenseVoice`（`FunASR Model License`，详见 `https://github.com/modelscope/FunASR/blob/main/MODEL_LICENSE`），经 `k2-fsa/sherpa-onnx` 导出为 ONNX |
| **Silero VAD**（ONNX） | 默认内置于 Windows 完整版与轻量版安装包 | `csukuangfj/vad`（`silero_vad.onnx`） | 源自 Silero Team / `snakers4/silero-vad`（**MIT License**，详见 `https://github.com/snakers4/silero-vad/blob/master/LICENSE`），经 `k2-fsa/sherpa-onnx` 托管分发 |
| **FireRedASR-AED-L**（ONNX） | 不随包内置，由用户在设置中按需自行下载 | `csukuangfj/sherpa-onnx-fire-red-asr-large-zh_en-2025-02-16` | 源自 `FireRedTeam/FireRedASR`，经 `k2-fsa/sherpa-onnx` 导出为 ONNX；请遵循上游模型许可协议 |

---

## 2. 运行时第三方库

| 组件 | 许可协议 | 用途 |
| --- | --- | --- |
| `sherpa-onnx` / `onnxruntime` | Apache-2.0 / MIT | 本地离线 ONNX 语音识别推理 |
| `PyAudioWPatch` | Apache-2.0 | Windows WASAPI 扬声器环回内录与麦克风采集 |
| `huggingface-hub` | Apache-2.0 | 按需下载可选离线模型权重 |
| `requests` | Apache-2.0 | HTTP 模型下载传输 |
| `hf-xet` | Apache-2.0 | Hugging Face 权重传输支持 |
| `FastAPI` | MIT | 本地 Web / API 服务框架 |
| `Pydantic` / `pydantic-core` / `annotated-types` | MIT | 数据校验与序列化 |
| `anyio` / `h11` | MIT | 异步 IO 与 HTTP/1.1 协议 |
| `sniffio` | MIT OR Apache-2.0 | 异步运行时探测 |
| `pythonnet` / `clr-loader` / `cffi` / `proxy-tools` / `bottle` | MIT | `pywebview` .NET / WebView2 桥接 |
| `filelock` / `PyYAML` | MIT | 文件锁与配置解析 |
| `Uvicorn` / `Starlette` / `websockets` | BSD-3-Clause | ASGI 本地服务与 WebSocket 实时推送 |
| `httpx` / `httpcore` / `idna` / `click` / `pycparser` / `fsspec` / `colorama` | BSD-3-Clause | HTTP 客户端与基础工具 |
| `NumPy` | BSD-3-Clause | 音频重采样与电平计算 |
| `pywebview` | BSD-3-Clause | 原生桌面窗口（Windows Edge WebView2） |
| `packaging` | Apache-2.0 OR BSD-2-Clause | 版本号解析 |
| `Python Runtime` / `typing-extensions` | PSF-2.0 | Python 3.12 运行时 |
| `certifi` | MPL-2.0（未修改） | CA 根证书包（原始源码见 `https://github.com/certifi/python-certifi`） |
| `tqdm` | MIT / MPL-2.0（未修改） | 下载进度条 |

---

## 3. 构建工具与系统组件（非本软件源代码）

- **PyInstaller**（GPLv2-or-later，附带特殊引导程序例外条款）：仅用于构建期打包；依其官方 Bootloader 特殊例外条款，使用 PyInstaller 打包生成的可执行文件可按任意协议分发。
- **Pillow**（MIT-CMU）：仅在构建期用于生成多尺寸 `.ico` / PNG 图标，不随桌面端运行时分发。
- **Inno Setup 6**：用于生成 Windows 安装程序（`HearParse-*-Setup.exe`）。
- **Microsoft Edge WebView2 Runtime**：由 Windows 操作系统提供（Windows 11 已自带）。

> 如任何上游组件或模型的协议文本或版权声明需要补充或更正，请通过官方发布页 Issues 联系我们处理。
