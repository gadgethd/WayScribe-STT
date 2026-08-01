"""Settings dialog (GTK3).

The dictation indicator itself is rendered inside GNOME Shell by the
WayScribe-STT extension (D-Bus Update signals) so it can never steal focus.
"""

import subprocess
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk

from . import config as cfgmod
from .config import (
    EXTENSION_KEY,
    EXTENSION_SCHEMA,
    EXTENSION_UUID,
    MODEL_LOADING_ON_DEMAND,
    MODEL_LOADING_STARTUP,
)


class SettingsDialog:
    def __init__(self, app):
        self.app = app
        self.cfg = app.cfg
        self._recording = False
        self._pending_hotkey = self.cfg.get("hotkey")

        self.dialog = Gtk.Dialog(title="WayScribe-STT Settings", modal=True)
        self.dialog.set_default_size(460, -1)
        self.dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        self.dialog.add_button("Save", Gtk.ResponseType.OK)
        area = self.dialog.get_content_area()
        area.set_margin_top(12)
        area.set_margin_bottom(12)
        area.set_margin_start(12)
        area.set_margin_end(12)

        grid = Gtk.Grid(column_spacing=12, row_spacing=8)
        grid.set_halign(Gtk.Align.FILL)
        area.add(grid)

        # Hotkey
        grid.attach(self._label("Hotkey"), 0, 0, 1, 1)
        self.hotkey_label = Gtk.Label(label=self._accel_display(self._pending_hotkey))
        self.hotkey_label.set_halign(Gtk.Align.START)
        self.hotkey_label.set_hexpand(True)
        self.hotkey_btn = Gtk.Button(label="Change\u2026")
        self.hotkey_btn.connect("clicked", self._start_recording)
        grid.attach(self.hotkey_label, 1, 0, 1, 1)
        grid.attach(self.hotkey_btn, 2, 0, 1, 1)

        # Microphone
        grid.attach(self._label("Microphone"), 0, 1, 1, 1)
        self.mic_combo = Gtk.ComboBoxText()
        self.mic_combo.append("", "System default")
        try:
            import sounddevice as sd

            for i, d in enumerate(sd.query_devices()):
                if d.get("max_input_channels", 0) > 0:
                    self.mic_combo.append(d.get("name", f"Device {i}"), f"{i}: {d.get('name', '')}")
        except Exception:
            pass
        self._select_mic()
        grid.attach(self.mic_combo, 1, 1, 2, 1)

        # Language
        grid.attach(self._label("Language"), 0, 2, 1, 1)
        self.lang_entry = Gtk.Entry(text=self.cfg.get("language"))
        self.lang_entry.set_width_chars(8)
        grid.attach(self.lang_entry, 1, 2, 2, 1)

        # Model path
        grid.attach(self._label("Model folder"), 0, 3, 1, 1)
        self.model_entry = Gtk.Entry(text=self.cfg.get("model_path"))
        self.model_entry.set_hexpand(True)
        browse = Gtk.Button(label="Browse\u2026")
        browse.connect("clicked", self._browse_model)
        grid.attach(self.model_entry, 1, 3, 1, 1)
        grid.attach(browse, 2, 3, 1, 1)

        # Compute
        grid.attach(self._label("Compute"), 0, 4, 1, 1)
        self.compute_combo = Gtk.ComboBoxText()
        self.compute_combo.append("cuda", "GPU (CUDA, float16)")
        self.compute_combo.append("cpu", "CPU (int8)")
        self.compute_combo.set_active(0 if self.cfg.get("compute") == "cuda" else 1)
        grid.attach(self.compute_combo, 1, 4, 2, 1)

        # Model lifecycle
        grid.attach(self._label("Model loading"), 0, 5, 1, 1)
        self.model_loading_combo = Gtk.ComboBoxText()
        self.model_loading_combo.append(
            MODEL_LOADING_STARTUP,
            "At app startup (fastest first use)",
        )
        self.model_loading_combo.append(
            MODEL_LOADING_ON_DEMAND,
            "When dictation starts (lower idle RAM)",
        )
        self.model_loading_combo.set_active_id(self.cfg.model_loading_mode())
        grid.attach(self.model_loading_combo, 1, 5, 2, 1)

        # Silence auto-finish
        grid.attach(self._label("Auto-finish"), 0, 6, 1, 1)
        auto_finish_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        silence_seconds = max(0.0, float(self.cfg.get("auto_stop_silence")))
        self.auto_finish_check = Gtk.CheckButton(label="After")
        self.auto_finish_check.set_active(silence_seconds > 0)
        self.auto_finish_spin = Gtk.SpinButton.new_with_range(0.5, 5.0, 0.1)
        self.auto_finish_spin.set_digits(1)
        self.auto_finish_spin.set_value(silence_seconds or 3.0)
        self.auto_finish_spin.set_sensitive(silence_seconds > 0)
        self.auto_finish_check.connect(
            "toggled",
            lambda button: self.auto_finish_spin.set_sensitive(button.get_active()),
        )
        auto_finish_box.pack_start(self.auto_finish_check, False, False, 0)
        auto_finish_box.pack_start(self.auto_finish_spin, False, False, 0)
        auto_finish_box.pack_start(Gtk.Label(label="seconds of silence"), False, False, 0)
        grid.attach(auto_finish_box, 1, 6, 2, 1)

        hint = Gtk.Label(
            label="Model folder / compute changes apply the next time the model loads.",
            xalign=0.0,
        )
        hint.get_style_context().add_class("dim-label")
        area.add(hint)

        self.dialog.connect("key-press-event", self._on_key)
        self.dialog.connect("response", self._on_response)
        self.dialog.show_all()

    def present(self):
        self.dialog.present()

    @staticmethod
    def _label(text: str) -> Gtk.Label:
        lbl = Gtk.Label(label=text)
        lbl.set_halign(Gtk.Align.START)
        return lbl

    @staticmethod
    def _accel_display(accel: str) -> str:
        return accel if accel else "(none)"

    def _select_mic(self) -> None:
        device = self.cfg.get("mic_device")
        model = self.mic_combo.get_model()
        if not device:
            self.mic_combo.set_active(0)
            return
        for i, row in enumerate(model):
            if device and device.lower() in str(row[0]).lower():
                self.mic_combo.set_active(i)
                return
        self.mic_combo.set_active(0)

    # ---- hotkey recording -----------------------------------------------------

    def _start_recording(self, _btn) -> None:
        self._recording = True
        self.hotkey_label.set_text("Press the new combination\u2026 (Esc to cancel)")
        self.dialog.grab_add()

    def _on_key(self, _win, event) -> bool:
        if not self._recording:
            return False
        if event.keyval == Gdk.KEY_Escape:
            self._recording = False
            self.dialog.grab_remove()
            self.hotkey_label.set_text(self._accel_display(self._pending_hotkey))
            return True
        keyname = Gdk.keyval_name(event.keyval) or ""
        if keyname in (
            "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R",
            "Super_L", "Super_R", "Meta_L", "Meta_R",
        ):
            return True
        accel = Gtk.accelerator_name(event.keyval, event.state)
        if accel and accel.lower() not in ("esc", "space"):
            self._pending_hotkey = accel
        self._recording = False
        self.dialog.grab_remove()
        self.hotkey_label.set_text(self._accel_display(self._pending_hotkey))
        return True

    def _browse_model(self, _btn) -> None:
        chooser = Gtk.FileChooserDialog(
            title="Select Whisper model folder",
            transient_for=self.dialog,
            action=Gtk.FileChooserAction.SELECT_FOLDER,
        )
        chooser.add_button("Cancel", Gtk.ResponseType.CANCEL)
        chooser.add_button("Select", Gtk.ResponseType.OK)
        chooser.set_filename(str(cfgmod.resolve_path(self.model_entry.get_text())))
        if chooser.run() == Gtk.ResponseType.OK:
            self.model_entry.set_text(chooser.get_filename())
        chooser.destroy()

    # ---- save -----------------------------------------------------------------

    def _on_response(self, _dlg, response) -> None:
        if response == Gtk.ResponseType.OK:
            self._save()
        self.dialog.destroy()

    def _save(self) -> None:
        self.cfg.set("hotkey", self._pending_hotkey)
        mic = self.mic_combo.get_active_id() or None
        self.cfg.set("mic_device", mic)
        self.cfg.set("language", self.lang_entry.get_text().strip() or "en")
        self.cfg.set("model_path", self.model_entry.get_text().strip())
        if self.compute_combo.get_active_id() == "cuda":
            self.cfg.set("compute", "cuda")
            self.cfg.set("compute_type", "float16")
        else:
            self.cfg.set("compute", "cpu")
            self.cfg.set("compute_type", "int8")
        self.app.set_model_loading_mode(
            self.model_loading_combo.get_active_id() or MODEL_LOADING_STARTUP
        )
        self.cfg.set(
            "auto_stop_silence",
            self.auto_finish_spin.get_value() if self.auto_finish_check.get_active() else 0.0,
        )
        self._apply_hotkey(self._pending_hotkey)

    def _apply_hotkey(self, accel: str) -> None:
        if not accel:
            return
        schemas = (
            Path.home()
            / ".local/share/gnome-shell/extensions"
            / EXTENSION_UUID
            / "schemas"
        )
        try:
            subprocess.run(
                [
                    "gsettings", "--schemadir", str(schemas), "set",
                    EXTENSION_SCHEMA, EXTENSION_KEY, f"['{accel}']",
                ],
                check=True,
            )
        except Exception as exc:
            self._warn(f"Could not update the extension hotkey: {exc}")

    def _warn(self, text: str) -> None:
        dlg = Gtk.MessageDialog(
            transient_for=self.dialog,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.OK,
            text=text,
        )
        dlg.run()
        dlg.destroy()
