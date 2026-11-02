"""Fast low-res device preview of one master for user confirmation. No strict checks, no AI upscale, no generation calls."""
import argparse
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageFilter

from export_collection import center_crop_box, find_cjk_font
from render_previews import mac, phone, place

# Aspect ratios only; the preview never claims export resolution.
SHAPES = {'desktop': (16, 9), 'phone': (9, 16), 'tablet': (4, 3)}
PREVIEW_SIZE = (1920, 1080)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--master', required=True)
    ap.add_argument('--phone-master', help='Portrait artwork approved during preview; otherwise use the landscape center crop')
    ap.add_argument('--collection-type',choices=['phone-only','all-devices'],default='all-devices')
    ap.add_argument('--phone-size',type=int,nargs=2,default=[9,16],metavar=('WIDTH','HEIGHT'),help='Approved phone wallpaper aspect ratio')
    ap.add_argument('--title', required=True)
    ap.add_argument('--destination', default=str(Path.home()/'Desktop'/'壁纸作品'/'_预览'))
    ap.add_argument('--timezone', default='Asia/Shanghai')
    ap.add_argument('--font')
    args = ap.parse_args()
    font = find_cjk_font(args.font)
    if not font:
        ap.error('Chinese font missing: pass --font /path/to/CJK-font.ttf or set WALLPAPER_FONT.')
    with Image.open(args.master) as raw:
        master = ImageOps.exif_transpose(raw).convert('RGB')
    stamp = datetime.now(ZoneInfo(args.timezone))
    wallpapers = {name: master.crop(center_crop_box(master, shape)) for name, shape in SHAPES.items()}
    wallpapers['phone']=master.crop(center_crop_box(master,args.phone_size))
    if args.phone_master:
        with Image.open(args.phone_master) as raw:
            portrait = ImageOps.exif_transpose(raw).convert('RGB')
        wallpapers['phone'] = portrait.crop(center_crop_box(portrait, args.phone_size))
    # Draft approval uses one poster with exactly a computer and a phone.
    preview = ImageOps.fit(wallpapers['phone'].convert('RGBA'), PREVIEW_SIZE,
                           Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(65))
    computer = mac(wallpapers['desktop'], font, stamp) if args.collection_type=='all-devices' else None
    mobile = phone(wallpapers['phone'], 'lock', font, stamp)
    computer_width = min(1290, round(960 * computer.width / computer.height)) if computer is not None else 0
    mobile_width = 400
    computer_y = (PREVIEW_SIZE[1] - round(computer_width * computer.height / computer.width)) // 2 if computer is not None else 0
    mobile_y = (PREVIEW_SIZE[1] - round(mobile_width * mobile.height / mobile.width)) // 2
    if computer is not None:
        place(preview, computer, ((1400-computer_width)//2, computer_y), computer_width)
    place(preview, mobile, (1460 if computer is not None else (PREVIEW_SIZE[0]-mobile_width)//2, mobile_y), mobile_width)
    d = ImageDraw.Draw(preview)
    label = '低清预览，待确认'
    f = ImageFont.truetype(font, 30)
    w = d.textbbox((0, 0), label, font=f)[2]
    d.rounded_rectangle((PREVIEW_SIZE[0]-w-56, 20, PREVIEW_SIZE[0]-28, 70), radius=12, fill=(0, 0, 0, 150))
    d.text((PREVIEW_SIZE[0]-w-42, 27), label, font=f, fill='white')
    safe = re.sub(r'[^\w\-\u4e00-\u9fff]', '-', args.title).strip('-')[:45] or 'wallpaper'
    out = Path(args.destination)/f'{stamp:%Y-%m-%d}_{safe}_{stamp:%H%M%S}.jpg'
    out.parent.mkdir(parents=True, exist_ok=True)
    preview.convert('RGB').save(out, quality=88)
    print(str(out))


if __name__ == '__main__':
    main()
