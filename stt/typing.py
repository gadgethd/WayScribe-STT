import os
import shutil
import subprocess
from pathlib import Path

SOCKETS = ("/tmp/.ydotool_socket", "/var/run/ydotool.sock", "/run/ydotool.sock")


class Typer:
    """Inserts text into the focused window.

    The fast path copies the complete transcript with wl-copy and sends the
    plain-text Ctrl+Shift+V paste shortcut through ydotool. Per-key
    typing remains as a fallback when clipboard tools are unavailable.
    """

    def __init__(self, key_delay: int = 2):
        self.key_delay = key_delay
        self.engine = None
        self.error = None
        self.last_method = None

    def detect(self) -> None:
        self.error = None
        if shutil.which("ydotool") and any(
            Path(s).exists() and os.access(s, os.W_OK) for s in SOCKETS
        ):
            self.engine = "ydotool"
            return
        if shutil.which("wtype"):
            self.engine = "wtype"
            return
        self.engine = None
        self.error = (
            "No typing engine available. Install ydotool and start the "
            "ydotoold service (see setup.sh)."
        )

    @staticmethod
    def _clean(text: str) -> str:
        return " ".join((text or "").split())

    def _ydotool_env(self) -> dict[str, str]:
        env = dict(os.environ)
        env["YDOTOOL_SOCKET"] = next(
            (
                socket for socket in SOCKETS
                if Path(socket).exists() and os.access(socket, os.W_OK)
            ),
            env.get("YDOTOOL_SOCKET", ""),
        )
        return env

    def insert_text(self, text: str) -> bool:
        """Paste the transcript in one operation, falling back to typing."""
        clean = self._clean(text)
        if not clean:
            return True
        if self.engine is None:
            self.detect()

        clipboard = shutil.which("wl-copy")
        if clipboard and self.engine in ("ydotool", "wtype"):
            try:
                subprocess.run(
                    [clipboard, "--type", "text/plain;charset=utf-8"],
                    input=clean,
                    text=True,
                    check=True,
                    timeout=5,
                )
                if self.engine == "ydotool":
                    env = self._ydotool_env()
                    try:
                        subprocess.run(
                            [
                                "ydotool", "key", "--key-delay", "5",
                                "29:1", "42:1", "47:1",
                                "47:0", "42:0", "29:0",
                            ],
                            check=True,
                            timeout=5,
                            env=env,
                        )
                    finally:
                        # Defensive key-up events prevent an interrupted
                        # virtual shortcut from affecting physical typing.
                        subprocess.run(
                            [
                                "ydotool", "key", "--key-delay", "5",
                                "29:0", "47:0", "42:0", "110:0", "20:0",
                            ],
                            check=False,
                            timeout=5,
                            env=env,
                        )
                else:
                    subprocess.run(
                        [
                            "wtype", "-M", "ctrl", "-M", "shift", "-k", "v",
                            "-m", "shift", "-m", "ctrl",
                        ],
                        check=True,
                        timeout=5,
                    )
                self.error = None
                self.last_method = "clipboard paste"
                return True
            except Exception as exc:
                paste_error = exc
        else:
            paste_error = RuntimeError("clipboard paste is unavailable")

        if self.type_text(clean):
            return True
        self.error = f"Paste failed ({paste_error}); {self.error or 'typing fallback failed'}"
        return False

    def type_text(self, text: str) -> bool:
        if not text:
            return True
        if self.engine is None:
            self.detect()
        clean = self._clean(text)
        try:
            if self.engine == "ydotool":
                subprocess.run(
                    ["ydotool", "type", "--key-delay", str(self.key_delay), "--", clean],
                    check=True,
                    timeout=60,
                    env=self._ydotool_env(),
                )
            elif self.engine == "wtype":
                subprocess.run(
                    ["wtype", "-s", str(self.key_delay), clean],
                    check=True,
                    timeout=60,
                )
            else:
                return False
            self.last_method = "key-by-key fallback"
            return True
        except Exception as exc:
            self.error = f"Typing failed: {exc}"
            return False
