"""Reusable Xiaohongshu cover; locally rendered from actual wallpaper."""
from PIL import Image,ImageDraw,ImageFont,ImageOps
from render_previews import phone,place


def render_cover(wallpaper,font,stamp,title,headline=None,subtitle=None):
    canvas=ImageOps.fit(wallpaper,(1080,1440),Image.Resampling.LANCZOS,centering=(.5,.24)).convert('RGBA')
    shade=Image.new('RGBA',canvas.size);sd=ImageDraw.Draw(shade)
    for y in range(1440):
        a=max(55*max(0,1-y/480),150*max(0,(y-720)/720))
        sd.line((0,y,1080,y),fill=(5,17,35,round(a)))
    canvas=Image.alpha_composite(canvas,shade);d=ImageDraw.Draw(canvas)
    F=lambda n:ImageFont.truetype(font,n)
    lines=(headline or ('把日照金山\n装进手机' if '金山' in title else '把喜欢的风景\n装进手机')).split('\n')[:2]
    d.text((68,65),'W A L L P A P E R   /   0 1',font=F(22),fill='#f5dfb4')
    for y,line,size in zip([118,225],lines,[88,102]):
        while d.textbbox((0,0),line,font=F(size))[2]>910 and size>24:size-=2
        d.text((61,y),line,font=F(size),fill='#fff9ee',stroke_width=1)
    sub=subtitle or title
    sub_size=27
    while d.textbbox((0,0),sub,font=F(sub_size))[2]>810 and sub_size>16:sub_size-=1
    d.line((68,366,126,366),fill='#ffce82',width=3)
    d.text((146,348),sub,font=F(sub_size),fill='#f9f2e7')
    dev=phone(wallpaper,'lock',font,stamp)
    dev=dev.resize((355,round(355*dev.height/dev.width)),Image.Resampling.LANCZOS).rotate(-6,resample=Image.Resampling.BICUBIC,expand=True)
    place(canvas,dev,(612,624),dev.width)
    d=ImageDraw.Draw(canvas)
    d.text((70,993),'让屏幕',font=F(43),fill='#fff8ec')
    d.text((70,1053),'也成为一处风景',font=F(43),fill='#fff8ec')
    d.line((72,1140,405,1140),fill='#eeeeee',width=1)
    d.text((72,1173),'电脑 / 手机 / 平板',font=F(29),fill='#f7e5c8')
    d.text((72,1220),'三端同系列壁纸',font=F(25),fill='#e4e6e9')
    d.rounded_rectangle((71,1310,292,1367),radius=28,outline='#f4d59c',width=2)
    d.text((181,1338),'滑动看上屏效果',font=F(23),fill='#fff1d5',anchor='mm')
    return canvas.convert('RGB')
