"""Draft-only review gallery. Never upscale, export wallpapers, or upload."""
import argparse
from datetime import datetime
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
from render_previews import render_previews, find_cjk_font


def render_review(phone, font, stamp, desktop=None, tablet=None, title=''):
    wallpapers={'phone':phone}
    kind='phone-only'
    if desktop is not None:
        if tablet is None:
            raise ValueError('Three-device review requires an explicit tablet draft; inspect its full composition first.')
        wallpapers.update(desktop=desktop,tablet=tablet);kind='all-devices'
    posters=[p for p in render_previews(wallpapers,font,stamp,kind) if p is not None]
    sheet=Image.new('RGB',(540*len(posters),770),'#f4f1ec')
    ImageDraw.Draw(sheet).text((20,12),title,font=ImageFont.truetype(font,28),fill='#333333')
    for i,p in enumerate(posters):
        sheet.paste(p.resize((540,720),Image.Resampling.LANCZOS),(540*i,50))
    return sheet,posters


def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('--phone',required=True);a.add_argument('--desktop');a.add_argument('--tablet')
    a.add_argument('--title',default='');a.add_argument('--out',required=True);a.add_argument('--font')
    args=a.parse_args();font=find_cjk_font(args.font)
    if not font:a.error('Chinese font missing: pass --font or set WALLPAPER_FONT')
    if args.tablet and not args.desktop:a.error('--tablet requires --desktop')
    def load(path):
        if path:
            with Image.open(path) as image:return image.convert('RGB')
    sheet,posters=render_review(load(args.phone),font,datetime.now(),load(args.desktop),load(args.tablet),args.title)
    out=Path(args.out);out.parent.mkdir(parents=True,exist_ok=True);sheet.save(out,quality=92)

if __name__=='__main__':main()
