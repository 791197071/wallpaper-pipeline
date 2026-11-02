"""Centered phone scene poster; local compositing only."""
import random
from pathlib import Path
from PIL import Image,ImageDraw,ImageOps,ImageFilter

SIZE=(1080,1440)
TEMPLATE_VERSION='local-v13-centered-phone-xing-atelier'

def frosted_background(wallpaper):
    first=ImageOps.fit(wallpaper.convert('RGBA'),SIZE,Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(23))
    first=Image.alpha_composite(first,Image.new('RGBA',SIZE,(245,239,226,32)))
    rng=random.Random(42);grain=Image.new('RGBA',SIZE)
    grain.putdata([(255,255,255,rng.randrange(0,7)) for _ in range(SIZE[0]*SIZE[1])])
    return Image.alpha_composite(first,grain)

def render_parameter_base(wallpaper,font,stamp):
    from render_previews import specs_phone
    base=frosted_background(wallpaper)
    phone=specs_phone(wallpaper,font,stamp);width=610;height=round(width*phone.height/phone.width)
    phone=phone.resize((width,height),Image.Resampling.LANCZOS);px,py=(SIZE[0]-width)//2,(SIZE[1]-height)//2
    floor=Image.new('RGBA',SIZE);ImageDraw.Draw(floor).ellipse((px+75,1363,px+width-55,1393),fill=(47,30,34,69))
    base=Image.alpha_composite(base,floor.filter(ImageFilter.GaussianBlur(19)))
    for dx,dy,alpha,blur in [(16,36,60,34),(5,14,38,14)]:
        shadow=Image.new('RGBA',SIZE);mask=phone.getchannel('A').point(lambda v:round(v*alpha/255))
        shadow.paste((49,30,34,255),(px+dx,py+dy),mask)
        base=Image.alpha_composite(base,shadow.filter(ImageFilter.GaussianBlur(blur)))
    base.alpha_composite(phone,(px,py))
    return add_brand_signature(base,font)

def add_parameter_details(base,title,collection_id,records,font,stamp):
    """Compatibility hook: publishing covers deliberately contain no metadata."""
    return base.convert('RGB')


def render_watermarked_artwork(wallpaper,font,watermark='预览专用 · 请勿盗用'):
    """Artwork-only candidate: complete portrait, no hardware/UI, tiled visible watermark.

    This deters reuse; it cannot prevent screenshots. Never use this renderer for
    the clean wallpaper exports. Keep the full portrait within the 3:4 poster.
    """
    from PIL import ImageFont
    base=frosted_background(wallpaper)
    art=ImageOps.contain(wallpaper.convert('RGBA'),SIZE,Image.Resampling.LANCZOS)
    base.alpha_composite(art,((SIZE[0]-art.width)//2,(SIZE[1]-art.height)//2))
    tile=Image.new('RGBA',(1800,2000))
    d=ImageDraw.Draw(tile);face=ImageFont.truetype(font,28)
    for row,y in enumerate(range(0,2000,180)):
        for x in range(-200,1800,390):
            d.text((x+(row%2)*195,y),watermark,font=face,fill=(255,255,255,92),
                   stroke_width=1,stroke_fill=(20,20,20,44))
    tile=tile.rotate( -28,resample=Image.Resampling.BICUBIC)
    tile=ImageOps.fit(tile,SIZE,Image.Resampling.LANCZOS)
    return Image.alpha_composite(base,tile).convert('RGB')


def add_brand_signature(base,font):
    """Approved white typed signature; no graphic logo or image generation."""
    from PIL import ImageFont
    im=base.convert('RGB');d=ImageDraw.Draw(im)
    candidates=['/System/Library/Fonts/Supplemental/Arial Bold.ttf','C:/Windows/Fonts/arialbd.ttf','/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',font]
    bold=next(p for p in candidates if Path(p).is_file())
    latin=ImageFont.truetype(bold,28);cjk=ImageFont.truetype(font,32)
    parts=[('「',cjk),(' ',latin)]+[(c,latin) for c in 'XING ATELIER']+[(' ',latin),('」',cjk)]
    spacing=4
    width=sum(d.textlength(c,font=f) for c,f in parts)+spacing*(len(parts)-1)
    x=(im.width-width)/2
    for c,f in parts:
        d.text((round(x),1400),c,font=f,fill='white',anchor='lm')
        x+=d.textlength(c,font=f)+spacing
    return im
