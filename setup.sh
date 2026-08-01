#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UUID="wayscribe-stt@gadgethd.github.io"
SCHEMA="org.gnome.shell.extensions.wayscribe-stt"
LEGACY_UUID="stt-hotkey@fedora-stt"
AUTOSTART_DIR="$HOME/.config/autostart"
APPLICATIONS_DIR="$HOME/.local/share/applications"
VENV_DIR="$PROJECT_DIR/.venv"
MODEL_DIR="$PROJECT_DIR/whisper"
CONFIG_DIR="$HOME/.config/wayscribe-stt"
LEGACY_CONFIG="$HOME/.config/fedora-stt/config.json"
BUILD_DIR="$(mktemp -d)"
YDOTOOL_OVERRIDE="$(mktemp)"

cleanup() {
    rm -rf "$BUILD_DIR"
    rm -f "$YDOTOOL_OVERRIDE"
}
trap cleanup EXIT

missing_model_files=()
for model_file in config.json model.bin tokenizer.json vocabulary.txt; do
    if [[ ! -s "$MODEL_DIR/$model_file" ]]; then
        missing_model_files+=("$model_file")
    fi
done
if (( ${#missing_model_files[@]} > 0 )); then
    echo "WayScribe-STT needs the faster-whisper-small model before installation."
    echo "Missing from $MODEL_DIR: ${missing_model_files[*]}"
    echo ""
    echo "Download and verify it with:"
    echo "    ./scripts/download-model.sh"
    echo ""
    echo "See MODEL.md for the manual download procedure."
    exit 1
fi

echo "==> Installing Fedora packages (sudo needed)"
sudo dnf install -y \
    curl desktop-file-utils glib2 gnome-shell gtk3 python3 python3-gobject \
    python3-pip portaudio wl-clipboard ydotool

# Fedora starts ydotoold as root and its default socket is mode 0600. Give
# only the installing desktop user access to that socket; membership of the
# broad input group neither fixes the socket nor is needed.
cat > "$YDOTOOL_OVERRIDE" <<EOF
[Service]
ExecStart=
ExecStart=/usr/bin/ydotoold --socket-own=$(id -u):$(id -g) --socket-perm=0660
EOF
sudo rm -f /etc/systemd/system/ydotool.service.d/90-fedora-stt.conf
sudo install -D -m 0644 "$YDOTOOL_OVERRIDE" \
    /etc/systemd/system/ydotool.service.d/90-wayscribe-stt.conf
sudo systemctl daemon-reload
sudo systemctl enable ydotool.service
sudo systemctl restart ydotool.service

echo "==> Installing Python dependencies in an isolated environment"
# PyGObject and GTK come from Fedora packages, so the virtual environment must
# retain access to system site packages.
python3 -m venv --system-site-packages "$VENV_DIR"
"$VENV_DIR/bin/python" -m pip install --upgrade pip
"$VENV_DIR/bin/python" -m pip install --upgrade -r "$PROJECT_DIR/requirements.txt"

echo "==> Ensuring the optional Silero VAD model is available"
SILERO="$PROJECT_DIR/stt/silero_vad.onnx"
SILERO_REVISION="bfdc0193023f121ea5b3cc7b176dbed570a68a59"
SILERO_SHA256="1a153a22f4509e292a94e67d6f9b85e8deb25b4988682b7e174c65279d8788e3"
if [[ ! -f "$SILERO" ]]; then
    SILERO_DOWNLOAD="$BUILD_DIR/silero_vad.onnx"
    if curl --fail --location --max-time 60 --output "$SILERO_DOWNLOAD" \
        "https://raw.githubusercontent.com/snakers4/silero-vad/$SILERO_REVISION/src/silero_vad/data/silero_vad.onnx" \
        && echo "$SILERO_SHA256  $SILERO_DOWNLOAD" | sha256sum --check --status; then
        install -m 0644 "$SILERO_DOWNLOAD" "$SILERO"
    else
        echo "    Download failed; WayScribe-STT will use energy-based voice detection."
    fi
fi

echo "==> Installing the GNOME Shell extension"
glib-compile-schemas --strict --dry-run "$PROJECT_DIR/extension/schemas"
gnome-extensions pack --force --out-dir="$BUILD_DIR" \
    --extra-source=LICENSE --extra-source=COPYRIGHT "$PROJECT_DIR/extension"
if gnome-extensions list | grep -Fqx "$LEGACY_UUID"; then
    echo "    Removing the pre-release Fedora-STT extension identity."
    gnome-extensions disable "$LEGACY_UUID" 2>/dev/null || true
    gnome-extensions uninstall "$LEGACY_UUID"
fi
if gnome-extensions list --enabled | grep -Fqx "$UUID"; then
    gnome-extensions disable "$UUID"
fi
gnome-extensions install --force "$BUILD_DIR/$UUID.shell-extension.zip"

if gnome-extensions enable "$UUID" 2>/dev/null; then
    echo "    Extension enabled."
else
    # GNOME Shell does not discover a newly installed extension until the next
    # login on Wayland. Queue the UUID in Shell's settings now so that the new
    # session enables it instead of merely discovering it in a disabled state.
    if "$VENV_DIR/bin/python" - "$UUID" "$LEGACY_UUID" <<'PY'
import sys

from gi.repository import Gio

uuid, legacy_uuid = sys.argv[1:]
settings = Gio.Settings.new("org.gnome.shell")
enabled = [item for item in settings.get_strv("enabled-extensions") if item != legacy_uuid]
disabled = [item for item in settings.get_strv("disabled-extensions") if item != uuid]
if uuid not in enabled:
    enabled.append(uuid)
settings.set_strv("enabled-extensions", enabled)
settings.set_strv("disabled-extensions", disabled)
Gio.Settings.sync()
PY
    then
        echo "    Extension installed and queued for enablement at the next login."
    else
        echo "    Extension installed; enable it after logging back in with:"
        echo "        gnome-extensions enable $UUID"
    fi
fi

echo "==> Configuring the user-defined shortcut"
if [[ ! -f "$CONFIG_DIR/config.json" && -f "$LEGACY_CONFIG" ]]; then
    install -D -m 0600 "$LEGACY_CONFIG" "$CONFIG_DIR/config.json"
fi
HOTKEY=""
if [[ -t 0 ]]; then
    read -r -p "Assign Ctrl+Space to WayScribe-STT now? [y/N] " hotkey_reply || true
    case "${hotkey_reply:-}" in
        y|Y|yes|YES|Yes) HOTKEY="<Control>space" ;;
    esac
fi
SCHEMA_DIR="$HOME/.local/share/gnome-shell/extensions/$UUID/schemas"
if [[ -n "$HOTKEY" ]]; then
    gsettings --schemadir "$SCHEMA_DIR" set "$SCHEMA" keybinding "['$HOTKEY']"
fi
"$VENV_DIR/bin/python" - "$PROJECT_DIR" "$HOTKEY" <<'PY'
import sys

sys.path.insert(0, sys.argv[1])
from stt.config import Config

Config().set("hotkey", sys.argv[2])
PY

echo "==> Installing autostart and Settings launchers"
mkdir -p "$AUTOSTART_DIR" "$APPLICATIONS_DIR"
rm -f "$AUTOSTART_DIR/fedora-stt.desktop"
"$VENV_DIR/bin/python" - \
    "$VENV_DIR/bin/python" \
    "$PROJECT_DIR/main.py" \
    "$PROJECT_DIR/wayscribe-stt.desktop" \
    "$AUTOSTART_DIR/wayscribe-stt.desktop" \
    "$PROJECT_DIR/wayscribe-stt-settings.desktop" \
    "$APPLICATIONS_DIR/wayscribe-stt-settings.desktop" <<'PY'
import sys
from pathlib import Path


def desktop_exec_arg(value):
    value = value.replace("\\", "\\\\").replace('"', '\\"')
    value = value.replace("`", "\\`").replace("$", "\\$")
    return f'"{value}"'


python, main = map(Path, sys.argv[1:3])
paths = list(map(Path, sys.argv[3:]))
for template, destination in zip(paths[::2], paths[1::2]):
    text = template.read_text()
    text = text.replace("__PYTHON__", desktop_exec_arg(str(python)))
    text = text.replace("__MAIN__", desktop_exec_arg(str(main)))
    destination.write_text(text)
PY
if command -v desktop-file-validate >/dev/null; then
    desktop-file-validate "$AUTOSTART_DIR/wayscribe-stt.desktop"
    desktop-file-validate "$APPLICATIONS_DIR/wayscribe-stt-settings.desktop"
fi
if command -v update-desktop-database >/dev/null; then
    update-desktop-database "$APPLICATIONS_DIR"
fi

echo ""
echo "WayScribe-STT is installed. Log out and back in, then start dictating."
if [[ -n "$HOTKEY" ]]; then
    echo "Shortcut: Ctrl+Space"
else
    echo "No shortcut was assigned. Open 'WayScribe-STT Settings' from the app grid."
fi
echo "Manual start: $VENV_DIR/bin/python $PROJECT_DIR/main.py"
