#!/usr/bin/env bash
# Download the models Asset Studio uses into ./models (about 50 GB), and set up the work folders.
#   bash scripts/download-models.sh --plan       what suits your card, with sizes and VRAM estimates; downloads nothing
#   bash scripts/download-models.sh              everything, with image model files to suit your card
#   bash scripts/download-models.sh flux3        only these image models: klein, klein9b, flux3, qwen (one or more)
#   VRAM=16 bash scripts/download-models.sh      choose for a 16 GB card instead of the one found here
#   SKIP_QWEN=1 ...                              leave out Qwen-Image (non-commercial licence, ~17 GB)
#   SKIP_KLEIN9B=1 ...                           leave out FLUX.2 klein 9B (non-commercial, ~19 GB; only part of the set from 16 GB up)
#   FLUX3_ENCODER=standard ...                   FLUX 3 with the ordinary text encoder instead of the uncensored one
#   SKIP_AUDIO=1 ...                             leave out the audio models (~23 GB)
#   SKIP_PAINT21=1 ...                           leave out Hunyuan3D-2.1 Paint (PBR texturing, ~11.5 GB)
#   MODELS_DIR=/path CONFIG=/path/config.json    if your models or config.json are somewhere else
set -euo pipefail
cd "$(dirname "$0")/.."
export MODELS_DIR=${MODELS_DIR:-models}
M=$MODELS_DIR
get() {  # get <repo> <file in repo> <destination>
  local dest="$M/$3"
  [ -s "$dest" ] && { echo "have  $3"; return; }
  mkdir -p "$(dirname "$dest")"
  echo "get   $3"
  curl -fL --retry 5 -C - -o "$dest.part" "https://huggingface.co/$1/resolve/main/$2" && mv "$dest.part" "$dest"
}

# ---- image models (text to image and editing): which files suit which card is in scripts/image_models.py
PLAN=; [ "${1:-}" = --plan ] && { PLAN=1; shift; }
images() { python3 scripts/image_models.py "$1" ${VRAM:+--vram "$VRAM"} "${@:2}"; }
images plan "$@"
[ -n "$PLAN" ] && exit 0
LIST=$(images files "$@")
while IFS=$'\t' read -r repo file dest; do get "$repo" "$file" "$dest" </dev/null; done <<<"$LIST"
images config "$@"            # adds their profiles to config.json, so they show up in the studio
[ $# -gt 0 ] && { echo "done: $*"; exit 0; }

# ---- image to 3D: Hunyuan3D-2.1 (single image) and 2mv turbo (view sets)  (Tencent community licence)
H=Hunyuan
for p in hunyuan3d-dit-v2-1/config.yaml hunyuan3d-dit-v2-1/model.fp16.ckpt hunyuan3d-vae-v2-1/config.yaml hunyuan3d-vae-v2-1/model.fp16.ckpt; do
  get tencent/Hunyuan3D-2.1 "$p" "$H/Hunyuan3D-2.1/$p"; done
for p in hunyuan3d-dit-v2-mv-turbo/config.yaml hunyuan3d-dit-v2-mv-turbo/model.fp16.safetensors; do
  get tencent/Hunyuan3D-2mv "$p" "$H/tencent/Hunyuan3D-2mv/$p"; done
for p in hunyuan3d-vae-v2-0/config.yaml hunyuan3d-vae-v2-0/model.fp16.safetensors \
         hunyuan3d-vae-v2-0-turbo/config.yaml hunyuan3d-vae-v2-0-turbo/model.fp16.safetensors; do
  get tencent/Hunyuan3D-2 "$p" "$H/tencent/Hunyuan3D-2/$p"; done

# ---- image to 3D: TripoSG (MIT licence, ~8 GB), the "triposg" profile: safe for assets sold anywhere
for p in model_index.json feature_extractor_dinov2/preprocessor_config.json image_encoder_dinov2/config.json \
         image_encoder_dinov2/model.safetensors scheduler/scheduler_config.json transformer/config.json \
         transformer/diffusion_pytorch_model.safetensors vae/config.json vae/diffusion_pytorch_model.safetensors; do
  get VAST-AI/TripoSG "$p" "TripoSG/$p"; done

# ---- texturing: Hunyuan3D-2.0 Paint turbo + delight (the 7 GB unet .bin is skipped: the .safetensors copy is used)
for p in model_index.json feature_extractor/preprocessor_config.json image_encoder/config.json image_encoder/model.safetensors \
         image_encoder/preprocessor_config.json scheduler/scheduler_config.json text_encoder/config.json text_encoder/pytorch_model.bin \
         tokenizer/merges.txt tokenizer/special_tokens_map.json tokenizer/tokenizer_config.json tokenizer/vocab.json \
         unet/config.json unet/diffusion_pytorch_model.safetensors vae/config.json vae/diffusion_pytorch_model.bin; do
  get tencent/Hunyuan3D-2 "hunyuan3d-paint-v2-0-turbo/$p" "$H/tencent/Hunyuan3D-2/hunyuan3d-paint-v2-0-turbo/$p"; done
for p in model_index.json feature_extractor/preprocessor_config.json scheduler/scheduler_config.json text_encoder/config.json \
         text_encoder/model.safetensors tokenizer/merges.txt tokenizer/special_tokens_map.json tokenizer/tokenizer_config.json \
         tokenizer/vocab.json unet/config.json unet/diffusion_pytorch_model.safetensors vae/config.json vae/diffusion_pytorch_model.safetensors; do
  get tencent/Hunyuan3D-2 "hunyuan3d-delight-v2-0/$p" "$H/tencent/Hunyuan3D-2/hunyuan3d-delight-v2-0/$p"; done
# Paint's unet loader, patched to read the .safetensors copy
cp scripts/paint_unet_modules.py "$M/$H/tencent/Hunyuan3D-2/hunyuan3d-paint-v2-0-turbo/unet/modules.py"

# ---- texturing: RealESRGAN x4 (BSD-3, 64 MB) upscales the 512 px views Paint draws before they are baked,
#      and pieces in asset ripping
get lllyasviel/Annotators          RealESRGAN_x4plus.pth                            upscale/RealESRGAN_x4plus.pth

# ---- texturing: Hunyuan3D-2.0 Paint full (non-turbo), the "hunyuan-full" texture profile (~5.3 GB)
if [ -z "${SKIP_PAINT_FULL:-}" ]; then
  for p in model_index.json feature_extractor/preprocessor_config.json scheduler/scheduler_config.json text_encoder/config.json \
           text_encoder/pytorch_model.bin tokenizer/merges.txt tokenizer/special_tokens_map.json tokenizer/tokenizer_config.json \
           tokenizer/vocab.json unet/config.json unet/diffusion_pytorch_model.safetensors unet/modules.py \
           vae/config.json vae/diffusion_pytorch_model.safetensors; do
    get tencent/Hunyuan3D-2 "hunyuan3d-paint-v2-0/$p" "$H/tencent/Hunyuan3D-2/hunyuan3d-paint-v2-0/$p"; done
  python3 scripts/patch_paint_full.py "$M/$H/tencent/Hunyuan3D-2/hunyuan3d-paint-v2-0/unet/modules.py"
fi

# ---- texturing: Hunyuan3D-2.1 Paint (PBR: colour + metal/roughness), the "hunyuan21" profile (~11.5 GB with
#      dinov2-giant, which it uses to read your reference image). SKIP_PAINT21=1 leaves it out.
if [ -z "${SKIP_PAINT21:-}" ]; then
  for p in model_index.json feature_extractor/preprocessor_config.json scheduler/scheduler_config.json \
           text_encoder/config.json text_encoder/pytorch_model.bin tokenizer/merges.txt tokenizer/special_tokens_map.json \
           tokenizer/tokenizer_config.json tokenizer/vocab.json image_encoder/config.json image_encoder/model.safetensors \
           unet/config.json unet/diffusion_pytorch_model.bin unet/model.py unet/modules.py unet/attn_processor.py \
           vae/config.json vae/diffusion_pytorch_model.bin; do
    get tencent/Hunyuan3D-2.1 "hunyuan3d-paintpbr-v2-1/$p" "$H/Hunyuan3D-2.1/hunyuan3d-paintpbr-v2-1/$p"; done
  for p in config.json preprocessor_config.json model.safetensors; do
    get facebook/dinov2-giant "$p" "$H/dinov2-giant/$p"; done
fi

# ---- audio (into models/audio, seen as /models/audio): ~20 GB. SKIP_AUDIO=1 leaves it out.
# Stable Audio 3 Small SFX is gated on Hugging Face: accept its terms there, then put a token in
# models/audio/hf/token and run this script again: it fetches it into models/audio/hf.
getrepo() {  # getrepo <repo> <destination folder>: every file in the repo
  python3 -c "import json,sys,urllib.request as u; [print(s['rfilename']) for s in json.load(u.urlopen('https://huggingface.co/api/models/'+sys.argv[1]))['siblings']]" "$1" |
    while read -r f; do get "$1" "$f" "audio/$2/$f"; done
}
if [ -z "${SKIP_AUDIO:-}" ]; then
  getrepo hexgrad/Kokoro-82M kokoro               # narration, Apache-2.0
  getrepo ResembleAI/chatterbox chatterbox        # character voices, MIT
  getrepo ACE-Step/Ace-Step1.5 ace-step           # music, MIT
  if [ -f "$M/audio/hf/token" ]; then              # sound effects, Stability AI Community Licence (gated)
    HF_HOME="$M/audio/hf" python3 -c "from huggingface_hub import snapshot_download as s; s('stabilityai/stable-audio-3-small-sfx')" ||
      echo "Stable Audio 3: download failed (terms accepted on huggingface.co? token valid?)"
  else echo "Stable Audio 3 skipped: no token in $M/audio/hf/token"; fi
fi

# ---- work folders + config
mkdir -p asset-studio/inbox/{images,models,textures} asset-studio/{library,boards,jobs,system}
echo "done. Models are in ./$M"
