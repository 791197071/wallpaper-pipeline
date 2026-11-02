#!/bin/zsh
# One-time setup of the local AI models (Apple Silicon only). Safe to rerun: finished steps are skipped.
#   .venv                                   mflux (MLX) runtime, about 1GB
#   ~/.cache/wallpaper-pipeline/models/
#     seedvr2-7b-q8      SeedVR2-7B super-resolution, 8-bit, Apache-2.0
#     z-image-turbo-q8   Z-Image Turbo generator, 8-bit, Apache-2.0
# Originals (about 50GB) are fetched from ModelScope, which is much faster than Hugging Face from mainland China,
# quantized locally, then deleted. Set WALLPAPER_KEEP_DOWNLOADS=1 to keep them.
set -euo pipefail
ROOT=${0:A:h:h}
MODELS=$HOME/.cache/wallpaper-pipeline/models
DL=$HOME/.cache/wallpaper-pipeline/downloads
MFLUX_VERSION=0.21.0

if [[ ! -x $ROOT/.venv/bin/mflux-save ]]; then
  command -v uv >/dev/null || { echo "uv is required: brew install uv"; exit 1; }
  uv venv --python 3.12 $ROOT/.venv
  uv pip install --python $ROOT/.venv/bin/python "mflux==$MFLUX_VERSION"
fi

fetch() {  # fetch <modelscope-repo> <dest> <file>...  resumable, skips finished files
  local repo=$1 dest=$2; shift 2
  for f in "$@"; do
    mkdir -p "$dest/${f:h}"
    [[ -f "$dest/$f.done" ]] && continue
    local ok=0
    for try in 1 2 3 4 5 6; do
      curl -fL -C - --retry 5 --progress-bar -o "$dest/$f" "https://www.modelscope.cn/api/v1/models/$repo/repo?Revision=master&FilePath=$f" && { ok=1; break; }
      sleep 5
    done
    [[ $ok == 1 ]] || { echo "download failed: $repo/$f"; exit 1; }
    touch "$dest/$f.done"
  done
}

quantize() {  # quantize <mflux-model-name> <source-dir> <output-dir>
  [[ -d $3 ]] && return
  HF_HUB_OFFLINE=1 $ROOT/.venv/bin/mflux-save --model "$2" --base-model "$1" --quantize 8 --path "$3.partial"
  mv "$3.partial" "$3"
}

mkdir -p $MODELS
if [[ ! -d $MODELS/seedvr2-7b-q8 ]]; then
  fetch numz/SeedVR2_comfyUI $DL/seedvr2-7b ema_vae_fp16.safetensors seedvr2_ema_7b_fp16.safetensors
  quantize seedvr2-7b $DL/seedvr2-7b $MODELS/seedvr2-7b-q8
fi
if [[ ! -d $MODELS/z-image-turbo-q8 ]]; then
  fetch Tongyi-MAI/Z-Image-Turbo $DL/z-image-turbo model_index.json scheduler/scheduler_config.json \
    tokenizer/merges.txt tokenizer/tokenizer.json tokenizer/tokenizer_config.json tokenizer/vocab.json \
    text_encoder/config.json text_encoder/generation_config.json text_encoder/model.safetensors.index.json \
    transformer/config.json transformer/diffusion_pytorch_model.safetensors.index.json vae/config.json \
    vae/diffusion_pytorch_model.safetensors text_encoder/model-0000{1,2,3}-of-00003.safetensors \
    transformer/diffusion_pytorch_model-0000{1,2,3}-of-00003.safetensors
  quantize z-image-turbo $DL/z-image-turbo $MODELS/z-image-turbo-q8
fi
[[ ${WALLPAPER_KEEP_DOWNLOADS:-0} == 1 ]] || rm -rf $DL
du -sh $MODELS/*
