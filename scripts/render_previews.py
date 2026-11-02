"""Deterministic screen replacement using transparent hardware and UI assets.
No network, image model, credentials or image-generation calls.
"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageFilter, ImageStat

ROOT=Path(__file__).resolve().parent.parent
LAYERS=ROOT/'assets/layers'
SIZE=(1080,1440)
DISPLAY_TIME='05:20'
APPS=['facetime','calendar','photos','camera','mail','clock','maps','weather','notes','reminders','app-store','settings','files','books','health','wallet']


def font_path(fallback):
    for p in ['/System/Library/Fonts/Supplemental/Arial.ttf','C:/Windows/Fonts/arial.ttf','/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',fallback]:
        if Path(p).is_file():return p
    raise ValueError('Font missing')


def rounded_mask(size,r):
    im=Image.new('L',size);ImageDraw.Draw(im).rounded_rectangle((0,0,size[0]-1,size[1]-1),radius=r,fill=255);return im


def icon(name,size,stamp=None,font=None):
    if name=="calendar" and stamp is not None:
        im=Image.new("RGBA",(100,100));d=ImageDraw.Draw(im)
        d.rounded_rectangle((0,0,99,99),radius=21,fill="white")
        fp=font_path(font or str(LAYERS/"unused"))
        d.text((50,19),stamp.strftime("%a").upper(),font=ImageFont.truetype(fp,18),fill="#ee3939",anchor="mm")
        d.text((50,62),str(stamp.day),font=ImageFont.truetype(fp,54),fill="#15181b",anchor="mm")
        return im.resize((size,size),Image.Resampling.LANCZOS)
    with Image.open(LAYERS/f'{name}.png') as im:return im.convert('RGBA').resize((size,size),Image.Resampling.LANCZOS)


def glass_panel(im,box,radius):
    """Frosted glass computed from NEW wallpaper, not baked old screen pixels."""
    x,y,w,h=box
    glass=im.crop((x,y,x+w,y+h)).filter(ImageFilter.GaussianBlur(15)).convert('RGBA')
    glass=Image.alpha_composite(glass,Image.new('RGBA',(w,h),(235,239,242,105)))
    im.paste(glass,(x,y),rounded_mask((w,h),radius))


def status(d,w,font,ink='white'):
    d.text((58,34),DISPLAY_TIME,font=font,fill=ink)
    w-=35
    for i in range(4):d.rounded_rectangle((w-98+i*7,47-i*4,w-94+i*7,58),radius=1,fill=ink)
    d.arc((w-67,38,w-39,59),202,338,fill=ink,width=3)
    d.arc((w-62,43,w-44,58),210,330,fill=ink,width=3)
    d.ellipse((w-54,53,w-51,56),fill=ink)
    d.rounded_rectangle((w-33,42,w-8,56),radius=3,outline=ink,width=2)
    d.rectangle((w-29,45,w-12,53),fill=ink)


def phone(wallpaper,state,font,stamp,screen_only=False):
    # Render screen at a stable internal resolution. Both states use identical crop.
    w,h=666,1474
    screen=ImageOps.fit(wallpaper.convert('RGBA'),(w,h),Image.Resampling.LANCZOS)
    d=ImageDraw.Draw(screen);fp=font_path(font)
    F=lambda n:ImageFont.truetype(fp,n)
    sample=screen.convert('L').crop((0,0,w,round(h*.30)))
    ink='#85858b' if ImageStat.Stat(sample).mean[0]>215 else 'white'
    status(d,w,F(25),ink)
    d.rounded_rectangle((w//2-112,18,w//2+112,72),radius=27,fill='#030405')
    d.ellipse((w//2+73,32,w//2+93,52),fill='#0b1924')
    if state=='lock':
        d.text((w/2,171),stamp.strftime('%A, %B ')+str(stamp.day),font=F(31),fill=ink,anchor='mm')
        d.text((w/2,284),DISPLAY_TIME,font=F(144),fill=ink,anchor='mm')
        # Small illustrative weather and activity widgets.
        d.ellipse((226,393,250,417),fill=ink)
        for x,y,xx,yy in [(238,383,238,377),(238,427,238,433),(215,405,209,405),(261,405,267,405)]:d.line((x,y,xx,yy),fill=ink,width=3)
        d.text((238,455),'18°',font=F(36),fill=ink,anchor='mm')
        for r,c in [(37,'#f9fcff'),(27,'#c5dfef'),(17,'#91bfdc')]:d.arc((416-r,426-r,416+r,426+r),-90,220,fill=c,width=7)
        for cx,name in [(98,'flash'),(w-98,'camera')]:
            glass_panel(screen,(cx-45,h-174,90,90),45)
            d=ImageDraw.Draw(screen);cy=h-129
            if name=='flash':
                d.polygon([(cx-11,cy-24),(cx+11,cy-24),(cx+7,cy-11),(cx+5,cy+23),(cx-5,cy+23),(cx-7,cy-11)],fill=ink)
                d.line((cx-10,cy-18,cx+10,cy-18),fill='#455462',width=2)
            else:
                d.rounded_rectangle((cx-22,cy-14,cx+22,cy+16),radius=5,fill=ink)
                d.rectangle((cx-12,cy-20,cx+6,cy-12),fill=ink)
                d.ellipse((cx-10,cy-10,cx+10,cy+10),outline='#455462',width=3)
    else:
        for i,name in enumerate(APPS):
            row,col=divmod(i,4);x=38+col*159;y=155+row*184
            screen.alpha_composite(icon(name,112,stamp,font),(x,y))
            d=ImageDraw.Draw(screen)
            label={'facetime':'FaceTime','app-store':'App Store'}.get(name,name.title())
            d.text((x+56,y+132),label,font=F(21),fill=ink,anchor='mm',stroke_width=0)
        glass_panel(screen,(20,h-211,w-40,153),42)
        for i,name in enumerate(['phone','safari','messages','music']):screen.alpha_composite(icon(name,111),(39+i*159,h-190))
        d=ImageDraw.Draw(screen)
        for i in range(3):d.ellipse((w//2-24+i*23,h-255,w//2-14+i*23,h-245),fill=ink if i==0 else '#a9b6c4')
    d=ImageDraw.Draw(screen);d.rounded_rectangle((w//2-114,h-34,w//2+114,h-25),radius=5,fill=ink)
    if screen_only:return screen
    frame=Image.open(LAYERS/'phone-frame.png').convert('RGBA')
    device=Image.new('RGBA',frame.size)
    ImageDraw.Draw(device).rounded_rectangle((3,3,frame.width-4,frame.height-4),radius=55 if frame.width<400 else 38,fill='#080a0c')
    tile=screen.resize((333,737),Image.Resampling.LANCZOS)
    device.paste(tile,(18,17),rounded_mask(tile.size,48))
    device.alpha_composite(frame)
    return device


def dock_screen(wallpaper,size,font,stamp,tablet=False):
    w,h=size
    screen=ImageOps.fit(wallpaper.convert('RGBA'),size,Image.Resampling.LANCZOS)
    d=ImageDraw.Draw(screen);fp=font_path(font);F=lambda n:ImageFont.truetype(fp,n)
    if tablet:
        d.text((18,12),DISPLAY_TIME,font=F(14),fill='white')
        d.text((w-78,12),'100%',font=F(13),fill='white')
    else:
        bar=Image.new('RGBA',(w,24),(242,247,255,195));screen.alpha_composite(bar)
        d=ImageDraw.Draw(screen);d.text((12,5),'Finder   File   Edit   View   Go   Window   Help',font=F(11),fill='#19212a')
        d.text((w-135,5),stamp.strftime('%a')+'   '+DISPLAY_TIME+' AM',font=F(11),fill='#19212a')
    names=['safari','messages','mail','photos','files','settings'] if tablet else ['files','safari','messages','mail','photos','calendar','notes','settings']
    sz=42 if tablet else 43;gap=12;dw=len(names)*(sz+gap)+12;dh=sz+18
    x=(w-dw)//2;y=h-dh-14
    glass_panel(screen,(x,y,dw,dh),18)
    for i,name in enumerate(names):screen.alpha_composite(icon(name,sz,stamp,font),(x+12+i*(sz+gap),y+9))
    if tablet:
        d=ImageDraw.Draw(screen);d.rounded_rectangle((w//2-62,h-6,w//2+62,h-3),radius=2,fill='white')
    return screen


def tablet(wallpaper,font,stamp):
    frame=Image.open(LAYERS/'tablet-frame.png').convert('RGBA')
    device=Image.new('RGBA',frame.size)
    ImageDraw.Draw(device).rounded_rectangle((3,3,frame.width-4,frame.height-4),radius=55 if frame.width<400 else 38,fill='#080a0c')
    screen=dock_screen(wallpaper,(610,440),font,stamp,True)
    device.paste(screen,(26,23),rounded_mask(screen.size,22));device.alpha_composite(frame)
    return device


def mac(wallpaper,font,stamp):
    frame=Image.open(LAYERS/'mac-frame.png').convert('RGBA').crop((0,0,948,680))
    device=Image.new('RGBA',(948,805));d=ImageDraw.Draw(device)
    # Stand is rendered separately; the old stand was partly occluded by iPad.
    d.polygon([(405,671),(541,671),(558,757),(636,786),(312,786),(390,757)],fill='#a7adb2')
    d.rounded_rectangle((306,781,642,797),radius=7,fill='#cdd1d4',outline='#707980',width=2)
    screen=dock_screen(wallpaper,(878,544),font,stamp)
    device.paste(screen,(35,35));device.alpha_composite(frame)
    return device


def place(canvas,device,xy,width):
    h=round(width*device.height/device.width)
    device=device.resize((width,h),Image.Resampling.LANCZOS)
    shadow=Image.new('RGBA',canvas.size)
    shadow.paste((0,0,0,130),(xy[0]+8,xy[1]+16,xy[0]+8+width,xy[1]+16+h),device.getchannel('A'))
    canvas.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(14)))
    canvas.alpha_composite(device,xy)


def specs_phone(wallpaper,font,stamp,state='lock'):
    """Upright black hardware with visible side keys and layered metal highlights."""
    device=Image.new('RGBA',(740,1560));d=ImageDraw.Draw(device)
    # Raised black side controls, outside the main chassis.
    for box in [(7,230,20,285),(7,340,20,450),(7,480,20,590),(720,365,733,535)]:
        d.rounded_rectangle(box,radius=5,fill='#141719',outline='#606466',width=2)
    d.rounded_rectangle((16,8,724,1550),radius=122,fill='#08090a')
    # Thin reflective rim: dark metal with localized bright edge highlights.
    for inset,color in [(2,'#4d5052'),(5,'#aeb1b0'),(8,'#35393a'),(12,'#050606')]:
        d.rounded_rectangle((16+inset,8+inset,724-inset,1550-inset),radius=122-inset,outline=color,width=3)
    d.line((23,162,23,580),fill='#d5d6d3',width=2)
    d.line((716,960,716,1385),fill='#737878',width=2)
    screen=phone(wallpaper,state,font,stamp,screen_only=True)
    device.paste(screen,(37,38),rounded_mask(screen.size,91))
    # Black bezel surrounds the actual wallpaper; no stretching or perspective.
    return device


def frosted_grain():
    import random
    rng=random.Random(42)
    grain=Image.new('RGBA',SIZE)
    grain.putdata([(255,255,255,rng.randrange(0,7)) for _ in range(SIZE[0]*SIZE[1])])
    return grain


def lock_home_comparison(wallpaper,font,stamp,grain=None):
    """Lock Screen and Home Screen phones side by side on the frosted wallpaper (phone-only sets and Live Photos)."""
    grain=grain or frosted_grain()
    # Matching frosted background and black hardware for lock/home comparison.
    third=ImageOps.fit(wallpaper.convert('RGBA'),SIZE,Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(23))
    third=Image.alpha_composite(third,Image.new('RGBA',SIZE,(245,239,226,32)))
    third=Image.alpha_composite(third,grain)
    place(third,specs_phone(wallpaper,font,stamp,'lock'),(75,245),440)
    place(third,specs_phone(wallpaper,font,stamp,'home'),(565,245),440)
    return third


def render_previews(wallpapers,font,stamp,collection_type='all-devices'):
    """Return three full-size posters using exactly the exported wallpaper crops."""
    bg=ImageOps.fit(wallpapers['phone'].convert('RGBA'),SIZE,Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(65))
    lock=phone(wallpapers['phone'],'lock',font,stamp)
    home=phone(wallpapers['phone'],'home',font,stamp)
    first=ImageOps.fit(wallpapers['phone'].convert('RGBA'),SIZE,Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(23))
    first=Image.alpha_composite(first,Image.new('RGBA',SIZE,(245,239,226,32)))
    # Subtle deterministic frosted grain, retaining recognizable wallpaper shapes.
    import random
    rng=random.Random(42)
    grain=Image.new('RGBA',SIZE)
    grain.putdata([(255,255,255,rng.randrange(0,7)) for _ in range(SIZE[0]*SIZE[1])])
    first=Image.alpha_composite(first,grain)
    # Approved larger proportional floating phone; shared by every collection type.
    from render_specs import render_parameter_base
    first=render_parameter_base(wallpapers['phone'],font,stamp)
    second=bg.copy()
    third=lock_home_comparison(wallpapers['phone'],font,stamp,grain)
    if collection_type == 'phone-only':
        return first.convert('RGB'),third.convert('RGB'),None
    place(second,mac(wallpapers['desktop'],font,stamp),(72,113),936)
    place(second,tablet(wallpapers['tablet'],font,stamp),(58,855),654)
    place(second,lock,(786,843),236)
    return tuple(im.convert('RGB') for im in [first,second,third])
