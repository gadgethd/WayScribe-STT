# Whisper model setup

WayScribe-STT requires a local model converted for CTranslate2. Model weights are
not committed to this repository because the recommended model is approximately
486 MB.

## Recommended download

From the repository root, run:

```bash
./scripts/download-model.sh
```

The downloader retrieves the following immutable upstream revision:

```text
Repository: Systran/faster-whisper-small
Revision:   536b0662742c02347bc0e980a01041f333bce120
License:    MIT
Source:     https://huggingface.co/Systran/faster-whisper-small
```

It writes the verified files to `whisper/`, the default model folder expected
by WayScribe-STT.

## Manual download

If you do not want to run the helper script, execute these commands from the
repository root:

```bash
MODEL_REVISION=536b0662742c02347bc0e980a01041f333bce120
MODEL_BASE_URL="https://huggingface.co/Systran/faster-whisper-small/resolve/$MODEL_REVISION"
mkdir -p whisper
curl --fail --location --output whisper/config.json "$MODEL_BASE_URL/config.json"
curl --fail --location --output whisper/model.bin "$MODEL_BASE_URL/model.bin"
curl --fail --location --output whisper/tokenizer.json "$MODEL_BASE_URL/tokenizer.json"
curl --fail --location --output whisper/vocabulary.txt "$MODEL_BASE_URL/vocabulary.txt"
```

Verify the files before starting WayScribe-STT:

```bash
sha256sum whisper/config.json whisper/model.bin whisper/tokenizer.json whisper/vocabulary.txt
```

Expected output:

```text
b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828  whisper/config.json
3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671  whisper/model.bin
fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab  whisper/tokenizer.json
34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913  whisper/vocabulary.txt
```

Do not continue if any checksum differs. Delete the mismatched file and
download it again from the pinned revision.

## Folder requirements

The default layout must be:

```text
WayScribe-STT/
├── main.py
├── whisper/
│   ├── config.json
│   ├── model.bin
│   ├── tokenizer.json
│   └── vocabulary.txt
└── ...
```

The `whisper/` directory is excluded by `.gitignore`; downloading a model will
not accidentally add hundreds of megabytes to a commit.

## Using another model

WayScribe-STT accepts another local **CTranslate2 Whisper model directory**. It
cannot load the original PyTorch `.pt` checkpoint directly.

1. Download or convert a faster-whisper-compatible model.
2. Keep all of that model's files together in one directory.
3. Open WayScribe-STT Settings.
4. Select the directory under **Model folder**.
5. Restart WayScribe-STT.

Model memory use and transcription speed vary substantially. The `small` model
is the tested balance for this project.

## Model licensing

OpenAI releases Whisper code and model weights under the MIT License. The
SYSTRAN CTranslate2 conversion used here is also marked MIT. WayScribe-STT does not
relicense those files; upstream notices are preserved in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
