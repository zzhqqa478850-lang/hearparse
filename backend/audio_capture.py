from __future__ import annotations

import abc
import logging
import math
import queue
import sys
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

import numpy as np

logger = logging.getLogger(__name__)

TARGET_SAMPLE_RATE = 16000
SILERO_WINDOW_SAMPLES = 512  # 32 ms @ 16 kHz


class _SileroChannelVad:
    """Dedicated per-channel stateful Silero VAD wrapper built on `sherpa-onnx`.

    Loopback and microphone streams MUST each instantiate their own wrapper so
    recurrent hidden states never bleed across speakers.
    """

    def __init__(self, model_path: Path, *, is_mic: bool) -> None:
        import sherpa_onnx

        # Loopback is clean digital audio (often scaled down by volume); mic carries room noise
        silero_cfg = sherpa_onnx.SileroVadModelConfig(
            model=str(model_path),
            threshold=0.52 if is_mic else 0.38,
            min_silence_duration=0.70 if is_mic else 0.65,
            min_speech_duration=0.28 if is_mic else 0.25,
            window_size=SILERO_WINDOW_SAMPLES,
            max_speech_duration=12.0,
        )
        vad_cfg = sherpa_onnx.VadModelConfig(
            silero_vad=silero_cfg,
            sample_rate=TARGET_SAMPLE_RATE,
            num_threads=1,
            provider="cpu",
            debug=False,
        )
        self._vad = sherpa_onnx.VoiceActivityDetector(vad_cfg, buffer_size_in_seconds=30.0)
        self._pending = np.empty(0, dtype=np.float32)

    def accept(self, samples_16k: np.ndarray) -> List[np.ndarray]:
        if len(samples_16k) == 0:
            return []
        chunk = np.asarray(samples_16k, dtype=np.float32).reshape(-1)
        buf = np.concatenate((self._pending, chunk)) if len(self._pending) else chunk
        offset = 0
        total = len(buf)
        while offset + SILERO_WINDOW_SAMPLES <= total:
            frame = np.ascontiguousarray(buf[offset : offset + SILERO_WINDOW_SAMPLES], dtype=np.float32)
            self._vad.accept_waveform(frame)
            offset += SILERO_WINDOW_SAMPLES
        self._pending = buf[offset:].copy() if offset < total else np.empty(0, dtype=np.float32)
        return self._drain()

    def feed_silence_if_active(self, duration_sec: float) -> List[np.ndarray]:
        """Advances Silero VAD clock when Windows WASAPI loopback pauses callbacks during silence."""
        if not self._vad.is_speech_detected() and len(self._pending) == 0:
            return []
        n_samples = max(SILERO_WINDOW_SAMPLES, int(round(TARGET_SAMPLE_RATE * max(0.032, duration_sec))))
        return self.accept(np.zeros(n_samples, dtype=np.float32))

    def flush(self) -> List[np.ndarray]:
        if len(self._pending) > 0:
            pad_len = SILERO_WINDOW_SAMPLES - len(self._pending)
            frame = np.pad(self._pending, (0, pad_len), mode="constant").astype(np.float32, copy=False)
            self._pending = np.empty(0, dtype=np.float32)
            self._vad.accept_waveform(np.ascontiguousarray(frame, dtype=np.float32))
        self._vad.flush()
        return self._drain()

    def reset(self) -> None:
        self._pending = np.empty(0, dtype=np.float32)
        self._vad.reset()

    def _drain(self) -> List[np.ndarray]:
        out: List[np.ndarray] = []
        while not self._vad.empty():
            seg = self._vad.front
            samples = np.asarray(seg.samples, dtype=np.float32).copy()
            self._vad.pop()
            if len(samples) > 0:
                out.append(samples)
        return out


def _try_create_silero_vad(*, is_mic: bool) -> Optional[_SileroChannelVad]:
    try:
        from backend.asr_engine import find_silero_vad_model

        model_path = find_silero_vad_model()
        if model_path is None:
            return None
        return _SileroChannelVad(model_path, is_mic=is_mic)
    except Exception as exc:
        logger.warning("Failed initializing Silero VAD (%s); falling back to RMS gate.", exc)
        return None


def get_vad_availability() -> Dict[str, Any]:
    """Reports whether local `silero_vad.onnx` is staged and ready for capture."""
    try:
        from backend.asr_engine import find_silero_vad_model

        fp = find_silero_vad_model()
        return {"available": fp is not None, "backend": "silero-vad" if fp is not None else "rms-fallback"}
    except Exception:
        return {"available": False, "backend": "rms-fallback"}


@dataclass
class SpeechSegment:
    speaker: str
    audio: np.ndarray  # 16kHz mono float32 in [-1.0, 1.0]
    sample_rate: int = TARGET_SAMPLE_RATE


def _rms_to_meter_pct(rms: float) -> int:
    """Maps RMS amplitude to a human-readable 0-100% dB meter (-58 dB .. -6 dB)."""
    if rms <= 1e-6:
        return 0
    db = 20.0 * math.log10(rms)
    pct = (db + 58.0) / 52.0 * 100.0
    return max(0, min(100, int(round(pct))))


def _resample_to_16k_mono(raw_bytes: bytes, channels: int, sample_rate: int) -> np.ndarray:
    samples = np.frombuffer(raw_bytes, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        usable = (len(samples) // channels) * channels
        samples = samples[:usable].reshape(-1, channels).mean(axis=1)
    if sample_rate == TARGET_SAMPLE_RATE or len(samples) == 0:
        return samples
    target_len = max(1, int(round(len(samples) * TARGET_SAMPLE_RATE / sample_rate)))
    x_old = np.linspace(0.0, 1.0, num=len(samples), endpoint=False)
    x_new = np.linspace(0.0, 1.0, num=target_len, endpoint=False)
    return np.interp(x_new, x_old, samples).astype(np.float32)


class AudioCaptureDriver(abc.ABC):
    """Platform-agnostic contract for dual-channel (system loopback + mic) audio capture.

    Implementations plug in per OS:
    - Windows (v1.0): WindowsWasapiCapture via pyaudiowpatch (WASAPI Loopback)
    - macOS (planned): ScreenCaptureKit / CoreAudio Process Tap
    - Linux (planned): PipeWire / PulseAudio monitor source
    """

    platform_name: str = "unknown"

    def __init__(
        self,
        on_segment: Callable[[SpeechSegment], None],
        on_level: Optional[Callable[[str, int], None]] = None,
    ) -> None:
        self.on_segment = on_segment
        self.on_level = on_level
        self.loopback_enabled = True
        self.mic_enabled = True
        self.loopback_device_index: Optional[int] = None
        self.mic_device_index: Optional[int] = None
        self.last_error: str = ""

    @property
    @abc.abstractmethod
    def is_running(self) -> bool:
        ...

    @abc.abstractmethod
    def list_devices(self) -> Dict[str, Any]:
        ...

    @abc.abstractmethod
    def start(
        self,
        loopback_enabled: bool = True,
        mic_enabled: bool = True,
        loopback_device_index: Optional[int] = None,
        mic_device_index: Optional[int] = None,
    ) -> Dict[str, Any]:
        ...

    @abc.abstractmethod
    def stop(self) -> Dict[str, Any]:
        ...

    def set_channels(
        self,
        loopback_enabled: Optional[bool] = None,
        mic_enabled: Optional[bool] = None,
    ) -> Dict[str, Any]:
        if loopback_enabled is not None:
            self.loopback_enabled = bool(loopback_enabled)
        if mic_enabled is not None:
            self.mic_enabled = bool(mic_enabled)
        return self.get_status()

    @abc.abstractmethod
    def get_status(self) -> Dict[str, Any]:
        ...


class UnsupportedPlatformCapture(AudioCaptureDriver):
    """Graceful placeholder driver for OS platforms without native loopback support yet."""

    _HINTS = {
        "darwin": "macOS 音频内录驱动尚未发布（计划通过 CoreAudio Process Tap / ScreenCaptureKit 支持）。当前可使用手动输入模拟发言。",
        "linux": "Linux 音频内录驱动尚未发布（计划通过 PipeWire / PulseAudio monitor 支持）。当前可使用手动输入模拟发言。",
    }

    def __init__(
        self,
        on_segment: Callable[[SpeechSegment], None],
        on_level: Optional[Callable[[str, int], None]] = None,
        platform_tag: Optional[str] = None,
    ) -> None:
        super().__init__(on_segment=on_segment, on_level=on_level)
        self._platform_tag = (platform_tag or sys.platform).lower()
        self.platform_name = f"{self._platform_tag}-stub"

    def _hint(self) -> str:
        if self._platform_tag == "darwin":
            return self._HINTS["darwin"]
        if self._platform_tag.startswith("linux"):
            return self._HINTS["linux"]
        return f"当前操作系统 ({self._platform_tag}) 暂不支持系统音频内录，v1.0 仅支持 Windows WASAPI。"

    @property
    def is_running(self) -> bool:
        return False

    def list_devices(self) -> Dict[str, Any]:
        return {
            "available": False,
            "driver": self.platform_name,
            "error": self._hint(),
            "loopback_devices": [],
            "mic_devices": [],
            "default_loopback": None,
            "default_mic": None,
        }

    def start(
        self,
        loopback_enabled: bool = True,
        mic_enabled: bool = True,
        loopback_device_index: Optional[int] = None,
        mic_device_index: Optional[int] = None,
    ) -> Dict[str, Any]:
        self.last_error = self._hint()
        raise RuntimeError(self.last_error)

    def stop(self) -> Dict[str, Any]:
        return self.get_status()

    def get_status(self) -> Dict[str, Any]:
        return {
            "running": False,
            "driver": self.platform_name,
            "loopback_enabled": self.loopback_enabled,
            "mic_enabled": self.mic_enabled,
            "loopback_device_index": None,
            "mic_device_index": None,
            "vad_backend": "none",
            "vad_model_available": False,
            "last_error": self.last_error,
        }


class WindowsWasapiCapture(AudioCaptureDriver):
    """Captures Windows WASAPI Loopback (system call audio) + Microphone simultaneously."""

    platform_name: str = "windows-wasapi"

    def __init__(
        self,
        on_segment: Callable[[SpeechSegment], None],
        on_level: Optional[Callable[[str, int], None]] = None,
    ) -> None:
        super().__init__(on_segment=on_segment, on_level=on_level)
        self._running = False
        self._stop_event = threading.Event()
        self._threads: List[threading.Thread] = []
        self._channel_threads: Dict[str, threading.Thread] = {}
        self._channel_vad_modes: Dict[str, str] = {}
        self._lock = threading.Lock()
        self._pa: Any = None

    @property
    def is_running(self) -> bool:
        return self._running

    def list_devices(self) -> Dict[str, Any]:
        try:
            import pyaudiowpatch as pyaudio
        except Exception as exc:
            return {
                "available": False,
                "driver": self.platform_name,
                "error": f"pyaudiowpatch 未安装或不可用: {exc}",
                "loopback_devices": [],
                "mic_devices": [],
                "default_loopback": None,
                "default_mic": None,
            }

        loopback_devices: List[Dict[str, Any]] = []
        mic_devices: List[Dict[str, Any]] = []
        default_loopback_idx: Optional[int] = None
        default_mic_idx: Optional[int] = None

        p = pyaudio.PyAudio()
        try:
            try:
                wasapi_info = p.get_host_api_info_by_type(pyaudio.paWASAPI)
                default_speakers = p.get_device_info_by_index(wasapi_info["defaultOutputDevice"])
                if not default_speakers.get("isLoopbackDevice"):
                    for lb in p.get_loopback_device_info_generator():
                        if default_speakers["name"] in lb["name"]:
                            default_loopback_idx = lb["index"]
                            break
                else:
                    default_loopback_idx = default_speakers["index"]
            except Exception as exc:
                logger.warning("Default WASAPI loopback detection failed: %s", exc)

            try:
                for lb in p.get_loopback_device_info_generator():
                    loopback_devices.append(
                        {
                            "index": lb["index"],
                            "name": lb["name"],
                            "channels": int(lb["maxInputChannels"]),
                            "sample_rate": int(lb["defaultSampleRate"]),
                            "is_default": lb["index"] == default_loopback_idx,
                        }
                    )
                if default_loopback_idx is None and loopback_devices:
                    default_loopback_idx = loopback_devices[0]["index"]
                    loopback_devices[0]["is_default"] = True
            except Exception as exc:
                logger.warning("Enumerating loopback devices failed: %s", exc)

            try:
                def_in = p.get_default_input_device_info()
                default_mic_idx = def_in["index"]
            except Exception:
                default_mic_idx = None

            seen_mics = set()
            for idx in range(p.get_device_count()):
                info = p.get_device_info_by_index(idx)
                if info.get("maxInputChannels", 0) <= 0:
                    continue
                if info.get("isLoopbackDevice"):
                    continue
                name = info.get("name", f"Mic {idx}")
                if name in seen_mics and idx != default_mic_idx:
                    continue
                seen_mics.add(name)
                mic_devices.append(
                    {
                        "index": idx,
                        "name": name,
                        "channels": int(info["maxInputChannels"]),
                        "sample_rate": int(info["defaultSampleRate"]),
                        "is_default": idx == default_mic_idx,
                    }
                )
        finally:
            p.terminate()

        return {
            "available": True,
            "driver": self.platform_name,
            "error": "",
            "loopback_devices": loopback_devices,
            "mic_devices": mic_devices,
            "default_loopback": default_loopback_idx,
            "default_mic": default_mic_idx,
        }

    def start(
        self,
        loopback_enabled: bool = True,
        mic_enabled: bool = True,
        loopback_device_index: Optional[int] = None,
        mic_device_index: Optional[int] = None,
    ) -> Dict[str, Any]:
        if self._running:
            self.stop()

        import pyaudiowpatch as pyaudio

        devices = self.list_devices()
        if not devices["available"]:
            raise RuntimeError(devices["error"])

        self.loopback_enabled = loopback_enabled
        self.mic_enabled = mic_enabled
        self.loopback_device_index = (
            loopback_device_index if loopback_device_index is not None else devices["default_loopback"]
        )
        self.mic_device_index = (
            mic_device_index if mic_device_index is not None else devices["default_mic"]
        )
        self.last_error = ""

        if not self.loopback_enabled and not self.mic_enabled:
            raise RuntimeError("请至少开启「对方声音」或「我的麦克风」中的一个")

        self._stop_event.clear()
        self._pa = pyaudio.PyAudio()
        self._running = True
        self._threads = []
        self._channel_threads = {}

        started_any = False
        if self.loopback_enabled and self.loopback_device_index is not None:
            self._spawn_channel_thread("loopback")
            started_any = True

        if self.mic_enabled and self.mic_device_index is not None:
            self._spawn_channel_thread("mic")
            started_any = True

        if not started_any:
            self.stop()
            raise RuntimeError("未找到可用的音频采集设备，请检查系统扬声器或麦克风设置")

        return self.get_status()

    def _spawn_channel_thread(self, channel_key: str) -> bool:
        existing = self._channel_threads.get(channel_key)
        if existing is not None and existing.is_alive():
            return True
        if self._pa is None or not self._running:
            return False
        if channel_key == "loopback":
            if self.loopback_device_index is None:
                return False
            # WASAPI loopback is digital & scaled by system volume -> lower energy gate catches quiet speakers
            args = (self.loopback_device_index, "对方发言", "loopback", 0.0025, 0.008)
        else:
            if self.mic_device_index is None:
                return False
            # Microphone has room ambient noise -> base gate + adaptive noise floor prevents hum triggers
            args = (self.mic_device_index, "我", "mic", 0.016, 0.032)
        t = threading.Thread(
            target=self._capture_loop,
            args=args,
            daemon=True,
            name=f"capture-{channel_key}",
        )
        t.start()
        self._threads.append(t)
        self._channel_threads[channel_key] = t
        return True

    def set_channels(
        self,
        loopback_enabled: Optional[bool] = None,
        mic_enabled: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Live-mutes or live-enables loopback/mic channels while recording continues."""
        with self._lock:
            if loopback_enabled is not None:
                self.loopback_enabled = bool(loopback_enabled)
                if not self.loopback_enabled and self.on_level:
                    self.on_level("loopback", 0)
                elif self.loopback_enabled and self._running:
                    self._spawn_channel_thread("loopback")
            if mic_enabled is not None:
                self.mic_enabled = bool(mic_enabled)
                if not self.mic_enabled and self.on_level:
                    self.on_level("mic", 0)
                elif self.mic_enabled and self._running:
                    self._spawn_channel_thread("mic")
        return self.get_status()

    def stop(self) -> Dict[str, Any]:
        self._running = False
        self._stop_event.set()
        for t in self._threads:
            t.join(timeout=2.0)
        self._threads = []
        self._channel_threads = {}
        self._channel_vad_modes = {}
        if self._pa is not None:
            try:
                self._pa.terminate()
            except Exception:
                pass
            self._pa = None
        if self.on_level:
            self.on_level("loopback", 0)
            self.on_level("mic", 0)
        return self.get_status()

    def get_status(self) -> Dict[str, Any]:
        avail = get_vad_availability()
        active_modes = set(self._channel_vad_modes.values())
        if "silero-vad" in active_modes:
            vad_backend = "silero-vad"
        elif active_modes:
            vad_backend = next(iter(active_modes))
        else:
            vad_backend = avail["backend"]
        return {
            "running": self._running,
            "driver": self.platform_name,
            "loopback_enabled": self.loopback_enabled,
            "mic_enabled": self.mic_enabled,
            "loopback_device_index": self.loopback_device_index,
            "mic_device_index": self.mic_device_index,
            "vad_backend": vad_backend,
            "vad_model_available": bool(avail["available"]),
            "last_error": self.last_error,
        }

    def _capture_loop(
        self,
        device_index: int,
        speaker: str,
        channel_key: str,
        energy_threshold: float,
        min_peak: float,
    ) -> None:
        import pyaudiowpatch as pyaudio

        stream = None
        try:
            dev_info = self._pa.get_device_info_by_index(device_index)
            channels = max(1, int(dev_info["maxInputChannels"]))
            sample_rate = int(dev_info["defaultSampleRate"])
            chunk_frames = max(512, int(sample_rate * 0.08))  # 80ms responsive chunks

            audio_q: "queue.Queue[bytes]" = queue.Queue(maxsize=120)

            def _cb(in_data, frame_count, time_info, status):
                if not self._stop_event.is_set():
                    try:
                        audio_q.put_nowait(in_data)
                    except queue.Full:
                        pass
                return (None, pyaudio.paContinue)

            stream = self._pa.open(
                format=pyaudio.paInt16,
                channels=channels,
                rate=sample_rate,
                input=True,
                input_device_index=device_index,
                frames_per_buffer=chunk_frames,
                stream_callback=_cb,
            )
            stream.start_stream()

            speech_chunks: List[np.ndarray] = []
            in_speech = False
            silence_sec = 0.0
            speech_sec = 0.0
            # Low-latency real-time chunking: flush every 0.5s pause or max 4.5s continuous speech
            max_segment_sec = 4.5
            min_segment_sec = 0.45
            silence_trigger_sec = 0.50
            last_level_emit = 0.0
            muted_zero_sent = False
            is_mic = channel_key == "mic"
            noise_floor: Optional[float] = None
            warmup_chunks = 0
            silero_vad = _try_create_silero_vad(is_mic=is_mic)
            vad_mode = "silero-vad" if silero_vad is not None else "rms-fallback"
            self._channel_vad_modes[channel_key] = vad_mode
            logger.info("Capture channel [%s] started (%d Hz, %d ch, vad=%s)", channel_key, sample_rate, channels, vad_mode)

            while not self._stop_event.is_set():
                channel_on = self.mic_enabled if is_mic else self.loopback_enabled
                try:
                    raw = audio_q.get(timeout=0.12)
                except queue.Empty:
                    if not channel_on:
                        if silero_vad is not None:
                            silero_vad.reset()
                        speech_chunks = []
                        in_speech = False
                        silence_sec = 0.0
                        speech_sec = 0.0
                        if not muted_zero_sent and self.on_level:
                            self.on_level(channel_key, 0)
                            muted_zero_sent = True
                        continue
                    if silero_vad is not None:
                        for seg_audio in silero_vad.feed_silence_if_active(0.12):
                            self._flush_segment(
                                speaker, channel_key, [seg_audio], len(seg_audio) / TARGET_SAMPLE_RATE, 0.25, min_peak * 0.65
                            )
                    elif in_speech:
                        silence_sec += 0.12
                        if silence_sec >= silence_trigger_sec:
                            eff_peak = max(min_peak, (noise_floor or 0.0) * 2.6) if is_mic else min_peak
                            self._flush_segment(
                                speaker, channel_key, speech_chunks, speech_sec, min_segment_sec, eff_peak
                            )
                            speech_chunks = []
                            in_speech = False
                            silence_sec = 0.0
                            speech_sec = 0.0
                    if self.on_level and (time.time() - last_level_emit) > 0.2:
                        self.on_level(channel_key, 0)
                        last_level_emit = time.time()
                    continue

                if not channel_on:
                    # Drop audio immediately when user toggles this channel OFF mid-meeting
                    if silero_vad is not None:
                        silero_vad.reset()
                    if in_speech or speech_chunks:
                        speech_chunks = []
                        in_speech = False
                        silence_sec = 0.0
                        speech_sec = 0.0
                    if not muted_zero_sent and self.on_level:
                        self.on_level(channel_key, 0)
                        muted_zero_sent = True
                    continue
                muted_zero_sent = False

                mono_16k = _resample_to_16k_mono(raw, channels, sample_rate)
                if len(mono_16k) == 0:
                    continue

                # Remove hardware DC offset so steady non-zero bias never triggers VAD or stuck meters
                dc = float(np.mean(mono_16k))
                if abs(dc) > 1e-5:
                    mono_16k = (mono_16k - dc).astype(np.float32)

                chunk_dur = len(mono_16k) / TARGET_SAMPLE_RATE
                rms = float(np.sqrt(np.mean(mono_16k * mono_16k)))
                level = _rms_to_meter_pct(rms)
                if self.on_level and (time.time() - last_level_emit) > 0.08:
                    self.on_level(channel_key, level)
                    last_level_emit = time.time()

                if silero_vad is not None:
                    for seg_audio in silero_vad.accept(mono_16k):
                        self._flush_segment(
                            speaker, channel_key, [seg_audio], len(seg_audio) / TARGET_SAMPLE_RATE, 0.25, min_peak * 0.65
                        )
                    continue

                eff_threshold = energy_threshold
                if is_mic:
                    if noise_floor is None:
                        noise_floor = rms
                        warmup_chunks = 1
                    elif warmup_chunks < 6:
                        noise_floor = min(noise_floor, rms) * 0.6 + rms * 0.4
                        warmup_chunks += 1
                    elif rms <= noise_floor:
                        noise_floor = noise_floor * 0.85 + rms * 0.15
                    elif rms <= noise_floor * 2.1:
                        # Slowly adapt upward to steady fan / electrical hum noise floors
                        noise_floor = noise_floor * 0.98 + rms * 0.02
                    eff_threshold = min(0.14, max(energy_threshold, noise_floor * 2.2 + 0.004))

                if rms >= eff_threshold:
                    in_speech = True
                    silence_sec = 0.0
                    speech_chunks.append(mono_16k)
                    speech_sec += chunk_dur
                elif in_speech:
                    speech_chunks.append(mono_16k)
                    speech_sec += chunk_dur
                    silence_sec += chunk_dur

                if in_speech and (silence_sec >= silence_trigger_sec or speech_sec >= max_segment_sec):
                    eff_peak = max(min_peak, (noise_floor or 0.0) * 2.6) if is_mic else min_peak
                    self._flush_segment(
                        speaker, channel_key, speech_chunks, speech_sec, min_segment_sec, eff_peak
                    )
                    speech_chunks = []
                    in_speech = False
                    silence_sec = 0.0
                    speech_sec = 0.0

            channel_on = self.mic_enabled if is_mic else self.loopback_enabled
            if channel_on:
                if silero_vad is not None:
                    for seg_audio in silero_vad.flush():
                        self._flush_segment(
                            speaker, channel_key, [seg_audio], len(seg_audio) / TARGET_SAMPLE_RATE, 0.25, min_peak * 0.65
                        )
                elif speech_chunks and speech_sec >= min_segment_sec:
                    eff_peak = max(min_peak, (noise_floor or 0.0) * 2.6) if is_mic else min_peak
                    self._flush_segment(
                        speaker, channel_key, speech_chunks, speech_sec, min_segment_sec, eff_peak
                    )

        except Exception as exc:
            logger.exception("Audio capture failed for %s: %s", speaker, exc)
            self.last_error = f"{speaker} 采集出错: {exc}"
        finally:
            if stream is not None:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass
            if self.on_level:
                self.on_level(channel_key, 0)
            self._channel_vad_modes.pop(channel_key, None)

    def _flush_segment(
        self,
        speaker: str,
        channel_key: str,
        chunks: List[np.ndarray],
        duration: float,
        min_duration: float,
        min_peak: float,
    ) -> None:
        if not chunks or duration < min_duration:
            return
        if channel_key == "mic" and not self.mic_enabled:
            return
        if channel_key == "loopback" and not self.loopback_enabled:
            return
        audio = np.concatenate(chunks)
        peak = float(np.max(np.abs(audio)))
        if peak < min_peak:
            return
        # Reject steady flat electrical hum / fan static on microphone (>= 1.5s with near-constant envelope)
        if channel_key == "mic" and len(audio) >= int(TARGET_SAMPLE_RATE * 1.5):
            frame_len = int(TARGET_SAMPLE_RATE * 0.1)  # 100ms frames
            n_frames = len(audio) // frame_len
            if n_frames >= 12:
                frames = audio[: n_frames * frame_len].reshape(n_frames, frame_len)
                f_rms = np.sqrt(np.mean(frames * frames, axis=1))
                mean_r = float(np.mean(f_rms))
                if mean_r > 1e-6:
                    cv = float(np.std(f_rms)) / mean_r
                    p95 = float(np.percentile(f_rms, 95))
                    p20 = float(np.percentile(f_rms, 20))
                    if cv < 0.16 and (p95 / max(p20, 1e-6)) < 1.45:
                        return
        # Gentle auto-gain normalization (stronger only for digital loopback; cap mic to avoid amplifying noise)
        if peak < 0.25:
            max_gain = 2.0 if channel_key == "mic" else 8.0
            gain = min(max_gain, 0.45 / max(peak, 1e-5))
            audio = np.clip(audio * gain, -1.0, 1.0).astype(np.float32)
        try:
            self.on_segment(SpeechSegment(speaker=speaker, audio=audio))
        except Exception as exc:
            logger.exception("on_segment handler error: %s", exc)


def create_audio_capture(
    on_segment: Callable[[SpeechSegment], None],
    on_level: Optional[Callable[[str, int], None]] = None,
    *,
    platform_override: Optional[str] = None,
) -> AudioCaptureDriver:
    """Factory returning the native audio capture driver for the current OS."""
    plat = (platform_override or sys.platform).lower()
    if plat.startswith("win"):
        return WindowsWasapiCapture(on_segment=on_segment, on_level=on_level)
    return UnsupportedPlatformCapture(
        on_segment=on_segment,
        on_level=on_level,
        platform_tag=plat,
    )


class AudioCaptureManager:
    """Backward-compatible facade delegating to the active OS AudioCaptureDriver."""

    def __init__(
        self,
        on_segment: Callable[[SpeechSegment], None],
        on_level: Optional[Callable[[str, int], None]] = None,
        *,
        driver: Optional[AudioCaptureDriver] = None,
        platform_override: Optional[str] = None,
    ) -> None:
        self._driver: AudioCaptureDriver = driver or create_audio_capture(
            on_segment=on_segment,
            on_level=on_level,
            platform_override=platform_override,
        )

    @property
    def platform_name(self) -> str:
        return self._driver.platform_name

    @property
    def is_running(self) -> bool:
        return self._driver.is_running

    @property
    def last_error(self) -> str:
        return self._driver.last_error

    def list_devices(self) -> Dict[str, Any]:
        return self._driver.list_devices()

    def start(
        self,
        loopback_enabled: bool = True,
        mic_enabled: bool = True,
        loopback_device_index: Optional[int] = None,
        mic_device_index: Optional[int] = None,
    ) -> Dict[str, Any]:
        return self._driver.start(
            loopback_enabled=loopback_enabled,
            mic_enabled=mic_enabled,
            loopback_device_index=loopback_device_index,
            mic_device_index=mic_device_index,
        )

    @property
    def loopback_enabled(self) -> bool:
        return bool(self._driver.loopback_enabled)

    @property
    def mic_enabled(self) -> bool:
        return bool(self._driver.mic_enabled)

    def set_channels(
        self,
        loopback_enabled: Optional[bool] = None,
        mic_enabled: Optional[bool] = None,
    ) -> Dict[str, Any]:
        return self._driver.set_channels(
            loopback_enabled=loopback_enabled,
            mic_enabled=mic_enabled,
        )

    def stop(self) -> Dict[str, Any]:
        return self._driver.stop()

    def get_status(self) -> Dict[str, Any]:
        return self._driver.get_status()
