import ctypes
import glob
import os
import queue
import threading
import traceback

import numpy as np

from .config import Config

_CUDA_LIBS = ("libcublas.so.12", "libcublasLt.so.12", "libcudart.so.12")


def _cuda_search_dirs() -> list[str]:
    dirs = [d for d in os.environ.get("LD_LIBRARY_PATH", "").split(":") if d]
    dirs += glob.glob("/usr/local/cuda*/lib64")
    dirs.append("/usr/local/lib/ollama/cuda_v12")
    try:
        import site

        for sp in site.getsitepackages() + [site.getusersitepackages()]:
            dirs += glob.glob(os.path.join(sp, "nvidia", "*", "lib"))
    except Exception:
        pass
    return dirs


def _preload_cuda_libs() -> None:
    """Make ctranslate2's dlopen('libcublas.so.12') resolve.

    Preloading with RTLD_GLOBAL puts the SONAME in the process's loaded
    libraries, so a later dlopen by the shared object name succeeds even
    though LD_LIBRARY_PATH was fixed at process start.
    """
    searched = _cuda_search_dirs()
    for name in _CUDA_LIBS:
        for base in searched:
            candidate = os.path.join(base, name)
            if os.path.exists(candidate):
                try:
                    ctypes.CDLL(candidate, mode=ctypes.RTLD_GLOBAL)
                except OSError:
                    continue
                break


class Transcriber:
    """faster-whisper worker: loads the model once, processes jobs in a thread."""

    def __init__(self, config: Config):
        self.cfg = config
        self.model = None
        self.error = None
        self.busy = False
        self._jobs: queue.Queue = queue.Queue()
        self._thread = threading.Thread(target=self._worker, daemon=True)
        self._thread.start()

    def load_async(self, on_ready) -> None:
        def run():
            from faster_whisper import WhisperModel

            if self.cfg.get("compute") == "cuda":
                _preload_cuda_libs()
            path = self.cfg.model_path()
            for device, compute_type in (
                (self.cfg.get("compute"), self.cfg.get("compute_type")),
                ("cpu", "int8"),
            ):
                try:
                    self.model = WhisperModel(path, device=device, compute_type=compute_type)
                    self.compute = (device, compute_type)
                    self.error = None
                    break
                except Exception as exc:
                    self.error = exc
            on_ready()

        threading.Thread(target=run, daemon=True).start()

    @property
    def ready(self) -> bool:
        return self.model is not None

    def _worker(self) -> None:
        while True:
            kind, audio, callback = self._jobs.get()
            self.busy = True
            try:
                if self.model is None:
                    detail = f": {self.error}" if self.error else ""
                    raise RuntimeError(f"Speech model is not ready{detail}")
                if kind == "partial":
                    text = self._transcribe(audio, final=False)
                else:
                    text = self._transcribe(audio, final=True)
            except Exception as exc:
                result = Exception(str(exc))
            else:
                result = text
            finally:
                self.busy = False
            try:
                callback(result)
            except Exception:
                # A UI callback must not permanently kill the transcription
                # worker and strand all future jobs.
                traceback.print_exc()

    def _transcribe(self, audio: np.ndarray, final: bool) -> str:
        segments, _info = self.model.transcribe(
            audio,
            language=self.cfg.get("language") or None,
            beam_size=1,
            best_of=1,
            temperature=0.0,
            condition_on_previous_text=final,
            without_timestamps=True,
            # Capture already spans the exact user-controlled interval. A
            # second VAD pass can discard quiet words, so Whisper receives the
            # complete waveform for both partial and final transcription.
            vad_filter=False,
        )
        return "".join(seg.text for seg in segments).strip()

    def submit_partial(self, audio: np.ndarray, callback) -> None:
        self._jobs.put(("partial", audio, callback))

    def submit_final(self, audio: np.ndarray, callback) -> None:
        self._jobs.put(("final", audio, callback))
