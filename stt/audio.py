import threading
import time

import numpy as np
import sounddevice as sd

from .vad import SpeechDetector

TARGET_RATE = 16000


def resample(x: np.ndarray, src: int, dst: int) -> np.ndarray:
    if src == dst:
        return x
    n = int(round(len(x) * dst / src))
    if n == 0:
        return np.zeros(1, dtype=np.float32)
    xi = np.arange(n) * (len(x) - 1) / max(n - 1, 1)
    return np.interp(xi, np.arange(len(x)), x).astype(np.float32)


class AudioCapture:
    """Captures microphone audio at 16 kHz mono into a rolling buffer."""

    def __init__(self, device: str | None = None, max_seconds: float | None = None):
        self.device = device
        self.max_seconds = max_seconds
        self.vad = SpeechDetector(rate=TARGET_RATE)
        self.rate = TARGET_RATE
        self._stream = None
        self._chunks: list[np.ndarray] = []
        self._seconds = 0.0
        self._lock = threading.Lock()
        self.state = "idle"  # idle | listening | speaking
        self._has_speech = False
        self._last_speech_at: float | None = None

    def _match_device(self) -> int | None:
        if not self.device:
            return None
        devs = sd.query_devices()
        for i, d in enumerate(devs):
            name = d.get("name", "")
            if self.device.lower() in name.lower() and d.get("max_input_channels", 0) > 0:
                return i
        return None

    def start(self) -> None:
        if self._stream is not None:
            return

        # Each dictation is a separate utterance. Keeping the previous chunks
        # makes the second and later results retranscribe everything said since
        # the application was launched.
        with self._lock:
            self._chunks.clear()
            self._seconds = 0.0
            self._has_speech = False
            self._last_speech_at = None
        self.vad.reset()
        self.state = "listening"

        idx = self._match_device()
        try:
            try:
                self._stream = sd.InputStream(
                    device=idx,
                    samplerate=TARGET_RATE,
                    channels=1,
                    dtype="float32",
                    blocksize=480,
                    callback=self._callback,
                )
                self.rate = TARGET_RATE
            except sd.PortAudioError:
                self._stream = sd.InputStream(
                    device=idx,
                    channels=1,
                    dtype="float32",
                    blocksize=480,
                    callback=self._callback,
                )
                self.rate = int(self._stream.samplerate)
            self._stream.start()
        except Exception:
            try:
                if self._stream is not None:
                    self._stream.close()
            finally:
                self._stream = None
                self.state = "idle"
            raise

    def stop(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        self.vad.reset()
        self.state = "idle"

    def _callback(self, indata, frames, time_info, status) -> None:
        x = indata[:, 0]
        if self.rate != TARGET_RATE:
            x = resample(x, self.rate, TARGET_RATE)
        x = x.astype(np.float32)
        with self._lock:
            self._chunks.append(x)
            self._seconds += len(x) / TARGET_RATE
            if self.max_seconds is not None:
                while self._seconds > self.max_seconds and self._chunks:
                    dropped = self._chunks.pop(0)
                    self._seconds -= len(dropped) / TARGET_RATE
        speaking = self.vad.update(x)
        with self._lock:
            self.state = "speaking" if speaking else "listening"
            if speaking:
                self._has_speech = True
                self._last_speech_at = time.monotonic()

    @property
    def has_speech(self) -> bool:
        with self._lock:
            return self._has_speech

    @property
    def silence_seconds(self) -> float:
        """Wall-clock silence since the detector last reported speech."""
        with self._lock:
            last_speech_at = self._last_speech_at
        if last_speech_at is None:
            return 0.0
        return max(0.0, time.monotonic() - last_speech_at)

    def windowed(self, seconds: float) -> np.ndarray:
        """Audio from the last `seconds` seconds (for live partials)."""
        with self._lock:
            if not self._chunks:
                return np.zeros(1, dtype=np.float32)
            want = int(seconds * TARGET_RATE)
            out = np.concatenate(self._chunks)
        if len(out) > want:
            out = out[-want:]
        return out

    def all_audio(self) -> np.ndarray:
        with self._lock:
            if not self._chunks:
                return np.zeros(1, dtype=np.float32)
            return np.concatenate(self._chunks)
