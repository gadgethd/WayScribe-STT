# WayScribe-STT

[![CI](https://github.com/gadgethd/WayScribe-STT/actions/workflows/ci.yml/badge.svg)](https://github.com/gadgethd/WayScribe-STT/actions/workflows/ci.yml)

WayScribe-STT is private, offline, system-wide speech-to-text dictation for GNOME
on Wayland. Press a global shortcut, speak naturally, and WayScribe-STT transcribes
the complete recording locally before pasting it into the focused application.

Audio and transcripts are not uploaded to a transcription service. WayScribe-STT
uses a local CTranslate2 conversion of OpenAI's Whisper model.

## Features

- Global, user-defined GNOME Shell shortcut.
- Native Shell overlay with a live rolling transcript.
- Complete final transcription for recordings of any length supported by
  available memory.
- Automatic finish after a configurable period of silence.
- Fast plain-text paste using `Ctrl+Shift+V`, with key-by-key fallback.
- Local CPU (`int8`) or NVIDIA CUDA (`float16`) inference.
- No account, cloud API key, telemetry, or saved audio.

## Supported system

The initial release is tested on:

- Fedora Linux 44 Workstation
- GNOME Shell 50.3 on Wayland
- Python 3.14
- x86-64

The code may work on older GNOME releases, but only GNOME 50 is currently
declared in the extension metadata. The installer uses `dnf` and is therefore
Fedora-specific for now.

## Architecture

```text
GNOME shortcut / overlay
          |
          | session D-Bus: io.github.gadgethd.WayScribeSTT
          v
Python recorder -> local faster-whisper model -> wl-copy -> ydotool
```

The GNOME extension owns the shortcut and overlay so the overlay never steals
keyboard focus. A separate Python companion process records and transcribes
audio. The extension package contains no Python modules, model weights or
native binaries.

## Installation

### 1. Clone the repository

```bash
git clone https://github.com/gadgethd/WayScribe-STT.git
cd WayScribe-STT
```

### 2. Download the Whisper model

The model is not stored in GitHub because it is approximately 486 MB. Download
the pinned and verified model with:

```bash
./scripts/download-model.sh
```

The script installs these files in the required `whisper/` folder:

```text
WayScribe-STT/
└── whisper/
    ├── config.json
    ├── model.bin
    ├── tokenizer.json
    └── vocabulary.txt
```

It downloads the exact `Systran/faster-whisper-small` revision used during
development and verifies every SHA-256 checksum before installing anything.
For manual downloads, provenance, checksums and alternative model instructions,
see [MODEL.md](MODEL.md).

### 3. Install WayScribe-STT

```bash
./setup.sh
```

The installer will:

1. install the Fedora packages `wl-clipboard`, `ydotool`, PortAudio, GTK and
   PyGObject;
2. configure the `ydotoold` socket for the current desktop user;
3. create `.venv/` and install the tested Python dependencies;
4. validate and install the GNOME Shell extension;
5. ask whether to assign `Ctrl+Space` as your user-defined shortcut; and
6. install the autostart entry and WayScribe-STT Settings launcher.

The system service change requires `sudo`. Review [setup.sh](setup.sh) before
running it if you want to inspect every privileged operation.

### 4. Log out and back in

A login cycle is normally required after installing a new GNOME Shell
extension on Wayland. If it is not enabled automatically, run:

```bash
gnome-extensions enable wayscribe-stt@gadgethd.github.io
```

Start the companion manually if required:

```bash
.venv/bin/python main.py
```

### Upgrading from the private Fedora-STT development build

`setup.sh` migrates the existing configuration, removes the obsolete extension
identity and autostart entry, and replaces the old `ydotoold` drop-in. The model
already in `whisper/` is reused, so it does not need to be downloaded again.

## Using WayScribe-STT

1. Place the text cursor in any application.
2. Press your chosen shortcut.
3. Speak for as long as needed.
4. Pause for three seconds or press the shortcut again.
5. The complete transcript is pasted into the focused application.

WayScribe-STT uses `Ctrl+Shift+V` for plain-text paste. This prevents terminals and
tools such as Codex from treating a normal clipboard paste as an image.

Open **WayScribe-STT Settings** from the application grid to change:

- the global shortcut;
- microphone;
- language;
- model folder;
- CPU or CUDA inference;
- model loading at startup or only when dictation begins; and
- silence auto-finish timeout.

The default **At app startup** mode keeps Whisper in memory for the quickest
first dictation. Choose **When dictation starts** to keep idle RAM use lower.
The first shortcut press then shows a loading state and starts listening as soon
as the local model is ready. WayScribe-STT releases the model again after the
transcript has been pasted. The same option is available by right-clicking the
dictation overlay and toggling **Load model only when needed**.

You can also open Settings from a terminal:

```bash
.venv/bin/python main.py --settings
```

## Troubleshooting

### Extension is installed but the shortcut does nothing

```bash
gnome-extensions info wayscribe-stt@gadgethd.github.io
gsettings get org.gnome.shell disable-user-extensions
journalctl --user -b _COMM=gnome-shell
```

If GNOME disabled user extensions after an earlier Shell failure, restore them
after installing the current extension:

```bash
gsettings set org.gnome.shell disable-user-extensions false
```

### Model does not load

Verify the required files:

```bash
./scripts/download-model.sh
```

The downloader is safe to rerun. A failed or mismatched download is discarded
before it can replace the model directory.

### CUDA is unavailable

WayScribe-STT automatically retries with CPU `int8` inference when CUDA loading
fails. Select CPU explicitly in Settings if CUDA is not installed. GPU mode
expects the CUDA 12 cuBLAS runtime; the installer deliberately does not install
proprietary NVIDIA components.

### Text is copied but not pasted

Check the virtual-input daemon and socket:

```bash
systemctl status ydotool.service
ls -l /run/ydotool.sock /var/run/ydotool.sock /tmp/.ydotool_socket 2>/dev/null
```

## Privacy and security

- Microphone audio is processed locally and held in memory for the active
  dictation; WayScribe-STT does not save recordings.
- There is no telemetry or network transcription.
- The model downloader and Python package installer require network access
  during installation.
- The completed transcript remains on the Wayland clipboard after pasting.
- `ydotoold` is a privileged virtual-input service. The installer restricts
  its socket to the installing desktop user, but any process running as that
  user may be able to request synthetic keyboard input.

## Uninstall

```bash
gnome-extensions disable wayscribe-stt@gadgethd.github.io
gnome-extensions uninstall wayscribe-stt@gadgethd.github.io
rm -f ~/.config/autostart/wayscribe-stt.desktop
rm -f ~/.local/share/applications/wayscribe-stt-settings.desktop
sudo rm -f /etc/systemd/system/ydotool.service.d/90-wayscribe-stt.conf
sudo systemctl daemon-reload
```

The cloned directory, downloaded model and `~/.config/wayscribe-stt/` settings can
then be removed if they are no longer needed. WayScribe-STT does not remove the
Fedora `ydotool` or `wl-clipboard` packages because other applications may use
them.

## Development

Run the unit tests and extension validation with:

```bash
python3 -m unittest discover -s tests -v
glib-compile-schemas --strict --dry-run extension/schemas
gnome-extensions pack --force \
  --extra-source=LICENSE --extra-source=COPYRIGHT extension
```

The extension is intentionally unminified and contains only reviewable GJS,
CSS, a GSettings schema and its GPL license.

## License and attribution

WayScribe-STT is licensed under the GNU General Public License v3.0 or later. See
[LICENSE](LICENSE).

Whisper, the converted model, Silero VAD and runtime dependencies remain under
their respective upstream licenses. See
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

WayScribe-STT is an independent project and is not affiliated with or endorsed by
the Fedora Project, Red Hat, GNOME, SYSTRAN or OpenAI. Fedora is a registered
trademark of Red Hat, Inc. or its subsidiaries in the United States and other
countries.
