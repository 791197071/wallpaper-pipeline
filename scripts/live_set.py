"""The rest of a Live Photo set, next to 实况壁纸.pvt and the preview posters (user, 2026-10-28: "实况里要有完整的3秒钟
视频源，和实况壁纸，静态壁纸", with 上传信息; local only, no Quark upload while the Live Photo flow is experimental):

  安卓壁纸视频.mp4          video wallpaper for Android phones: the whole motion at real speed (records approach.mkv),
                            forward then backward so the loop is seamless (about 6 s),
                            H.264 High / yuv420p limited range / bt709 tags / faststart, the most widely supported
                            MP4 for Android video wallpapers (the Live Photo itself is for iPhone)
  静态壁纸_2160x4784.jpg    the cover pose (last frame of that motion) upscaled with SeedVR2 to the phone size, with the
                            same Rec.709 "HDTV" ICC profile as the Live Photo cover, so the still looks exactly like the
                            Live Photo when it rests
  上传信息.txt              title / body / tags in the static sets' template, written for a Live Photo set; the
                            【网盘地址】 says it was not uploaded

    .venv-video/bin/python scripts/live_set.py <壁纸作品/日期/主题实况_日期> --title 主题 --post-intro '...' --post-tags '...'
(live_photo.py runs this itself when given --post-intro.)
"""
import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image

import ai_upscale
import live_photo as lp
import upload_info

STILL_SIZE = (2160, 4784)  # the static phone sets' tall-screen size
VIDEO_NAME = '安卓壁纸视频.mp4'
STILL_NAME = f'静态壁纸_{STILL_SIZE[0]}x{STILL_SIZE[1]}.jpg'
NOT_UPLOADED = ['状态：未上传（实况流程试验阶段，只做本地套图）']
SET_TAGS = ['实况壁纸', '动态壁纸', '锁屏壁纸', '手机壁纸', '4K壁纸']


def read_approach(folder):
    path = lp.RECORDS/folder.name/lp.APPROACH
    if not path.is_file():
        raise RuntimeError(f'{path} missing: rerun live_photo.py for this clip (it saves the real-speed motion)')
    w, h, fps = lp.probe(str(path))
    raw = lp.run(['ffmpeg', '-v', 'error', '-i', str(path), '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-']).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3), fps


def write_video_source(frames, fps, path):
    """Android video wallpaper: H.264 High at the clip's own size and speed, yuv420p limited range (full-range
    yuvj is not handled by every Android player), bt709 tags so it shows the same colour as the Live Photo.
    Played forward then backward without repeating the end frames, so the wallpaper loops without a jump (user, 2026-10-28).
    Returns the loop length in seconds."""
    frames = np.concatenate([frames, frames[-2:0:-1]])
    h, w = frames.shape[1:3]
    lp.run(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{w}x{h}', '-r', str(fps), '-i', '-',
            '-vf', 'scale=out_color_matrix=bt709:out_range=tv,format=yuv420p', '-an', '-c:v', 'libx264',
            '-profile:v', 'high', '-crf', '14', '-preset', 'slow', '-color_primaries', 'bt709', '-color_trc', 'bt709',
            '-colorspace', 'bt709', '-color_range', 'tv', '-movflags', '+faststart', str(path)], input=frames.tobytes())
    return len(frames)/fps


def write_still(frame, path):
    big, info = ai_upscale.upscale(Image.fromarray(frame), STILL_SIZE)
    big = big.resize(STILL_SIZE, Image.Resampling.LANCZOS) if big.size != STILL_SIZE else big
    if abs(frame.shape[1]/frame.shape[0] - STILL_SIZE[0]/STILL_SIZE[1]) > 0.01:
        print(f'note: cover {frame.shape[1]}x{frame.shape[0]} is not {STILL_SIZE[0]}:{STILL_SIZE[1]}; fitted', file=sys.stderr)
    big.save(path, quality=95, subsampling=0, icc_profile=lp.HDTV_ICC.read_bytes())
    lp.run(['exiftool', '-q', '-overwrite_original', f'-ImageDescription={lp.AI_NOTE}', f'-XMP-dc:Description={lp.AI_NOTE}',
            str(path)])
    return info


def upload_text(title, intro, tags, video_size, seconds):
    theme = title if title.endswith('实况') else title+'实况'
    body = [*upload_info.paragraphs(intro), '',
            '✨ 一套包含：',
            '🍎 苹果实况壁纸（锁屏亮屏会动）',
            f'🤖 安卓壁纸视频 MP4 {seconds:.0f}秒循环 {video_size[0]}×{video_size[1]}',
            f'📱 静态壁纸 4K {STILL_SIZE[0]}×{STILL_SIZE[1]}',
            '',
            '苹果：存到相册 → 用作墙纸 → 打开左下角实况按钮；低电量模式下不会动',
            '安卓：在主题/壁纸设置里选择视频壁纸，导入 MP4',
            upload_info.CLOSING]
    hashtags = ' '.join('#'+t for t in dict.fromkeys([*upload_info.clean_tags(tags), *SET_TAGS]))
    lines = ['【壁纸标题】', upload_info.wallpaper_title(theme, True), '', '【正文】（整段复制）', '\n'.join(body)+'\n\n'+hashtags]
    return '\n'.join(lines)+'\n'


def make_set(folder, title, intro, tags):
    folder = Path(folder)
    frames, fps = read_approach(folder)
    seconds = write_video_source(frames, fps, folder/VIDEO_NAME)
    info = write_still(frames[-1], folder/STILL_NAME) if not (folder/STILL_NAME).exists() else {}  # SeedVR2 is slow
    path = folder/upload_info.FILENAME
    path.write_text(upload_text(title, intro, tags, frames.shape[2:0:-1], seconds), encoding='utf-8')
    upload_info.set_cloud_address(path, NOT_UPLOADED)
    return {'video_source': VIDEO_NAME, 'video_seconds': round(seconds, 2), 'still': STILL_NAME,
            'still_upscale': {k: v for k, v in info.items() if k in ('model', 'scale', 'input_pixels', 'output_pixels')},
            'upload_info': upload_info.FILENAME, 'uploaded': False}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('folder')
    ap.add_argument('--title', required=True, help='Theme, e.g. 浅紫睡衣女孩揉眼睛 (实况 is appended in the title)')
    ap.add_argument('--post-intro', required=True, help='Theme intro lines for the post body')
    ap.add_argument('--post-tags', required=True, help='Theme hashtags; 实况/动态/锁屏/手机/4K tags are added')
    a = ap.parse_args()
    print(make_set(a.folder, a.title, a.post_intro, a.post_tags))


if __name__ == '__main__':
    main()
