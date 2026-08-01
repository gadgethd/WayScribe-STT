#!/usr/bin/env python3
"""WayScribe-STT: private speech-to-text dictation for GNOME on Wayland.

Hotkey and the on-screen indicator come from the WayScribe-STT GNOME Shell
extension over D-Bus: the extension owns keyboard focus and renders the
indicator inside the shell, so it can never steal focus from the app being
typed into.
"""

import sys
import threading
import time

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib, Gtk

sys.stdout.reconfigure(line_buffering=True)
sys.stderr.reconfigure(line_buffering=True)

from stt.audio import AudioCapture
from stt.config import Config, MODEL_LOADING_ON_DEMAND, MODEL_LOADING_STARTUP
from stt.dbus_service import APP_NAME, APP_PATH, DBusService
from stt.indicator import SettingsDialog
from stt.transcriber import Transcriber
from stt.typing import Typer

# The overlay is a single line. Always send a compact rolling tail so GNOME
# cannot hide the newest words even if a theme constrains label measurement.
MAX_PARTIAL_CHARS = 48


def tail_preview(text: str, limit: int = MAX_PARTIAL_CHARS) -> str:
    """Keep the newest complete words for the single-line live overlay."""
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    start = len(text) - limit
    if start > 0 and not text[start - 1].isspace():
        next_space = text.find(" ", start)
        if next_space >= 0:
            start = next_space + 1
    return "\u2026 " + text[start:]


class STTApp:
    def __init__(self):
        self.cfg = Config()
        self.audio = AudioCapture(device=self.cfg.get("mic_device"))
        self.typer = Typer(key_delay=self.cfg.get("key_delay"))
        self.typer.detect()
        self.transcriber = Transcriber(self.cfg)
        self.dbus = DBusService(self)
        self.active = False
        self._timer_id = None
        self._finishing = False
        self._last_partial = ""
        self._settings_dialog = None
        self._final_started_at = None
        self._pending_start = False

        if self.model_loading_mode() == MODEL_LOADING_STARTUP:
            self._load_model()
        else:
            print("[wayscribe-stt] model will load when dictation starts")
        self._state_timer = GLib.timeout_add(100, self._tick_state)
        self.dbus.start()
        self.dbus.emit_update("off")

    # ---- lifecycle ------------------------------------------------------------

    def run(self):
        if self.typer.error:
            print(f"[wayscribe-stt] WARNING: {self.typer.error}", file=sys.stderr)
        print(
            "[wayscribe-stt] running. Toggle dictation with %s"
            % (self.cfg.get("hotkey") or "the extension hotkey")
        )
        Gtk.main()

    def quit(self):
        self.stop()
        self.dbus.emit_update("off")
        Gtk.main_quit()

    def show_settings(self):
        if self._settings_dialog is not None:
            self._settings_dialog.present()
            return
        self._settings_dialog = SettingsDialog(self)
        self._settings_dialog.dialog.connect("destroy", self._settings_destroyed)

    def _settings_destroyed(self, _dlg):
        self._settings_dialog = None

    # ---- model ------------------------------------------------------------------

    def model_loading_mode(self):
        return self.cfg.model_loading_mode()

    def _load_model(self):
        started = self.transcriber.load_async(
            lambda: GLib.idle_add(self._model_loaded)
        )
        if started:
            print(f"[wayscribe-stt] loading model: {self.cfg.model_path()}")
        return started

    def _model_loaded(self):
        if self.transcriber.ready:
            print(
                "[wayscribe-stt] model ready: %s (%s, %s)"
                % (self.cfg.model_path(), *self.transcriber.compute)
            )
            if self._pending_start:
                self._pending_start = False
                self.start()
            else:
                self._release_model_if_idle()
        else:
            self._pending_start = False
            print(
                f"[wayscribe-stt] model failed to load: {self.transcriber.error}",
                file=sys.stderr,
            )
            self.dbus.emit_update("error", f"Model failed to load: {self.transcriber.error}")
        return False

    def _release_model_if_idle(self):
        if (
            self.model_loading_mode() == MODEL_LOADING_ON_DEMAND
            and not self.active
            and not self._finishing
            and not self._pending_start
            and self.transcriber.unload()
        ):
            print("[wayscribe-stt] model unloaded to reduce idle memory")
            return True
        return False

    def set_model_loading_mode(self, mode):
        if mode not in (MODEL_LOADING_STARTUP, MODEL_LOADING_ON_DEMAND):
            mode = MODEL_LOADING_STARTUP
        self.cfg.set("model_loading", mode)
        self.dbus.emit_model_loading_mode(mode)
        if mode == MODEL_LOADING_STARTUP:
            if not self.transcriber.ready and not self.transcriber.loading:
                self._load_model()
        else:
            self._release_model_if_idle()
        print(f"[wayscribe-stt] model loading mode: {mode}")

    # ---- hotkey / state ----------------------------------------------------------

    def toggle(self):
        if self.active:
            self.stop()
        elif self._pending_start:
            self._pending_start = False
            self.dbus.emit_update("off")
            self._release_model_if_idle()
            print("[wayscribe-stt] pending dictation cancelled")
        else:
            self.start()

    def start(self):
        if self.active or self._finishing or self._pending_start:
            return
        if not self.transcriber.ready:
            self._pending_start = True
            self.dbus.emit_update(
                "loading",
                "Loading Whisper locally; listening will start automatically\u2026",
            )
            if self.transcriber.loading:
                print("[wayscribe-stt] waiting for model before dictation")
            else:
                self._load_model()
            return
        try:
            self.audio.start()
        except Exception as exc:
            print(f"[wayscribe-stt] microphone error: {exc}", file=sys.stderr)
            self.dbus.emit_update("error", f"Microphone error: {exc}")
            return
        print(f"[wayscribe-stt] dictation started (device: {self.cfg.get('mic_device') or 'default'})")
        self.active = True
        self._last_partial = ""
        self.dbus.emit_update("listening")
        interval = max(0.5, float(self.cfg.get("stream_interval")))
        self._timer_id = GLib.timeout_add(int(interval * 1000), self._stream_tick)

    def stop(self):
        if not self.active:
            return
        self.active = False
        if self._timer_id is not None:
            GLib.source_remove(self._timer_id)
            self._timer_id = None
        self.audio.stop()
        audio = self.audio.all_audio()
        print(f"[wayscribe-stt] dictation stopped, captured {len(audio) / 16000:.1f}s")
        self._finishing = True
        self._final_started_at = time.monotonic()
        self.dbus.emit_update("transcribing", "Transcribing\u2026")
        self.transcriber.submit_final(audio, self._on_final)

    def _on_final(self, result):
        GLib.idle_add(self._handle_final, result)

    def _handle_final(self, result):
        if isinstance(result, Exception):
            self._finishing = False
            print(f"[wayscribe-stt] transcription error: {result}", file=sys.stderr)
            self.dbus.emit_update("error", f"Error: {result}")
            self._release_model_if_idle()
            return False
        text = (result or "").strip()
        elapsed = (
            time.monotonic() - self._final_started_at
            if self._final_started_at is not None
            else 0.0
        )
        if text:
            print(f"[wayscribe-stt] transcript ready in {elapsed:.2f}s: {text}")
            self.dbus.emit_update("typing", tail_preview(text))
            threading.Thread(
                target=self._type_result,
                args=(text,),
                daemon=True,
            ).start()
        else:
            self._finishing = False
            self.dbus.emit_update("off")
            self._release_model_if_idle()
        return False

    def _type_result(self, text):
        started_at = time.monotonic()
        success = self.typer.insert_text(text)
        elapsed = time.monotonic() - started_at
        if success:
            print(
                f"[wayscribe-stt] inserted via {self.typer.last_method or 'input'} "
                f"in {elapsed:.2f}s"
            )
        GLib.idle_add(self._typing_finished, success)

    def _typing_finished(self, success):
        self._finishing = False
        if success:
            self.dbus.emit_update("off")
        else:
            message = self.typer.error or "No typing engine is available."
            print(f"[wayscribe-stt] {message}", file=sys.stderr)
            self.dbus.emit_update("error", message)
        self._release_model_if_idle()
        return False

    def set_hotkey(self, accel: str):
        if not accel:
            return
        self.cfg.set("hotkey", accel)
        try:
            import subprocess
            from pathlib import Path

            from stt.config import EXTENSION_KEY, EXTENSION_SCHEMA, EXTENSION_UUID

            schemas = (
                Path.home()
                / ".local/share/gnome-shell/extensions"
                / EXTENSION_UUID
                / "schemas"
            )
            subprocess.run(
                [
                    "gsettings", "--schemadir", str(schemas), "set",
                    EXTENSION_SCHEMA, EXTENSION_KEY, f"['{accel}']",
                ],
                check=True,
            )
        except Exception:
            pass

    # ---- streaming partials ------------------------------------------------------

    def _stream_tick(self):
        if not self.active:
            return False
        if not self.transcriber.ready or self.transcriber.busy:
            return True
        silence_limit = max(0.0, float(self.cfg.get("auto_stop_silence")))
        if (
            silence_limit > 0
            and self.audio.has_speech
            and self.audio.silence_seconds >= silence_limit * 0.6
        ):
            # Do not start another speculative partial when the final pass is
            # imminent; this keeps auto-finish responsive.
            return True
        audio = self.audio.windowed(self.cfg.get("max_window"))
        self.transcriber.submit_partial(audio, self._on_partial)
        return True

    def _on_partial(self, result):
        if not self.active or isinstance(result, Exception):
            return
        self._last_partial = result
        GLib.idle_add(self._emit_partial)

    def _emit_partial(self):
        if not self.active:
            return
        # Keep the live end of a long partial visible; the final pass still
        # receives the complete recording.
        text = tail_preview(self._last_partial)
        state = "speaking" if self.audio.state == "speaking" else "listening"
        self.dbus.emit_update(state, text)

    def _tick_state(self):
        if self.active and not self._finishing:
            silence_limit = max(0.0, float(self.cfg.get("auto_stop_silence")))
            if (
                silence_limit > 0
                and self.audio.has_speech
                and self.audio.silence_seconds >= silence_limit
            ):
                print(
                    "[wayscribe-stt] silence detected; finishing dictation "
                    f"after {self.audio.silence_seconds:.1f}s"
                )
                self.stop()
                return True
            self._emit_partial()
        return True


def _show_settings_in_running_instance() -> bool:
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        bus.call_sync(
            APP_NAME,
            APP_PATH,
            APP_NAME,
            "ShowSettings",
            None,
            None,
            Gio.DBusCallFlags.NONE,
            2000,
            None,
        )
        return True
    except GLib.Error:
        return False


def main():
    if "--settings" in sys.argv and _show_settings_in_running_instance():
        return
    app = STTApp()
    if "--settings" in sys.argv:
        GLib.idle_add(app.show_settings)
    app.run()


if __name__ == "__main__":
    main()
