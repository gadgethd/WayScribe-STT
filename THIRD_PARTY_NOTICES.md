# Third-party notices

WayScribe-STT is distributed under GPL-3.0-or-later. The following separately
licensed components are used or downloaded by the project.

## OpenAI Whisper

- Project: <https://github.com/openai/whisper>
- Copyright: Copyright (c) 2022 OpenAI
- License: MIT

OpenAI states that both the Whisper code and model weights are released under
the MIT License.

## SYSTRAN faster-whisper-small

- Model: <https://huggingface.co/Systran/faster-whisper-small>
- Exact revision: `536b0662742c02347bc0e980a01041f333bce120`
- Conversion software: <https://github.com/SYSTRAN/faster-whisper>
- Copyright: Copyright (c) 2023 SYSTRAN
- License: MIT

The downloaded files are a CTranslate2 conversion of `openai/whisper-small`.

## Silero VAD

- Project: <https://github.com/snakers4/silero-vad>
- Copyright: Copyright (c) 2020-present Silero Team
- License: MIT

WayScribe-STT includes `stt/silero_vad.onnx`. Its SHA-256 is
`1a153a22f4509e292a94e67d6f9b85e8deb25b4988682b7e174c65279d8788e3`.

## MIT license text for the components above

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

## Runtime dependencies

Python packages are installed from PyPI rather than copied into this source
repository. Direct and material transitive dependencies include:

| Component | License |
|---|---|
| faster-whisper | MIT |
| CTranslate2 | MIT |
| sounddevice | MIT |
| ONNX Runtime | MIT |
| NumPy | BSD-3-Clause |
| PyAV | BSD-3-Clause |
| Hugging Face Hub | Apache-2.0 |
| tokenizers | Apache-2.0 |

Fedora installs `ydotool` (AGPL-3.0-only), `wl-clipboard`
(GPL-3.0-or-later), PyGObject and GTK as separate system components. They are
not vendored in this repository. Their packages provide their complete license
texts and notices.
