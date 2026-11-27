"""The rest of a Live Photo set, next to YYYYMMDD-HHMMSS-mmm_live.pvt and the three preview Live Photos. The finished
local folder (user, 2026-11-14) holds nine things: the set ZIP, the Live Photo wallpaper, the still, the three previews,
预览.zip, 生产视频.mp4 and 上传信息.txt; finish_local moves 原视频.mp4 out to the records once it is inside the set ZIP. Made here:

  原视频.mp4               the whole input clip at real speed, including optional reference-colour correction, playing in the order the wallpaper plays
                            (a clip generated backwards for --mode reverse is turned around); the shared video in the set,
                            H.264 High / yuv420p / faststart MP4, also usable as an Android video wallpaper
  静态壁纸_2160x4784.jpg    the cover pose (last frame of the motion) upscaled with SeedVR2 to the phone size, with the
                            same sRGB ICC profile as the Live Photo cover, as the explicit colour baseline; phone transition still needs validation
  上传信息.txt              only with --post-intro: title / body / tags in the static sets' template, written for a
                            Live Photo set; the 【网盘地址】 says 未上传 until quark_upload.publish fills it in

live_photo.py makes the video and the still for every wallpaper, and 上传信息 when given --post-intro. For an existing folder:
    .venv-video/bin/python scripts/live_set.py <壁纸作品/日期/主题实况_日期> --title 主题 --post-intro '...' --post-tags '...'
"""
import argparse
import math
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image

import ai_upscale
import live_photo as lp
import upload_info

STILL_SIZE = (2160, 4784)  # the static phone sets' tall-screen size
STILL_PAD = 32             # mirrored margin (source pixels) around the frame while it is upscaled
VIDEO_NAME = '原视频.mp4'
PRODUCTION_NAME = '生产视频.mp4'  # 仅本地：原视频按原速连续播放两遍
STILL_NAME = f'静态壁纸_{STILL_SIZE[0]}x{STILL_SIZE[1]}.jpg'
PREVIEW_DIR = '预览'  # 预览.zip 及其解压出的文件夹名
NOT_UPLOADED = ['状态：未上传']
SET_TAGS = ['实况壁纸', '动态壁纸', '锁屏壁纸', '手机壁纸', '4K壁纸']


def read_approach(folder):
    path = lp.RECORDS/folder.name/lp.APPROACH
    if not path.is_file():
        raise RuntimeError(f'{path} missing: rerun live_photo.py for this clip (it saves the real-speed motion)')
    w, h, fps = lp.probe(str(path))
    raw = lp.run(['ffmpeg', '-v', 'error', '-i', str(path), '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-']).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3), fps


def write_original(video, mode, path):
    """The pipeline input clip (after optional reference-colour correction) as one MP4 in the wallpaper's playing order; returns (width, height, seconds)."""
    lp.run(['ffmpeg', '-v', 'error', '-y', '-i', str(video), '-vf',
            ('reverse,' if mode == 'reverse' else '')+'scale=out_color_matrix=bt709:out_range=tv', '-an',
            '-c:v', 'libx264', '-profile:v', 'high', '-pix_fmt', 'yuv420p', '-crf', '14', '-preset', 'slow',
            '-color_primaries', 'bt709', '-color_trc', 'iec61966-2-1', '-colorspace', 'bt709',
            '-color_range', 'tv', '-movflags', '+faststart', str(path)])
    return made_video(path.parent)


def made_video(folder):
    """(width, height, seconds) of the set's 原视频.mp4."""
    path = lp.original_video(folder, VIDEO_NAME)
    if not path.is_file():
        raise RuntimeError(f'{path} missing: rerun live_photo.py for this clip')
    w, h, _, seconds = lp.probe(str(path), include_duration=True)
    return w, h, seconds


def _track_expression(tops, fps, seconds, limit):
    """ffmpeg crop 的 y 表达式：按抽样点线性插值，两遍播放时每遍从头跟随（mod 时长）。"""
    times = [i/fps for i in range(len(tops))]
    expr = str(tops[-1])
    for i in range(len(tops)-2, -1, -1):
        t0, t1, y0, y1 = times[i], times[i+1], tops[i], tops[i+1]
        expr = f'if(lt(T,{t1}),{y0}+({y1-y0})*(T-{t0})/{t1-t0},{expr})'
    return "'min(" + expr.replace('T', f'mod(t,{seconds})') + f",{limit})'"


def write_production_video(folder):
    """仅本地保留3:4双遍原速MP4；围绕主体裁切填满，不补边、不拉伸。"""
    folder = Path(folder)
    source = lp.original_video(folder, VIDEO_NAME)
    expected = lp.probe(str(source), include_duration=True)
    from live_preview import crop_track
    w, h = expected[:2]
    # 整段抽样，裁切窗口装下主体活动范围；装不下时窗口竖直平滑跟随主体（与全屏预览同一规则）
    fps = 4
    raw = lp.run(['ffmpeg', '-v', 'error', '-i', str(source), '-vf', f'fps={fps}',
                  '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-']).stdout
    clip = np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3)
    left, tops, crop_w, crop_h = crop_track(clip, (3, 4))
    unit = min(crop_w//6, crop_h//8)  # 3:4 且两边均为偶数，兼容 yuv420p
    out_w, out_h = unit*6, unit*8
    tops = [min(t, h-out_h) for t in tops]
    top = tops[0] if len(set(tops)) == 1 else _track_expression(tops, fps, expected[3], h-out_h)
    with tempfile.TemporaryDirectory(prefix='.production-', dir=folder) as tmp:
        candidate = Path(tmp)/PRODUCTION_NAME
        lp.run(['ffmpeg', '-v', 'error', '-y', '-stream_loop', '1', '-i', str(source),
                '-map', '0:v:0', '-vf', f'crop={out_w}:{out_h}:{left}:{top},setsar=1',
                '-c:v', 'libx264', '-profile:v', 'high', '-pix_fmt', 'yuv420p', '-crf', '14', '-preset', 'fast',
                '-color_primaries', 'bt709', '-color_trc', 'iec61966-2-1', '-colorspace', 'bt709',
                '-color_range', 'tv', '-movflags', '+faststart', str(candidate)])
        actual = lp.probe(str(candidate), include_duration=True)
        if actual[:3] != (out_w, out_h, expected[2]) or abs(actual[3]-2*expected[3]) > max(0.02, 1/expected[2]):
            raise RuntimeError('生产视频尺寸、帧率或双倍时长核对失败')
        lp.run(['ffmpeg', '-v', 'error', '-xerror', '-i', str(candidate), '-f', 'null', '-'])
        candidate.replace(folder/PRODUCTION_NAME)
    return folder/PRODUCTION_NAME


def upscale_frame(frame, size):
    """把封面姿势超分到能等比放进 size 的大小（不补边），返回 (图, 信息)。高清封面和静态壁纸共用这一次超分。
    SeedVR2 brightens the outermost rows (2026-11-14: the bottom 28 rows of a white wall came out 9 levels lighter),
    so the frame is upscaled with a mirrored margin that is cut off again."""
    h, w = frame.shape[:2]
    scale = min(size[0]/w, size[1]/h)
    padded = np.pad(frame, ((STILL_PAD, STILL_PAD), (STILL_PAD, STILL_PAD), (0, 0)), mode='reflect')
    need = (math.ceil(scale*padded.shape[1]), math.ceil(scale*padded.shape[0]))
    big, info = ai_upscale.upscale(Image.fromarray(padded), need)
    kx, ky = big.width/padded.shape[1], big.height/padded.shape[0]
    return big.crop((round(STILL_PAD*kx), round(STILL_PAD*ky), round((STILL_PAD+w)*kx), round((STILL_PAD+h)*ky))), info


def write_still(frame, path, big=None):
    """静态壁纸：等比放进目标尺寸，余下用平滑背景色补齐（lp.fit_canvas，与实况同一补边），不拉伸主体。"""
    source_h, source_w = frame.shape[:2]
    big, info = big or upscale_frame(frame, STILL_SIZE)
    still = lp.fit_canvas(np.asarray(big.convert('RGB')), *STILL_SIZE)
    scale = min(STILL_SIZE[0]/big.width, STILL_SIZE[1]/big.height)
    sw, sh = min(STILL_SIZE[0], round(big.width*scale/2)*2), min(STILL_SIZE[1], round(big.height*scale/2)*2)
    left, top = (STILL_SIZE[0]-sw)//2, (STILL_SIZE[1]-sh)//2
    padding = [left, top, STILL_SIZE[0]-sw-left, STILL_SIZE[1]-sh-top]
    if abs(source_w/source_h - STILL_SIZE[0]/STILL_SIZE[1]) > 0.01:
        print(f'note: cover {source_w}x{source_h} is not {STILL_SIZE[0]}:{STILL_SIZE[1]}; fitted', file=sys.stderr)
    Image.fromarray(still).save(path, quality=95, subsampling=0, icc_profile=lp.RGB_ICC)
    lp.run(['exiftool', '-q', '-overwrite_original', f'-ImageDescription={lp.AI_NOTE}', f'-XMP-dc:Description={lp.AI_NOTE}',
            str(path)])
    return {**info, 'canvas_padding': padding, 'source_frame_pixels': [source_w, source_h]}


def upload_text(title, intro, tags, seconds):
    body = [*upload_info.paragraphs(intro), '',
            '✨ 一套包含：',
            '🍎 苹果实况壁纸（锁屏亮屏会动）',
            f'🤖 原视频 MP4 {seconds:.0f}秒（安卓可设为视频壁纸）',
            '📱 静态壁纸 4K',
            '',
            '苹果：先解压实况ZIP，保留完整PVT包并导入相册 → 用作墙纸 → 打开实况按钮；低电量模式下不会动',
            '安卓：在主题/壁纸设置里选择视频壁纸，导入 MP4',
            upload_info.CLOSING]
    hashtags = ' '.join('#'+t for t in dict.fromkeys([*upload_info.clean_tags(tags), *SET_TAGS]))
    lines = ['【壁纸标题】', upload_info.wallpaper_title(title, True, dynamic=True), '', '【正文】（整段复制）', '\n'.join(body)+'\n\n'+hashtags]
    return '\n'.join(lines)+'\n'



def archive_live_collection(folder):
    """整套ZIP直接包含PVT、MP4和静态图，不嵌套另一个ZIP。"""
    folder = Path(folder)
    package = lp.primary_live_package(folder)
    if package is None:
        raise ValueError('缺少最终PVT实况包')
    required = {'live.mov', 'live.jpg', 'metadata.plist'}
    entries = {p.name: p for p in package.iterdir() if p.name != '.DS_Store'}
    if set(entries) != required or any(not p.is_file() or p.is_symlink() for p in entries.values()):
        raise ValueError('实况包必须完整包含live.mov、live.jpg、metadata.plist三件')
    paths = {package.name+'/'+name: path for name, path in entries.items()}
    for name, path in ((VIDEO_NAME, lp.original_video(folder, VIDEO_NAME)), (STILL_NAME, folder/STILL_NAME)):
        if not path.is_file() or path.is_symlink():
            raise ValueError(f'整套压缩包缺少{name}')
        paths[name] = path
    # 额外静态壁纸（如 静态壁纸2_2160x4784.jpg）一并打进整套ZIP（用户 2026-11-15：小新一套要两张静态壁纸）
    for extra in sorted(folder.glob(f'静态壁纸*_{STILL_SIZE[0]}x{STILL_SIZE[1]}.jpg')):
        if extra.name != STILL_NAME and extra.is_file() and not extra.is_symlink():
            paths[extra.name] = extra
    return write_archive(folder/(package.stem.removesuffix('_live')+'.zip'), paths)


def archive_previews(folder):
    """预览.zip：解压得到「预览」文件夹，内含三份动态预览PVT；与上传信息同层（用户 2026-11-14）。没有预览时返回None。"""
    from live_preview import PREVIEW_NAMES
    folder = Path(folder)
    paths = {f'{PREVIEW_DIR}/{name}.pvt/{p.name}': p
             for name in PREVIEW_NAMES if (folder/(name+'.pvt')).is_dir()
             for p in sorted((folder/(name+'.pvt')).iterdir()) if p.is_file() and p.name != '.DS_Store'}
    return write_archive(folder/(PREVIEW_DIR+'.zip'), paths) if paths else None


def write_archive(archive, paths):
    """按 {包内路径: 本地文件} 写ZIP并逐文件核对；内容已一致时不重写。"""
    content = {name: path.read_bytes() for name, path in paths.items()}
    def matches(path):
        try:
            with zipfile.ZipFile(path) as zipped:
                names = [n for n in zipped.namelist() if not n.endswith('/')]  # 目录条目不算内容
                return len(names) == len(content) and set(names) == set(content) and all(zipped.read(n) == b for n, b in content.items())
        except (OSError, zipfile.BadZipFile, RuntimeError):
            return False
    if not matches(archive):
        with tempfile.TemporaryDirectory(prefix='live-photo-zip-') as tmp:
            candidate = Path(tmp)/archive.name
            with zipfile.ZipFile(candidate, 'w', compression=zipfile.ZIP_DEFLATED) as zipped:
                for name in sorted(content):
                    zipped.write(paths[name], name)
            if not matches(candidate):
                raise RuntimeError(f'{archive.name}逐文件核对失败，未交付')
            shutil.copy2(candidate, archive)
    return archive


def finish_local(folder):
    """本地收尾：整套ZIP和预览.zip就位并核对后，把散放的原视频.mp4移到项目记录的工作源文件（它已在整套ZIP里）。可重复运行。"""
    folder = Path(folder)
    archive = archive_live_collection(folder)
    previews = archive_previews(folder)
    write_production_video(folder)
    loose = folder/VIDEO_NAME
    if loose.is_file():
        kept = lp.RECORDS/folder.name/lp.WORK_SOURCE/VIDEO_NAME
        kept.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(loose, kept)
        if kept.read_bytes() != loose.read_bytes():
            raise RuntimeError('原视频工作源副本与原件不一致，未收尾')
        loose.unlink()
        archive_live_collection(folder)  # 从工作源再核对一遍整套ZIP
    return {'status': 'clean', 'archive': archive.name, 'previews_archive': previews.name if previews else None,
            'files': sorted(p.name for p in folder.iterdir() if p.name != '.DS_Store')}


def make_assets(folder, video, mode, big=None):
    """原视频.mp4 and the upscaled still, for every Live Photo wallpaper. big: 已超分的封面姿势 (图, 信息)，省掉第二次 SeedVR2。"""
    folder = Path(folder)
    w, h, seconds = write_original(video, mode, folder/VIDEO_NAME)
    frames, _ = read_approach(folder)
    info = write_still(frames[-1], folder/STILL_NAME, big) if not (folder/STILL_NAME).exists() else {}  # SeedVR2 is slow
    colour_checks = lp.verify_colour_set(folder, STILL_NAME, VIDEO_NAME)
    archive = archive_live_collection(folder)
    return {'delivery_archive': archive.name, 'video': VIDEO_NAME, 'video_size': [w, h], 'video_seconds': round(seconds, 2), 'still': STILL_NAME,
            'still_upscale': {k: v for k, v in info.items() if k in ('model', 'scale', 'input_pixels', 'output_pixels', 'canvas_padding', 'source_frame_pixels')},
            'colour_checks': colour_checks}


def make_set(folder, title, intro, tags):
    """上传信息.txt for a folder that already has its video and still."""
    folder = Path(folder)
    _, _, seconds = made_video(folder)
    path = folder/upload_info.FILENAME
    path.write_text(upload_text(title, intro, tags, seconds), encoding='utf-8')
    upload_info.set_cloud_address(path, NOT_UPLOADED)
    return {'upload_info': upload_info.FILENAME, 'uploaded': False}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('folder')
    ap.add_argument('--title', required=True, help='Theme, e.g. 浅紫睡衣女孩揉眼睛 (动态 is added to the title)')
    ap.add_argument('--post-intro', required=True, help='Theme intro lines for the post body')
    ap.add_argument('--post-tags', required=True, help='Theme hashtags; 实况/动态/锁屏/手机/4K tags are added')
    a = ap.parse_args()
    print(make_set(a.folder, a.title, a.post_intro, a.post_tags))


if __name__ == '__main__':
    main()
