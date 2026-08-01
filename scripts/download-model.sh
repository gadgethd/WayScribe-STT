#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
MODEL_DIR="${WAYSCRIBE_STT_MODEL_DIR:-$PROJECT_DIR/whisper}"
MODEL_REVISION="536b0662742c02347bc0e980a01041f333bce120"
MODEL_BASE_URL="https://huggingface.co/Systran/faster-whisper-small/resolve/$MODEL_REVISION"
MODEL_FILES=(config.json model.bin tokenizer.json vocabulary.txt)
MODEL_SHA256=(
    b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828
    3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671
    fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab
    34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913
)
DOWNLOAD_DIR="$(mktemp -d)"

cleanup() {
    rm -rf "$DOWNLOAD_DIR"
}
trap cleanup EXIT

if ! command -v curl >/dev/null; then
    echo "curl is required. On Fedora Linux: sudo dnf install curl" >&2
    exit 1
fi

echo "Downloading faster-whisper-small revision ${MODEL_REVISION:0:12}"
echo "Destination: $MODEL_DIR"
echo "The download is approximately 486 MB."
for index in "${!MODEL_FILES[@]}"; do
    model_file="${MODEL_FILES[$index]}"
    echo "  -> $model_file"
    curl --fail --location --retry 3 --output "$DOWNLOAD_DIR/$model_file" \
        "$MODEL_BASE_URL/$model_file"
done

for index in "${!MODEL_FILES[@]}"; do
    model_file="${MODEL_FILES[$index]}"
    expected="${MODEL_SHA256[$index]}"
    echo "$expected  $DOWNLOAD_DIR/$model_file" | sha256sum --check --status || {
        echo "Checksum verification failed for $model_file" >&2
        exit 1
    }
done

mkdir -p "$MODEL_DIR"
for model_file in "${MODEL_FILES[@]}"; do
    install -m 0644 "$DOWNLOAD_DIR/$model_file" "$MODEL_DIR/$model_file"
done

echo "Model downloaded and verified successfully."
echo "Next step: ./setup.sh"
