# Contributing to WayScribe-STT

Bug reports, compatibility results and focused pull requests are welcome.
Please do not include private recordings, transcripts, credentials or other
sensitive clipboard content in an issue.

## Development setup

1. Follow the installation instructions in `README.md`.
2. Create a branch for one focused change.
3. Add or update tests for behavioural changes.
4. Run the complete validation commands below.
5. Explain the user-visible effect and tested GNOME/Fedora versions in the
   pull request.

## Validation

```bash
python3 -m unittest discover -s tests -v
bash -n setup.sh scripts/download-model.sh
glib-compile-schemas --strict --dry-run extension/schemas
gnome-extensions pack --force \
  --extra-source=LICENSE --extra-source=COPYRIGHT extension
desktop-file-validate wayscribe-stt.desktop
desktop-file-validate wayscribe-stt-settings.desktop
```

Runtime changes to the extension should be tested in a real or nested GNOME
Shell session. Only add a version to `shell-version` after testing it.

## Licensing

Contributions are accepted under `GPL-3.0-or-later`, the project license. Do
not copy code, model files or artwork into the project without recording its
source, copyright and compatible license.
