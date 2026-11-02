"""Turn a downloaded image-to-video clip into an iPhone Live Photo Lock Screen wallpaper (experimental: no upload, no full set).

The motion comes from an online image-to-video tool; this script only edits, checks and repairs it. Tested on the user's
iPhone 2026-10-28: the Lock Screen plays only the ~8 frames (0.27 s) right before the photo's still-image time, then rests
on the photo, whatever the clip contains. So the clip is built around that window:
  1. cut a segment and arrange it so its LAST frame is the pose to rest on (the cover):
       pingpong  forward then back, ends on the segment start (default)
       once      forward only, for clips that end on the pose to keep (e.g. rub eyes -> eyes open)
       reverse   backward only, for motions generated in reverse (e.g. putting a sleep mask on -> taking it off)
  2. repair brightness/colour drift and flicker: every frame is matched to the cover frame with a per-channel gain and
     offset fitted on pixels that do not move. This is the only colour step, and it runs before the cover exists, so
     video and cover can never get two different looks (user, 2026-10-28: "不要有两种")
  3. lay it out as a 3 s, 30 fps clip with the cover at frame 46 (1.533 s, mid-clip like a camera Live Photo): the last
     --burst seconds of the motion (default: where 95% of the change toward the cover happens) are sped up into the 8
     frames the Lock Screen shows; the rest runs before them, and the clip mirrors back after the cover (Photos plays it all)
  4. encode it like a seller's Live Photo wallpaper that animates on the user's phone: 1080x1920 H.264, full range, 30 fps,
     no B-frames, plus the metadata tracks of a real iPhone Live Photo (scripts/assets/live_photo_metadata.mov, muxed by
     scripts/live_photo_mux.swift); a narrower frame is padded with its edge colour (the phone crops 9:16 to its screen anyway)
  5. the cover is frame 46 itself, raw video RGB as JPEG with the Rec.709 "HDTV" ICC profile, so the phone shows photo and
     video with the same tone curve (an sRGB cover looked darker); no upscaling, no zoom compensation - the motion ends
     exactly on the photo, so nothing jumps
  6. verify: the cover as the phone shows it (ICC-managed) and the still frame as Apple decodes the video must agree
     within 1 level per channel, or nothing is delivered
  7. pair with makelive into a .pvt, report the checks before/after and save a QA sheet under output/records/live-photo/
Personal-use copies can also have the platform's visible "AI生成" label filled from the original still
(--label-box with --still); "AI生成" always stays in the cover's metadata.

Run with the video-tools Python (OpenCV, makelive):
    .venv-video/bin/python scripts/live_photo.py clip.mp4 --title 揉眼睛 --mode once
    .venv-video/bin/python scripts/live_photo.py clip.mov --title 摘眼罩 --mode reverse --seconds 4 \\
        --label-box 238,1820,860,2034 --still still.jpg
Output: <destination>/<YYYY-MM-DD>/<title>实况_<YYYYMMDD>/ with 实况壁纸.pvt, the preview posters and (with
--post-intro) the Android video, 4K still and 上传信息 from live_set.py
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
MAKELIVE = ROOT/'.venv-video'/'bin'/'makelive'
MUX, MUX_SRC = ROOT/'.venv-video'/'bin'/'live-photo-mux', ROOT/'scripts'/'live_photo_mux.swift'
TEMPLATE = ROOT/'scripts'/'assets'/'live_photo_metadata.mov'  # metadata tracks of a real iPhone Live Photo (iOS 17)
HDTV_ICC = ROOT/'scripts'/'assets'/'rec709_hdtv.icc'
# Timeline of the template: 90 frames at 30 fps, still-image time at frame 46. The Lock Screen shows frames 38-46.
FPS, FRAMES, STILL, LOCK_FRAMES = 30, 90, 46, 8
OUT_W, OUT_H = 1080, 1920
RECORDS = ROOT/'output'/'records'/'live-photo'
APPROACH = 'approach.mkv'  # in the records folder: the motion at real speed, read by live_preview.py
# A drift or flicker below these (8-bit levels, on still pixels) is invisible on a phone.
DRIFT_LIMIT, FLICKER_LIMIT = 2.0, 1.0
FLOW_SMOOTH = 4.0  # px; Gaussian sigma on the optical flow used to move the label fill
LABEL_ERROR_LIMIT = 12.0  # the rub-eye clip's patch ring error was 5–7 with nothing moving under the label
COVER_MATCH_LIMIT = 1.0  # levels per channel between the cover and the still frame, both as Apple renders them
BURST_SHARE = 0.95  # auto --burst: the tail of the motion that holds this share of the change toward the cover
MAX_SPEEDUP = 4.5  # fastest the user approved on the phone (rub eyes; the mask push looked good at 3x)
AI_NOTE = 'AI生成'      # kept in the files' metadata whether or not a visible label was removed


def run(cmd, **kw):
    out = subprocess.run(cmd, capture_output=True, **kw)
    if out.returncode:
        err = out.stderr.decode() if isinstance(out.stderr, bytes) else out.stderr
        raise RuntimeError(f'{Path(cmd[0]).name} failed: {err.strip()[-800:]}')
    return out


def probe(video):
    err = subprocess.run(['ffmpeg', '-hide_banner', '-i', video], capture_output=True, text=True).stderr
    m = re.search(r'Video:.*?(\d{2,5})x(\d{2,5}).*?([\d.]+) fps', err)
    if not m:
        raise RuntimeError(f'cannot read video stream from {video}')
    return int(m[1]), int(m[2]), float(m[3])


def read_frames(video, start, seconds, size):
    w, h = size
    raw = run(['ffmpeg', '-v', 'error', '-ss', str(start), '-t', str(seconds), '-i', video,
               '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-']).stdout
    frames = np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3)
    if len(frames) < 2:
        raise RuntimeError('segment has fewer than 2 frames; check --start/--seconds')
    return frames


def arrange(frames, mode):
    """Order the segment so the last frame is the one the lock screen settles on."""
    if mode == 'pingpong':
        return np.concatenate([frames, frames[-2::-1]])  # ends exactly on frame 0
    if mode == 'reverse':
        return frames[::-1].copy()
    return frames


def linfit(x, y):
    """Least-squares gain/offset y ≈ a*x + b; a near-uniform x (white background) gets a plain offset instead."""
    x, y = x.astype(np.float64), y.astype(np.float64)
    vx = x.var()
    a = 1.0 if vx < 25 else float(np.clip(((x-x.mean())*(y-y.mean())).mean()/vx, 0.5, 2.0))
    return a, float(y.mean()-a*x.mean())


def colour_fits(frames, ref):
    """Per-frame, per-channel gain/offset mapping each frame onto ref, fitted on pixels that do not move."""
    step = max(1, min(ref.shape[:2])//270)  # fit on a ~270px-short-side grid; enough samples, fast
    r = ref[::step, ::step].reshape(-1, 3).astype(np.float32)
    fits = []
    for f in frames:
        x = f[::step, ::step].reshape(-1, 3).astype(np.float32)
        keep = np.ones(len(x), bool)
        for _ in range(3):  # refit without the moving pixels (largest residuals)
            ab = [linfit(x[keep, c], r[keep, c]) for c in range(3)]
            res = np.abs(np.stack([x[:, c]*a+b for c, (a, b) in enumerate(ab)], 1)-r).mean(1)
            keep = res <= np.percentile(res, 70)
        fits.append(ab)
    # No temporal smoothing: each fit uses tens of thousands of still pixels, so it is already stable (0.4–0.6
    # levels of residual flicker in tests), while smoothing lagged behind real drift and added up to 3 levels.
    return np.array(fits)  # (frames, 3, 2)


def remove_label(frames, box, still_path, ref=-1, pad=10, ring=40):
    """Personal-use copies only: fill the platform's visible label box with the user's original still.

    The still is aligned to the key frame (SIFT + similarity transform, the label excluded) and fills the box of the
    key frame. Every other frame replaces only the label's strokes, with that clean key frame pulled into its pose
    by optical flow, so a plush or feet that move under the label stay correct. The returned error compares the
    flowed fill with the frame beside the strokes; a high value means the motion was not tracked well.
    """
    import cv2
    h, w = frames.shape[1:3]
    x0, y0, x1, y1 = box
    x0, y0, x1, y1 = max(1, x0-pad), max(1, y0-pad), min(w-2, x1+pad), min(h-2, y1+pad)
    with Image.open(still_path) as im:
        still = np.asarray(im.convert('RGB'))
    scale = w/still.shape[1]
    small = cv2.resize(still, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    mask = np.full((h, w), 255, np.uint8)
    mask[y0:y1, x0:x1] = 0
    sift = cv2.SIFT_create(6000)
    ka, da = sift.detectAndCompute(cv2.cvtColor(small, cv2.COLOR_RGB2GRAY), None)
    kb, db = sift.detectAndCompute(cv2.cvtColor(frames[ref], cv2.COLOR_RGB2GRAY), mask)
    matches = [m for m, n in cv2.BFMatcher().knnMatch(da, db, k=2) if m.distance < 0.75*n.distance]
    if len(matches) < 30:
        raise RuntimeError(f'--still does not match the video ({len(matches)} feature matches)')
    A, inliers = cv2.estimateAffinePartial2D(np.float32([ka[m.queryIdx].pt for m in matches]),
                                             np.float32([kb[m.trainIdx].pt for m in matches]),
                                             method=cv2.RANSAC, ransacReprojThreshold=2.0)
    if A is None or inliers.sum() < 30:
        raise RuntimeError('--still could not be aligned to the video')
    A = A @ np.array([[scale, 0, 0], [0, scale, 0], [0, 0, 1]])  # original still pixels -> video pixels
    warped = cv2.warpAffine(still, A, (w, h), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_REPLICATE).astype(np.float32)

    # 1. A clean key frame: the whole box filled from the still, which matches the key frame's pose.
    region = np.zeros((h, w), np.uint8)
    region[y0:y1, x0:x1] = 255
    around = np.zeros((h, w), bool)
    around[max(0, y0-ring):y1+ring, max(0, x0-ring):x1+ring] = True
    around[y0:y1, x0:x1] = False
    key = frames[ref]
    matched = warped.copy()
    for c in range(3):  # take on the key frame's tint, then blend so the edge matches exactly
        a, b = linfit(warped[..., c][around], key[..., c][around])
        matched[..., c] = matched[..., c]*a+b
    # seamlessClone overwrites the mask it is given, so it always gets a copy.
    clean_key = cv2.seamlessClone(np.clip(matched, 0, 255).astype(np.uint8), key, region.copy(),
                                  ((x0+x1)//2, (y0+y1)//2), cv2.NORMAL_CLONE)

    # 2. Only the label's strokes are replaced in every frame; the rest of the box keeps the frame's own moving
    # pixels. Strokes are the pixels that stay dark in almost every frame (the label never moves).
    dark = (frames[:, y0:y1, x0:x1].mean(3) < 80).mean(0) >= 0.9
    strokes = np.zeros((h, w), np.uint8)
    strokes[y0:y1, x0:x1] = dark
    strokes = cv2.dilate(strokes, np.ones((9, 9), np.uint8))
    alpha = np.clip(cv2.GaussianBlur(strokes.astype(np.float32), (0, 0), 1.5)*1.5, 0, 1)[..., None]
    beside = (region > 0) & (cv2.dilate(strokes, np.ones((15, 15), np.uint8)) == 0)

    # 3. The stroke fill follows the motion: optical flow from each frame to the key frame (flow under the strokes
    # is inpainted from around them, since the static label pins it to zero there) pulls the clean key frame into
    # each frame's pose before its stroke pixels are used.
    flow_engine = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    key_grey = cv2.cvtColor(key, cv2.COLOR_RGB2GRAY)
    gx, gy = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    out, errs = np.empty_like(frames), []
    for i, f in enumerate(frames):
        if i == ref % len(frames):
            src = clean_key.astype(np.float32)
        else:
            flow = flow_engine.calc(cv2.cvtColor(f, cv2.COLOR_RGB2GRAY), key_grey, None)
            for c in range(2):  # smoothed: raw flow is noisy at the edges of moving shapes and makes them jagged
                flow[..., c] = cv2.GaussianBlur(cv2.inpaint(flow[..., c], strokes, 5, cv2.INPAINT_TELEA), (0, 0), FLOW_SMOOTH)
            src = cv2.remap(clean_key, gx+flow[..., 0], gy+flow[..., 1], cv2.INTER_LINEAR,
                            borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
            for c in range(3):  # this frame's tint, fitted where the box shows no label
                a, b = linfit(src[..., c][beside], f[..., c][beside])
                src[..., c] = src[..., c]*a+b
        errs.append(float(np.abs(src[beside]-f[beside]).mean()))
        out[i] = np.clip(f*(1-alpha)+src*alpha, 0, 255).astype(np.uint8)
    changed = np.abs(out[:, y0:y1, x0:x1].astype(np.int16)-frames[:, y0:y1, x0:x1]).mean((1, 2, 3))
    if changed.min() < 1:
        raise RuntimeError(f'label box left unchanged in {int((changed < 1).sum())} frame(s)')
    return out, {'box': [x0, y0, x1, y1], 'inliers': int(inliers.sum()), 'ring_error_max': round(max(errs), 2)}


def apply_fits(frames, fits):
    out = np.empty_like(frames)
    for i, (f, ab) in enumerate(zip(frames, fits)):
        g = f.astype(np.float32)*ab[:, 0]+ab[:, 1]
        out[i] = np.clip(np.round(g), 0, 255).astype(np.uint8)
    return out


def still_mask(frames):
    """Pixels that barely move over the clip (after removing each frame's global brightness)."""
    small = frames[:, ::8, ::8].mean(3).astype(np.float32)
    small -= small.mean((1, 2), keepdims=True)
    spread = small.std(0)
    return spread <= np.percentile(spread, 60)


def checks(frames, mask, key=-1):
    small = frames[:, ::8, ::8].mean(3).astype(np.float32)
    level = np.array([s[mask].mean() for s in small])
    drift = np.abs(level-level[key])
    return {'drift_max': round(float(drift.max()), 2), 'flicker_max': round(float(np.abs(np.diff(level)).max()), 2),
            'start_vs_end': round(float(np.abs(frames[0].astype(np.float32)-frames[-1]).mean()), 2)}


def burst_frames(frames, fps, share=BURST_SHARE):
    """How many source frames before the cover hold `share` of the change toward it (they go in the Lock Screen window)."""
    small = frames[:, ::8, ::8].astype(np.float32)
    dist = np.abs(small-small[-1]).mean((1, 2, 3))
    far = np.nonzero(dist >= share*dist.max())[0]
    tail = len(frames)-1-int(far.max()) if len(far) else LOCK_FRAMES
    return int(np.clip(tail, LOCK_FRAMES, int(MAX_SPEEDUP*LOCK_FRAMES*fps/FPS)))  # cap in output speed


def lock_screen_timeline(frames, burst):
    """90 frames with the cover at STILL: the last `burst` source frames squeezed into the Lock Screen window, the rest
    before them, then the approach mirrored back."""
    last = len(frames)-1
    burst = min(burst, last)
    lead = STILL-LOCK_FRAMES
    idx = np.concatenate([np.linspace(0, last-burst, lead, endpoint=False), np.linspace(last-burst, last, LOCK_FRAMES+1)])
    head = frames[np.round(idx).astype(int)]
    return np.concatenate([head, head[-2::-1]])[:FRAMES]


def encode(frames, path, size=(OUT_W, OUT_H)):
    """1080x1920 H.264 full range at 30 fps, no B-frames, muxed with the iPhone Live Photo metadata template.
    (size: the desk preview is 1080x1440 like the static set's posters.)"""
    out_w, out_h = size
    if not MUX.is_file() or MUX.stat().st_mtime < MUX_SRC.stat().st_mtime:
        run(['swiftc', '-O', str(MUX_SRC), '-o', str(MUX)])
    h, w = frames.shape[1:3]
    scale = min(out_w/w, out_h/h)
    sw, sh = min(out_w, round(w*scale/2)*2), min(out_h, round(h*scale/2)*2)
    px, py = (out_w-sw)//2, (out_h-sh)//2
    vf = f'scale={sw}:{sh}:flags=lanczos,pad={out_w}:{out_h}:{px}:{py}'
    if px or py:  # edge colour into the padding (plain backdrop); the phone crops 9:16 to its taller screen anyway
        vf += f',fillborders=left={px}:right={out_w-sw-px}:top={py}:bottom={out_h-sh-py}:mode=smear'
    raw = path.with_suffix('.raw.mov')
    run(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{w}x{h}', '-r', str(FPS), '-i', '-',
         '-vf', vf + ',scale=out_color_matrix=bt709:out_range=pc,format=yuvj420p', '-an',
         '-c:v', 'libx264', '-profile:v', 'high', '-crf', '14', '-preset', 'slow', '-bf', '0',
         '-video_track_timescale', '600', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-colorspace', 'bt709',
         '-color_range', 'pc', str(raw)], input=frames.tobytes())
    run([str(MUX), 'mux', str(raw), str(TEMPLATE), str(path)])
    raw.unlink()


def write_cover(video, path, frame=STILL):
    """The cover is the still frame of the encoded video: raw RGB with the Rec.709 profile, i.e. the video's tone curve."""
    png = path.with_suffix('.png')
    run(['ffmpeg', '-v', 'error', '-y', '-i', str(video), '-vf',
         f'select=eq(n\\,{frame}),scale=in_color_matrix=bt709:in_range=pc:flags=accurate_rnd+full_chroma_int,format=rgb24',
         '-frames:v', '1', str(png)])
    Image.open(png).convert('RGB').save(path, quality=97, subsampling=0, icc_profile=HDTV_ICC.read_bytes())
    png.unlink()


def cover_vs_video(video, cover, index=STILL):
    """Mean per-channel difference between the still frame as Apple decodes the video and the cover as the phone
    shows it (its ICC profile applied), both rendered to sRGB with Core Graphics."""
    import AVFoundation
    import CoreMedia
    import Quartz
    from Foundation import NSURL

    def pixels(img):
        w, h = Quartz.CGImageGetWidth(img), Quartz.CGImageGetHeight(img)
        ctx = Quartz.CGBitmapContextCreate(None, w, h, 8, w*4, Quartz.CGColorSpaceCreateWithName(Quartz.kCGColorSpaceSRGB),
                                           Quartz.kCGImageAlphaNoneSkipLast)
        Quartz.CGContextDrawImage(ctx, Quartz.CGRectMake(0, 0, w, h), img)
        return np.frombuffer(Quartz.CGBitmapContextGetData(ctx).as_buffer(w*h*4), np.uint8).reshape(h, w, 4)[..., :3].copy()  # before ctx is freed
    gen = AVFoundation.AVAssetImageGenerator.assetImageGeneratorWithAsset_(
        AVFoundation.AVURLAsset.URLAssetWithURL_options_(NSURL.fileURLWithPath_(str(video)), None))
    gen.setRequestedTimeToleranceBefore_(CoreMedia.kCMTimeZero)
    gen.setRequestedTimeToleranceAfter_(CoreMedia.kCMTimeZero)
    frame, _ = gen.copyCGImageAtTime_actualTime_error_(CoreMedia.CMTimeMake((index*2+1)*10, 600), None, None)  # mid-frame
    photo = Quartz.CGImageSourceCreateImageAtIndex(
        Quartz.CGImageSourceCreateWithURL(NSURL.fileURLWithPath_(str(cover)), None), 0, None)
    v, c = pixels(frame).astype(np.float32), pixels(photo).astype(np.float32)
    return [round(float(d), 2) for d in (v-c).reshape(-1, 3).mean(0)]


def save_approach(frames, fps, path):
    """The repaired, arranged motion at its own speed (ends on the cover), near-lossless, for the desk preview."""
    h, w = frames.shape[1:3]
    run(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{w}x{h}', '-r', str(fps), '-i', '-',
         '-c:v', 'libx264rgb', '-crf', '0', '-preset', 'fast', str(path)], input=frames.tobytes())


def qa_sheet(before, after, path):
    idx = np.round(np.linspace(0, len(after)-1, 6)).astype(int)
    row = lambda fs: np.concatenate([np.asarray(Image.fromarray(fs[i]).resize((180, round(180*fs.shape[1]/fs.shape[2]))))
                                     for i in idx], 1)
    Image.fromarray(np.concatenate([row(before), row(after)], 0)).save(path, quality=90)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('video', help='Downloaded image-to-video clip (mp4/mov)')
    ap.add_argument('--title', required=True)
    ap.add_argument('--mode', choices=['pingpong', 'once', 'reverse'], default='pingpong')
    ap.add_argument('--start', type=float, default=0.0, help='Segment start in seconds')
    ap.add_argument('--seconds', type=float, help='Segment length (default 1.5 for pingpong, else 3)')
    ap.add_argument('--burst', type=float,
                    help='Seconds of motion before the cover to speed up into the 0.27 s the Lock Screen plays '
                         f'(default: the tail holding {round(BURST_SHARE*100)}%% of the change, at most {MAX_SPEEDUP}x fast; tested 0.8 s for a mask push, 1.2 s for rub eyes)')
    ap.add_argument('--no-repair', action='store_true', help='Skip the brightness/colour repair (checks still run)')
    ap.add_argument('--label-box', help='Personal use only: platform label box x0,y0,x1,y1 in video pixels to fill from --still')
    ap.add_argument('--still', help='The original still the clip was generated from (fills the label box)')
    ap.add_argument('--destination', default=str(Path.home()/'Desktop'/'壁纸作品'))
    ap.add_argument('--timezone', default='Asia/Shanghai')
    ap.add_argument('--no-preview', action='store_true', help='Skip the preview posters (01-实况预览, 02-锁屏主屏对比)')
    ap.add_argument('--post-intro', help='Make the whole set (scripts/live_set.py): 3 s video source, 4K still and 上传信息 '
                                         'with these intro lines; local only, not uploaded')
    ap.add_argument('--post-tags', help='Theme hashtags for 上传信息 (with --post-intro)')
    a = ap.parse_args()
    if not Path(a.video).is_file():
        ap.error(f'video not found: {a.video}')
    if not MAKELIVE.is_file():
        ap.error(f'makelive missing: {MAKELIVE} (uv venv .venv-video && uv pip install --python .venv-video/bin/python makelive)')
    box = None
    if a.label_box:
        try:
            box = [int(v) for v in a.label_box.split(',')]
            assert len(box) == 4 and box[0] < box[2] and box[1] < box[3]
        except (ValueError, AssertionError):
            ap.error('--label-box must be x0,y0,x1,y1')
        if not a.still or not Path(a.still).is_file():
            ap.error('--label-box needs --still, the original image the clip was generated from')
    seconds = a.seconds or (1.5 if a.mode == 'pingpong' else 3.0)

    w, h, fps = probe(a.video)
    source = arrange(read_frames(a.video, a.start, seconds, (w, h)), a.mode)
    key = -1  # the arranged segment ends on the cover pose
    frames, label = (remove_label(source, box, a.still, ref=key) if box else (source, None))
    mask = still_mask(frames)
    before = checks(frames, mask, key)
    fixed = frames if a.no_repair else apply_fits(frames, colour_fits(frames, frames[key]))
    after = checks(fixed, mask, key)
    burst = round(a.burst*fps) if a.burst else burst_frames(fixed, fps)
    timeline = lock_screen_timeline(fixed, burst)
    report = {'video': a.video, 'mode': a.mode, 'start': a.start, 'seconds': seconds, 'frames': len(fixed), 'fps': fps,
              'size': [w, h], 'before': before, 'after': after, 'repaired': not a.no_repair, 'label_removed': label,
              'burst_frames': burst, 'burst_seconds': round(burst/fps, 2),
              'lock_screen_speedup': round(burst/LOCK_FRAMES*FPS/fps, 1),
              'output': {'size': [OUT_W, OUT_H], 'fps': FPS, 'frames': FRAMES, 'still_frame': STILL,
                         'cover': 'JPEG, still frame, Rec.709 HDTV ICC'}}
    warnings = []
    if label and label['ring_error_max'] > LABEL_ERROR_LIMIT:
        warnings.append(f'label patch differs from its surroundings by {label["ring_error_max"]} levels; '
                        'something may move under the label - check the QA sheet')
    if after['drift_max'] > DRIFT_LIMIT:
        warnings.append(f'brightness still drifts {after["drift_max"]} levels from the key frame')
    if after['flicker_max'] > FLICKER_LIMIT:
        warnings.append(f'frame-to-frame flicker {after["flicker_max"]} levels')
    if len(fixed)/fps < 1.0:
        warnings.append(f'segment is only {len(fixed)/fps:.2f}s; the lead-in before the Lock Screen window will be slow motion')
    if report['lock_screen_speedup'] > MAX_SPEEDUP+0.05:
        warnings.append(f'the Lock Screen window plays the motion {report["lock_screen_speedup"]}x fast; try a shorter --burst')
    report['warnings'] = warnings

    stamp = datetime.now(ZoneInfo(a.timezone))
    safe = re.sub(r'[^\w\-一-鿿]', '-', a.title).strip('-')[:45] or 'wallpaper'
    with tempfile.TemporaryDirectory() as temp:
        temp = Path(temp)
        encode(timeline, temp/'live.mov')
        write_cover(temp/'live.mov', temp/'live.jpg')
        report['cover_vs_video'] = cover_vs_video(temp/'live.mov', temp/'live.jpg')
        if max(map(abs, report['cover_vs_video'])) > COVER_MATCH_LIMIT:
            raise RuntimeError(f'cover and video differ by {report["cover_vs_video"]} levels (R,G,B); not delivered')
        if shutil.which('exiftool'):
            run(['exiftool', '-q', '-overwrite_original', f'-ImageDescription={AI_NOTE}', f'-XMP-dc:Description={AI_NOTE}',
                 str(temp/'live.jpg')])
        else:
            warnings.append(f'exiftool missing: the cover carries no "{AI_NOTE}" metadata (brew install exiftool)')

        run([str(MAKELIVE), '-p', '--manual', str(temp/'live.jpg'), str(temp/'live.mov')])
        check = run([str(MAKELIVE), '-c', '--manual', str(temp/'live.pvt'/'live.jpg'), str(temp/'live.pvt'/'live.mov')],
                    text=True).stdout
        if 'are Live Photos' not in check:
            raise RuntimeError(f'pairing check failed: {check.strip()}')

        day = Path(a.destination)/f'{stamp:%Y-%m-%d}'
        folder = day/f'{safe}实况_{stamp:%Y%m%d}'
        n = 2
        while folder.exists():
            folder = day/f'{safe}实况-{n}_{stamp:%Y%m%d}'
            n += 1
        folder.mkdir(parents=True)
        shutil.copytree(temp/'live.pvt', folder/'实况壁纸.pvt')

    records = RECORDS/folder.name
    records.mkdir(parents=True, exist_ok=True)
    qa_sheet(source, timeline[:STILL+1], records/'qa-before-after.jpg')
    save_approach(fixed, fps, records/APPROACH)  # real-speed motion for scripts/live_preview.py
    if not a.no_preview:  # the set's posters: 01 desk-phone Live Photo (replaces the static specs poster), 02 comparison
        from live_preview import make_previews
        report['previews'] = make_previews(folder, a.timezone)
    if a.post_intro:
        from live_set import make_set
        report['set'] = make_set(folder, a.title, a.post_intro, a.post_tags or '')
    (records/'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f"checks before {before} after {after}" + (f"; WARN {'; '.join(warnings)}" if warnings else ''), file=sys.stderr)
    # Keep recovery data until the separate cloud-delivery step succeeds.
    print(folder)


if __name__ == '__main__':
    main()
