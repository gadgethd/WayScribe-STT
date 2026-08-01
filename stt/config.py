import json
from pathlib import Path

CONFIG_DIR = Path.home() / ".config" / "wayscribe-stt"
CONFIG_PATH = CONFIG_DIR / "config.json"

PROJECT_ROOT = Path(__file__).resolve().parent.parent

EXTENSION_UUID = "wayscribe-stt@gadgethd.github.io"
EXTENSION_SCHEMA = "org.gnome.shell.extensions.wayscribe-stt"
EXTENSION_KEY = "keybinding"

MODEL_LOADING_STARTUP = "startup"
MODEL_LOADING_ON_DEMAND = "on_demand"
MODEL_LOADING_MODES = (MODEL_LOADING_STARTUP, MODEL_LOADING_ON_DEMAND)

DEFAULTS = {
    # GNOME Extensions requires clipboard-related shortcuts to be explicitly
    # chosen by the user. setup.sh offers Ctrl+Space after installation.
    "hotkey": "",
    "language": "en",
    "model_path": "whisper",
    # Keep today's fast first-use behavior by default. People who prefer lower
    # idle RAM can switch to on-demand loading in Settings.
    "model_loading": MODEL_LOADING_STARTUP,
    "compute": "cuda",
    "compute_type": "float16",
    "mic_device": None,
    # Short partials keep the GPU available for the final pass and refresh the
    # live tail quickly. Final transcription always receives the full capture.
    "stream_interval": 0.8,
    "max_window": 12.0,
    "auto_stop_silence": 3.0,
    # ydotool's delay applies to both key-down and key-up. Two milliseconds is
    # fast while still reliable across Electron, GTK, and browser text fields.
    "key_delay": 2,
}


def resolve_path(path: str) -> Path:
    p = Path(path).expanduser()
    if not p.is_absolute():
        p = PROJECT_ROOT / p
    return p


class Config:
    def __init__(self, path: Path = CONFIG_PATH):
        self.path = Path(path)
        self.data = dict(DEFAULTS)
        self.load()

    def load(self) -> None:
        if self.path.exists():
            try:
                loaded = json.loads(self.path.read_text())
                if isinstance(loaded, dict):
                    self.data.update(loaded)
            except Exception:
                pass

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=2) + "\n")

    def get(self, key, default=None):
        return self.data.get(key, DEFAULTS.get(key, default))

    def set(self, key, value) -> None:
        self.data[key] = value
        self.save()

    def model_path(self) -> str:
        return str(resolve_path(self.get("model_path")))

    def model_loading_mode(self) -> str:
        mode = self.get("model_loading")
        return mode if mode in MODEL_LOADING_MODES else MODEL_LOADING_STARTUP
