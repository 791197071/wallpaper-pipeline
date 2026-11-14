"""Centered phone scene poster; local compositing only."""
from pathlib import Path
from PIL import Image,ImageDraw,ImageOps,ImageFilter

SIZE=(1080,1440)
TEMPLATE_VERSION='local-v13-centered-phone-xing-atelier'

def frosted_background(wallpaper,grain=None):
    from render_previews import frosted_grain
    first=ImageOps.fit(wallpaper.convert('RGBA'),SIZE,Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(23))
    first=Image.alpha_composite(first,Image.new('RGBA',SIZE,(245,239,226,32)))
    return Image.alpha_composite(first,grain if grain is not None else frosted_grain())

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

def add_brand_signature(base,font,y=1400,fill='white'):
    """Approved white typed signature; no graphic logo or image generation. (y, fill: the Live Photo previews place it on other canvases and bright backdrops.)"""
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
        d.text((round(x),y),c,font=f,fill=fill,anchor='lm')
        x+=d.textlength(c,font=f)+spacing
    return im
