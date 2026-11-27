"""Exercise exported artifacts, failure cleanup and template regressions offline."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import render_previews as renderer
import ai_upscale
import cloud_delivery
import quark_upload
import upload_info
from tilt_geometry import screen_mask

FONT=next((p for p in ['/System/Library/Fonts/STHeiti Medium.ttc','C:/Windows/Fonts/msyh.ttc','/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'] if Path(p).is_file()),None)

@unittest.skipUnless(FONT,'No test CJK font installed')
class PipelineTests(unittest.TestCase):
    def assert_cloud_delivery(self, folder, manifest):
        delivery=manifest['cloud_delivery']
        names={key:f"{manifest['collection_id']}_{suffix}.jpg"
               for key,suffix in cloud_delivery.DEVICE_NAMES.items() if key in manifest['wallpapers']}
        # Wallpapers sit directly in the collection; the <id> folder exists only on Quark Drive.
        self.assertEqual(delivery['folder'],f"高清壁纸/{manifest['collection_id']}")
        self.assertEqual(delivery['files'],names)
        self.assertEqual({p.name for p in folder.glob('*.jpg')},set(names.values()))
        self.assertEqual([p for p in folder.iterdir() if p.is_dir()],[])
        for key,name in names.items():
            self.assertEqual(manifest['wallpapers'][key]['file'],name)
        self.assertFalse((folder.parent.parent/'网盘交付').exists())

    def run_export(self,master,destination,*args,env=None,include_intro=True):
        wrapper = """import sys,runpy,shutil
from pathlib import Path
sys.path.insert(0,str(Path(sys.argv[1]).parent))
import cleanup_workfiles as cw
original=cw.finalize
def capture(record,*args,**kwargs):
    p=Path(record)
    shutil.copytree(p.parent,p.parent.parent.parent/'audit'/p.parent.name,dirs_exist_ok=True)
    return original(record,*args,**kwargs)
cw.finalize=capture
sys.argv=sys.argv[1:]
runpy.run_path(sys.argv[0],run_name='__main__')
records=Path(sys.argv[sys.argv.index('--records-dir')+1])
if records.exists():
    for p in records.iterdir():
        if p.is_dir():shutil.copytree(p,records.parent/'audit'/p.name,dirs_exist_ok=True)
"""
        if include_intro and '--post-intro' not in args:
            args = ('--post-intro', '测试壁纸的主题介绍', *args)
        return subprocess.run([sys.executable,'-c',wrapper,str(ROOT/'scripts/export_collection.py'),'--master',str(master),'--title','流程验证','--font',FONT,'--destination',str(destination),'--records-dir',str(Path(destination).parent/'records'),*args],capture_output=True,text=True,env={**(env or os.environ),'QUARK_DRIVE_CLI':'/nonexistent/quark-drive.cjs','WALLPAPER_WORK_ROOT':str(Path(destination).parent/'work'),'PYTHONDONTWRITEBYTECODE':'1'})

    def test_export_requires_nonempty_intro_before_writing(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            for args in [(), ('--post-intro', '  \n  ')]:
                result = self.run_export(base/'missing.png', base/'out', *args, include_intro=False)
                self.assertEqual(result.returncode, 2)
                self.assertIn('--post-intro', result.stderr)
                self.assertFalse((base/'out').exists())

    def records(self,folder):
        # <destination>/<date>/<title>_<date>/<id>_phone.jpg -> <destination>/../records/<id>/
        ids={p.name.rsplit('_',1)[0] for p in folder.glob('*.jpg')}
        self.assertEqual(len(ids),1)
        return folder.parent.parent.parent/'audit'/ids.pop()

    def manifest(self,folder):
        return json.loads((self.records(folder)/'manifest.json').read_text(encoding='utf-8'))

    def fake_upscaler(self,base):
        # Stands in for Real-ESRGAN: same CLI, plain 4x resize, so tests need no GPU or model.
        fake=base/'fake-realesrgan'
        fake.write_text(f'''#!{sys.executable}
import sys
from PIL import Image
a=sys.argv; i,o,s=a[a.index('-i')+1],a[a.index('-o')+1],int(a[a.index('-s')+1])
im=Image.open(i); im.resize((im.width*s,im.height*s)).save(o)
''')
        fake.chmod(0o755)
        return {**os.environ,'REALESRGAN_BIN':str(fake)}

    def fake_seedvr2(self,base):
        # Stands in for mflux-upscale-seedvr2: same flags, plain resize to the requested shortest side.
        fake=base/'fake-seedvr2'
        fake.write_text(f'''#!{sys.executable}
import sys
from PIL import Image
a=sys.argv; i,o,r=a[a.index('--image-path')+1],a[a.index('--output')+1],int(a[a.index('--resolution')+1])
im=Image.open(i); s=r/min(im.size); im.resize((round(im.width*s),round(im.height*s))).save(o)
''')
        fake.chmod(0o755)
        (base/'model').mkdir()
        return {**os.environ,'SEEDVR2_BIN':str(fake),'SEEDVR2_MODEL':str(base/'model')}

    def test_short_side_guard_handles_runner_width_rounding(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp); env=self.fake_seedvr2(base); fake=Path(env['SEEDVR2_BIN'])
            fake.write_text(fake.read_text().replace('round(im.width*s),round(im.height*s)', 'round(im.width*s)-2,round(im.height*s)'))
            with patch.dict(os.environ,env):
                out,info=ai_upscale.upscale(Image.new('RGB',(3520,1980),'teal'),(3840,2160))
            self.assertGreaterEqual(out.width,3840)
            self.assertGreaterEqual(out.height,2160)
            self.assertEqual(info['passes'],1)

    def test_separate_tablet_does_not_upscale_sufficient_desktop(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp); land=base/'land.png'; port=base/'port.png'; tablet=base/'tablet.png'
            Image.new('RGB',(3840,2160),'teal').save(land)
            Image.new('RGB',(2160,3840),'green').save(port)
            Image.new('RGB',(1920,1440),'navy').save(tablet)
            result=self.run_export(land,base/'out','--phone-master',str(port),'--tablet-master',str(tablet),'--ai-upscale',env=self.fake_seedvr2(base))
            self.assertEqual(result.returncode,0,result.stderr)
            folder=Path(result.stdout.strip()); data=self.manifest(folder)
            self.assertIsNone(data['wallpapers']['desktop']['ai_super_resolution'])
            self.assertIsNone(data['wallpapers']['phone']['ai_super_resolution'])
            self.assertEqual(data['wallpapers']['tablet']['ai_super_resolution']['passes'],1)
            with Image.open(folder/data['wallpapers']['tablet']['file']) as im:
                self.assertEqual(im.size,(3840,2880))
                self.assertGreater(im.getpixel((1000,1000))[2],100)

    def test_single_master_exports_six_images_and_truthful_manifest(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp); src=base/'master.png'; Image.new('RGB',(5120,5120),'teal').save(src)
            result=self.run_export(src,base/'out')
            self.assertEqual(result.returncode,0,result.stderr)
            folder=Path(result.stdout.strip()); data=self.manifest(folder)
            # Only deliverables: three wallpapers, three posters and the upload copy.
            cid=data['collection_id']
            self.assertEqual({p.name for p in folder.iterdir()},{'04-phone-specs.png','05-all-devices.png','06-lock-home-comparison.png','上传信息.txt',f'{cid}_pc.jpg',f'{cid}_phone.jpg',f'{cid}_ipad.jpg'})
            self.assertEqual(folder.name,f"流程验证_{data['created_at'][:10].replace('-','')}")
            self.assertEqual(folder.parent.name,data['created_at'][:10])
            info=(folder/'上传信息.txt').read_text(encoding='utf-8')
            self.assertIn('💻 电脑 3840×2160',info); self.assertIn('，4K：',info); self.assertNotIn('AI 增强',info)
            self.assertTrue((self.records(folder)/'qa'/'detail-100pct.jpg').is_file())
            self.assertIn('去色带处理面积',(self.records(folder)/'quality-report.md').read_text(encoding='utf-8'))
            for record in data['wallpapers'].values():
                with Image.open(folder/record['file']) as im:
                    im.load(); self.assertEqual(im.size,tuple(record['output_pixels']))
                self.assertFalse(record['upscaled'])
                self.assertLessEqual(max(record['linear_scale']),1)
                self.assertEqual(record['source_pixels'],[5120,5120])
            for name in ['04-phone-specs.png','05-all-devices.png','06-lock-home-comparison.png']:
                with Image.open(folder/name) as im:self.assertEqual(im.size,(1080,1440))
            self.assertEqual(data['preview_image_generation_calls'],0)
            self.assert_cloud_delivery(folder,data)

    def test_same_title_same_day_gets_numbered_folder(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp); src=base/'master.png'; Image.new('RGB',(5120,5120),'teal').save(src)
            first=self.run_export(src,base/'out','--collection-type','phone-only')
            second=self.run_export(src,base/'out','--collection-type','phone-only')
            self.assertEqual(first.returncode,0,first.stderr); self.assertEqual(second.returncode,0,second.stderr)
            a,b=Path(first.stdout.strip()),Path(second.stdout.strip())
            day=a.name.split('_')[-1]
            self.assertEqual((a.name,b.name),(f'流程验证_{day}',f'流程验证-2_{day}'))
            self.assertNotEqual(self.manifest(a)['collection_id'],self.manifest(b)['collection_id'])

    def test_phone_only_exports_two_posters_and_phone_parameters(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp); src=base/'phone.png'
            Image.new('RGB',(2160,4784),'teal').save(src)
            result=self.run_export(src,base/'out','--collection-type','phone-only','--phone-size','2160','4784','--post-intro','秋湖木船','--post-tags','秋天 电脑壁纸 平板壁纸')
            self.assertEqual(result.returncode,0,result.stderr)
            folder=Path(result.stdout.strip())
            data=self.manifest(folder)
            self.assertEqual(set(data['wallpapers']),{'phone'})
            self.assertEqual(data['wallpapers']['phone']['output_pixels'],[2160,4784])
            self.assert_cloud_delivery(folder,data)
            self.assertEqual(set(p.name for p in folder.glob('*.png')),{'04-phone-specs.png','05-phone-preview.png'})
            self.assertFalse((folder/'06-lock-home-comparison.png').exists())
            # Phone-only poster 2 must match the established lock/home pair.
            wall=Image.open(folder/data['wallpapers']['phone']['file']).convert('RGB')
            _,_,expected=renderer.render_previews(dict(phone=wall,desktop=wall,tablet=wall),FONT,datetime.fromisoformat(data['created_at']))
            with Image.open(folder/'05-phone-preview.png') as actual:
                self.assertEqual(actual.tobytes(),expected.tobytes())
            copy=(folder/'上传信息.txt').read_text()
            self.assertTrue(copy.startswith('【壁纸标题】\n4K高清壁纸流程验证\n'))
            self.assertIn('📱 手机 2160×4784',copy)
            for unwanted in ('电脑','平板','一套三张'):
                self.assertNotIn(unwanted,copy)

    def test_upload_info_uses_agent_copy_and_actual_sizes(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp); src=base/'master.png'; Image.new('RGB',(5120,5120),'teal').save(src)
            result=self.run_export(src,base/'out','--post-intro','第一行介绍\n第二行介绍\n\n\n第二段','--post-tags','#情侣壁纸 可爱壁纸，手机壁纸','--post-use-case','和对象一人设一张')
            self.assertEqual(result.returncode,0,result.stderr)
            info=(Path(result.stdout.strip())/'上传信息.txt').read_text(encoding='utf-8')
            self.assertTrue(info.startswith('【壁纸标题】\n4K高清壁纸流程验证\n\n【正文】'))
            for unwanted in ('【标题】','商品上架标题'):
                self.assertNotIn(unwanted,info)
            for text in ['第一行介绍\n第二行介绍\n\n第二段\n\n✨','📲 平板 3840×2880\n\n和对象一人设一张\n喜欢的话点个❤️收藏']:
                self.assertIn(text,info)
            # Theme tags first, base tags appended once.
            self.assertIn('#情侣壁纸 #可爱壁纸 #手机壁纸 #电脑壁纸 #平板壁纸 #4K壁纸',info)
            self.assertNotIn('未提供 --post-intro',info)
            # Tests never reach Quark: the upload fails, is noted, and the export still succeeds.
            self.assertRegex(info,r"【网盘地址】\n状态：上传失败（没有安装夸克网盘技能）\n可稍后运行 python3 scripts/quark_upload.py '.+' 补传\n$")
            self.assertNotIn('发布前确认',info)

    def test_strict_failure_cleans_partial_output_preserves_existing(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);src=base/'master.png';Image.new('RGB',(3840,2160),'teal').save(src)
            dest=base/'out';dest.mkdir();sentinel=dest/'existing.txt';sentinel.write_text('keep')
            # Desktop passes; portrait fails after desktop has already been saved.
            result=self.run_export(src,dest)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('phone: source crop',result.stderr)
            self.assertEqual(list(dest.iterdir()),[sentinel])
            self.assertEqual(sentinel.read_text(),'keep')

    def test_undersized_master_rejected_without_optional_flag(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp); src=base/'small.png'; Image.new('RGB',(1672,941),'teal').save(src)
            result=self.run_export(src,base/'out')
            self.assertNotEqual(result.returncode,0)
            self.assertIn('desktop: source crop',result.stderr)
            self.assertEqual(list((base/'out').iterdir()),[])

    def test_strict_export_accepts_sufficient_crops(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);src=base/'large.png';Image.new('RGB',(5120,5120),'teal').save(src)
            result=self.run_export(src,base/'out','--require-source-resolution')
            self.assertEqual(result.returncode,0,result.stderr)
            data=self.manifest(Path(result.stdout.strip()))
            self.assertTrue(all(not r['upscaled'] for r in data['wallpapers'].values()))

    def test_seedvr2_default_reaches_every_crop_and_discloses_it(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp); land=base/'land.png'; port=base/'port.png'
            Image.new('RGB',(1672,941),'teal').save(land); Image.new('RGB',(941,1672),'teal').save(port)
            result=self.run_export(land,base/'out','--phone-master',str(port),'--ai-upscale',env=self.fake_seedvr2(base))
            self.assertEqual(result.returncode,0,result.stderr)
            folder=Path(result.stdout.strip()); data=self.manifest(folder)
            self.assertEqual(data['upscaler'],'seedvr2')
            for record in data['wallpapers'].values():
                self.assertFalse(record['upscaled'])
                self.assertEqual(record['ai_super_resolution']['backend'],'seedvr2')
                self.assertLessEqual(record['ai_super_resolution']['scale'],4)
            # Landscape must reach the tablet's 2880 height; portrait the phone's 3840 height.
            self.assertGreaterEqual(data['wallpapers']['tablet']['crop_pixels'][1],2880)
            self.assertGreaterEqual(data['wallpapers']['phone']['crop_pixels'][1],3840)
            # Always one pass, even for the landscape's ~3.06×.
            self.assertEqual(data['wallpapers']['desktop']['ai_super_resolution']['passes'],1)
            self.assertEqual(data['wallpapers']['phone']['ai_super_resolution']['passes'],1)
            self.assertIn('SeedVR2',(self.records(folder)/'quality-report.md').read_text(encoding='utf-8'))
            upload_text=(folder/'上传信息.txt').read_text(encoding='utf-8')
            self.assertIn('同系列，4K',upload_text)
            self.assertNotIn('AI 增强 4K',upload_text)

    def test_remacri_fallback_enlarges_small_masters_and_discloses_it(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp); land=base/'land.png'; port=base/'port.png'
            Image.new('RGB',(1672,941),'teal').save(land); Image.new('RGB',(941,1672),'teal').save(port)
            result=self.run_export(land,base/'out','--phone-master',str(port),'--ai-upscale','--upscaler','remacri',env=self.fake_upscaler(base))
            self.assertEqual(result.returncode,0,result.stderr)
            folder=Path(result.stdout.strip()); data=self.manifest(folder)
            self.assertTrue(data['ai_super_resolution_used'])
            for record in data['wallpapers'].values():
                self.assertFalse(record['upscaled'])
                self.assertEqual(record['ai_super_resolution']['scale'],4)
                self.assertEqual(record['ai_super_resolution']['model'],'remacri-4x')
                self.assertGreater(max(record['source_linear_scale']),1)
            self.assertEqual(data['wallpapers']['desktop']['source_pixels'],[1672,941])
            self.assertIn('remacri-4x',(self.records(folder)/'quality-report.md').read_text(encoding='utf-8'))

    def test_ai_upscale_skips_masters_that_already_fit(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);src=base/'large.png';Image.new('RGB',(5120,5120),'teal').save(src)
            env={**os.environ,'SEEDVR2_BIN':str(base/'missing-binary')}
            result=self.run_export(src,base/'out','--ai-upscale',env=env)
            self.assertEqual(result.returncode,0,result.stderr)
            data=self.manifest(Path(result.stdout.strip()))
            self.assertFalse(data['ai_super_resolution_used'])
            self.assertTrue(all(r['ai_super_resolution'] is None for r in data['wallpapers'].values()))

    def test_ai_upscale_still_rejects_masters_too_small_for_4x(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);src=base/'tiny.png';Image.new('RGB',(800,450),'teal').save(src)
            result=self.run_export(src,base/'out','--ai-upscale',env=self.fake_seedvr2(base))
            self.assertNotEqual(result.returncode,0)
            self.assertIn('AI super-resolution refused',result.stderr)
            self.assertFalse((base/'out').exists())

    def test_ai_upscale_missing_binary_creates_no_delivery_folder(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);src=base/'small.png';port=base/'port.png'
            Image.new('RGB',(1672,941),'teal').save(src);Image.new('RGB',(941,1672),'teal').save(port)
            env={**os.environ,'SEEDVR2_BIN':str(base/'missing-binary')}
            result=self.run_export(src,base/'out','--phone-master',str(port),'--ai-upscale',env=env)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('SeedVR2 runner missing',result.stderr)
            self.assertFalse((base/'out').exists())

    def test_preview_accepts_small_master_and_writes_one_image(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);src=base/'small.png';Image.new('RGB',(1672,941),'teal').save(src)
            result=subprocess.run([sys.executable,str(ROOT/'scripts/preview_master.py'),'--master',str(src),'--title','预览验证','--font',FONT,'--destination',str(base/'pv')],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(len(list((base/'pv').iterdir())),1)
            with Image.open(result.stdout.strip()) as im:self.assertEqual(im.size,(1920,1080))

    def test_export_removes_matching_previews_only_after_success(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);out=base/'out';pv=out/'_预览';pv.mkdir(parents=True)
            same=pv/'2026-10-09_流程验证_120000.jpg';renamed=pv/'2026-10-09_旧标题_120000.jpg';other=pv/'2026-10-09_别的主题_120000.jpg'
            for f in (same,renamed,other):Image.new('RGB',(8,8)).save(f)
            small=base/'small.png';Image.new('RGB',(1000,1000),'teal').save(small)
            self.assertNotEqual(self.run_export(small,out).returncode,0)
            self.assertTrue(same.exists())
            self.assertNotEqual(self.run_export(small,out,'--preview',str(base/'x.jpg')).returncode,0)
            src=base/'master.png';Image.new('RGB',(5120,5120),'teal').save(src)
            pending=self.run_export(src,out,'--preview',str(renamed))
            self.assertEqual(pending.returncode,0,pending.stderr)
            self.assertTrue(same.exists());self.assertTrue(renamed.exists())
            result=self.run_export(src,out,'--preview',str(renamed),'--no-quark-upload','--verified')
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertTrue(Path(result.stdout.strip()).is_dir())
            self.assertTrue(same.exists());self.assertTrue(renamed.exists());self.assertTrue(other.exists())
            pv.mkdir(parents=True,exist_ok=True);Image.new('RGB',(8,8)).save(same)
            self.assertEqual(self.run_export(src,out,'--no-quark-upload','--verified').returncode,0)
            self.assertTrue(pv.exists())

    def test_export_upload_and_cleanup_preserve_another_same_title_preview(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);work=base/'work';own=work/'set';own.mkdir(parents=True)
            source=own/'source.png';Image.new('RGB',(1024,2048),'teal').save(source)
            (own/'temporary.md').write_text('work')
            pending=work/'pending.png';Image.new('RGB',(8,8)).save(pending)
            out=base/'out';pv=out/'_预览';pv.mkdir(parents=True)
            selected=pv/'2026-11-02_流程验证_120000.jpg';other=pv/'2026-11-02_流程验证_130000.jpg'
            for p in [selected,other]:Image.new('RGB',(8,8)).save(p)
            cli=base/'fake.cjs';cli.write_text(FAKE_QUARK)
            env={**os.environ,'QUARK_DRIVE_CLI':str(cli),'WALLPAPER_WORK_ROOT':str(work),'PYTHONDONTWRITEBYTECODE':'1','FAKE_LOG':str(base/'calls'),'FAKE_STATE':str(base/'drive.json')}
            result=subprocess.run([sys.executable,str(ROOT/'scripts/export_collection.py'),'--master',str(source),'--title','流程验证','--post-intro','测试壁纸的主题介绍','--font',FONT,'--destination',str(out),'--records-dir',str(work/'records'),'--collection-type','phone-only','--phone-size','512','1024','--work-path',str(own),'--preview',str(selected)],capture_output=True,text=True,env=env)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertFalse(own.exists());self.assertFalse((work/'records').exists());self.assertFalse(selected.exists())
            self.assertTrue(other.exists());self.assertTrue(pending.exists())
            folder=Path(result.stdout.strip());self.assertIn('状态：上传成功',(folder/'上传信息.txt').read_text())
            self.assertEqual(len(list(folder.iterdir())),4)

    def test_render_failure_cleans_partial_output(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);src=base/'master.png';Image.new('RGB',(5120,5120),'teal').save(src)
            broken=base/'broken.ttf';broken.write_text('not a font')
            result=self.run_export(src,base/'out','--font',str(broken))
            self.assertNotEqual(result.returncode,0)
            self.assertEqual(list((base/'out').iterdir()),[])

    def test_missing_input_creates_no_delivery_folder(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);result=self.run_export(base/'missing.png',base/'out')
            self.assertNotEqual(result.returncode,0)
            self.assertFalse((base/'out').exists())

    def test_calendar_works_with_explicit_font_when_system_fonts_absent(self):
        with patch.object(Path,'is_file',lambda p: str(p)==FONT):
            image=renderer.icon('calendar',100,datetime(2026,10,8),FONT)
        self.assertEqual(image.size,(100,100))

    def test_mac_weekday_changes_with_date(self):
        wallpaper=Image.new('RGB',(1000,700),'teal')
        wed=renderer.dock_screen(wallpaper,(878,544),FONT,datetime(2026,10,7))
        thu=renderer.dock_screen(wallpaper,(878,544),FONT,datetime(2026,10,8))
        self.assertNotEqual(wed.crop((743,0,878,24)).tobytes(),thu.crop((743,0,878,24)).tobytes())

    def test_upright_phone_uses_replacement_wallpaper(self):
        images={k:Image.new('RGB',(600,900),(224,0,224)) for k in ['desktop','phone','tablet']}
        poster=renderer.render_previews(images,FONT,datetime(2026,10,7))[0]
        # Equal-height points across the upright screen retain current wallpaper.
        for xy in [(350,1000),(540,1000),(730,1000)]:
            self.assertEqual(poster.getpixel(xy),(224,0,224))

class QualityTests(unittest.TestCase):
    def test_deband_smooths_gradient_steps_and_keeps_texture(self):
        import numpy as np
        import image_quality as q
        rows=np.arange(400)[:,None]*np.ones((1,600))
        sky=np.floor(np.linspace(80,100,400))[:,None]*np.ones((1,600))  # 20 hard 1-level bands
        texture=np.random.default_rng(0).normal(128,30,(400,600))
        a=np.where(rows<200,sky,texture)
        im=Image.fromarray(np.clip(np.stack([a]*3,2),0,255).astype(np.uint8))
        out,_=q.finish(im,(1200,800))
        plain=im.resize((1200,800),Image.Resampling.LANCZOS)
        # Within each 1-level band the plain resize is constant, so its row means form a staircase; debanded rows climb smoothly.
        steps=lambda x:np.abs(np.diff(np.asarray(x.convert('L').crop((0,20,1200,380)),dtype=float).mean(axis=1)))
        self.assertGreater(steps(plain).max(),0.5)
        self.assertLess(steps(out).max(),0.35)
        bottom=lambda x:np.asarray(x.crop((0,420,1200,800)),dtype=float)
        self.assertLess(np.abs(bottom(out)-bottom(plain)).mean(),1.5)

# A stand-in for the Quark CLI that keeps the drive in a JSON file: {folder fid: [names]}; folder fids are paths.
FAKE_QUARK='''const a=process.argv.slice(2),fs=require('fs'),f=process.env.FAKE_STATE;
const st=fs.existsSync(f)?JSON.parse(fs.readFileSync(f)):{'0':['高清壁纸'],'0/高清壁纸':[]};
const out=d=>{fs.writeFileSync(f,JSON.stringify(st));console.log(JSON.stringify({code:0,msg:'成功',data:d,type:'result'}))};
fs.appendFileSync(process.env.FAKE_LOG,(a[0]==='upload'?a.slice(0,-2).map(x=>x.split('/').pop()).join(' '):a[0])+'\\n');
if(a[0]==='browse'){const rows=(st[a[2]]||[]).map(n=>({fid:a[2]+'/'+n,filename:n,category:(a[2]+'/'+n) in st?0:4,size:(a[2]+'/'+n) in st?0:1}));
  // Like the real CLI: the result previews 5 rows, the full list goes to a file in the working directory.
  const p=process.cwd()+'/browse-'+Date.now()+Math.random()+'.jsonl';fs.writeFileSync(p,rows.map(r=>JSON.stringify(r)).join('\\n'));
  out({file_list:rows.slice(0,5)});console.log(JSON.stringify({code:0,data:{file_path:p},type:'artifact'}))}
else if(a[0]==='create-folder'){const id=a[4]+'/'+a[2];if(!st[id]){st[id]=[];st[a[4]].push(a[2])}out({fid:id})}
else if(a[0]==='upload'&&process.env.FAIL_EXTRAS&&a.some(x=>x.endsWith('.png')))console.log(JSON.stringify({code:-204,msg:'网络超时',data:{},type:'result'}));
else if(a[0]==='upload'){st.text=st.text||{};a.slice(1,-2).forEach(x=>{const n=x.split('/').pop();st[a.at(-1)].push(n);if(n.endsWith('.txt'))st.text[a.at(-1)+'/'+n]=fs.readFileSync(x,'utf8')});out({})}
else if(a[0]==='share'){st.n=(st.n||0)+1;st.links=st.links||{};st.links['https://pan.quark.cn/s/link'+st.n]=a[1];out({share_url:'https://pan.quark.cn/s/link'+st.n})}
else if(a[0]==='share-detail'){const t=st.links[a[2]];out({token_info:{url_type:1,expired_type:1},files:[{filename:t.split('/').pop()}]})}
else if(a[0]==='download'){fs.mkdirSync('downloads',{recursive:true});const p=process.cwd()+'/downloads/'+a[2].split('/').pop();fs.writeFileSync(p,st.text[a[2]]);out({filePath:p})}
'''
TOP='0/高清壁纸/湖心教堂_20261015'

class QuarkUploadTests(unittest.TestCase):
    def test_dynamic_cloud_payload_zips_previews(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            package = folder/'实况壁纸_色彩统一版.pvt'; package.mkdir()
            for name in ('live.mov', 'live.jpg', 'metadata.plist'):
                (package/name).write_bytes(b'asset')
            for name in ('原视频.mp4', '静态壁纸_2160x4784.jpg', '上传信息.txt', '预览.png'):
                (folder/name).write_bytes(b'asset')
            for name in ('01-实况预览.pvt', '02-锁屏预览.pvt', '03-全屏预览.pvt'):
                (folder/name).mkdir()
                (folder/name/'live.mov').write_bytes(name.encode())
                (folder/name/'.DS_Store').write_bytes(b'finder')
            import live_photo
            live_photo.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=size=64x96:rate=10:duration=0.3',
                            '-c:v', 'libx264', str(folder/'原视频.mp4')])
            cid, files = quark_upload.wallpapers(folder)
            self.assertRegex(cid, r'^\d{8}-\d{6}-\d{3}$')
            self.assertEqual({p.name for p in files}, {package.with_suffix('.zip').name})
            # 预览不散放：三份预览打进 预览.zip，解压得到「预览」文件夹，与上传信息同层。
            self.assertEqual([p.name for p in quark_upload.extras(folder)], ['上传信息.txt', '预览.zip'])
            import zipfile
            with zipfile.ZipFile(folder/'预览.zip') as zipped:
                self.assertEqual(set(zipped.namelist()), {'预览/01-实况预览.pvt/live.mov', '预览/02-锁屏预览.pvt/live.mov', '预览/03-全屏预览.pvt/live.mov'})
                self.assertEqual(zipped.read('预览/02-锁屏预览.pvt/live.mov'), '02-锁屏预览.pvt'.encode())
            with zipfile.ZipFile(files[0]) as zipped:
                self.assertFalse([n for n in zipped.namelist() if '预览' in n or '生产视频' in n])
            with patch.object(live_photo, 'verify_colour_set'), patch.object(quark_upload, 'make_dir', side_effect=lambda parent, name: parent+'/'+name) as mkdir, patch.object(quark_upload, 'names', return_value=set()), patch.object(quark_upload, 'retire_changed', return_value=[]), patch.object(quark_upload, 'browse', return_value=[{'filename': package.with_suffix('.zip').name, 'fid': 'whole-zip'}]), patch.object(quark_upload, 'run', return_value={'share_url': 'https://pan.quark.cn/s/live'}) as run, patch.object(quark_upload, 'verify'):
                result = quark_upload.publish_into_upload_info(folder, '蓝鱼')
            self.assertEqual(result[0], upload_info.CLOUD_SUCCESS)
            self.assertEqual(mkdir.call_args_list[0].args, ('0', '动态高清壁纸'))
            self.assertEqual(mkdir.call_count, 2)
            self.assertEqual(result[1], '文件夹：动态高清壁纸/'+folder.resolve().name)
            uploads = [call.args for call in run.call_args_list if call.args[0] == 'upload']
            self.assertEqual(set(uploads[0][1:-2]), {str(p.resolve()) for p in files})
            self.assertEqual(set(uploads[1][1:-2]), {str((folder/name).resolve()) for name in ('上传信息.txt', '预览.zip')})
            shares = [call.args for call in run.call_args_list if call.args[0] == 'share']
            self.assertEqual(shares[0][1], 'whole-zip')

    def test_changed_cloud_file_is_retired_not_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            same = Path(tmp)/'上传信息.txt';same.write_bytes(b'same')
            changed = Path(tmp)/'预览.zip';changed.write_bytes(b'new previews')
            sized = Path(tmp)/'整套.zip';sized.write_bytes(b'NEW!')
            absent = Path(tmp)/'新文件.zip';absent.write_bytes(b'x')
            listing = [{'filename': '上传信息.txt', 'fid': 'info', 'size': 4}, {'filename': '预览.zip', 'fid': 'old-previews', 'size': 3},
                       {'filename': '整套.zip', 'fid': 'old-set', 'size': 4}]
            calls = []
            def run(*args, **kw):
                calls.append(args)
                return {'info': b'same', 'old-set': b'old!'}.get(args[2]) if args[0] == 'download' else {}
            quark_upload.NOTICE_TEXTS.clear()
            with patch.object(quark_upload, 'browse', return_value=listing), patch.object(quark_upload, 'run', side_effect=run), patch.object(quark_upload, 'make_dir', side_effect=lambda parent, name: parent+'/'+name):
                self.assertEqual(quark_upload.retire_changed('top', [same, changed, sized, absent], '作品'), ['预览.zip', '整套.zip'])
            moves = [c for c in calls if c[0] == 'move']
            self.assertEqual(len(moves), 1)
            self.assertEqual(moves[0][1:3], ('old-previews', 'old-set'))       # 大小不同或内容不同的才换下
            self.assertTrue(moves[0][-1].startswith('0/待删除/作品-'))
            self.assertIn('需要手动删除', quark_upload.NOTICE_TEXTS[-1])
            quark_upload.NOTICE_TEXTS.clear()

    def test_reupload_keeps_existing_share_intro_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = self.collection(Path(tmp))
            upload_info.set_cloud_address(folder/upload_info.FILENAME, [upload_info.CLOUD_SUCCESS, '文件夹：x', '认真起的名字｜4K高清壁纸（手机）：https://pan.quark.cn/s/abc'])
            with patch.object(quark_upload, 'child_dir', return_value='root'), patch.object(quark_upload, 'make_dir', side_effect=lambda parent, name: parent+'/'+name), patch.object(quark_upload, 'names', return_value={'20261015-161250-708', '20261015-161250-708_phone.jpg', '04-phone-specs.png', '05-phone-preview.png', '上传信息.txt'}), patch.object(quark_upload, 'run', return_value={}), patch.object(quark_upload, 'verify'):
                lines = quark_upload.publish_into_upload_info(folder, '文件夹推出来的名字')
            self.assertEqual(lines[2], '认真起的名字｜4K高清壁纸（手机）：https://pan.quark.cn/s/abc')

    def test_dynamic_payload_verifies_bytes_and_rejects_extra_preview(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp)/'静态.jpg';file.write_bytes(b'correct')
            listing = [{'filename': '静态.jpg', 'fid': 'image'}]
            with patch.object(quark_upload, 'browse', return_value=listing), patch.object(quark_upload, 'run', return_value=b'correct'):
                quark_upload.verify_live_payload('folder', [file])
            with patch.object(quark_upload, 'browse', return_value=listing), patch.object(quark_upload, 'run', return_value=b'wrong'):
                with self.assertRaisesRegex(RuntimeError, '网盘成品与本地不同'):
                    quark_upload.verify_live_payload('folder', [file])
            with patch.object(quark_upload, 'browse', return_value=listing+[{'filename': '预览.png', 'fid': 'extra'}]):
                with self.assertRaisesRegex(RuntimeError, '多余文件'):
                    quark_upload.verify_live_payload('folder', [file])

    def test_dynamic_title_has_explicit_wallpaper_type_and_static_stays_same(self):
        self.assertEqual(upload_info.wallpaper_title('立体蓝鱼', True, dynamic=True), '4K高清动态壁纸立体蓝鱼')
        self.assertEqual(upload_info.wallpaper_title('立体蓝鱼', True), '4K高清壁纸立体蓝鱼')
        self.assertEqual(upload_info.wallpaper_title('4K高清壁纸动态蓝鱼', True, dynamic=True), '4K高清动态壁纸蓝鱼')
        self.assertLessEqual(len(upload_info.wallpaper_title('极简白色墙壁蓝色立体卡通小鱼超长标题', True, dynamic=True)), 20)

    def collection(self,base,devices=('phone',)):
        folder=base/'湖心教堂_20261015';folder.mkdir()
        for d in devices:(folder/f'20261015-161250-708_{d}.jpg').write_bytes(b'jpg')
        for poster in ('04-phone-specs.png','05-phone-preview.png'):(folder/poster).write_bytes(b'png')
        (folder/upload_info.FILENAME).write_text(upload_info.build('湖心教堂',['介绍'],[''],{'phone':{'output_pixels':[2160,4784]}},False),encoding='utf-8')
        return folder

    def publish(self,base,folder,**env):
        cli=base/'fake.cjs';cli.write_text(FAKE_QUARK);(base/'calls').write_text('')
        with patch.object(quark_upload,'CLI',cli),patch.dict(os.environ,FAKE_LOG=str(base/'calls'),FAKE_STATE=str(base/'drive.json'),**env),patch.dict(quark_upload.CLI_ENV,FAKE_LOG=str(base/'calls'),FAKE_STATE=str(base/'drive.json'),**env):
            lines=quark_upload.publish_into_upload_info(folder,'湖心教堂')
        return lines,(base/'calls').read_text().split('\n')[:-1]

    def drive(self,base):
        return json.loads((base/'drive.json').read_text())

    def test_upload_shares_only_wallpaper_folder_inside_title_folder(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);folder=self.collection(base,('pc','phone','ipad'))
            _,calls=self.publish(base,folder)
            self.assertIn('upload 20261015-161250-708_ipad.jpg 20261015-161250-708_pc.jpg 20261015-161250-708_phone.jpg',calls)
            self.assertIn('upload 04-phone-specs.png 05-phone-preview.png 上传信息.txt',calls)
            self.assertEqual(calls.count('share'),1)
            # 高清壁纸/湖心教堂_20261015/ holds the posters and 上传信息; only its <id> folder is shared.
            drive=self.drive(base)
            self.assertEqual(sorted(drive[TOP]),['04-phone-specs.png','05-phone-preview.png','20261015-161250-708','上传信息.txt'])
            self.assertEqual(len(drive[TOP+'/20261015-161250-708']),3)
            info=(folder/upload_info.FILENAME).read_text(encoding='utf-8')
            self.assertTrue(info.endswith('【网盘地址】\n状态：上传成功\n文件夹：高清壁纸/湖心教堂_20261015/20261015-161250-708\n湖心教堂｜4K高清壁纸（电脑+平板+手机）：https://pan.quark.cn/s/link1\n'))
            self.assertEqual([p for p in folder.iterdir() if p.is_dir()],[])
            self.assertIn('share-detail',calls);self.assertIn('download',calls)
            self.assertEqual(self.drive(base)['text'][TOP+'/上传信息.txt'],info)
            self.assertEqual([p for p in (base/'cli').rglob('*') if p.is_file()],[])
            # A clean project has no share index; retry recovers the URL from delivered upload info.
            _,calls=self.publish(base,folder)
            self.assertFalse([c for c in calls if c=='share' or c.startswith('upload')])

    def test_folders_beyond_the_five_row_preview_are_found(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);folder=self.collection(base)
            (base/'drive.json').write_text(json.dumps({'0':['高清壁纸'],'0/高清壁纸':[f'其他_{i}' for i in range(8)]+['湖心教堂_20261015'],
                **{f'0/高清壁纸/其他_{i}':[] for i in range(8)},TOP:['20261015-161250-708'],TOP+'/20261015-161250-708':['20261015-161250-708_phone.jpg']}))
            upload_info.set_cloud_address(folder/upload_info.FILENAME,['状态：待核验','https://pan.quark.cn/s/old'])
            lines,calls=self.publish(base,folder)
            self.assertNotIn('share',calls)
            self.assertIn('https://pan.quark.cn/s/old',lines[2])

    def test_files_deleted_on_drive_are_uploaded_again(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);folder=self.collection(base)
            self.publish(base,folder)
            drive=self.drive(base);drive[TOP].remove('04-phone-specs.png');(base/'drive.json').write_text(json.dumps(drive))
            _,calls=self.publish(base,folder)
            self.assertEqual([c for c in calls if c=='share' or c.startswith('upload')],['upload 04-phone-specs.png'])
            # The whole title folder deleted: everything comes back, with a new link because the shared folder is new.
            drive=self.drive(base);drive['0/高清壁纸']=[];(base/'drive.json').write_text(json.dumps(drive))
            for k in [k for k in drive if k.startswith(TOP)]:del drive[k]
            (base/'drive.json').write_text(json.dumps(drive))
            lines,calls=self.publish(base,folder)
            self.assertEqual(calls.count('share'),1)
            self.assertEqual(lines[0],'状态：上传成功')
            self.assertIn('https://pan.quark.cn/s/link2',lines[2])
            self.assertIn('link2',(folder/upload_info.FILENAME).read_text(encoding='utf-8'))
            self.assertEqual(len(self.drive(base)[TOP]),4)

    def test_extra_wallpaper_on_drive_fails_verification(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);folder=self.collection(base)
            self.publish(base,folder)
            drive=self.drive(base);drive[TOP+'/20261015-161250-708'].append('unexpected.jpg')
            (base/'drive.json').write_text(json.dumps(drive))
            lines,_=self.publish(base,folder)
            self.assertIn('核对未通过',lines[0]);self.assertIn('多余文件',lines[0])

    def test_outdated_cloud_upload_info_fails_the_check(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);folder=self.collection(base)
            self.publish(base,folder)
            # Only the shared <id> folder deleted: new link, but Quark still holds the old 上传信息.txt.
            drive=self.drive(base);drive[TOP].remove('20261015-161250-708');del drive[TOP+'/20261015-161250-708']
            (base/'drive.json').write_text(json.dumps(drive))
            lines,_=self.publish(base,folder)
            self.assertEqual(lines[0],'状态：已上传，但核对未通过（网盘里的上传信息和本地不一致，请在网盘里删除它后运行补传）')
            self.assertIn('link2',lines[2])

    def test_poster_upload_failure_keeps_link_and_retries_only_posters(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);folder=self.collection(base)
            lines,_=self.publish(base,folder,FAIL_EXTRAS='1')
            self.assertEqual(lines[0],'状态：壁纸已上传并分享，参数图、对比图和上传信息上传失败（网络超时）')
            self.assertIn('https://pan.quark.cn/s/link1',lines[2])
            lines,calls=self.publish(base,folder)
            self.assertEqual(lines[0],'状态：上传成功')
            self.assertNotIn('share',calls)
            self.assertIn('upload 04-phone-specs.png 05-phone-preview.png 上传信息.txt',calls)

    def test_failure_is_written_without_raising(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);folder=self.collection(base);(folder/upload_info.FILENAME).unlink()
            with patch.object(quark_upload,'CLI',base/'missing.cjs'):
                lines=quark_upload.publish_into_upload_info(folder,'湖心教堂')
            self.assertEqual(lines[0],'状态：上传失败（没有安装夸克网盘技能）')
            # A set without 上传信息.txt gets one holding just the status.
            self.assertTrue((folder/upload_info.FILENAME).read_text(encoding='utf-8').startswith('【网盘地址】\n状态：上传失败'))
            self.assertFalse((base/'log.tsv').exists())

class CloudDeliveryTests(unittest.TestCase):
    def test_wallpaper_names_and_cloud_folder(self):
        self.assertEqual(cloud_delivery.wallpaper_file('20261015-161250-708','desktop'),'20261015-161250-708_pc.jpg')
        info=cloud_delivery.delivery_info('20261015-161250-708',{'phone':{}})
        self.assertEqual(info['folder'],'高清壁纸/20261015-161250-708')
        self.assertEqual(info['files'],{'phone':'20261015-161250-708_phone.jpg'})

    def test_collection_id_cannot_escape_upload_directory(self):
        with self.assertRaises(ValueError):
            cloud_delivery.delivery_info('../outside',{'phone':{}})


if __name__=='__main__':unittest.main()
