"""Preview posters for a Live Photo wallpaper (the static set's posters, adapted):

  01-实况预览.pvt          a Live Photo: a phone lying on an office desk, seen from above, playing the real wallpaper
  02-锁屏预览.pvt          a Live Photo: one upright phone on the frosted wallpaper, its Lock Screen playing the same motion
                          (user, 2026-11-14: the poster must move too; no Home Screen phone)
  03-全屏预览.pvt          a Live Photo: the plain wallpaper filling the poster, no phone and no Lock Screen UI (user, 2026-11-14)

All three carry the shop signature 「 XING ATELIER 」 on every frame, like the static first poster (user, 2026-11-14);
the wallpaper itself stays clean. All three are 1080x1440 like the static posters (user, 2026-11-14: the third must
be the same size as the others, not a whole phone wallpaper). The desk poster is a fixed template (assets/live-preview/: desk with the
phone's shadow, the phone body with a transparent screen, template.json with the screen geometry); only the screen
content changes per wallpaper. The phone is drawn in code at full resolution (the static 368-px frame asset is too
small); the Lock Screen clock, date and buttons come from render_previews.phone.

The motion is the whole clip at real speed, played once and ending on the cover (user, 2026-10-28: "只播放一遍",
"真实一点，有点快了", "有点短"), read from the approach.mkv that live_photo.py keeps in the records folder - not the
Lock Screen burst. Photos plays the full clip, so this preview's cover is its last frame; it is for viewing, not for
use as a Lock Screen wallpaper. Cover and video share one colour treatment and are checked like the wallpaper.

    .venv-video/bin/python scripts/live_preview.py <壁纸作品/日期/主题实况_日期>      (live_photo.py runs this itself)
    .venv-video/bin/python scripts/live_preview.py --build-template               (only when the template changes)
"""
import argparse
import json
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

import live_photo as lp
import render_previews as rp

TEMPLATE = lp.ROOT/'assets'/'live-preview'
DESK = TEMPLATE/'desk_topdown_oak.png'   # local Z-Image desk, the stray phone the model drew painted out
SIZE = rp.SIZE                           # 1080x1440, the static posters' size
SCREEN_W = 480                           # phone screen width on the poster
SCREEN_RATIO = 1474/666                  # the Lock Screen template's aspect (iPhone)
BEZEL, RIM, R_OUT = 13, 6, 78            # black glass border, metal rim, outer corner radius (px)
TILT = -7                                # degrees, so the phone looks put down on the desk
CENTER = (SIZE[0]//2, SIZE[1]//2+10)
FONT = '/System/Library/Fonts/Supplemental/Arial.ttf'
LIVE_NAME, UPRIGHT_NAME, FULL_NAME = '01-实况预览', '02-锁屏预览', '03-全屏预览'
PREVIEW_NAMES = (LIVE_NAME, UPRIGHT_NAME, FULL_NAME)
UPRIGHT_H = 1230                         # upright phone height on the poster


def build_template():
    """Draw the desk + shadow background and the phone body once; record where the screen goes."""
    sw, sh = SCREEN_W, round(SCREEN_W*SCREEN_RATIO)
    w, h = sw+2*(BEZEL+RIM), sh+2*(BEZEL+RIM)
    metal = Image.composite(Image.new('RGBA', (w, h), '#d0d3d9'), Image.new('RGBA', (w, h), '#83878f'),
                            Image.linear_gradient('L').resize((w, h)).point(lambda v: v//2))
    body = Image.new('RGBA', (w+14, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(body)
    d.rounded_rectangle((w+4, 270, w+13, 350), radius=4, fill='#7d8087')                  # side button
    for y0, y1 in [(200, 250), (290, 380), (405, 495)]:                                   # action, volume
        d.rounded_rectangle((0, y0, 9, y1), radius=4, fill='#7d8087')
    body.paste(metal, (7, 0), rp.rounded_mask((w, h), R_OUT))
    glass = Image.new('RGBA', (w-2*RIM, h-2*RIM), '#050608')
    body.paste(glass, (7+RIM, RIM), rp.rounded_mask(glass.size, R_OUT-RIM))
    ox, oy, r_scr = 7+RIM+BEZEL, RIM+BEZEL, R_OUT-RIM-BEZEL
    hole = Image.new('L', body.size, 255)
    hole.paste(0, (ox, oy), rp.rounded_mask((sw, sh), r_scr))
    body.putalpha(Image.composite(body.getchannel('A'), hole, hole))
    phone = body.rotate(TILT, expand=True, resample=Image.BICUBIC)
    at = (CENTER[0]-phone.width//2, CENTER[1]-phone.height//2)

    desk = ImageOps.fit(Image.open(DESK).convert('RGB'), SIZE, Image.Resampling.LANCZOS).convert('RGBA')
    pad = 80
    alpha = Image.new('L', (body.width+2*pad, body.height+2*pad), 0)
    ImageDraw.Draw(alpha).rounded_rectangle((pad+7, pad, pad+body.width-8, pad+body.height-1), radius=R_OUT, fill=140)
    alpha = alpha.filter(ImageFilter.GaussianBlur(22)).rotate(TILT, expand=True, resample=Image.BICUBIC)
    shadow = Image.new('RGBA', alpha.size, (48, 34, 22, 0)); shadow.putalpha(alpha)
    desk.alpha_composite(shadow, (CENTER[0]-shadow.width//2+14, CENTER[1]-shadow.height//2+24))  # light from top left
    desk.convert('RGB').save(TEMPLATE/'background.png')
    phone.save(TEMPLATE/'phone.png')
    (TEMPLATE/'template.json').write_text(json.dumps(
        {'size': SIZE, 'screen': [sw, sh], 'screen_radius': r_scr, 'screen_offset_in_body': [ox, oy],
         'body': [body.width, body.height], 'tilt': TILT, 'phone_at': at}, indent=2))


def load_template():
    t = json.loads((TEMPLATE/'template.json').read_text())
    return t, Image.open(TEMPLATE/'background.png').convert('RGBA'), Image.open(TEMPLATE/'phone.png').convert('RGBA')


def decode(video, size):
    raw = lp.run(['ffmpeg', '-v', 'error', '-i', str(video), '-vf',
                  'scale=in_color_matrix=bt709:in_range=pc:flags=accurate_rnd+full_chroma_int,format=rgb24',
                  '-f', 'rawvideo', '-']).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, size[1], size[0], 3)


def preview_frames(folder):
    """90 frames at 30 fps: the whole motion at real speed, once, ending on the cover pose."""
    approach = lp.RECORDS/folder.name/lp.APPROACH
    if approach.is_file():
        w, h, fps = lp.probe(str(approach))
        src = np.frombuffer(lp.run(['ffmpeg', '-v', 'error', '-i', str(approach), '-f', 'rawvideo', '-pix_fmt', 'rgb24',
                                    '-']).stdout, np.uint8).reshape(-1, h, w, 3)  # lossless RGB, no matrix involved
        idx = (len(src)-1) - np.round(np.arange(lp.FRAMES)[::-1]*fps/lp.FPS).astype(int)
        return src[idx.clip(min=0)]  # a clip shorter than 3 s holds its first frame at the start
    print(f'no {approach}; using the wallpaper timeline (Lock Screen burst)', file=sys.stderr)
    package = lp.primary_live_package(folder)
    if package is None:
        raise RuntimeError('找不到最终实况包')
    f = decode(package/'live.mov', lp.probe(str(package/'live.mov'))[:2])
    return np.concatenate([f[:lp.STILL+1], np.repeat(f[lp.STILL:lp.STILL+1], lp.FRAMES-lp.STILL-1, 0)])


def desk_frames(frames, stamp):
    t, background, phone = load_template()
    (sw, sh), (ox, oy) = t['screen'], t['screen_offset_in_body']
    smask = rp.rounded_mask((sw, sh), t['screen_radius'])
    out = []
    for f in frames:
        screen = rp.phone(Image.fromarray(f), 'lock', FONT, stamp, screen_only=True)   # Lock Screen UI, 666x1474
        layer = Image.new('RGBA', tuple(t['body']), (0, 0, 0, 0))
        layer.paste(screen.resize((sw, sh), Image.Resampling.LANCZOS), (ox, oy), smask)
        layer = layer.rotate(t['tilt'], expand=True, resample=Image.BICUBIC)
        poster = background.copy()
        poster.alpha_composite(layer, tuple(t['phone_at']))
        poster.alpha_composite(phone, tuple(t['phone_at']))
        out.append(np.asarray(poster.convert('RGB')))
    return np.stack(out)


def upright_frames(frames, stamp):
    """One upright phone (the static comparison poster's hardware) on the frosted cover; only its screen changes."""
    from render_specs import frosted_background
    device = lambda f: rp.specs_phone(Image.fromarray(f), FONT, stamp, 'lock')
    first = device(frames[-1])
    width = round(UPRIGHT_H*first.width/first.height)
    at = ((SIZE[0]-width)//2, (SIZE[1]-UPRIGHT_H)//2)
    base = frosted_background(Image.fromarray(frames[-1]))
    rp.place(base, first, at, width)  # shadow and hardware once; the frames below repaint the phone in place
    out = []
    for f in frames:
        poster = base.copy()
        poster.alpha_composite(device(f).resize((width, UPRIGHT_H), Image.Resampling.LANCZOS), at)
        out.append(np.asarray(poster.convert('RGB')))
    return np.stack(out)


def full_frames(frames):
    """The plain wallpaper filling the poster: no phone, no Lock Screen UI (user, 2026-11-14). The wallpaper is taller
    than the poster, so one crop window for the whole clip is centred on where the picture's detail is (the subject)."""
    left, tops, crop_w, crop_h = crop_track(frames, SIZE)
    return np.stack([np.asarray(Image.fromarray(f[top:top+crop_h, left:left+crop_w]).resize(SIZE, Image.Resampling.LANCZOS))
                     for f, top in zip(frames, tops)])


def crop_track(clip, size):
    """每帧的裁切窗口 (left, 每帧top, 宽, 高)。默认整段同一个窗口；主体上下移动太大、一个窗口装不下时，
    窗口竖直方向平滑跟随主体，保证每帧主体完整，并尽量往上多留画面（用户 2026-11-15：小新拉窗帘要完整保留
    小新和钱袋，黑色区域尽量保留）。"""
    left, top, crop_w, crop_h = subject_crop_box(clip[-1], size, clip)
    h = clip.shape[1]
    # 真正在动的区域一个窗口装得下：整段固定窗口，以动作区域为中心（用户 2026-11-18：生产视频裁成中间人物动画
    # 的区域、3:4、不晃）。不能只看“有细节的行”：背景色块分界线也算细节，会误判主体太高而启用跟随，
    # 窗口来回上下走（小新睡泡）。
    motion = _motion_span(clip)
    if crop_h < h and motion is not None and motion[1]-motion[0]+1 <= crop_h:
        top = int(np.clip(round((motion[0]+motion[1]+1-crop_h)/2), 0, h-crop_h))
        return left, [top]*len(clip), crop_w, crop_h
    span = _detail_span(clip, 1)
    if crop_h >= h or span is None or span[1]-span[0]+1 <= crop_h:
        return left, [top]*len(clip), crop_w, crop_h
    grey = clip.astype(np.float32).mean(axis=3)
    energy = np.abs(np.diff(grey, axis=2)).sum(axis=2)          # (帧, 行)
    margin = 0.03*crop_h
    lo, hi = np.empty(len(clip)), np.empty(len(clip))
    for i, e in enumerate(energy):
        rows = np.flatnonzero(e > 0.05*energy.max())
        a, b = (rows[0], rows[-1]) if len(rows) else (0, h-1)
        lo[i], hi[i] = b+1+margin-crop_h, a-margin               # 窗口上沿可取的范围
    want = np.clip(np.where(lo <= hi, lo, (lo+hi)/2), 0, h-crop_h)  # 能装下就取最靠上的位置，多留上方画面
    # 窗口像镜头一样平滑移动：把“刚好装下主体底部”的位置在时间上做高斯平滑，再整体下移一个最小量，
    # 保证每帧仍装下主体底部；不能一开始不动、主体碰到边缘后突然全速跟上（2026-11-15 生产视频卡顿）。
    sigma = max(2.0, len(clip)/15)
    kernel = np.exp(-0.5*(np.arange(-int(3*sigma), int(3*sigma)+1)/sigma)**2)
    kernel /= kernel.sum()
    floor = np.clip(want, 0, h-crop_h)
    tops = np.convolve(np.pad(floor, len(kernel)//2, mode='edge'), kernel, mode='valid')
    tops = tops+max(0.0, float((floor-tops).max()))
    # 头部也要完整：超出上限的部分不直接截平（会顿一下），而是把超出量做成平滑的包络整体减掉
    ceiling = np.clip(hi, 0, h-crop_h)
    over = np.where(ceiling >= floor, np.maximum(tops-ceiling, 0), 0)
    if over.max() > 0:
        width = len(kernel)
        env = np.array([over[max(0, i-width//2):i+width//2+1].max() for i in range(len(over))])
        env = np.convolve(np.pad(env, width//2, mode='edge'), kernel, mode='valid')
        env *= over.max()/max(env.max(), 1e-6)
        tops = np.maximum(tops-np.maximum(env, over), floor)
    return left, [int(round(t)) for t in np.clip(tops, 0, h-crop_h)], crop_w, crop_h


def subject_crop_box(frame, size, clip=None):
    """按主体细节定位固定裁切窗口；整段共用，不跟随动作抖动。
    给了 clip（整段帧）时，窗口再挪到能装下全片主体活动范围的位置：主体大幅移动时（如小新从顶上被拉下来），
    只按末帧定位会把开头的头部裁掉（2026-11-15）。装不下时保持末帧定位。"""
    h, w = frame.shape[:2]
    crop_h = min(h, round(w*size[1]/size[0]))
    crop_w = min(w, round(h*size[0]/size[1]))
    grey = frame.astype(np.float32).mean(axis=2)
    def start(energy, length, total):
        centre = (energy*np.arange(total)).sum()/energy.sum() if energy.sum() else total/2
        return int(np.clip(round(centre-length/2), 0, total-length))
    top = start(np.abs(np.diff(grey, axis=0)).sum(axis=1), crop_h, h-1) if crop_h < h else 0
    left = start(np.abs(np.diff(grey, axis=1)).sum(axis=0), crop_w, w-1) if crop_w < w else 0
    if clip is not None and len(clip) > 1:
        top = _cover_span(top, crop_h, h, _detail_span(clip, 1)) if crop_h < h else 0
        left = _cover_span(left, crop_w, w, _detail_span(clip, 0)) if crop_w < w else 0
    return left, top, crop_w, crop_h


def _motion_span(clip):
    """全片中与末帧有明显差别的行的首尾位置；没有变化（静止或只有一帧）时返回 None。
    和末帧比、取各帧最大值：慢动作预览里相邻帧只差一点，会被整帧的压缩/插帧噪声淹没（2026-11-18 全屏预览）。"""
    if len(clip) < 2:
        return None
    grey = clip.astype(np.float32).mean(axis=3)
    change = np.abs(grey-grey[-1]).mean(axis=2).max(axis=0)
    if change.max() <= 0:
        return None
    rows = np.flatnonzero(change > 0.2*change.max())
    return int(rows[0]), int(rows[-1])


def _detail_span(clip, axis):
    """全片有细节的行（axis=1）或列（axis=0）的首尾位置；纯色背景、大块纯色区域内部不算细节。"""
    picks = clip[np.linspace(0, len(clip)-1, min(len(clip), 12)).round().astype(int)]
    grey = picks.astype(np.float32).mean(axis=3)
    energy = np.abs(np.diff(grey, axis=2 if axis == 1 else 1)).sum(axis=axis+1).max(axis=0)
    rows = np.flatnonzero(energy > 0.05*energy.max()) if energy.max() > 0 else []
    return (int(rows[0]), int(rows[-1])) if len(rows) else None


def _cover_span(start, length, total, span):
    if span is None or span[1]-span[0]+1 > length:
        return start
    # 有余量时主体离窗口边缘留一点距离，不贴边；画面本身的边界不算
    margin = min(0.05*length, (length-(span[1]+1-span[0]))/2)
    lo, hi = max(0, span[1]+1-length+margin), min(total-length, span[0]-margin)
    chosen = np.clip(start, lo, hi) if lo <= hi else (lo+hi)/2
    return int(round(np.clip(chosen, 0, total-length)))


def signed(posters, y=1400):
    """The shop signature on every frame; one ink for the whole clip (grey on a bright backdrop, like the Lock Screen clock) so it never flickers."""
    from render_specs import add_brand_signature
    under = posters[-1][y-24:y+24, posters.shape[2]//2-220:posters.shape[2]//2+220]
    ink = '#85858b' if under.mean() > 200 else 'white'
    font = rp.find_cjk_font()
    return np.stack([np.asarray(add_brand_signature(Image.fromarray(p), font, y, ink)) for p in posters])


def write_live(posters, folder, name):
    """Poster frames -> <name>.pvt in folder (a Live Photo, no loose video: user, 2026-11-14), cover = last frame; returns the cover/video colour difference."""
    with tempfile.TemporaryDirectory() as temp:
        temp = Path(temp)
        lp.encode(posters, temp/'live.mov', size=SIZE)
        last = lp.FRAMES-1
        lp.write_cover(temp/'live.mov', temp/'live.jpg', last)
        metrics = lp.cover_vs_video(temp/'live.mov', temp/'live.jpg', last, details=True)
        lp.validate_colour_match(metrics)
        diff = metrics['mean_rgb']
        lp.run(['exiftool', '-q', '-overwrite_original', f'-ImageDescription={lp.AI_NOTE}',
                f'-XMP-dc:Description={lp.AI_NOTE}', str(temp/'live.jpg')])
        lp.run([str(lp.MAKELIVE), '-p', '--manual', str(temp/'live.jpg'), str(temp/'live.mov')])
        check = lp.run([str(lp.MAKELIVE), '-c', '--manual', str(temp/'live.pvt'/'live.jpg'),
                        str(temp/'live.pvt'/'live.mov')], text=True).stdout
        if 'are Live Photos' not in check:
            raise RuntimeError(f'preview pairing check failed: {check.strip()}')
        shutil.rmtree(folder/f'{name}.pvt', ignore_errors=True)
        shutil.copytree(temp/'live.pvt', folder/f'{name}.pvt')
    return diff



def make_previews(folder, timezone='Asia/Shanghai'):
    folder = Path(folder)
    stamp = datetime.now(ZoneInfo(timezone))
    frames = preview_frames(folder)
    desk = write_live(signed(desk_frames(frames, stamp)), folder, LIVE_NAME)
    upright = write_live(signed(upright_frames(frames, stamp)), folder, UPRIGHT_NAME)
    full = write_live(signed(full_frames(frames)), folder, FULL_NAME)
    return {'live_preview': f'{LIVE_NAME}.pvt', 'upright_preview': f'{UPRIGHT_NAME}.pvt', 'full_preview': f'{FULL_NAME}.pvt',
            'preview_cover_vs_video': desk, 'upright_cover_vs_video': upright, 'full_cover_vs_video': full}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('folder', nargs='?', help='A live_photo.py output folder (holds a timestamp_live.pvt)')
    ap.add_argument('--build-template', action='store_true', help='Redraw assets/live-preview/ from the desk photo')
    ap.add_argument('--timezone', default='Asia/Shanghai')
    a = ap.parse_args()
    if a.build_template:
        build_template()
        print(TEMPLATE)
    if a.folder:
        print(make_previews(a.folder, a.timezone))
    elif not a.build_template:
        ap.error('give an output folder or --build-template')


if __name__ == '__main__':
    main()
