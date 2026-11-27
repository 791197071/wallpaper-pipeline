"""将一段连续动作制作成个人自用的 iPhone 实况壁纸。

默认读取 assets/live-photo/current-device.json 中当前用户手机已验收的配置，
按主要动作区域的实际位移重排，并用亚像素双向光流合成中间位置。
源视频长度不限于三秒；输出沿用90帧/30fps、封面第46帧的兼容封装。
完整规则与人工验收：references/live-photo-workflow.md。

    .venv-video/bin/python scripts/live_photo.py clip.mp4 --title 主题 --mode once
    .venv-video/bin/python scripts/live_photo.py clip.mp4 --title 主题 --mode reverse --colour-reference 原图.png

不会调用生成接口或上传网盘。每套输出原视频、三张预览实况、锁屏实况和静态图；
不满足质量检查时中止。新成品仍须检查伪影和所需动作，不能把默认配置等同于全部已验收。
"""
import argparse
import hashlib
import io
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
from PIL import Image, ImageCms

ROOT = Path(__file__).resolve().parents[1]
MAKELIVE = ROOT/'.venv-video'/'bin'/'makelive'
MUX, MUX_SRC = ROOT/'.venv-video'/'bin'/'live-photo-mux', ROOT/'scripts'/'live_photo_mux.swift'
TEMPLATE = ROOT/'scripts'/'assets'/'live_photo_metadata.mov'  # metadata tracks of a real iPhone Live Photo (iOS 17)
DEFAULT_PROFILE = ROOT/'assets'/'live-photo'/'current-device.json'
# 输入来自Pillow/RGB帧，使用同一sRGB传递函数，不能只把sRGB数值贴成709。
RGB_ICC = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
# 封装为90帧/30fps，封面46；LOCK_FRAMES=8只供历史legacy对照，当前配置单独保存。
FPS, FRAMES, STILL, LOCK_FRAMES = 30, 90, 46, 8
OUT_W, OUT_H = 1080, 1920
# 封面与视频同为9:16、尺寸翻倍：手机静止时显示的是封面，1080×1920的视频帧被放大到屏幕会发糊（2026-11-16 小新云朵/气球）。
COVER_W, COVER_H = 2160, 3840
EDGE_SKIP, EDGE_BAND = 4, 32  # 补边取色：跳过最外几列（生成视频边缘常有亮边），取向内一条带的均值
TAIL_DETAIL_FRAMES = 13  # 封面前13帧（=锁屏窗口33~46）：细节低于开头时锐化到开头水平，动画收尾不发软
RECORDS = ROOT/'output'/'records'/'live-photo'
WORK_SOURCE = '工作源文件'  # in the records folder: 原视频.mp4 after the local folder is tidied
APPROACH = 'approach.mkv'  # in the records folder: the motion at real speed, read by live_preview.py
# 8位静止像素的质量阈值；不等同于手机切回静态时已无亮度变化。
DRIFT_LIMIT, FLICKER_LIMIT = 2.0, 1.0
FLOW_SMOOTH = 4.0  # px; Gaussian sigma on the optical flow used to move the label fill
LABEL_ERROR_LIMIT = 12.0  # the rub-eye clip's patch ring error was 5–7 with nothing moving under the label
COVER_MATCH_LIMIT = 1.0  # levels per channel between the cover and the still frame, both as Apple renders them
JUDDER_LIMIT = 0.3  # 固定相位帧比平滑速度平均快出这个比例就算周期跳步（小新/金币原片约0.5，去跳步后约0.16）
BURST_SHARE = 0.95  # auto --burst: the tail of the motion that holds this share of the change toward the cover
WINDOW_SHARE_MIN = 0.8  # below this the Lock Screen window misses most of the motion (0.39 on the motionless 2026-11-14 clip)
MOTION_BLUR = 0  # --motion-blur N：锁屏窗口帧加动态模糊（子采样数），默认关闭
SHARP_RESAMPLE = False  # --sharp-resample：插帧用三次插值，且大部分帧只用一侧原图变形，减少细密纹理（气球）被两图平均糊掉
MAX_SPEEDUP = 4.5  # fastest the user approved on the phone (rub eyes; the mask push looked good at 3x)
AI_NOTE = 'AI生成'      # kept in the files' metadata whether or not a visible label was removed


def run(cmd, **kw):
    out = subprocess.run(cmd, capture_output=True, **kw)
    if out.returncode:
        err = out.stderr.decode() if isinstance(out.stderr, bytes) else out.stderr
        raise RuntimeError(f'{Path(cmd[0]).name} failed: {err.strip()[-800:]}')
    return out


def probe(video, include_duration=False):
    err = subprocess.run(['ffmpeg', '-hide_banner', '-i', video], capture_output=True, text=True).stderr
    m = re.search(r'Video:.*?(\d{2,5})x(\d{2,5}).*?([\d.]+) fps', err)
    if not m:
        raise RuntimeError(f'cannot read video stream from {video}')
    size_fps = (int(m[1]), int(m[2]), float(m[3]))
    if include_duration:
        duration = re.search(r'Duration: (\d+):(\d+):([\d.]+)', err)
        if not duration:
            raise RuntimeError(f'cannot read video duration: {video}')
        hours, minutes, seconds = map(float, duration.groups())
        return (*size_fps, hours*3600+minutes*60+seconds)
    return size_fps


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


def colour_fits(frames, ref, still=None):
    """Per-frame, per-channel gain/offset mapping each frame onto ref, fitted on pixels that do not move.
    still: 可选的整段静止像素遮罩（still_mask 的结果）；主体移动占画面大半时，逐帧残差筛选会把运动像素当成背景，
    拟合出 0.5~0.6 的增益把前段对比度压扁（2026-11-16 小新爱心气球），此时只在整段都不动的像素上拟合。"""
    step = max(1, min(ref.shape[:2])//270)  # fit on a ~270px-short-side grid; enough samples, fast
    r = ref[::step, ::step].reshape(-1, 3).astype(np.float32)
    base = np.ones(len(r), bool)
    if still is not None:
        import cv2
        gh, gw = ref[::step, ::step].shape[:2]
        base = cv2.resize(still.astype(np.uint8), (gw, gh), interpolation=cv2.INTER_NEAREST).ravel() > 0
    fits = []
    for f in frames:
        x = f[::step, ::step].reshape(-1, 3).astype(np.float32)
        keep = base.copy()
        for _ in range(3):  # refit without the moving pixels (largest residuals)
            ab = [linfit(x[keep, c], r[keep, c]) for c in range(3)]
            res = np.abs(np.stack([x[:, c]*a+b for c, (a, b) in enumerate(ab)], 1)-r).mean(1)
            keep = base & (res <= np.percentile(res[base], 70))
        fits.append(ab)
    # No temporal smoothing: each fit uses tens of thousands of still pixels, so it is already stable (0.4–0.6
    # levels of residual flicker in tests), while smoothing lagged behind real drift and added up to 3 levels.
    return np.array(fits)  # (frames, 3, 2)


def reference_lut(source, reference):
    """同构图首帧与原图建立固定色调表，全片共用，避免逐帧校色引入闪烁。"""
    if source.shape != reference.shape or source.ndim != 3 or source.shape[2] != 3:
        raise ValueError('颜色参考必须与首帧尺寸一致且为 RGB')
    lut = np.empty((3, 256), np.uint8)
    for c in range(3):
        x, y = source[..., c].ravel(), reference[..., c].ravel()
        order = np.argsort(x, kind='stable')
        xs, ys = x[order], y[order]
        starts = np.searchsorted(xs, np.arange(257))
        values = np.full(256, np.nan)
        minimum = min(200, max(2, len(x)//1000))
        for v in range(256):
            a, b = starts[v:v+2]
            if b-a >= minimum:
                values[v] = np.median(ys[a:b])
        valid = np.isfinite(values)
        if valid.sum() < 2:
            raise ValueError('首帧有效色阶不足，无法可靠匹配原图')
        values = np.interp(np.arange(256), np.flatnonzero(valid), values[valid])
        values = np.convolve(np.pad(values, 4, mode='edge'), np.ones(9)/9, mode='valid')
        lut[c] = np.clip(np.rint(np.maximum.accumulate(values)), 0, 255).astype(np.uint8)
    return lut


def apply_reference_lut(frames, lut):
    """只做固定逐通道映射，不改变帧序、构图和运动。"""
    return np.stack([lut[c][frames[..., c]] for c in range(3)], axis=-1)


def match_reference_video(video, reference_path, destination):
    """保留原片，保存全长校色中间片，供成品视频、实况及预览共用。"""
    w, h, fps = probe(str(video))
    raw = run(['ffmpeg', '-v', 'error', '-i', str(video), '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-']).stdout
    frames = np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3)
    if len(frames) < 2:
        raise ValueError('原片帧数不足')
    with Image.open(reference_path) as image:
        reference = np.asarray(image.convert('RGB').resize((w, h), Image.Resampling.BOX))
    # 图生视频首帧与输入原图同构图；其他姿态的图片不适合用作此参数。
    lut = reference_lut(frames[0], reference)
    first = apply_reference_lut(frames[0], lut)
    info = {'reference': str(Path(reference_path).resolve()), 'source_video': str(Path(video).resolve()),
            'corrected_video': str(destination.resolve()), 'frames': len(frames), 'fps': fps,
            'first_frame_mae_before': round(float(np.abs(frames[0].astype(float)-reference).mean()), 3),
            'first_frame_mae_after': round(float(np.abs(first.astype(float)-reference).mean()), 3),
            'lut': lut.tolist()}
    destination.parent.mkdir(parents=True, exist_ok=True)
    corrected = np.empty_like(frames)
    for i, frame in enumerate(frames):
        corrected[i] = apply_reference_lut(frame, lut)
    save_approach(corrected, fps, destination)
    destination.with_suffix('.json').write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding='utf-8')
    return info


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
    # 用原始亮度算波动，不减每帧整体均值：大面积变化（如黑色窗帘盖住近半画面）会让整体均值大幅变化，
    # 减掉后所有背景都像在动，误报亮度漂移（2026-11-15 小新拉窗帘：白底实测恒为252，旧算法报18.9级）。
    small = frames[:, ::8, ::8].mean(3).astype(np.float32)
    spread = small.std(0)
    # 默认取最稳的60%像素；运动区域超过四成时，第60百分位已落进运动区，改用“比最稳三成略宽”的门槛
    limit = min(np.percentile(spread, 60), max(4*np.percentile(spread, 30), 3.0))
    return spread <= limit


def checks(frames, mask, key=-1):
    small = frames[:, ::8, ::8].mean(3).astype(np.float32)
    level = np.array([s[mask].mean() for s in small])
    drift = np.abs(level-level[key])
    return {'drift_max': round(float(drift.max()), 2), 'flicker_max': round(float(np.abs(np.diff(level)).max()), 2),
            'start_vs_end': round(float(np.abs(frames[0].astype(np.float32)-frames[-1]).mean()), 2)}


def burst_frames(frames, fps, share=BURST_SHARE, window_frames=LOCK_FRAMES, region=None):
    """How many source frames before the cover hold `share` of the change toward it (they go in the Lock Screen window)."""
    if region is not None:
        arc = motion_progress(frames, region)
        first = max(0, int(np.searchsorted(arc, 1-share))-1)
        return len(frames)-1-first
    small = frames[:, ::8, ::8].astype(np.float32)
    dist = np.abs(small-small[-1]).mean((1, 2, 3))
    far = np.nonzero(dist >= share*dist.max())[0]
    tail = len(frames)-1-int(far.max()) if len(far) else LOCK_FRAMES
    return int(np.clip(tail, window_frames, int(MAX_SPEEDUP*window_frames*fps/FPS)))  # cap in output speed


def window_share(frames, burst):
    """Share of the clip's change toward the cover that the Lock Screen window still has to show (1 = all of it).
    Low when the clip rests on the cover pose longer than the window can hold: the phone then plays a still."""
    small = frames[:, ::8, ::8].astype(np.float32)
    dist = np.abs(small-small[-1]).mean((1, 2, 3))
    return float(dist[max(0, len(frames)-1-burst)]/dist.max()) if dist.max() > 0 else 0.0


def load_playback_profile(path=DEFAULT_PROFILE):
    """默认加载随项目保存的已验收配置，不依赖临时录屏目录。"""
    if str(path) == 'legacy':
        return None
    profile = json.loads(Path(path).read_text(encoding='utf-8'))
    playback_profile(profile)
    output = profile.get('output', {})
    if any(output.get(k, v) != v for k, v in {'fps': FPS, 'frames': FRAMES, 'still_frame': STILL}.items()):
        raise ValueError('播放配置与当前实况封装模板不兼容')
    return profile


def validate_source_frames(frames):
    """拦截全黑闪帧与疑似切镜，不把不连续片段默认为一个动作。"""
    if frames.ndim != 4 or frames.shape[-1] != 3 or len(frames) < 2:
        raise ValueError('有效RGB源帧不足')
    step = max(1, max(frames.shape[1:3])//128)
    small = frames[:, ::step, ::step].astype(np.float32)
    black = np.flatnonzero(frames.max((1, 2, 3)) < 3)
    if len(black):
        raise ValueError(f'片段中包含接近全黑的帧{black.tolist()}，请先核对或重选连续动作片段')
    changes = np.abs(np.diff(small, axis=0)).mean((1, 2, 3))
    cuts = np.flatnonzero(changes > 40)+1
    if len(cuts):
        raise ValueError(f'第{cuts.tolist()}帧疑似切镜或大幅跳变，不能直接当作连续动作处理')
    return {'frames': len(frames), 'black_frames': [], 'suspected_cuts': [],
            'largest_mean_frame_change': round(float(changes.max()), 3)}


def detect_motion_region(frames):
    """按本片最明显的连续运动区域定位，不套用蓝鱼的手臂坐标。"""
    import cv2
    h, w = frames.shape[1:3]
    step = max(1, max(h, w)//320)
    small = frames[:, ::step, ::step].astype(np.float32)
    energy = small.std(axis=0).mean(axis=2)
    mask = (energy > max(1.5, float(energy.max())*.28)).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    candidates = [i for i in range(1, count) if stats[i, cv2.CC_STAT_AREA] >= 8]
    if not candidates:
        raise ValueError('未检测到明确动作区域，请换连续动作片段或显式指定--motion-region')
    chosen = max(candidates, key=lambda i: float(energy[labels == i].sum()))
    ys, xs = np.where(labels == chosen)
    margin = max(8, round(min(h, w)*.05))
    return (max(0, int(xs.min())*step-margin), max(0, int(ys.min())*step-margin),
            min(w, (int(xs.max())+1)*step+margin), min(h, (int(ys.max())+1)*step+margin))


def resolve_input_settings(args, profile):
    """只对完全相同的已验收源片复用裁剪和参考图，其他视频逐片选择。"""
    recipe = (profile or {}).get('reference_recipe', {})
    known = False
    source = Path(args.video)
    if recipe and source.stat().st_size == recipe.get('source_bytes'):
        digest = hashlib.sha256()
        with source.open('rb') as stream:
            for chunk in iter(lambda: stream.read(1 << 20), b''):
                digest.update(chunk)
        known = digest.hexdigest() == recipe.get('source_sha256')
    baseline = recipe if known else {}
    if args.start is not None and (not np.isfinite(args.start) or args.start < 0):
        raise ValueError('片段起点必须为非负数')
    if args.seconds is not None and (not np.isfinite(args.seconds) or args.seconds <= 0):
        raise ValueError('片段时长必须为正数')
    args.mode = args.mode or baseline.get('mode', 'once')
    args.start = args.start if args.start is not None else baseline.get('start', 0.0)
    args.seconds = args.seconds if args.seconds is not None else baseline.get('seconds')
    if known and not args.colour_reference:
        args.colour_reference = str(ROOT/recipe['colour_reference_asset'])
    return baseline


def verify_encoded_structure(video):
    """对实际编码文件检查帧数、尺寸和黑帧，不只检查内存数组。"""
    w, h, fps = probe(str(video))
    raw = run(['ffmpeg', '-v', 'error', '-i', str(video), '-map', '0:v:0', '-vf', 'scale=1:1',
               '-vsync', '0', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-']).stdout
    levels = np.frombuffer(raw, np.uint8).reshape(-1, 3)
    if (w, h) != (OUT_W, OUT_H) or abs(fps-FPS) > .001 or len(levels) != FRAMES:
        raise RuntimeError(f'实况编码结构不符：{w}x{h}，{fps}fps，{len(levels)}帧')
    if (levels.max(1) < 2).any():
        raise RuntimeError('实况编码后出现接近全黑的帧，未交付')
    return {'size': [w, h], 'fps': fps, 'frames': len(levels), 'black_frames': []}


def playback_profile(profile):
    """验证实测播放曲线，首末是封装帧位，时间是录屏中的相对时间。"""
    indexes = np.asarray(profile['video_frame_indexes'], dtype=int)
    elapsed = np.asarray(profile['observed_elapsed_seconds'], dtype=float)
    if (len(indexes) < 3 or len(indexes) != len(elapsed) or indexes[0] < 1
            or indexes[-1] != STILL or not (np.diff(indexes) == 1).all()
            or not np.isfinite(elapsed).all() or not (np.diff(elapsed) > 0).all()):
        raise ValueError('播放校准必须是连续递增帧位，结束于封面帧，时间严格递增')
    return indexes, (elapsed-elapsed[0])/(elapsed[-1]-elapsed[0])


def motion_progress(frames, region):
    """以指定动作区域的光流位移累计进度，避免把原片的减速原样保留。"""
    import cv2
    x0, y0, x1, y1 = region
    h, w = frames.shape[1:3]
    if not (0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h):
        raise ValueError('动作区域必须位于源视频内')
    scale = min(1, 400/max(x1-x0, y1-y0))
    size = (max(32, round((x1-x0)*scale)), max(32, round((y1-y0)*scale)))
    grey = [cv2.cvtColor(cv2.resize(f[y0:y1, x0:x1], size), cv2.COLOR_RGB2GRAY) for f in frames]
    speeds = []
    for a, b in zip(grey, grey[1:]):
        flow = cv2.calcOpticalFlowFarneback(a, b, None, .5, 3, 21, 3, 5, 1.2, 0)
        values = np.linalg.norm(flow, axis=2).ravel()
        k = max(64, len(values)//30)
        speeds.append(float(np.partition(values, -k)[-k:].mean()))
    speeds = np.asarray(speeds)
    if not len(speeds) or speeds.max() < .05:
        raise ValueError('动作区域中未检测到足够位移，不能建立连续速度曲线')
    # 极短的低运动段保留微小时间，避免时间戳重叠；不删掉动作内容。
    distance = np.r_[0, np.cumsum(np.maximum(speeds, speeds.max()*.01))]
    return distance/distance[-1]


def resample_motion(frames, positions):
    """以亚像素双向光流变形取样，避免整数运动矢量造成小位移忽快忽慢。"""
    import cv2
    n, h, w, _ = frames.shape
    positions = np.asarray(positions, dtype=float)
    if (n < 2 or len(positions) < 2 or not np.isfinite(positions).all()
            or abs(positions[0]) > 1e-6 or abs(positions[-1]-(n-1)) > 1e-6
            or not (np.diff(positions) > 0).all()):
        raise ValueError('运动取样位置须从首帧严格递增到末帧')
    scale = min(1, 960/max(w, h))
    small = (max(32, round(w*scale)), max(32, round(h*scale)))
    grey = [cv2.cvtColor(cv2.resize(f, small), cv2.COLOR_RGB2GRAY) for f in frames]
    engine = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    gy, gx = np.mgrid[:h, :w].astype(np.float32)
    last_pair, forward, backward = None, None, None
    result = []
    for position in positions:
        i = min(int(position), n-2)
        alpha = float(position-i)
        if alpha < 1e-6:
            result.append(frames[i].copy())
            continue
        if alpha > 1-1e-6:
            result.append(frames[i+1].copy())
            continue
        if i != last_pair:
            def flow(a, b):
                field = engine.calc(a, b, None)
                field = cv2.resize(field, (w, h))
                field[..., 0] *= w/small[0]
                field[..., 1] *= h/small[1]
                return field
            forward, backward = flow(grey[i], grey[i+1]), flow(grey[i+1], grey[i])
            last_pair = i
        mode = cv2.INTER_CUBIC if SHARP_RESAMPLE else cv2.INTER_LINEAR
        a = cv2.remap(frames[i].astype(np.float32), gx-alpha*forward[..., 0], gy-alpha*forward[..., 1],
                      mode, borderMode=cv2.BORDER_REPLICATE)
        b = cv2.remap(frames[i+1].astype(np.float32), gx-(1-alpha)*backward[..., 0], gy-(1-alpha)*backward[..., 1],
                      mode, borderMode=cv2.BORDER_REPLICATE)
        weight = alpha
        if SHARP_RESAMPLE:
            weight = float(np.clip((alpha-.5)/.12+.5, 0, 1))
            weight = weight*weight*(3-2*weight)
        result.append(np.clip(np.rint(a*(1-weight)+b*weight), 0, 255).astype(np.uint8))
    return np.stack(result)


def resample_by_motion(frames, progress, region, blur=0):
    """按位移进度重排；去掉几乎无位移的内部参考帧，避免插值器延续停顿。
    blur>1（--motion-blur）：锁屏窗口只有 14 个采样，大幅动作在手机上一跳一跳；每个输出帧改为在
    “上一帧到本帧”后半段时间里取 blur 个子采样求平均，相当于 180° 快门的动态模糊。首帧和最后一帧（封面）不模糊。"""
    arc = motion_progress(frames, region)
    steps = np.diff(arc)
    keep = np.r_[0, np.flatnonzero(steps > steps.max()*.02)+1]
    if keep[-1] != len(frames)-1:
        # 最后仍使用原始收尾姿态，而不多插入一个几乎相同的静止参考。
        keep[-1] = len(frames)-1
    positions = np.interp(progress, arc[keep], np.arange(len(keep)))
    if blur <= 1 or len(positions) < 3:
        return resample_motion(frames[keep], positions)
    groups, flat = [], []
    for k, pos in enumerate(positions):
        sub = [pos] if k in (0, len(positions)-1) else list(np.linspace(pos-(pos-positions[k-1])*.5, pos, blur))
        sub = [x for x in sub if not flat or x > flat[-1]+1e-6]
        groups.append(len(sub)); flat.extend(sub)
    rendered = resample_motion(frames[keep], np.asarray(flat))
    out, i = [], 0
    for n in groups:
        if n == 0:
            out.append(out[-1]); continue
        out.append(np.clip(np.rint(rendered[i:i+n].astype(np.float32).mean(0)), 0, 255).astype(np.uint8)); i += n
    return np.stack(out)


def lock_screen_timeline(frames, burst, fps=FPS, profile=None, motion_region=None):
    """90 frames with the cover at STILL: the last `burst` source frames squeezed into the Lock Screen window, the rest
    before them, then the approach mirrored back. The lead-in is never slower than real speed: a short segment holds
    its first frame instead of being stretched, because repeated frames inside the motion show as stutter on the
    phone (user, 2026-11-14: "有几处轻微的停顿")."""
    last = len(frames)-1
    burst = min(burst, last)
    if profile is not None:
        indexes, progress = playback_profile(profile)
        lead = int(indexes[0])
        before = last-burst
        step = max(before/lead, fps/FPS)
        prefix = frames[np.rint(np.clip(before-step*np.arange(lead, 0, -1), 0, None)).astype(int)]
        # 按录屏中实际经历的时间分配动作，抵消手机接近封面时的逐渐减速。
        tail = (resample_by_motion(frames[before:], progress, motion_region, blur=MOTION_BLUR) if motion_region is not None
                else resample_motion(frames[before:], progress*burst))
        head = np.concatenate([prefix, tail])
        return np.concatenate([head, head[-2::-1]])[:FRAMES]
    lead = STILL-LOCK_FRAMES
    before = last-burst
    step = max(before/lead, fps/FPS)
    idx = np.concatenate([np.clip(before-step*np.arange(lead, 0, -1), 0, None), np.linspace(before, last, LOCK_FRAMES+1)])
    head = frames[np.round(idx).astype(int)]
    return np.concatenate([head, head[-2::-1]])[:FRAMES]


def _smooth_rows(line, sigma):
    """沿第0轴高斯平滑 (n, 3) 颜色序列。"""
    r = max(1, int(3*sigma))
    k = np.exp(-0.5*(np.arange(-r, r+1)/sigma)**2)
    padded = np.pad(line, ((r, r), (0, 0)), mode='reflect' if len(line) > r else 'edge')
    return np.stack([np.convolve(padded[:, c], k/k.sum(), mode='valid') for c in range(line.shape[1])], 1)


def backdrop_pad(img, left, top, right, bottom):
    """补边：颜色取边缘向内一条带的逐行（逐列）均值再平滑，不复制最外一列像素。
    旧做法 fillborders=smear 把单列噪点拉成竖向拉丝，生成视频的亮边也被拉宽，两边色调与中间不一致（2026-11-16 用户反馈）。"""
    img = np.asarray(img)
    h, w = img.shape[:2]
    out = np.zeros((h+top+bottom, w+left+right, 3), np.float32)
    out[top:top+h, left:left+w] = img
    skip, band = min(EDGE_SKIP, w//8), max(1, min(EDGE_BAND, w//4))
    sigma = max(2.0, h/80)
    if left:
        out[top:top+h, :left] = _smooth_rows(img[:, skip:skip+band].astype(np.float32).mean(1), sigma)[:, None]
    if right:
        out[top:top+h, left+w:] = _smooth_rows(img[:, w-skip-band:w-skip].astype(np.float32).mean(1), sigma)[:, None]
    rows, full_w = out[top:top+h], out.shape[1]
    skip, band = min(EDGE_SKIP, h//8), max(1, min(EDGE_BAND, h//4))
    sigma = max(2.0, full_w/80)
    if top:
        out[:top] = _smooth_rows(rows[skip:skip+band].mean(0), sigma)[None]
    if bottom:
        out[top+h:] = _smooth_rows(rows[h-skip-band:h-skip].mean(0), sigma)[None]
    # 画面最外几列（生成视频的亮/暗边）渐变到补边颜色，交界处不留台阶（气球交界原有3.5级）
    fw, fh = min(EDGE_SKIP+12, w//4), min(EDGE_SKIP+12, h//4)
    ramp_x = (np.arange(fw, dtype=np.float32)+1)/(fw+1)
    ramp_y = (np.arange(fh, dtype=np.float32)+1)/(fh+1)
    if left:
        edge = out[:, left-1:left]
        out[:, left:left+fw] = edge*(1-ramp_x[None, :, None])+out[:, left:left+fw]*ramp_x[None, :, None]
    if right:
        edge = out[:, left+w:left+w+1]
        seg = out[:, left+w-fw:left+w]
        out[:, left+w-fw:left+w] = edge*(1-ramp_x[::-1][None, :, None])+seg*ramp_x[::-1][None, :, None]
    if top:
        edge = out[top-1:top]
        out[top:top+fh] = edge*(1-ramp_y[:, None, None])+out[top:top+fh]*ramp_y[:, None, None]
    if bottom:
        edge = out[top+h:top+h+1]
        seg = out[top+h-fh:top+h]
        out[top+h-fh:top+h] = edge*(1-ramp_y[::-1][:, None, None])+seg*ramp_y[::-1][:, None, None]
    return np.clip(np.rint(out), 0, 255).astype(np.uint8)


def fit_canvas(img, out_w, out_h):
    """等比缩放进画布，余下部分用平滑背景色补齐（不拉伸主体）。"""
    import cv2
    img = np.asarray(img)
    h, w = img.shape[:2]
    scale = min(out_w/w, out_h/h)
    sw, sh = min(out_w, round(w*scale/2)*2), min(out_h, round(h*scale/2)*2)
    if (sw, sh) != (w, h):
        # 一律 Lanczos：与原 ffmpeg flags=lanczos 一致；INTER_AREA 缩小会把云朵绒毛再磨软约5%
        img = cv2.resize(img, (sw, sh), interpolation=cv2.INTER_LANCZOS4)
    px, py = (out_w-sw)//2, (out_h-sh)//2
    return backdrop_pad(img, px, py, out_w-sw-px, out_h-sh-py) if (px or py) else img


def encode(frames, path, size=None):
    """OUT_W×OUT_H (default 1080x1920; --live-size) H.264 full range sRGB transfer / BT709 matrix at 30 fps, no B-frames,
    muxed with the iPhone Live Photo metadata template. (size: the desk preview is 1080x1440 like the static set's posters.)"""
    out_w, out_h = size or (OUT_W, OUT_H)
    if not MUX.is_file() or MUX.stat().st_mtime < MUX_SRC.stat().st_mtime:
        run(['swiftc', '-O', str(MUX_SRC), '-o', str(MUX)])
    if frames.shape[1:3] != (out_h, out_w):
        frames = np.stack([fit_canvas(f, out_w, out_h) for f in frames])
    raw = path.with_suffix('.raw.mov')
    run(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{out_w}x{out_h}', '-r', str(FPS), '-i', '-',
         '-vf', 'scale=out_color_matrix=bt709:out_range=pc,format=yuvj420p', '-an',
         '-c:v', 'libx264', '-profile:v', 'high', '-crf', '14', '-preset', 'slow', '-bf', '0',
         '-video_track_timescale', '600', '-color_primaries', 'bt709', '-color_trc', 'iec61966-2-1', '-colorspace', 'bt709',
         '-color_range', 'pc', str(raw)], input=frames.tobytes())
    run([str(MUX), 'mux', str(raw), str(TEMPLATE), str(path)])
    raw.unlink()


def write_cover(video, path, frame=STILL):
    """The cover is the still frame of the encoded video: raw RGB with the same sRGB transfer function as the video."""
    png = path.with_suffix('.png')
    run(['ffmpeg', '-v', 'error', '-y', '-i', str(video), '-vf',
         f'select=eq(n\\,{frame}),scale=in_color_matrix=bt709:in_range=pc:flags=accurate_rnd+full_chroma_int,format=rgb24',
         '-frames:v', '1', str(png)])
    Image.open(png).convert('RGB').save(path, quality=97, subsampling=0, icc_profile=RGB_ICC)
    png.unlink()


def decoded_frame(video, frame=STILL):
    """编码后视频某一帧的RGB（与 write_cover 同一解码方式）。"""
    w, h = probe(str(video))[:2]
    raw = run(['ffmpeg', '-v', 'error', '-i', str(video), '-vf',
               f'select=eq(n\\,{frame}),scale=in_color_matrix=bt709:in_range=pc:flags=accurate_rnd+full_chroma_int,format=rgb24',
               '-frames:v', '1', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-']).stdout
    return np.frombuffer(raw, np.uint8).reshape(h, w, 3)


def detail_level(frame, mask=None, block=32, percentile=90):
    """细节量：1~2px 与 2~4px 两个带通幅度之和，按 block 小块求均值，取 mask 内小块的第90百分位。
    按小块取高位数，比整幅标准差更贴近主体纹理本身（整幅会被高对比轮廓或大片平底主导；2026-11-16 小新云朵
    离线对照：第90百分位求得的锐化量让收尾云朵追平开头 1.775/1.781，整幅标准差只给到 0.05 几乎不动）。"""
    import cv2
    g = cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY).astype(np.float32)
    b1, b2, b4 = (cv2.GaussianBlur(g, (0, 0), s) for s in (1, 2, 4))
    energy = np.abs(b1-b2)+np.abs(b2-b4)
    h, w = g.shape
    hb, wb = h//block, w//block
    if not hb or not wb:
        return float(energy.mean())
    tiles = energy[:hb*block, :wb*block].reshape(hb, block, wb, block).mean((1, 3))
    if mask is not None:
        keep = mask[:hb*block, :wb*block].reshape(hb, block, wb, block).mean((1, 3)) > 0.5
        if keep.any():
            tiles = tiles[keep]
    return float(np.percentile(tiles, percentile))


def motion_mask(frames):
    """整段有运动经过的像素（still_mask 取反、放大回原尺寸并外扩）。主体从开头位置移到收尾位置，
    这块区域在开头和收尾都包含同一个主体加一片背景，细节量可以直接比较。"""
    import cv2
    h, w = frames.shape[1:3]
    moving = (~still_mask(frames)).astype(np.uint8)
    moving = cv2.resize(moving, (w, h), interpolation=cv2.INTER_NEAREST)
    return cv2.dilate(moving, np.ones((25, 25), np.uint8)) > 0


def match_tail_detail(timeline, frames=TAIL_DETAIL_FRAMES, max_amount=1.5):
    """锁屏窗口（封面前 frames 帧）细节低于开头静止段时逐帧轻度锐化到开头水平，只抬不降；锐化量向封面单调不减，
    避免忽清忽糊，镜像段同步。只在运动主体区域比较（整幅比较会被清晰的轮廓拉平，云朵仍软7%）。
    2026-11-16 小新云朵：源片收尾云朵比开头软约12%，动画一停就显糊。"""
    import cv2
    first = STILL-frames
    if first < 1:
        return timeline, []
    mask = motion_mask(timeline[:STILL+1])
    if mask.mean() < 0.01:
        mask = None
    target = float(np.median([detail_level(f, mask) for f in timeline[:first:max(1, first//6)]]))
    amounts, out = [], timeline.copy()
    for k in range(first, STILL+1):
        f = timeline[k].astype(np.float32)
        hp = f-cv2.GaussianBlur(f, (0, 0), 1.2)
        amount = 0.0
        while amount < max_amount and detail_level(np.clip(f+amount*hp, 0, 255).astype(np.uint8), mask) < target:
            amount = round(amount+0.05, 2)
        amounts.append(max([amount, *amounts]))  # 单调不减
    for k, amount in zip(range(first, STILL+1), amounts):
        if amount:
            f = timeline[k].astype(np.float32)
            frame = np.clip(np.rint(f+amount*(f-cv2.GaussianBlur(f, (0, 0), 1.2))), 0, 255).astype(np.uint8)
            out[k] = frame
            if 2*STILL-k < len(out) and k != STILL:
                out[2*STILL-k] = frame  # 片尾是前半段的镜像
    return out, amounts


def write_sharp_cover(big, video, path, frame=STILL, size=(COVER_W, COVER_H)):
    """高清封面：AI超分后的封面姿势，按视频同样方式放进9:16画布；再把低频颜色锁到编码视频的同一帧，
    只多出细节、不改明暗，播完切回封面时不跳亮度（色彩门照常检查）。"""
    import cv2
    cover = fit_canvas(np.asarray(big.convert('RGB')), *size).astype(np.float32)
    ref = cv2.resize(decoded_frame(video, frame), size, interpolation=cv2.INTER_CUBIC).astype(np.float32)
    sigma = size[0]/270  # 约8px：只校正颜色和明暗，不把视频的模糊带回来
    cover += cv2.GaussianBlur(ref, (0, 0), sigma)-cv2.GaussianBlur(cover, (0, 0), sigma)
    Image.fromarray(np.clip(np.rint(cover), 0, 255).astype(np.uint8)).save(
        path, quality=97, subsampling=0, icc_profile=RGB_ICC)


def cover_vs_video(video, cover, index=STILL, details=False):
    """Mean per-channel difference between the still frame as Apple decodes the video and the cover as the phone
    shows it (its ICC profile applied), both rendered to sRGB with Core Graphics."""
    import AVFoundation
    import CoreMedia
    import Quartz
    from Foundation import NSURL

    def pixels(img, size=None):
        # size: 高清封面缩到视频尺寸再比较（封面可以比视频大，手机按屏幕缩放显示）
        w, h = size or (Quartz.CGImageGetWidth(img), Quartz.CGImageGetHeight(img))
        ctx = Quartz.CGBitmapContextCreate(None, w, h, 8, w*4, Quartz.CGColorSpaceCreateWithName(Quartz.kCGColorSpaceSRGB),
                                           Quartz.kCGImageAlphaNoneSkipLast)
        Quartz.CGContextSetInterpolationQuality(ctx, Quartz.kCGInterpolationHigh)
        Quartz.CGContextDrawImage(ctx, Quartz.CGRectMake(0, 0, w, h), img)
        return np.frombuffer(Quartz.CGBitmapContextGetData(ctx).as_buffer(w*h*4), np.uint8).reshape(h, w, 4)[..., :3].copy()  # before ctx is freed
    gen = AVFoundation.AVAssetImageGenerator.assetImageGeneratorWithAsset_(
        AVFoundation.AVURLAsset.URLAssetWithURL_options_(NSURL.fileURLWithPath_(str(video)), None))
    gen.setRequestedTimeToleranceBefore_(CoreMedia.kCMTimeZero)
    gen.setRequestedTimeToleranceAfter_(CoreMedia.kCMTimeZero)
    frame, _ = gen.copyCGImageAtTime_actualTime_error_(CoreMedia.CMTimeMake((index*2+1)*10, 600), None, None)  # mid-frame
    photo = Quartz.CGImageSourceCreateImageAtIndex(
        Quartz.CGImageSourceCreateWithURL(NSURL.fileURLWithPath_(str(cover)), None), 0, None)
    v = pixels(frame).astype(np.float32)
    c = pixels(photo, (v.shape[1], v.shape[0])).astype(np.float32)
    metrics = colour_match_metrics(v, c)
    return metrics if details else metrics['mean_rgb']



def colour_match_metrics(video_rgb, still_rgb):
    """检查局部和中间调，避免正负误差抵消、白墙淹没主体变化。"""
    v, c = np.asarray(video_rgb, np.float32), np.asarray(still_rgb, np.float32)
    if v.shape != c.shape or v.ndim != 3 or v.shape[2] != 3:
        raise ValueError('视频帧与静态图必须是同尺寸RGB')
    delta = v-c
    midtones = (c.mean(2) > 25) & (c.mean(2) < 235)
    tile_max = 0.0
    for row in np.array_split(delta, min(12, len(delta)), axis=0):
        for tile in np.array_split(row, min(12, delta.shape[1]), axis=1):
            tile_max = max(tile_max, float(abs(tile.mean((0, 1))).max()))
    return {'mean_rgb': np.round(delta.mean((0, 1)), 3).tolist(),
            'absolute_mean': round(float(abs(delta).mean()), 3),
            'midtones_mae': round(float(abs(delta[midtones]).mean()), 3) if midtones.any() else 0.0,
            'tile_mean_max': round(tile_max, 3),
            'pixel_error_p95': round(float(np.percentile(abs(delta).mean(2), 95)), 3)}



def validate_colour_match(metrics):
    """封面和预览共用同一局部明暗验收门。"""
    if (max(map(abs, metrics['mean_rgb'])) > COVER_MATCH_LIMIT
            or metrics['tile_mean_max'] > 2 or metrics['midtones_mae'] > 2):
        raise RuntimeError(f'封面/视频局部明暗不一致，未交付：{metrics}')




def original_video(folder, video_name):
    """原视频.mp4：收尾前在作品文件夹里，收尾后只在整套ZIP和项目记录的工作源文件里。"""
    folder = Path(folder)
    local = folder/video_name
    return local if local.is_file() else RECORDS/folder.name/WORK_SOURCE/video_name


def primary_live_package(folder):
    """识别时间序列号成品，兼容历史名称，排除展示预览。"""
    packages = [p for p in Path(folder).glob('*.pvt') if p.is_dir() and
                (p.name.startswith('实况壁纸') or re.fullmatch(r'\d{8}-\d{6}-\d{3}_live\.pvt', p.name))]
    if len(packages) > 1:
        raise ValueError('动态作品只能保留一份最终实况包')
    return packages[0] if packages else None


def verify_colour_set(folder, still_name, video_name):
    """实际交付文件的强制色彩门，检查视频标记、ICC及配对后的封面明暗。"""
    folder = Path(folder)
    packages = sorted(folder.glob('*.pvt'))
    primary = primary_live_package(folder)
    if primary is None:
        raise RuntimeError('色彩统一检测缺少主实况')
    videos = [original_video(folder, video_name), *(p/'live.mov' for p in packages)]
    images = [folder/still_name, *(p/'live.jpg' for p in packages)]
    result = {'status': 'passed', 'encoding': 'sRGB', 'videos': {}, 'images': {}, 'cover_matches': {}}
    for path in videos:
        output = run(['ffmpeg', '-hide_banner', '-i', str(path), '-map', '0:v:0', '-c', 'copy',
                      '-bsf:v', 'trace_headers', '-f', 'null', '-'], text=True).stderr
        headers = re.findall(r'Video:.*', output)
        tags = {key: set(map(int, re.findall(r'\b'+key+r'\s+[01]+ = (\d+)', output)))
                for key in ('colour_primaries', 'transfer_characteristics', 'matrix_coefficients')}
        if (not headers or any('bt709/bt709/iec61966-2-1' not in h for h in headers)
                or tags != {'colour_primaries': {1}, 'transfer_characteristics': {13}, 'matrix_coefficients': {1}}):
            raise RuntimeError(f'色彩统一检测失败：{path.name}容器/码流不是统一sRGB色彩标记')
        result['videos'][str(path.relative_to(folder)) if path.is_relative_to(folder) else path.name] = 'primaries=1, transfer=13, matrix=1'
    # 用灰阶和彩色立方体核对ICC实际效果，不只相信配置的名字。
    cube = np.array(np.meshgrid(*([np.array([0, 32, 64, 96, 128, 160, 192, 224, 255], np.uint8)]*3)),
                    np.uint8).reshape(3, -1).T.reshape(27, 27, 3)
    for path in images:
        with Image.open(path) as image:
            icc = image.info.get('icc_profile')
        if not icc:
            raise RuntimeError(f'色彩统一检测失败：{path.name}缺少ICC')
        converted = np.asarray(ImageCms.profileToProfile(Image.fromarray(cube),
            ImageCms.ImageCmsProfile(io.BytesIO(icc)), ImageCms.createProfile('sRGB'), outputMode='RGB'))
        error = int(abs(converted.astype(int)-cube.astype(int)).max())
        if error > 1:
            raise RuntimeError(f'色彩统一检测失败：{path.name}的ICC不是统一sRGB，色块最大偏差{error}')
        result['images'][str(path.relative_to(folder))] = {'icc_srgb_max_error': error}
    for package in packages:
        index = STILL if package == primary else FRAMES-1
        metrics = cover_vs_video(package/'live.mov', package/'live.jpg', index, details=True)
        validate_colour_match(metrics)
        result['cover_matches'][package.name] = metrics
    return result


def judder(frames):
    """检测周期跳步：3.0 等模型输出常见“每5帧一大步”（像低帧率硬转30帧）。按全画面光流位移逐帧速度，
    找出某个固定相位的帧比平滑速度系统性偏快的周期。返回 (程度, 周期)；程度≥JUDDER_LIMIT 才处理。"""
    h, w = frames.shape[1:3]
    try:
        steps = np.diff(motion_progress(frames, (0, 0, w, h)))
    except ValueError:
        return 0.0, None
    r = 18
    k = np.exp(-0.5*(np.arange(-r, r+1)/6)**2)
    smooth = np.convolve(np.pad(steps, r, mode='edge'), k/k.sum(), mode='valid')
    moving = np.flatnonzero(smooth > 0.25*smooth.max())
    rel = steps[moving]/smooth[moving]-1
    best = (0.0, None)
    for period in (4, 5, 6):
        for phase in range(period):
            on = moving % period == phase
            if on.sum() >= 3 and (~on).sum() >= 3:
                score = float(rel[on].mean()-rel[~on].mean())
                if score > best[0]:
                    best = (score, period)
    return round(best[0], 3), best[1]


def dejudder(frames, period):
    """去跳步：位移进度按一个周期做滑动平均（正好抵消周期跳步，几乎不改动作快慢），再用光流重排；首末帧不变。"""
    h, w = frames.shape[1:3]
    region = (0, 0, w, h)
    arc = motion_progress(frames, region)
    r = period//2
    smooth = np.convolve(np.pad(arc, r, mode='edge'), np.ones(2*r+1)/(2*r+1), mode='valid')
    smooth = np.maximum.accumulate(smooth)
    smooth = (smooth-smooth[0])/(smooth[-1]-smooth[0])*(arc[-1]-arc[0])+arc[0]
    out = resample_by_motion(frames, smooth, region)
    out[0], out[-1] = frames[0], frames[-1]
    return out


def save_approach(frames, fps, path):
    """The repaired, arranged motion at its own speed (ends on the cover), near-lossless, for the desk preview."""
    h, w = frames.shape[1:3]
    run(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{w}x{h}', '-r', str(fps), '-i', '-',
         '-c:v', 'libx264rgb', '-crf', '0', '-preset', 'fast', str(path)], input=frames.tobytes())


def qa_sheet(before, after, path):
    """分别按两段各自长度取首尾样本，短源片也能生成完整检查图。"""
    def row(frames):
        if not len(frames):
            raise ValueError('检查图不能使用空帧序列')
        indexes = np.rint(np.linspace(0, len(frames)-1, 6)).astype(int)
        return np.concatenate([np.asarray(Image.fromarray(frames[i]).resize(
            (180, round(180*frames.shape[1]/frames.shape[2])))) for i in indexes], 1)
    Image.fromarray(np.concatenate([row(before), row(after)], 0)).save(path, quality=90)


def main():
    global SHARP_RESAMPLE, MOTION_BLUR
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('video', help='Downloaded image-to-video clip (mp4/mov)')
    ap.add_argument('--title', required=True)
    ap.add_argument('--mode', choices=['pingpong', 'once', 'reverse'], help='一次连续动作默认once；已验收参考源片自动复用方向')
    ap.add_argument('--start', type=float, help='Segment start in seconds')
    ap.add_argument('--seconds', type=float, help='连续动作时长；默认使用起点至源片末尾，不强制截成3秒')
    ap.add_argument('--burst', type=float,
                    help='Seconds of motion before the cover to place in the calibrated playback window '
                         f'(default: the tail holding {round(BURST_SHARE*100)}%% of the change, at most {MAX_SPEEDUP}x fast; tested 0.8 s for a mask push, 1.2 s for rub eyes)')
    ap.add_argument('--colour-reference', help='图生视频输入原图：首帧须同构图；全片固定校色，五样成品共用')
    ap.add_argument('--playback-profile', default=str(DEFAULT_PROFILE), help='默认使用当前手机已验收配置；可指定其他曲线JSON，legacy只用于历史对照')
    ap.add_argument('--motion-region', help='与--playback-profile合用：源视频动作区域x0,y0,x1,y1，按实际位移修正原片速度起伏')
    ap.add_argument('--motion-blur', type=int, default=0, help='锁屏窗口帧加动态模糊的子采样数（如 8）：大幅动作在 14 帧锁屏播放里不再一跳一跳，封面不受影响；默认关闭')
    ap.add_argument('--sharp-resample', action='store_true', help='插帧保清晰：三次插值、大部分帧只用一侧原图变形（细密纹理如气球用；默认关闭，保持已验收算法）')
    ap.add_argument('--cover-source', choices=['ai', 'video'], default='ai',
                    help='封面来源：ai=SeedVR2超分高清封面（默认，气球等硬边物体更清楚）；video=编码视频封面帧原样'
                         '（云朵、毛绒等蓬松纹理用：超分会把绒毛抹平，缩到手机尺寸反而比视频糊，2026-11-16 小新云朵）')
    ap.add_argument('--no-dejudder', action='store_true', help='不做自动去跳步（默认检测到周期跳步就先处理源视频）')
    ap.add_argument('--no-repair', action='store_true', help='Skip the brightness/colour repair (checks still run)')
    ap.add_argument('--label-box', help='Personal use only: platform label box x0,y0,x1,y1 in video pixels to fill from --still')
    ap.add_argument('--still', help='The original still the clip was generated from (fills the label box)')
    ap.add_argument('--destination', default=str(Path.home()/'Desktop'/'壁纸作品'))
    ap.add_argument('--timezone', default='Asia/Shanghai')
    ap.add_argument('--no-preview', action='store_true', help='Skip the preview posters (01-实况预览, 02-锁屏预览, 03-全屏预览)')
    ap.add_argument('--post-intro', help='Also write 上传信息 (scripts/live_set.py) '
                                         'with these intro lines; local only, not uploaded')
    ap.add_argument('--post-tags', help='Theme hashtags for 上传信息 (with --post-intro)')
    a = ap.parse_args()
    SHARP_RESAMPLE = a.sharp_resample
    MOTION_BLUR = a.motion_blur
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
    profile = load_playback_profile(a.playback_profile)
    baseline = resolve_input_settings(a, profile)
    motion_region = tuple(baseline['motion_region']) if baseline else None
    if a.motion_region:
        if a.playback_profile == 'legacy':
            ap.error('--motion-region requires a calibrated playback profile')
        try:
            motion_region = tuple(map(int, a.motion_region.split(',')))
            if len(motion_region) != 4:
                raise ValueError()
        except ValueError:
            ap.error('--motion-region must be x0,y0,x1,y1')
    window_frames = len(playback_profile(profile)[0])-1 if profile else LOCK_FRAMES

    original_video = a.video
    colour_reference = None
    if a.colour_reference:
        if not Path(a.colour_reference).is_file():
            ap.error(f'colour reference not found: {a.colour_reference}')
        work = ROOT/'output'/'live-colour'/datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        colour_reference = match_reference_video(a.video, a.colour_reference, work/'corrected.mkv')
        a.video = str(work/'corrected.mkv')
    # 去跳步作用在整条源视频上，原视频、生产视频、预览、实况全部用同一份（用户 2026-11-15 要求做成自动步骤）。
    # 已验收基准片按原配方复现，不处理。
    dejudder_info = {'status': 'skipped_by_flag'} if a.no_dejudder else {'status': 'skipped_baseline'} if baseline else None
    if dejudder_info is None:
        w0, h0 = probe(a.video)[:2]
        whole = read_frames(a.video, 0, probe(a.video, include_duration=True)[3], (w0, h0))
        score, period = judder(whole)
        dejudder_info = {'score': score, 'period': period, 'limit': JUDDER_LIMIT}
        if period and score >= JUDDER_LIMIT:
            fixed_clip = dejudder(whole, period)
            after_score = judder(fixed_clip)[0]
            work = ROOT/'output'/'live-dejudder'/datetime.now().strftime('%Y%m%d_%H%M%S_%f')
            work.mkdir(parents=True, exist_ok=True)
            save_approach(fixed_clip, probe(a.video)[2], work/'dejuddered.mkv')
            a.video = str(work/'dejuddered.mkv')
            dejudder_info.update(status='applied', score_after=after_score, video=a.video)
            print(f'去跳步：周期{period}帧，程度 {score} → {after_score}', file=sys.stderr)
        else:
            dejudder_info['status'] = 'not_needed'
    w, h, fps, duration = probe(a.video, include_duration=True)
    if a.start >= duration:
        raise ValueError('片段起点不在源片时长内')
    seconds = a.seconds if a.seconds is not None else duration-a.start
    source = arrange(read_frames(a.video, a.start, seconds, (w, h)), a.mode)
    source_checks = validate_source_frames(source)
    key = -1  # the arranged segment ends on the cover pose
    frames, label = (remove_label(source, box, a.still, ref=key) if box else (source, None))
    mask = still_mask(frames)
    before = checks(frames, mask, key)
    fits = None if a.no_repair else colour_fits(frames, frames[key])
    if fits is not None and (np.abs(fits[:, :, 0]-1) > .15).any():
        # 增益偏离超过 15% 说明拟合吃进了运动像素（或背景太单一，增益不可信）：改为只在整段静止的背景像素上
        # 求每帧每通道的亮度偏移，增益固定为 1，只修亮度漂移、不压对比度
        step = max(1, min(frames.shape[1:3])//270)
        import cv2
        gh, gw = frames[0, ::step, ::step].shape[:2]
        base = cv2.resize(mask.astype(np.uint8), (gw, gh), interpolation=cv2.INTER_NEAREST) > 0
        r = frames[key, ::step, ::step].astype(np.float32)[base]
        fits = np.array([[[1.0, float(np.median(r[:, c]-f[::step, ::step].astype(np.float32)[base][:, c]))] for c in range(3)]
                         for f in frames])
    fixed = frames if fits is None else apply_fits(frames, fits)
    after = checks(fixed, mask, key)
    if profile is not None and motion_region is None:
        motion_region = detect_motion_region(fixed)
    burst = (round(a.burst*fps) if a.burst else baseline['burst_frames'] if baseline
             else burst_frames(fixed, fps, window_frames=window_frames, region=motion_region))
    burst = min(burst, len(fixed)-1)
    if burst < 1:
        raise ValueError('动作窗口必须包含至少两个不同的源帧')
    distance_share = (float(1-motion_progress(fixed, motion_region)[len(fixed)-1-burst])
                      if motion_region is not None else None)
    timeline = lock_screen_timeline(fixed, burst, fps, profile=profile, motion_region=motion_region)
    approach = fixed.copy()
    if profile is not None:
        approach[-burst-1:] = resample_by_motion(fixed[-burst-1:], np.linspace(0, 1, burst+1), motion_region)
    timeline_checks = checks(timeline[:STILL+1], mask, -1)
    report = {'video': original_video, 'colour_reference': colour_reference, 'dejudder': dejudder_info, 'mode': a.mode, 'start': a.start, 'seconds': seconds, 'frames': len(fixed), 'fps': fps, 'actual_segment_seconds': round(len(fixed)/fps, 4),
              'size': [w, h], 'source_checks': source_checks, 'reference_recipe_reused': bool(baseline), 'timeline_checks': timeline_checks, 'before': before, 'after': after, 'repaired': not a.no_repair, 'label_removed': label,
              'burst_frames': burst, 'burst_seconds': round(burst/fps, 2),
              'lock_screen_speedup': round(burst/window_frames*FPS/fps, 1),
              'playback_profile': profile, 'motion_region': motion_region, 'motion_sampling': 'motion_compensated' if profile else 'nearest',
              'lock_screen_window_intervals': window_frames,
              'profile_scope': profile.get('scope', 'custom') if profile else 'legacy_unverified',
              'quality_status': 'computer_checks_pending_visual_review',
              'device_verification': {'this_artifact': 'not_yet_verified', 'reference_profile': profile.get('status', 'custom') if profile else 'legacy_unverified'},
              'lock_screen_motion_share': round(window_share(fixed, burst), 2),
              'motion_distance_share': round(distance_share, 4) if distance_share is not None else None,
              'output': {'size': [OUT_W, OUT_H], 'fps': FPS, 'frames': FRAMES, 'still_frame': STILL,
                         'cover': (f'JPEG {COVER_W}x{COVER_H}, AI-upscaled cover pose colour-locked to the encoded still frame' if a.cover_source == 'ai'
                                   else 'JPEG, encoded still frame')+', sRGB ICC; video sRGB transfer / BT709 matrix'}}
    warnings = []
    if label and label['ring_error_max'] > LABEL_ERROR_LIMIT:
        warnings.append(f'label patch differs from its surroundings by {label["ring_error_max"]} levels; '
                        'something may move under the label - check the QA sheet')
    if after['drift_max'] > DRIFT_LIMIT:
        warnings.append(f'brightness still drifts {after["drift_max"]} levels from the key frame')
    if after['flicker_max'] > FLICKER_LIMIT:
        warnings.append(f'frame-to-frame flicker {after["flicker_max"]} levels')
    report['notes'] = ['short source segment: initial pose held to fill the template'] if len(fixed)/fps < 1.0 else []
    if report['lock_screen_speedup'] > MAX_SPEEDUP+0.05:
        warnings.append(f'the Lock Screen window plays the motion {report["lock_screen_speedup"]}x fast; try a shorter --burst')
    if report['lock_screen_motion_share'] < WINDOW_SHARE_MIN:
        warnings.append(f'the Lock Screen window shows only {report["lock_screen_motion_share"]:.0%} of the motion: the clip '
                        'rests on the cover pose too long, so the phone plays almost a still - cut the rest with '
                        '--start/--seconds (2026-11-14: a 1.5 s hold left the window motionless)')
    if distance_share is not None and distance_share < WINDOW_SHARE_MIN and not baseline:
        warnings.append(f'动作窗口只覆盖约{distance_share:.0%}的位移，需重选完整动作，不能只截后半段交付')
    if timeline_checks['drift_max'] > DRIFT_LIMIT or timeline_checks['flicker_max'] > FLICKER_LIMIT:
        warnings.append(f'retimed motion still has colour drift/flicker: {timeline_checks}')
    report['warnings'] = warnings
    if warnings:
        raise RuntimeError('实况质量检查未通过，未导出：'+'; '.join(warnings))

    stamp = datetime.now(ZoneInfo(a.timezone))
    safe = re.sub(r'[^\w\-一-鿿]', '-', a.title).strip('-')[:45] or 'wallpaper'
    with tempfile.TemporaryDirectory() as temp:
        temp = Path(temp)
        timeline, tail_amounts = match_tail_detail(timeline)
        report['tail_detail'] = {'frames': TAIL_DETAIL_FRAMES, 'sharpen_amounts': tail_amounts}
        # 封面姿势只超分一次：高清封面和4K静态壁纸共用（live_set.write_still）
        from live_set import upscale_frame, STILL_SIZE
        cover_big, cover_upscale = upscale_frame(timeline[STILL], STILL_SIZE)
        encode(timeline, temp/'live.mov')
        report['encoded_checks'] = verify_encoded_structure(temp/'live.mov')
        if a.cover_source == 'ai':
            write_sharp_cover(cover_big, temp/'live.mov', temp/'live.jpg')
            report['output']['cover_upscale'] = {k: v for k, v in cover_upscale.items() if k in ('model', 'scale', 'input_pixels', 'output_pixels')}
        else:
            write_cover(temp/'live.mov', temp/'live.jpg')
        report['output']['cover_source'] = a.cover_source
        report['cover_match_details'] = cover_vs_video(temp/'live.mov', temp/'live.jpg', details=True)
        report['cover_vs_video'] = report['cover_match_details']['mean_rgb']
        validate_colour_match(report['cover_match_details'])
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
        package_name = stamp.strftime('%Y%m%d-%H%M%S-%f')[:-3]+'_live.pvt'
        shutil.copytree(temp/'live.pvt', folder/package_name)
        report['output']['live_package'] = package_name

    records = RECORDS/folder.name
    records.mkdir(parents=True, exist_ok=True)
    qa_sheet(source, timeline[:STILL+1], records/'qa-before-after.jpg')
    save_approach(approach, fps, records/APPROACH)  # real-speed motion for scripts/live_preview.py
    if not a.no_preview:  # the set's three signed preview Live Photos (scripts/live_preview.py)
        from live_preview import make_previews
        report['previews'] = make_previews(folder, a.timezone)
    from live_set import make_assets, make_set  # the set's only video (原视频.mp4) and the upscaled still
    report['set'] = make_assets(folder, a.video, a.mode, big=(cover_big, cover_upscale))
    if a.post_intro:
        report['set'].update(make_set(folder, a.title, a.post_intro, a.post_tags or ''))
    from live_set import finish_local  # 预览.zip, then 原视频.mp4 leaves the folder (it stays in the set ZIP and the records)
    report['local_delivery'] = finish_local(folder)
    (records/'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f"checks before {before} after {after}" + (f"; WARN {'; '.join(warnings)}" if warnings else ''), file=sys.stderr)
    # Keep recovery data until the separate cloud-delivery step succeeds.
    print(folder)


if __name__ == '__main__':
    main()
