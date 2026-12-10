from __future__ import annotations

import io
import logging
import os
import re
import threading
import time
import wave
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

# Disable hf-xet BEFORE importing huggingface_hub to prevent 0MB download hangs on Windows/mirrors
os.environ["HF_HUB_DISABLE_XET"] = "1"

import numpy as np

from backend.paths import (
    get_bundled_models_dirs,
    get_hf_cache_dir,
    get_user_models_dir,
    is_frozen,
)

logger = logging.getLogger(__name__)

# Regex to strip any raw special metadata tokens like <|zh|><|NEUTRAL|> if present
SPECIAL_TOKEN_RE = re.compile(r"<\|[^|]+\|>")

SILERO_VAD_META: Dict[str, Any] = {
    "key": "silero_vad",
    "label": "Silero VAD",
    "repo_id": "csukuangfj/vad",
    "filename": "silero_vad.onnx",
    "allow_patterns": ["silero_vad.onnx"],
    "est_mb": 1.7,
}

LOCAL_MODELS: Dict[str, Dict[str, Any]] = {
    "sensevoice": {
        "label": "SenseVoice-Small",
        "repo_id": "csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09",
        "allow_patterns": ["model.int8.onnx", "tokens.txt"],
        "est_mb": 226.5,
    },
    "firered": {
        "label": "FireRedASR-AED-L",
        "repo_id": "csukuangfj/sherpa-onnx-fire-red-asr-large-zh_en-2025-02-16",
        "allow_patterns": ["encoder.int8.onnx", "decoder.int8.onnx", "tokens.txt"],
        "est_mb": 1658.5,
    },
}


def find_bundled_model_dir(model_key: str) -> Optional[Path]:
    """Returns a local pre-bundled/direct directory holding all required model files."""
    meta = LOCAL_MODELS.get(model_key)
    if not meta:
        return None
    req_files = meta["allow_patterns"]
    candidates = [d / model_key for d in get_bundled_models_dirs()]
    candidates.append(get_user_models_dir() / model_key)
    for d in candidates:
        if d.is_dir() and all((d / fname).is_file() and (d / fname).stat().st_size > 0 for fname in req_files):
            return d
    return None


def list_bundled_models() -> list[str]:
    return [k for k in LOCAL_MODELS if find_bundled_model_dir(k) is not None]


def find_silero_vad_model() -> Optional[Path]:
    """Locates a local `silero_vad.onnx` file (bundled, user models dir, or offline HF cache)."""
    fname = SILERO_VAD_META["filename"]
    candidates: List[Path] = []
    for d in get_bundled_models_dirs():
        candidates.append(d / "silero_vad" / fname)
        candidates.append(d / fname)
    candidates.append(get_user_models_dir() / "silero_vad" / fname)
    for fp in candidates:
        try:
            if fp.is_file() and fp.stat().st_size > 0:
                return fp
        except OSError:
            continue

    # Offline lookup inside HuggingFace hub cache (zero network I/O)
    try:
        from huggingface_hub import snapshot_download

        primary_cache = get_hf_cache_dir()
        cache_candidates = [primary_cache]
        legacy_cache = Path.home() / ".cache" / "huggingface" / "hub"
        if legacy_cache != primary_cache:
            cache_candidates.append(legacy_cache)
        for cdir in cache_candidates:
            if not cdir.exists():
                continue
            try:
                snap = snapshot_download(
                    repo_id=SILERO_VAD_META["repo_id"],
                    allow_patterns=SILERO_VAD_META["allow_patterns"],
                    cache_dir=str(cdir),
                    local_files_only=True,
                )
                fp = Path(snap) / fname
                if fp.is_file() and fp.stat().st_size > 0:
                    return fp
            except Exception:
                continue
    except Exception:
        pass
    return None


def ensure_silero_vad_model(use_hf_mirror: bool = True) -> Optional[Path]:
    """Best-effort download of `silero_vad.onnx` (~0.6 MB) when not bundled locally."""
    existing = find_silero_vad_model()
    if existing is not None:
        return existing
    try:
        from huggingface_hub import snapshot_download

        primary_cache = get_hf_cache_dir()
        if is_frozen():
            primary_cache.mkdir(parents=True, exist_ok=True)
        endpoint = "https://hf-mirror.com" if use_hf_mirror else None
        snap = snapshot_download(
            repo_id=SILERO_VAD_META["repo_id"],
            allow_patterns=SILERO_VAD_META["allow_patterns"],
            cache_dir=str(primary_cache),
            endpoint=endpoint,
        )
        fp = Path(snap) / SILERO_VAD_META["filename"]
        if fp.is_file() and fp.stat().st_size > 0:
            return fp
    except Exception as exc:
        logger.info("Silero VAD model auto-fetch skipped (%s); RMS energy fallback remains active.", exc)
    return None


def _calc_repo_downloaded_mb(repo_id: str, cache_dir: Optional[Path] = None) -> float:
    hf_cache = cache_dir if cache_dir is not None else get_hf_cache_dir()
    repo_root = hf_cache / ("models--" + repo_id.replace("/", "--"))
    by_key: Dict[str, tuple[float, int]] = {}

    # Check both blobs/ (in-progress downloads) and snapshots/ (completed files on Windows)
    for sub in ("blobs", "snapshots"):
        d = repo_root / sub
        if not d.exists():
            continue
        for f in d.rglob("*"):
            try:
                if not f.is_file():
                    continue
                st = f.stat()
                if sub == "snapshots":
                    key = f"snap:{f.name}"
                    prio = 1e18
                else:
                    key = f"blob:{f.name.split('.')[0]}"
                    prio = 1e17 if not f.name.endswith(".incomplete") else st.st_mtime
                prev = by_key.get(key)
                if prev is None or prio > prev[0]:
                    by_key[key] = (prio, st.st_size)
            except OSError:
                pass

    # Avoid double-counting if both snapshots and blobs have the completed file
    snap_sum = sum(sz for k, (_, sz) in by_key.items() if k.startswith("snap:"))
    blob_sum = sum(sz for k, (_, sz) in by_key.items() if k.startswith("blob:"))
    return max(snap_sum, blob_sum) / (1024 * 1024)


class ASREngine:
    """Speech-to-text engine powered by local sherpa-onnx (SenseVoice-Small / FireRedASR) and optional Gemini API."""

    def __init__(self, on_status_change: Optional[Callable[[Dict[str, Any]], None]] = None) -> None:
        self._lock = threading.Lock()
        self._recognizer: Any = None
        self._loaded_model_key: str = ""
        self.on_status_change = on_status_change
        self.engine: str = "sherpa-onnx"  # sherpa-onnx | gemini
        self.local_model: str = "sensevoice"  # sensevoice | firered
        self.use_hf_mirror: bool = True
        self.status: str = "idle"  # idle | loading | ready | error
        self._model_source: str = "bundled" if find_bundled_model_dir("sensevoice") else "remote"
        self.status_message: str = (
            "就绪（已内置 SenseVoice-Small 离线模型，开始收听即刻加载）"
            if self._model_source == "bundled"
            else "就绪（SenseVoice-Small 本地极速引擎，开始收听时自动加载）"
        )
        self.download_percent: float = 0.0
        self.downloaded_mb: float = 0.0
        self.total_mb: float = 0.0
        self.speed_mb_s: float = 0.0

    def _emit_status(self) -> None:
        if self.on_status_change:
            try:
                self.on_status_change(self.get_status())
            except Exception:
                pass

    def configure(
        self,
        engine: str = "sherpa-onnx",
        local_model: str = "sensevoice",
        use_hf_mirror: bool = True,
    ) -> None:
        # Gracefully migrate legacy engine/model values
        if engine not in ("sherpa-onnx", "gemini"):
            engine = "sherpa-onnx"
        if local_model not in LOCAL_MODELS:
            local_model = "sensevoice"

        with self._lock:
            changed = (
                engine != self.engine
                or local_model != self.local_model
                or use_hf_mirror != self.use_hf_mirror
            )
            self.engine = engine
            self.local_model = local_model
            self.use_hf_mirror = use_hf_mirror
            label = LOCAL_MODELS[local_model]["label"]
            if changed and engine == "sherpa-onnx" and local_model != self._loaded_model_key:
                self._recognizer = None
                self._loaded_model_key = ""
                self.status = "idle"
                self.download_percent = 0.0
                self.downloaded_mb = 0.0
                self.total_mb = 0.0
                self.speed_mb_s = 0.0
                if find_bundled_model_dir(local_model):
                    self._model_source = "bundled"
                    self.status_message = f"已切换到内置离线模型 {label}（开始收听即刻加载）"
                else:
                    self._model_source = "remote"
                    self.status_message = f"已切换到本地模型 {label}（开始收听时自动加载）"
            elif engine == "gemini":
                self.download_percent = 0.0
                if os.environ.get("GEMINI_API_KEY"):
                    self.status = "ready"
                    self.status_message = "已切换到 Gemini 云端语音识别（免下载模型）"
                else:
                    self.status = "error"
                    self.status_message = "未检测到 GEMINI_API_KEY 环境变量，请切回本地模式或配置 Key"
        self._emit_status()

    def get_status(self) -> Dict[str, Any]:
        return {
            "engine": self.engine,
            "local_model": self.local_model,
            "use_hf_mirror": self.use_hf_mirror,
            "loaded_device": "ONNX 多线程引擎" if self._recognizer is not None else "",
            "status": self.status,
            "message": self.status_message,
            "download_percent": round(self.download_percent, 1),
            "downloaded_mb": round(self.downloaded_mb, 1),
            "total_mb": round(self.total_mb, 1),
            "speed_mb_s": round(self.speed_mb_s, 2),
            "model_source": self._model_source,
            "bundled_models": list_bundled_models(),
            "gemini_available": bool(os.environ.get("GEMINI_API_KEY")),
        }

    def _download_model_dir(self, model_key: str) -> Path:
        meta = LOCAL_MODELS[model_key]
        repo_id = meta["repo_id"]
        est_total_mb = float(meta["est_mb"])
        label = meta["label"]
        endpoint = "https://hf-mirror.com" if self.use_hf_mirror else None

        # Priority 1: Pre-bundled offline model shipped inside the desktop app (zero network)
        bundled_path = find_bundled_model_dir(model_key)
        if bundled_path is not None:
            self._model_source = "bundled"
            self.download_percent = 100.0
            self.downloaded_mb = est_total_mb
            self.total_mb = est_total_mb
            self.status = "loading"
            self.status_message = f"正在加载内置离线模型 {label}..."
            self._emit_status()
            return bundled_path

        from huggingface_hub import snapshot_download

        primary_cache = get_hf_cache_dir()
        cache_candidates = [primary_cache]
        legacy_cache = Path.home() / ".cache" / "huggingface" / "hub"
        if legacy_cache != primary_cache:
            cache_candidates.append(legacy_cache)

        # Priority 2: Already-cached local HuggingFace snapshot with zero network wait
        for cdir in cache_candidates:
            if not cdir.exists():
                continue
            try:
                cached_dir = snapshot_download(
                    repo_id=repo_id,
                    allow_patterns=meta["allow_patterns"],
                    cache_dir=str(cdir),
                    local_files_only=True,
                )
                cached_path = Path(cached_dir)
                if all((cached_path / fname).exists() for fname in meta["allow_patterns"]):
                    self._model_source = "cached"
                    self.download_percent = 100.0
                    self.downloaded_mb = est_total_mb
                    self.total_mb = est_total_mb
                    self.status = "loading"
                    self.status_message = f"正在从本地缓存加载 {label}..."
                    self._emit_status()
                    return cached_path
            except Exception:
                pass

        # Priority 3: On-demand download (e.g. optional FireRed model) into user data dir when frozen
        if is_frozen():
            primary_cache.mkdir(parents=True, exist_ok=True)
        self._model_source = "cached"
        self.total_mb = est_total_mb
        self.downloaded_mb = _calc_repo_downloaded_mb(repo_id, primary_cache)
        self.download_percent = min(99.0, (self.downloaded_mb / est_total_mb) * 100.0) if est_total_mb > 0 else 0.0
        self.speed_mb_s = 0.0
        self.status = "loading"
        self.status_message = f"正在检查/下载 {label}（{self.downloaded_mb:.1f} / {est_total_mb:.0f} MB）..."
        self._emit_status()

        stop_mon = threading.Event()

        def _monitor() -> None:
            prev_mb = _calc_repo_downloaded_mb(repo_id, primary_cache)
            prev_ts = time.time()
            while not stop_mon.wait(0.8):
                cur_mb = _calc_repo_downloaded_mb(repo_id, primary_cache)
                now = time.time()
                dt = max(0.1, now - prev_ts)
                speed = max(0.0, (cur_mb - prev_mb) / dt)
                self.downloaded_mb = cur_mb
                self.speed_mb_s = speed
                self.download_percent = min(99.0, (cur_mb / est_total_mb) * 100.0) if est_total_mb > 0 else 0.0
                speed_txt = f" · {speed:.1f} MB/s" if speed > 0.05 else " · 连接中..."
                self.status_message = (
                    f"正在下载 {label}：{cur_mb:.1f} / {est_total_mb:.0f} MB "
                    f"({self.download_percent:.0f}%){speed_txt}"
                )
                self._emit_status()
                prev_mb = cur_mb
                prev_ts = now

        mon_thread = threading.Thread(target=_monitor, daemon=True, name="hf-download-monitor")
        mon_thread.start()
        try:
            local_dir = snapshot_download(
                repo_id=repo_id,
                endpoint=endpoint,
                cache_dir=str(primary_cache),
                allow_patterns=meta["allow_patterns"],
            )
            self.download_percent = 100.0
            self.downloaded_mb = est_total_mb
            self.status_message = f"{label} 权重已就绪，正在初始化推理引擎..."
            self._emit_status()
            return Path(local_dir)
        finally:
            stop_mon.set()
            mon_thread.join(timeout=1.5)

    def ensure_loaded(self) -> None:
        if self.engine == "gemini":
            if not os.environ.get("GEMINI_API_KEY"):
                raise RuntimeError("未检测到 GEMINI_API_KEY，无法使用 Gemini 识别")
            self.status = "ready"
            self.status_message = "Gemini 云端语音识别就绪"
            self._emit_status()
            return

        with self._lock:
            if self._recognizer is not None and self._loaded_model_key == self.local_model:
                return

            model_dir = self._download_model_dir(self.local_model)
            label = LOCAL_MODELS[self.local_model]["label"]
            num_threads = min(8, max(2, (os.cpu_count() or 4) // 2))

            import sherpa_onnx

            if self.local_model == "sensevoice":
                recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                    model=str(model_dir / "model.int8.onnx"),
                    tokens=str(model_dir / "tokens.txt"),
                    num_threads=num_threads,
                    language="",  # auto-detect zh/en/yue/ja/ko
                    use_itn=True,
                    provider="cpu",
                    debug=False,
                )
            elif self.local_model == "firered":
                recognizer = sherpa_onnx.OfflineRecognizer.from_fire_red_asr(
                    encoder=str(model_dir / "encoder.int8.onnx"),
                    decoder=str(model_dir / "decoder.int8.onnx"),
                    tokens=str(model_dir / "tokens.txt"),
                    num_threads=num_threads,
                    decoding_method="greedy_search",
                    provider="cpu",
                    debug=False,
                )
            else:
                raise ValueError(f"不支持的本地模型: {self.local_model}")

            self._recognizer = recognizer
            self._loaded_model_key = self.local_model
            self.status = "ready"
            self.status_message = f"本地 {label} 已就绪 [sherpa-onnx · {num_threads}线程极速]"
            self._emit_status()

    def transcribe(self, audio_16k: np.ndarray, hotwords: Optional[List[str]] = None) -> str:
        if len(audio_16k) < 4000:
            return ""

        self.ensure_loaded()

        if self.engine == "gemini":
            return self._transcribe_gemini(audio_16k, hotwords=hotwords)

        with self._lock:
            recognizer = self._recognizer
        if recognizer is None:
            return ""

        samples = np.ascontiguousarray(audio_16k, dtype=np.float32)
        stream = recognizer.create_stream()
        stream.accept_waveform(16000, samples)
        recognizer.decode_stream(stream)
        raw_text = (stream.result.text or "").strip()
        cleaned = SPECIAL_TOKEN_RE.sub("", raw_text).strip()
        # Filter out trivial 1-character punctuation/noise artifacts
        stripped_punct = cleaned.strip("，。！？、,.!? ")
        if len(stripped_punct) <= 1 and stripped_punct not in ("好", "对", "行", "是", "嗯"):
            return ""
        return cleaned

    def _transcribe_gemini(self, audio_16k: np.ndarray, hotwords: Optional[List[str]] = None) -> str:
        import google.generativeai as genai

        api_key = os.environ.get("GEMINI_API_KEY", "")
        if not api_key:
            return ""
        genai.configure(api_key=api_key)

        pcm = np.clip(audio_16k * 32767.0, -32768, 32767).astype(np.int16)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(pcm.tobytes())

        prompt = (
            "请将这段会议语音准确转写为简体中文（保留英文技术术语）。"
            "只输出转写文本本身，不要添加任何说明或标点以外的修饰；"
            "如果只是噪声或无有效人声，直接输出空字符串。"
        )
        terms = [str(t).strip() for t in (hotwords or []) if str(t).strip()][:30]
        if terms:
            prompt += f"\n常见项目术语/人名（出现近音词时优先采用）：{'、'.join(terms)}"

        model = genai.GenerativeModel("gemini-2.0-flash")
        resp = model.generate_content(
            [
                prompt,
                {"mime_type": "audio/wav", "data": buf.getvalue()},
            ]
        )
        return (resp.text or "").strip()
