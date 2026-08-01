"""D-Bus service called by the WayScribe-STT GNOME Shell extension."""

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib

APP_NAME = "io.github.gadgethd.WayScribeSTT"
APP_PATH = "/io/github/gadgethd/WayScribeSTT"

INTROSPECTION = """<node>
  <interface name="io.github.gadgethd.WayScribeSTT">
    <method name="Toggle"/>
    <method name="Start"/>
    <method name="Stop"/>
    <method name="Quit"/>
    <method name="ShowSettings"/>
    <method name="GetModelLoadingMode">
      <arg type="s" name="mode" direction="out"/>
    </method>
    <method name="SetModelLoadingMode">
      <arg type="s" name="mode" direction="in"/>
    </method>
    <method name="SetHotkey">
      <arg type="s" name="hotkey" direction="in"/>
    </method>
    <signal name="Update">
      <arg type="s" name="state"/>
      <arg type="s" name="text"/>
    </signal>
    <signal name="ModelLoadingModeChanged">
      <arg type="s" name="mode"/>
    </signal>
  </interface>
</node>"""


class DBusService:
    def __init__(self, app):
        self.app = app
        self._node = Gio.DBusNodeInfo.new_for_xml(INTROSPECTION)
        self._bus = None
        self._owner_id = None

    def start(self) -> None:
        self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self._bus.register_object(APP_PATH, self._node.interfaces[0], self._on_method_call, None, None)
        self._owner_id = Gio.bus_own_name_on_connection(
            self._bus, APP_NAME, Gio.BusNameOwnerFlags.NONE, None, None
        )

    def emit_update(self, state: str, text: str = "") -> None:
        if self._bus is None:
            return
        self._bus.emit_signal(
            None, APP_PATH, APP_NAME, "Update", GLib.Variant("(ss)", (state, text))
        )

    def emit_model_loading_mode(self, mode: str) -> None:
        if self._bus is None:
            return
        self._bus.emit_signal(
            None,
            APP_PATH,
            APP_NAME,
            "ModelLoadingModeChanged",
            GLib.Variant("(s)", (mode,)),
        )

    def _on_method_call(self, conn, sender, obj_path, iface, method, params, invocation):
        if method == "Toggle":
            self.app.toggle()
        elif method == "Start":
            self.app.start()
        elif method == "Stop":
            self.app.stop()
        elif method == "Quit":
            self.app.quit()
        elif method == "ShowSettings":
            self.app.show_settings()
        elif method == "GetModelLoadingMode":
            invocation.return_value(
                GLib.Variant("(s)", (self.app.model_loading_mode(),))
            )
            return
        elif method == "SetModelLoadingMode":
            self.app.set_model_loading_mode(params.unpack()[0])
        elif method == "SetHotkey":
            self.app.set_hotkey(params.unpack()[0])
        invocation.return_value(None)
