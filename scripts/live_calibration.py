"""制作纯本机的帧编号实况，校准当前 iPhone 锁屏实际播放范围。"""
import argparse
import json
import shutil
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import live_photo as lp


def calibration_frames():
    font = ImageFont.truetype('/System/Library/Fonts/Supplemental/Arial Bold.ttf', 180)
    small = ImageFont.truetype('/System/Library/Fonts/Supplemental/Arial.ttf', 48)
    frames = []
    for i in range(lp.FRAMES):
        image = Image.new('RGB', (lp.OUT_W, lp.OUT_H), (250, 250, 250))
        draw = ImageDraw.Draw(image)
        # 中央编号避开锁屏时钟与底部按钮，每帧位置相同，便于录屏逐帧看。
        draw.text((lp.OUT_W//2, 820), f'F{i:03d}', font=font, fill=(20, 40, 80), anchor='mm')
        draw.text((lp.OUT_W//2, 1000), f'{i/lp.FPS:.3f} s | 30 fps', font=small, fill=(40, 40, 40), anchor='mm')
        draw.text((lp.OUT_W//2, 1100), 'Cover = F046', font=small, fill=(40, 40, 40), anchor='mm')
        x = 100+round(i/(lp.FRAMES-1)*880)
        draw.rectangle((x-8, 1200, x+8, 1450), fill=(0, 140, 220))
        frames.append(np.asarray(image))
    return np.stack(frames)


def make_calibration(destination):
    destination = Path(destination)
    if destination.exists():
        raise FileExistsError(f'不覆盖已有校准文件：{destination}')
    with tempfile.TemporaryDirectory() as temp:
        temp = Path(temp)
        lp.encode(calibration_frames(), temp/'live.mov')
        lp.write_cover(temp/'live.mov', temp/'live.jpg')
        delta = lp.cover_vs_video(temp/'live.mov', temp/'live.jpg')
        if max(map(abs, delta)) > lp.COVER_MATCH_LIMIT:
            raise RuntimeError(f'校准封面不匹配：{delta}')
        lp.run([str(lp.MAKELIVE), '-p', '--manual', str(temp/'live.jpg'), str(temp/'live.mov')])
        paired = lp.run([str(lp.MAKELIVE), '-c', '--manual', str(temp/'live.pvt'/'live.jpg'), str(temp/'live.pvt'/'live.mov')], text=True).stdout
        if 'are Live Photos' not in paired:
            raise RuntimeError(f'校准配对失败：{paired}')
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(temp/'live.pvt', destination)
    return {'frames': lp.FRAMES, 'fps': lp.FPS, 'cover_frame': lp.STILL, 'cover_vs_video': delta,
            'paired': True, 'purpose': '记录当前手机锁屏实际播放的起止编号，不能据本机文件推断真机范围'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    result = make_calibration(args.destination)
    args.destination.with_suffix('.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(args.destination)


if __name__ == '__main__':
    main()
