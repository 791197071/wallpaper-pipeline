"""Local finishing and measurement for exported wallpapers: float resize, debanding, dither, QA metrics, 100% detail sheet. Pure numpy/Pillow."""
import numpy as np
from PIL import Image

# Flat-area thresholds in 8-bit levels: below LO the area is treated as a smooth gradient, above HI as real texture.
FLAT_LO, FLAT_HI = 0.6, 2.0
SMOOTH_RADIUS = 12


def _box(a, r, axis):
    # Edge-padded running mean along one axis.
    pad = [(0, 0)]*a.ndim; pad[axis] = (r+1, r)
    c = np.cumsum(np.pad(a, pad, mode='edge'), axis=axis, dtype=np.float64)
    n = a.shape[axis]
    hi = np.take(c, np.arange(2*r+1, 2*r+1+n), axis=axis)
    lo = np.take(c, np.arange(0, n), axis=axis)
    return ((hi-lo)/(2*r+1)).astype(np.float32)


def blur(a, r):
    # Two box passes per axis approximate a Gaussian.
    for axis in (0, 1):
        a = _box(_box(a, r, axis), r, axis)
    return a


def resize_float(image, size):
    """Lanczos resize per channel in 32-bit float, so no intermediate 8-bit rounding."""
    return np.stack([np.asarray(c.convert('F').resize(size, Image.Resampling.LANCZOS)) for c in image.convert('RGB').split()], axis=2)


def finish(image, size, seed=0):
    """Resize to size, smooth 8-bit banding in flat gradients only, then dither back to 8-bit. Returns (image, stats)."""
    a = resize_float(image, size)
    smooth = blur(a, SMOOTH_RADIUS)
    deviation = blur(np.abs(a-smooth).mean(axis=2), 3)
    flat = np.clip((FLAT_HI-deviation)/(FLAT_HI-FLAT_LO), 0, 1)[..., None]
    a = a*(1-flat)+smooth*flat
    rng = np.random.default_rng(seed)
    # Triangular dither of about one level keeps the smoothed gradient from re-quantizing into bands.
    a += rng.random(a.shape, dtype=np.float32)-rng.random(a.shape, dtype=np.float32)
    out = Image.fromarray(np.clip(np.rint(a), 0, 255).astype(np.uint8), 'RGB')
    return out, {'debanded_area': round(float((flat > 0.5).mean()), 4)}


def luminance(image):
    return np.asarray(image.convert('L'), dtype=np.float32)


def laplacian(y):
    return np.abs(4*y[1:-1, 1:-1]-y[:-2, 1:-1]-y[2:, 1:-1]-y[1:-1, :-2]-y[1:-1, 2:])


def measure(image):
    """Objective checks at 100%: sharpness and clipped shadows/highlights. Banding is judged on the detail sheet;
    residual-based banding scores could not tell 1-level steps from fine fog or fur texture."""
    rgb = np.asarray(image.convert('RGB'))
    return {'sharpness': round(float(laplacian(luminance(image)).var()), 1),
            'clipped_shadows': round(float((rgb.max(axis=2) <= 2).mean()), 4),
            'clipped_highlights': round(float((rgb.min(axis=2) >= 253).mean()), 4)}


def detail_boxes(image, tile=512):
    """Pick 100% crops worth inspecting: the most detailed tile, the flattest tile and the center."""
    y = luminance(image)
    energy = laplacian(y)
    rows, cols = image.height//tile, image.width//tile
    scores = [(float(energy[r*tile:(r+1)*tile, c*tile:(c+1)*tile].mean()), c*tile, r*tile) for r in range(rows) for c in range(cols)]
    busiest, flattest = max(scores), min(scores)
    cx, cy = (image.width-tile)//2, (image.height-tile)//2
    return [('most-detail', busiest[1:]), ('flattest', flattest[1:]), ('center', (cx, cy))]


def detail_sheet(wallpapers, tile=512):
    """One sheet of unscaled 100% crops per wallpaper, for checking invented detail, seams and banding."""
    from PIL import ImageDraw
    rows = list(wallpapers.items())
    sheet = Image.new('RGB', (tile*3+40, (tile+36)*len(rows)+10), '#202020')
    d = ImageDraw.Draw(sheet)
    for i, (name, im) in enumerate(rows):
        for j, (label, (x, y)) in enumerate(detail_boxes(im, tile)):
            ox, oy = 10+j*(tile+10), 10+i*(tile+36)
            sheet.paste(im.crop((x, y, x+tile, y+tile)), (ox, oy+26))
            d.text((ox, oy+4), f'{name} {label} @({x},{y}) 100%', fill='white')
    return sheet
