"""Generate wallpaper artwork offline with Z-Image Turbo (mflux/MLX in the project .venv). No API, no quota.

draft: small and fast, for the Stage 1 preview. final: about 2 megapixels, the largest size the model handles well;
export_collection.py --ai-upscale then takes it to 4K with SeedVR2. A seed does not keep the composition across sizes,
so a final from an approved draft passes --from-image: the draft, center-cropped to the target shape, seeds the redraw.
"""
import argparse
import os
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from PIL import Image, ImageDraw, ImageOps

ROOT = Path(__file__).resolve().parents[1]
MODEL = Path(os.environ.get('ZIMAGE_MODEL', Path.home()/'.cache'/'wallpaper-pipeline'/'models'/'z-image-turbo-q8'))
BINARY = Path(os.environ.get('ZIMAGE_BIN', ROOT/'.venv'/'bin'/'mflux-generate-z-image-turbo'))
# Multiples of 16, 16:9 and 9:16.
SIZES = {('draft', 'landscape'): (1280, 720), ('draft', 'portrait'): (720, 1280),
         ('final', 'landscape'): (1920, 1088), ('final', 'portrait'): (1088, 1920)}
STEPS = 9
# Influence of --from-image (0 ignores it, 1 copies it): keeps layout and palette, leaves room to redraw fine detail.
FROM_IMAGE_STRENGTH = 0.6


def generate(prompt, size, seed, out, init=None, strength=FROM_IMAGE_STRENGTH):
    with tempfile.TemporaryDirectory() as temp:
        extra = []
        if init:
            with Image.open(init) as raw:
                ref = ImageOps.fit(ImageOps.exif_transpose(raw).convert('RGB'), size, Image.Resampling.LANCZOS)
            ref.save(Path(temp)/'init.png')
            extra = ['--image', str(Path(temp)/'init.png'), str(strength)]
        _run(prompt, size, seed, out, extra)


def _run(prompt, size, seed, out, extra):
    cmd = [str(BINARY), '--model', str(MODEL), '--base-model', 'z-image-turbo', '--prompt', prompt, '--width', str(size[0]),
           '--height', str(size[1]), '--steps', str(STEPS), '--seed', str(seed), '--output', str(out), '--no-exif', *extra]
    result = subprocess.run(cmd, capture_output=True, text=True, env={**os.environ, 'HF_HUB_OFFLINE': '1'})
    if result.returncode != 0 or not out.is_file():
        raise RuntimeError(f'Z-Image failed ({result.returncode}): {(result.stderr or result.stdout).strip()[-800:]}')


def contact_sheet(paths, out):
    thumbs = [Image.open(p).convert('RGB') for p in paths]
    w = 640; h = round(w*thumbs[0].height/thumbs[0].width)
    sheet = Image.new('RGB', (len(thumbs)*(w+10)+10, h+50), '#202020')
    d = ImageDraw.Draw(sheet)
    for i, (im, p) in enumerate(zip(thumbs, paths)):
        sheet.paste(im.resize((w, h), Image.Resampling.LANCZOS), (10+i*(w+10), 40))
        d.text((10+i*(w+10), 12), p.stem, fill='white')
    sheet.save(out, quality=90)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--prompt', required=True)
    ap.add_argument('--quality', choices=['draft', 'final'], default='draft')
    ap.add_argument('--orientation', choices=['landscape', 'portrait'], default='landscape')
    ap.add_argument('--seed', type=int, default=None, help='First seed; reuse the approved draft seed for the final')
    ap.add_argument('--from-image', help='Approved draft to redraw at this size; keeps its composition (center crop for portrait)')
    ap.add_argument('--strength', type=float, default=FROM_IMAGE_STRENGTH, help='How closely --from-image is followed, 0-1')
    ap.add_argument('--count', type=int, default=1, help='Candidates with consecutive seeds; >1 also writes a contact sheet')
    ap.add_argument('--destination', default=str(Path.home()/'Desktop'/'壁纸作品'/'_本地生成'))
    args = ap.parse_args()
    if not BINARY.is_file():
        ap.error(f'mflux missing at {BINARY}: run tools/setup_models.sh')
    if not MODEL.exists():
        ap.error(f'Z-Image model missing at {MODEL}: run tools/setup_models.sh or set ZIMAGE_MODEL')
    size = SIZES[(args.quality, args.orientation)]
    seed = args.seed if args.seed is not None else int(datetime.now().timestamp()) % 1_000_000
    dest = Path(args.destination); dest.mkdir(parents=True, exist_ok=True)
    stamp = f'{datetime.now():%Y-%m-%d_%H%M%S}'
    paths = []
    for s in range(seed, seed+args.count):
        out = dest/f'{stamp}_{args.quality}_{args.orientation}_seed{s}.png'
        generate(args.prompt, size, s, out, args.from_image, args.strength)
        paths.append(out)
        print(str(out), flush=True)
    if len(paths) > 1:
        sheet = dest/f'{stamp}_{args.quality}_{args.orientation}_candidates.jpg'
        contact_sheet(paths, sheet)
        print(str(sheet))


if __name__ == '__main__':
    main()
