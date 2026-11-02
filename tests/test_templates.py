import sys
import unittest
from pathlib import Path
from datetime import datetime
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from render_previews import phone,render_previews,LAYERS


class TemplateTests(unittest.TestCase):
    def setUp(self):
        candidates=['/System/Library/Fonts/STHeiti Medium.ttc','C:/Windows/Fonts/msyh.ttc','/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc']
        self.font=next((p for p in candidates if Path(p).exists()),None)
        if not self.font:self.skipTest('No test CJK font installed')
        self.stamp=datetime(2026,10,7,9,41)

    def test_swap_changes_only_wallpaper_not_hardware(self):
        red=phone(Image.new('RGB',(600,1200),'red'),'lock',self.font,self.stamp)
        blue=phone(Image.new('RGB',(600,1200),'blue'),'lock',self.font,self.stamp)
        # Clear interior area away from every UI overlay must use the new source.
        self.assertEqual(red.getpixel((184,510))[:3],(255,0,0))
        self.assertEqual(blue.getpixel((184,510))[:3],(0,0,255))
        self.assertEqual(red.getpixel((7,350)),blue.getpixel((7,350)))

    def test_same_wallpaper_crop_for_both_states(self):
        im=Image.new('RGB',(600,1200))
        for y in range(1200):
            for x in range(600):im.putpixel((x,y),(x%256,y%256,120))
        lock=phone(im,'lock',self.font,self.stamp)
        home=phone(im,'home',self.font,self.stamp)
        # Same unobstructed wallpaper region between app grid and Dock.
        self.assertEqual(lock.crop((70,510,300,570)).tobytes(),home.crop((70,510,300,570)).tobytes())

    def test_every_preview_has_publish_size(self):
        images={key:Image.new('RGB',(600,900),'teal') for key in ['desktop','phone','tablet']}
        posters=render_previews(images,self.font,self.stamp)
        self.assertEqual(len(posters),3)
        self.assertTrue(all(p.size==(1080,1440) for p in posters))

    def test_frames_have_transparent_screen_interiors(self):
        for name,box in [('phone',(66,65,303,706)),('tablet',(48,45,614,441)),('mac',(35,35,913,579))]:
            with Image.open(LAYERS/f'{name}-frame.png') as im:
                self.assertEqual(im.getchannel('A').crop(box).getextrema(),(0,0))


if __name__=='__main__':unittest.main()
