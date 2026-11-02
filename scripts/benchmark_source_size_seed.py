"""Offline experiment: (1) larger local Z-Image drafts vs upscale factor, (2) SeedVR2 seed variance. Never touches collections.

Stage seeds: Codex drafts, fixed crops, SeedVR2 3.078x with five seeds.
Stage gen: Z-Image txt2img at 1280x720, 1920x1088, 2560x1440, same prompt and seed (native quality, time, memory).
Stage chain: the 2560 image, plus Lanczos downscales to 1920x1080 and 1672x941, upscaled to the same final region.
Existing outputs are reused, so the script can be rerun after an interruption.
"""
import json, os, re, subprocess, sys, tempfile, time
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ai_upscale import ROOT, MODELS_DIR, SEEDVR2_SOFTNESS

OUT = ROOT/'benchmarks'/'2026-10-09-source-size-seed'
OUT.mkdir(parents=True, exist_ok=True)
CACHE = Path.home()/'.codex/generated_images/01a114af-a95f-7652-bc93-cd0dab3061ab'
SEEDVR2 = ROOT/'.venv'/'bin'/'mflux-upscale-seedvr2'
ZIMAGE = ROOT/'.venv'/'bin'/'mflux-generate-z-image-turbo'
FINAL_SHORT = 2896  # landscape master short side needed for the tablet crop
SEEDS = [42, 1, 7, 123, 2026]
SCENES = {
    'island': ('exec-d55adaca-49b7-4f3e-adb5-19970d67aa0f.png',
               'Landscape photograph of a small rocky island on a calm deep blue sea under a bright clear teal-blue sky, a single long '
               'white cumulus cloud floating above the island, thin pale haze clouds along the horizon, fine ripples on the water with '
               'soft sunlight reflection, natural daylight, realistic photography, high detail, no text, no watermark'),
    'stars': ('exec-3b712664-be42-4569-b7bb-e6fdd42caf46.png',
              'Night landscape photograph of snow-covered mountain peaks under the Milky Way, dense star field with round pinpoint '
              'stars, glowing galactic core with dust lanes, dark pine forest at the base of the mountains, cool blue tones, long '
              'exposure astrophotography, realistic, high detail, no text, no watermark'),
}
# Normalized regions (x, y, w) per scene; height follows 16:9 of the output tile.
REGIONS = {'island': {'island': (.38, .50, .26), 'cloud': (.30, .28, .26), 'sea': (.40, .72, .26)},
           'stars': {'sky': (.40, .10, .26), 'ridge': (.30, .42, .26), 'forest': (.10, .70, .26)}}
# The Z-Image images have their own composition, so the chain stage uses regions placed on them.
CHAIN_REGIONS = {'island': {'island': (.16, .50, .22), 'cloud': (.12, .20, .22), 'sea': (.30, .70, .22)},
                 'stars': {'milkyway': (.30, .12, .22), 'ridge': (.12, .45, .22), 'forest': (.55, .60, .22)}}
TILE = (1136, 640)
GEN_SIZES = [(1280, 720), (1920, 1088), (2560, 1440)]
LOG = OUT/'results.json'
results = json.loads(LOG.read_text()) if LOG.exists() else {}


def save():
    LOG.write_text(json.dumps(results, indent=1, ensure_ascii=False))


def timed(cmd, label):
    start = time.monotonic()
    r = subprocess.run(['/usr/bin/time', '-l', *cmd], capture_output=True, text=True, env={**os.environ, 'HF_HUB_OFFLINE': '1'})
    secs = time.monotonic()-start
    if r.returncode != 0:
        raise RuntimeError(f'{label} failed: {r.stderr[-800:]}')
    peak = re.search(r'(\d+)\s+peak memory footprint', r.stderr)
    return {'seconds': round(secs, 1), 'peak_gb': round(int(peak.group(1))/2**30, 2) if peak else None}


def seedvr2(src_img, short, seed, dst):
    if dst.exists():
        return None
    with tempfile.TemporaryDirectory() as t:
        p = Path(t)/'in.png'; src_img.save(p)
        info = timed([str(SEEDVR2), '--model', str(MODELS_DIR/'seedvr2-7b-q8'), '--image-path', str(p), '--output', str(dst),
                      '--resolution', str(short), '--softness', str(SEEDVR2_SOFTNESS), '--seed', str(seed), '--no-exif',
                      '--vae-tiling', '--mlx-cache-limit-gb', '6'], 'SeedVR2')
    return info


def crop_for(img, region):
    """Source crop whose upscale to FINAL_SHORT scale gives about TILE pixels."""
    scale = FINAL_SHORT/min(img.size)
    w, h = TILE[0]/scale, TILE[1]/scale
    x, y = region[0]*img.width, region[1]*img.height
    box = tuple(round(v) for v in (x, y, x+w, y+h))
    return img.crop(box), box, scale


def tile(path):
    with Image.open(path) as im:
        im = im.convert('RGB')
    l, t = (im.width-TILE[0])//2, (im.height-TILE[1])//2
    return im.crop((max(l, 0), max(t, 0), max(l, 0)+TILE[0], max(t, 0)+TILE[1]))


def sheet(rows, out, cols_label):
    w, h = TILE
    canvas = Image.new('RGB', (len(cols_label)*(w+10), len(rows)*(h+34)), 'white'); d = ImageDraw.Draw(canvas)
    for r, (name, paths) in enumerate(rows):
        for c, (lab, p) in enumerate(zip(cols_label, paths)):
            canvas.paste(tile(p), (c*(w+10), r*(h+34)+28)); d.text((c*(w+10)+6, r*(h+34)+8), f'{name} | {lab}', fill='black')
    canvas.save(out)


def stage_seeds():
    for scene, (fname, _) in SCENES.items():
        with Image.open(CACHE/fname) as im:
            src = im.convert('RGB')
        folder = OUT/'seeds'/scene; folder.mkdir(parents=True, exist_ok=True)
        rows = []
        for rname, region in REGIONS[scene].items():
            inp, box, scale = crop_for(src, region)
            inp.save(folder/f'{rname}-input.png')
            short = round(inp.height*scale)
            for s in SEEDS:
                info = seedvr2(inp, short, s, folder/f'{rname}-seed{s}.png')
                if info:
                    results.setdefault('seeds', {}).setdefault(scene, {}).setdefault(rname, {'box': box, 'scale': round(scale, 3)})[f'seed{s}'] = info
                    save(); print('seed', scene, rname, s, info, flush=True)
            arrs = [np.asarray(tile(folder/f'{rname}-seed{s}.png'), dtype=float) for s in SEEDS]
            pair = [float(np.abs(a-b).mean()) for i, a in enumerate(arrs) for b in arrs[i+1:]]
            results['seeds'][scene][rname]['pairwise_mae_mean'] = round(sum(pair)/len(pair), 2)
            rows.append((rname, [folder/f'{rname}-seed{s}.png' for s in SEEDS]))
        save(); sheet(rows, OUT/f'seeds-{scene}.png', [f'seed {s}' for s in SEEDS])


def stage_gen():
    for scene, (_, prompt) in SCENES.items():
        folder = OUT/'gen'/scene; folder.mkdir(parents=True, exist_ok=True)
        for w, h in GEN_SIZES:
            dst = folder/f'{w}x{h}.png'
            if dst.exists():
                continue
            print('gen', scene, w, h, flush=True)
            info = timed([str(ZIMAGE), '--model', str(MODELS_DIR/'z-image-turbo-q8'), '--base-model', 'z-image-turbo', '--prompt', prompt,
                          '--width', str(w), '--height', str(h), '--steps', '9', '--seed', '42', '--output', str(dst), '--no-exif'], 'Z-Image')
            results.setdefault('gen', {}).setdefault(scene, {})[f'{w}x{h}'] = info; save(); print(info, flush=True)


def stage_chain():
    sizes = {'2560x1440 (2.01x)': (2560, 1440), '1920x1080 (2.68x)': (1920, 1080), '1672x941 (3.08x)': (1672, 941)}
    for scene in SCENES:
        with Image.open(OUT/'gen'/scene/'2560x1440.png') as im:
            big = im.convert('RGB')
        folder = OUT/'chain'/scene; folder.mkdir(parents=True, exist_ok=True)
        rows = []
        for rname, region in CHAIN_REGIONS[scene].items():
            paths = []
            for label, size in sizes.items():
                src = big if size == big.size else big.resize(size, Image.Resampling.LANCZOS)
                inp, box, scale = crop_for(src, region)
                dst = folder/f'{rname}-{size[0]}.png'
                info = seedvr2(inp, round(inp.height*scale), 42, dst)
                if info:
                    results.setdefault('chain', {}).setdefault(scene, {}).setdefault(rname, {})[label] = {**info, 'box': box}
                    save(); print('chain', scene, rname, label, info, flush=True)
                paths.append(dst)
            rows.append((rname, paths))
        sheet(rows, OUT/f'chain-{scene}.png', list(sizes))


if __name__ == '__main__':
    for stage in sys.argv[1:] or ['seeds', 'gen', 'chain']:
        globals()[f'stage_{stage}']()
    print('ALL DONE', flush=True)
