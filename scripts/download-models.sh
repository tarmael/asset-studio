#!/usr/bin/env bash
# Download the models Asset Studio uses into ./models, check them, and set up the work folders.
#   bash scripts/download-models.sh --plan       what suits your card, with sizes, licences and VRAM estimates; downloads nothing
#   bash scripts/download-models.sh              everything, with image model files to suit your card
#   bash scripts/download-models.sh triposg      only these models (one or more; --plan lists the names)
#   bash scripts/download-models.sh --verify     compare the files that are here with their checksums (reads them all: slow)
#   bash scripts/download-models.sh --status     which models are here
#   VRAM=16 bash scripts/download-models.sh      choose for a 16 GB card instead of the one found here
#   SKIP_QWEN=1 ...                              leave out Qwen-Image (non-commercial licence, ~17 GB)
#   SKIP_KLEIN9B=1 ...                           leave out FLUX.2 klein 9B (non-commercial, ~19 GB; only part of the set from 16 GB up)
#   FLUX3_ENCODER=standard ...                   FLUX 3 with the ordinary text encoder instead of the uncensored one
#   SKIP_AUDIO=1 ...                             leave out the audio models (~28 GB)
#   SKIP_PAINT_FULL=1 ...                        leave out the full Hunyuan3D-2.0 Paint model (~5 GB)
#   SKIP_PAINT21=1 ...                           leave out Hunyuan3D-2.1 Paint (PBR texturing, ~11.5 GB)
#   MODELS_DIR=/path CONFIG=/path/config.json    if your models or config.json are somewhere else
# Stable Audio 3 is gated: accept its terms on Hugging Face, put a token in models/audio/hf/token, and run this again.
# The list of models is scripts/models.json; the work is done by scripts/get_models.py.
set -euo pipefail
cd "$(dirname "$0")/.."
DO=get
case "${1:-}" in --plan) DO=plan; shift;; --verify) DO=verify; shift;; --status) DO=status; shift;; esac
[ "$DO" = get ] && mkdir -p asset-studio/inbox/{images,models,textures} asset-studio/{library,boards,jobs,system}
exec python3 scripts/get_models.py "$DO" ${VRAM:+--vram "$VRAM"} "$@"
