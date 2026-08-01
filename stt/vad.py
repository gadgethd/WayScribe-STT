"""Speech activity detection.

Uses the Silero VAD ONNX model when available (installed by setup.sh),
otherwise falls back to an adaptive energy-based detector.
"""

from pathlib import Path

import numpy as np

MODEL_PATH = Path(__file__).parent / "silero_vad.onnx"

try:
    import onnxruntime

    _ORT_AVAILABLE = True
except Exception:
    _ORT_AVAILABLE = False

_LAST_SPEECH_FRAMES = 8  # frames of silence before "listening" again
_HANGOVER = 10  # keep "speaking" for N frames after last voiced frame


class _SileroDetector:
    def __init__(self, rate: int):
        self._session = onnxruntime.InferenceSession(
            str(MODEL_PATH), providers=["CPUExecutionProvider"]
        )
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._samples = np.zeros(0, dtype=np.float32)
        self._silence = 0
        self._last = False

    def reset(self) -> None:
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._samples = np.zeros(0, dtype=np.float32)
        self._silence = 0
        self._last = False

    def update(self, chunk: np.ndarray) -> bool:
        self._samples = np.concatenate([self._samples, chunk])
        n = (len(self._samples) // 512) * 512
        if n == 0:
            return self._last
        audio = self._samples[:n]
        self._samples = self._samples[n:]
        for i in range(0, len(audio), 512):
            frame = audio[i : i + 512]
            out = self._session.run(
                None,
                {
                    "input": frame[None, :],
                    "state": self._state,
                    "sr": np.array([16000], dtype=np.int64),
                },
            )
            self._state = out[1]
            self._last = float(out[0][0][0]) > 0.5
            self._silence = 0 if self._last else self._silence + 1
        return self._last


class _EnergyDetector:
    """Adaptive RMS threshold with hangover."""

    def __init__(self, rate: int):
        self._frame_len = int(rate * 0.03)
        self._noise_floor = 0.004
        self._threshold = 0.012
        self._hangover = 0
        self._last = False

    def reset(self) -> None:
        self._hangover = 0
        self._last = False

    def update(self, chunk: np.ndarray) -> bool:
        voiced = False
        for i in range(0, len(chunk) - self._frame_len + 1, self._frame_len):
            frame = chunk[i : i + self._frame_len]
            rms = float(np.sqrt(np.mean(frame ** 2)))
            if rms < self._threshold * 0.9:
                self._noise_floor = 0.92 * self._noise_floor + 0.08 * rms
            else:
                self._noise_floor = self._noise_floor * 0.98
            self._threshold = max(0.008, self._noise_floor * 3.0)
            if rms > self._threshold:
                self._hangover = _HANGOVER
                voiced = True
            elif self._hangover > 0:
                voiced = True
                self._hangover -= 1
        self._last = voiced
        return voiced


class SpeechDetector:
    def __init__(self, rate: int = 16000):
        self._silero = None
        if _ORT_AVAILABLE and MODEL_PATH.exists():
            try:
                self._silero = _SileroDetector(rate)
            except Exception:
                self._silero = None
        # Always run the adaptive detector as a safety net. Some microphone
        # paths and newer Silero model exports produce probabilities below the
        # binary threshold even for clearly transcribable speech.
        self._energy = _EnergyDetector(rate)

    @property
    def engine(self) -> str:
        if self._silero is not None:
            return "Silero+Energy"
        return type(self._energy).__name__

    def reset(self) -> None:
        if self._silero is not None:
            self._silero.reset()
        self._energy.reset()

    def update(self, chunk: np.ndarray) -> bool:
        energy_speech = self._energy.update(chunk)
        silero_speech = self._silero.update(chunk) if self._silero is not None else False
        return silero_speech or energy_speech
