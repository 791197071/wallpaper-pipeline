"""Local AI super-resolution, no network calls at run time.

seedvr2 (default): SeedVR2-7B diffusion super-resolution via mflux/MLX in the project .venv. It redraws plausible
detail at the target size instead of sharpening, so it is the quality path for AI drafts.
remacri: the older bundled Real-ESRGAN ncnn runner, fixed 4x, kept as a light fallback.
"""
import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
MODELS_DIR = Path.home()/'.cache'/'wallpaper-pipeline'/'models'
# SeedVR2 is trained for moderate factors; larger jumps invent too much.
MAX_SCALE = 4.1  # A locked 941px preview crop needs 3840/941 ≈ 4.081×.
SEEDVR2_SOFTNESS = 0.0
# One pass straight to the target: a second pass re-guesses already-invented detail. In paired tests at 2–4× one pass
# scored better on PSNR/SSIM/MAE in all 7 cases, while two passes restyled rocks, faces and stars and took ~41% longer
# (benchmarks/2026-10-09/report.md). Softness 0.15 made no visible difference.
REMACRI_MODEL, REMACRI_SCALE = 'remacri-4x', 4
# Share of the Remacri result; the rest is a Lanczos enlargement that tones down painted-looking texture.
REMACRI_WEIGHT = 0.8
BACKENDS = ('seedvr2', 'remacri')


def _executable(env, default, label):
    override = os.environ.get(env)
    candidates = [override] if override else default
    found = next((Path(p) for p in candidates if p and Path(p).is_file()), None)
    if not found:
        raise FileNotFoundError(f'{label} missing: run tools/setup_models.sh or set {env}')
    return found


def find_binary():
    return _executable('REALESRGAN_BIN', [ROOT/'tools'/'realesrgan'/'realesrgan-ncnn-vulkan', shutil.which('realesrgan-ncnn-vulkan')], 'Real-ESRGAN binary')


def required_scale(image, min_size):
    return max(min_size[0]/image.width, min_size[1]/image.height)


def _run(cmd, label):
    # HF_HUB_OFFLINE keeps mflux from reaching the network; models are local files.
    result = subprocess.run(cmd, capture_output=True, text=True, env={**os.environ, 'HF_HUB_OFFLINE': '1'})
    if result.returncode != 0:
        raise RuntimeError(f'{label} failed ({result.returncode}): {(result.stderr or result.stdout).strip()[-800:]}')


def seedvr2(image, min_size):
    binary = _executable('SEEDVR2_BIN', [ROOT/'.venv'/'bin'/'mflux-upscale-seedvr2'], 'mflux SeedVR2 runner')
    model = Path(os.environ.get('SEEDVR2_MODEL', MODELS_DIR/'seedvr2-7b-q8'))
    if not model.exists():
        raise FileNotFoundError(f'SeedVR2 model missing at {model}: run tools/setup_models.sh or set SEEDVR2_MODEL')
    scale = required_scale(image, min_size)
    # Target the shortest side, rounded up to the model's 16-pixel grid so every device crop fits.
    # The runner can round its aspect-ratio width down by a pixel or two. Keep one
    # pixel of short-side headroom before grid rounding rather than interpolating
    # a slightly undersized result after inference.
    short = math.ceil((min(image.size)*scale+1)/16)*16
    out = _seedvr2_pass(binary, model, image, short)
    return out, {'model': f'SeedVR2 ({model.name})', 'backend': 'seedvr2', 'scale': round(min(out.size)/min(image.size), 3), 'passes': 1, 'softness': SEEDVR2_SOFTNESS}


def _seedvr2_pass(binary, model, image, short):
    with tempfile.TemporaryDirectory() as temp:
        src, dst = Path(temp)/'in.png', Path(temp)/'out.png'
        image.save(src)
        _run([str(binary), '--model', str(model), '--image-path', str(src), '--output', str(dst), '--resolution', str(short),
              '--softness', str(SEEDVR2_SOFTNESS), '--seed', '42', '--no-exif', '--vae-tiling', '--mlx-cache-limit-gb', '6'], 'SeedVR2')
        with Image.open(dst) as out:
            return out.convert('RGB')


def remacri(image, min_size):
    binary = find_binary()
    with tempfile.TemporaryDirectory() as temp:
        src, dst = Path(temp)/'in.png', Path(temp)/'out.png'
        image.save(src)
        _run([str(binary), '-i', str(src), '-o', str(dst), '-n', REMACRI_MODEL, '-s', str(REMACRI_SCALE), '-m', str(binary.parent/'models')], 'Real-ESRGAN')
        with Image.open(dst) as out:
            out = out.convert('RGB')
    expected = (image.width*REMACRI_SCALE, image.height*REMACRI_SCALE)
    if out.size != expected:
        raise RuntimeError(f'Real-ESRGAN returned {out.size}, expected {expected}')
    out = Image.blend(image.resize(expected, Image.Resampling.LANCZOS), out, REMACRI_WEIGHT)
    return out, {'model': REMACRI_MODEL, 'backend': 'remacri', 'scale': REMACRI_SCALE, 'ai_weight': REMACRI_WEIGHT}


def upscale(image, min_size, backend='seedvr2'):
    """Enlarge image so it is at least min_size; returns (image, info). Detail is model-inferred, not native."""
    if required_scale(image, min_size) > MAX_SCALE:
        raise ValueError(f'master {image.size} needs more than {MAX_SCALE}x to reach {min_size}; AI super-resolution refused')
    out, info = {'seedvr2': seedvr2, 'remacri': remacri}[backend](image, min_size)
    if out.width < min_size[0] or out.height < min_size[1]:
        raise RuntimeError(f'{info["model"]} returned {out.size}, below required {min_size}')
    return out, {**info, 'input_pixels': image.size, 'output_pixels': out.size}
