#!/usr/bin/env bash
# Install the skill-local dependencies for the selected TTS workflow.
set -euo pipefail

usage() {
  printf '%s\n' \
    'Usage: setup_runtime.sh [--native|--python|--asr]' \
    '  --native  Install the native narration adapter dependencies (default).' \
    '  --python  Also install Python VoxCPM2 and its PyTorch backend.' \
    '  --asr     Also install the optional Whisper-based transcript tools.'
}

mode="${1:---native}"
case "$mode" in
  --help|-h) usage; exit 0 ;;
  --native|--python|--asr) ;;
  *) usage >&2; exit 2 ;;
esac
if [ "$#" -gt 1 ]; then
  usage >&2
  exit 2
fi

SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="$SKILL_DIR/.venv"
TTS_PYTHON="$VENV/bin/python"

command -v uv >/dev/null || { echo "uv is required: https://docs.astral.sh/uv/" >&2; exit 1; }

if [ ! -e "$VENV" ]; then
  uv venv "$VENV" --python 3.12
fi
if ! [ -x "$TTS_PYTHON" ] || ! "$TTS_PYTHON" -I -B -c '
from pathlib import Path
import sys

settings = dict(
    (key.strip().lower(), value.strip().lower())
    for key, _, value in (line.partition("=") for line in Path(sys.prefix, "pyvenv.cfg").read_text().splitlines())
    if key.strip()
)
raise SystemExit(sys.prefix == sys.base_prefix or settings.get("include-system-site-packages") != "false")
'; then
  printf 'Move the existing non-isolated or unusable environment aside and rerun setup: %s\n' "$VENV" >&2
  exit 1
fi

dependencies=(numpy scipy soundfile)
install_options=()

case "$mode" in
  --python)
    if [ -z "${TORCH_BACKEND:-}" ]; then
      if command -v nvidia-smi >/dev/null && nvidia-smi >/dev/null 2>&1; then
        TORCH_BACKEND=auto
      else
        TORCH_BACKEND=cpu
      fi
    fi
    install_options+=(--torch-backend "$TORCH_BACKEND")
    dependencies+=("voxcpm==2.0.3" "wetext==0.1.2" torch torchaudio)

    case "${OPENVINO:-auto}" in
      1) dependencies+=("openvino==2026.4.1") ;;
      0) ;;
      auto)
        for vendor_file in /sys/class/drm/renderD*/device/vendor; do
          if [ -r "$vendor_file" ] && [ "$(cat "$vendor_file")" = "0x8086" ]; then
            dependencies+=("openvino==2026.4.1")
            break
          fi
        done
        ;;
      *) echo 'OPENVINO must be auto, 1, or 0.' >&2; exit 2 ;;
    esac
    ;;
  --asr)
    dependencies+=("whisperx==3.8.5" faster-whisper)
    ;;
esac

uv pip install --python "$TTS_PYTHON" "${install_options[@]}" "${dependencies[@]}"

"$TTS_PYTHON" -I -B - "$mode" <<'PY'
from importlib import import_module
import sys

modules = ["numpy", "scipy.signal", "soundfile"]
if sys.argv[1] == "--python":
    modules.extend(("torch", "voxcpm"))
elif sys.argv[1] == "--asr":
    modules.extend(("whisperx", "faster_whisper"))
for module in modules:
    import_module(module)
print(f"TTS runtime ready ({sys.argv[1]}): {sys.executable}")
PY
