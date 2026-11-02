"""Export six-image wallpaper collection with source-resolution audit and QA. No network calls; optional local AI super-resolution."""
import argparse
import json
import math
import re
import shutil
import sys
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageFilter

sys.dont_write_bytecode = True

from render_previews import render_previews
import ai_upscale
import image_quality
import upload_info
import cloud_delivery
import quark_upload
import cleanup_workfiles

PREVIEW_SIZE = (1080, 1440)
# Production records stay in the project so the delivered collection folder holds only deliverables.
RECORDS_DIR = Path(__file__).resolve().parent.parent/'output'/'records'


def find_cjk_font(explicit=None):
    candidates=[explicit,os.environ.get('WALLPAPER_FONT'),'/System/Library/Fonts/STHeiti Medium.ttc','/System/Library/Fonts/STHeiti Light.ttc','/System/Library/Fonts/PingFang.ttc','C:/Windows/Fonts/msyh.ttc','/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc','/usr/share/fonts/truetype/wqy/wqy-microhei.ttc']
    return next((str(p) for p in candidates if p and Path(p).is_file()),None)


def center_crop_box(src,size):
    ratio=size[0]/size[1]
    cw,ch=(src.height*ratio,src.height) if src.width/src.height>ratio else (src.width,src.width/ratio)
    return (round((src.width-cw)/2),round((src.height-ch)/2),round((src.width+cw)/2),round((src.height+ch)/2))


def crop_fits(src,size):
    box=center_crop_box(src,size)
    return box[2]-box[0]>=size[0] and box[3]-box[1]>=size[1]


def min_master_size(src,sizes):
    # Smallest enlargement of src whose center crops all reach their targets.
    scale=max(max(w/(b[2]-b[0]),h/(b[3]-b[1])) for w,h in sizes for b in [center_crop_box(src,(w,h))])
    return (math.ceil(src.width*scale),math.ceil(src.height*scale))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ['master', 'title']:
        ap.add_argument('--'+name, required=True)
    ap.add_argument('--destination',default=str(Path.home()/'Desktop'/'壁纸作品'))
    ap.add_argument('--records-dir',default=str(RECORDS_DIR),help='Where manifest.json, quality-report.md and qa/ go, one <collection_id> folder each')
    ap.add_argument('--timezone',default='Asia/Shanghai')
    ap.add_argument('--font',help='Path to a Chinese-capable TTF/OTF/TTC font')
    ap.add_argument('--phone-master')
    ap.add_argument('--tablet-master',help='Optional locked tablet crop; keeps desktop processing independent')
    ap.add_argument('--collection-type',choices=['phone-only','all-devices'],default='all-devices')
    ap.add_argument('--phone-size',type=int,nargs=2,default=[2160,3840],metavar=('WIDTH','HEIGHT'),help='Actual phone export dimensions; retain the approved screen aspect ratio')
    ap.add_argument('--cover-headline',help='Two lines separated by a newline')
    ap.add_argument('--cover-subtitle')
    ap.add_argument('--require-source-resolution',action='store_true',help='Compatibility flag: source-resolution checks are always required')
    ap.add_argument('--collection-id',help='Preserve an existing collection ID when re-rendering')
    ap.add_argument('--ai-upscale',action='store_true',help='Enlarge undersized masters with local AI super-resolution before strict export; disclosed in manifest')
    ap.add_argument('--upscaler',choices=ai_upscale.BACKENDS,default='seedvr2',help='seedvr2 (default, diffusion, best detail) or remacri (fast Real-ESRGAN fallback)')
    ap.add_argument('--no-deband',action='store_true',help='Skip flat-area debanding and dither; plain Lanczos resize')
    ap.add_argument('--post-intro',help='Theme intro lines for the post body, one per line')
    ap.add_argument('--post-use-case',help='Optional use-case line placed just above the closing line, e.g. a couple-wallpaper line')
    ap.add_argument('--preview',action='append',default=[],help='Approval preview image tracked for cleanup after verified delivery (repeatable); same-title previews are tracked automatically')
    ap.add_argument('--work-path',action='append',default=[],help='Exact per-collection work file/directory under output; repeat for all revisions and temporary documents')
    ap.add_argument('--verified',action='store_true',help='Compatibility flag; verified cloud delivery always cleans production data')
    ap.add_argument('--keep-previews',action='store_true',help=argparse.SUPPRESS)
    ap.add_argument('--no-quark-upload',action='store_true',help='Skip uploading the <collection_id>/ folder to Quark Drive /高清壁纸 and sharing it')
    ap.add_argument('--post-tags',help='Theme hashtags, space or comma separated; base wallpaper tags are added')
    args = ap.parse_args()
    if args.keep_previews:
        ap.error('--keep-previews is no longer supported: previews are removed after local export')
    destination=Path(args.destination).resolve()
    if destination == cleanup_workfiles.ROOT.resolve() or destination.is_relative_to(cleanup_workfiles.ROOT.resolve()):
        ap.error('Final destination must be outside project output')
    if min(args.phone_size) <= 0:
        ap.error('--phone-size dimensions must be positive')
    if args.collection_id:
        try:
            cloud_delivery.validate_id(args.collection_id)
        except ValueError as error:
            ap.error(str(error))
    preview_dir=(Path(args.destination)/'_预览').resolve()
    for raw in args.preview:
        if Path(raw).resolve().parent!=preview_dir and not Path(raw).resolve().is_relative_to(cleanup_workfiles.ROOT.resolve()):
            ap.error(f'--preview must be a file inside output or {preview_dir}: {raw}')
    cleanup_workfiles.checked_paths(args.work_path)
    font=find_cjk_font(args.font)
    if not font:
        ap.error('Chinese font missing: pass --font /path/to/CJK-font.ttf or set WALLPAPER_FONT.')
    # Validate all inputs before creating a delivery directory.
    paths = {k: Path(v) for k, v in vars(args).items() if k in ['master','phone_master','tablet_master'] and v}
    assets = {}
    for k, path in paths.items():
        with Image.open(path) as raw:
            assets[k] = ImageOps.exif_transpose(raw).convert('RGB')
    specs = [('desktop',(3840,2160),'master'),('phone',tuple(args.phone_size),'phone_master' if 'phone_master' in assets else 'master'),('tablet',(3840,2880),'tablet_master' if 'tablet_master' in assets else 'master')]
    if args.collection_type == 'phone-only':
        specs = [s for s in specs if s[0] == 'phone']
    assets = {k:im for k,im in assets.items() if k in {s[2] for s in specs}}
    source_sizes = {k: im.size for k, im in assets.items()}
    ai_info = {}
    if args.ai_upscale:
        # Only masters with an undersized crop are enlarged; interpolation upscaling stays forbidden.
        for k in assets:
            sizes=[size for _,size,key in specs if key==k]
            if not all(crop_fits(assets[k],size) for size in sizes):
                assets[k],ai_info[k] = ai_upscale.upscale(assets[k],min_master_size(assets[k],sizes),args.upscaler)
    stamp = datetime.now(ZoneInfo(args.timezone))
    safe = re.sub(r'[^\w\-\u4e00-\u9fff]', '-', args.title).strip('-')[:45] or 'wallpaper'
    collection_id=args.collection_id or stamp.strftime('%Y%m%d-%H%M%S-%f')[:-3]
    # One folder per day so a day's collections are grouped and countable.
    # <title>_<date>; a repeated title on the same day becomes <title>-2_<date>.
    day = Path(args.destination) / f'{stamp:%Y-%m-%d}'
    folder = day / f'{safe}_{stamp:%Y%m%d}'
    n = 2
    while folder.exists():
        folder = day / f'{safe}-{n}_{stamp:%Y%m%d}'
        n += 1
    folder.mkdir(parents=True, exist_ok=False)
    records_dir = Path(args.records_dir) / collection_id
    records_existed = records_dir.exists()
    records = {}
    wallpapers = {}
    try:
        for name,size,key in specs:
            i={'desktop':1,'phone':2,'tablet':3}[name]
            src=assets[key]
            box=center_crop_box(src,size)
            crop=src.crop(box)
            if crop.width<size[0] or crop.height<size[1]:
                raise ValueError(f'{name}: source crop {crop.size} below target {size}; strict export stopped')
            if args.no_deband:
                result,finishing=crop.resize(size,Image.Resampling.LANCZOS),None
            else:
                result,finishing=image_quality.finish(crop,size,seed=i)
            filename=cloud_delivery.wallpaper_file(collection_id,name)
            result.save(folder/filename,quality=96,subsampling=0)
            with Image.open(folder/filename) as actual:
                wallpapers[name]=actual.convert('RGB')
            ai=ai_info.get(key)
            factor=ai['output_pixels'][0]/ai['input_pixels'][0] if ai else 1
            records[name]={'file':filename,'source_pixels':source_sizes[key],'crop_box':box,'output_pixels':size,'upscaled':crop.width<size[0] or crop.height<size[1], 'crop_pixels':crop.size, 'linear_scale':[round(size[0]/crop.width,4),round(size[1]/crop.height,4)], 'ai_super_resolution':ai, 'source_linear_scale':[round(size[0]*factor/crop.width,4),round(size[1]*factor/crop.height,4)], 'resize_method':(f"{ai['model']} {ai['scale']}x local AI super-resolution, then " if ai else '')+('float Lanczos to export size' if ai else 'float Lanczos; no generative super-resolution')+('' if args.no_deband else ', flat-area deband + dither'), 'finishing':finishing, 'qa':image_quality.measure(wallpapers[name]), 'source_resolution_check':'AI super-resolution; detail is model-inferred, not native' if ai else 'insufficient' if crop.width<size[0] or crop.height<size[1] else 'sufficient dimensions; native detail not verified'}

        (records_dir/'qa').mkdir(parents=True,exist_ok=True)
        image_quality.detail_sheet(wallpapers).save(records_dir/'qa'/'detail-100pct.jpg',quality=95)
        im,devices_preview,comparison_preview=render_previews(wallpapers,font,stamp,args.collection_type)
        from render_specs import TEMPLATE_VERSION
        im.save(folder/'04-phone-specs.png')
        preview_names=['04-phone-specs.png','05-phone-preview.png' if args.collection_type=='phone-only' else '05-all-devices.png']
        devices_preview.save(folder/preview_names[1])
        if comparison_preview is not None:
            comparison_preview.save(folder/'06-lock-home-comparison.png')
            preview_names.append('06-lock-home-comparison.png')
        manifest={'title':args.title,'collection_id':collection_id,'collection_folder':str(folder.resolve()),'created_at':stamp.isoformat(),'wallpapers':records,'preview_pixels':PREVIEW_SIZE,'preview_aspect_ratio':'3:4','preview_resize':'fixed local layers; aspect-preserving wallpaper fit; identical phone screen crop','previews':'Local layered device templates and illustrative system UI; screens use final exported wallpaper files','preview_image_generation_calls':0,'template_version':'local-v6-seedvr2-qa','resolution_policy':'mandatory per-device crop dimensions; interpolation upscaling forbidden; disclosed local AI super-resolution allowed with --ai-upscale','ai_super_resolution_used':bool(ai_info),'upscaler':args.upscaler if ai_info else None,'native_detail_verified':False,'cover_generated':False,'quality_note':'Pixel dimensions do not prove native detail. Source dimensions may already reflect upstream upscaling. AI super-resolution detail is model-inferred. No native-4K claim.'}
        # Keep a scoped deletion plan until final visual QA and cloud verification pass.
        work_paths=set(args.work_path)
        work_paths.update(str(p.resolve()) for p in paths.values() if p.resolve().is_relative_to(cleanup_workfiles.ROOT.resolve()))
        if not args.keep_previews:
            work_paths.update(args.preview)
            pattern=re.compile(rf'\d{{4}}-\d{{2}}-\d{{2}}_{re.escape(safe)}_\d{{6}}\.jpg')
            work_paths.update(str(p.resolve()) for p in preview_dir.glob('*.jpg') if pattern.fullmatch(p.name))
        manifest.update(collection_type=args.collection_type,publishing_images=preview_names,template_version=TEMPLATE_VERSION,
                        work_paths=sorted(work_paths),local_only=args.no_quark_upload)
        lines=['# 分辨率与画质检查','', '| 版本 | 原始母图像素 | AI 超分 | 裁切像素 | 导出像素 | 相对原图放大倍率 | 判定 |','|---|---|---|---|---|---|---|']
        for key,r in records.items():
            ai=r['ai_super_resolution']
            verdict='AI 超分版，细节为模型推测，非原生4K' if ai else '插值放大，非原生4K验收' if r['upscaled'] else '输入像素足够，原生细节未验证'
            lines.append(f"| {key} | {r['source_pixels'][0]} × {r['source_pixels'][1]} | {ai['model']+' '+str(ai['scale'])+'×' if ai else '无'} | {r['crop_pixels'][0]} × {r['crop_pixels'][1]} | {r['output_pixels'][0]} × {r['output_pixels'][1]} | {max(r['source_linear_scale']):.2f} | {verdict} |")
        lines += ['','## 自动质检（100% 像素）','','| 版本 | 清晰度(拉普拉斯方差) | 暗部死黑 | 高光溢出 | 去色带处理面积 |','|---|---|---|---|---|']
        for key,r in records.items():
            m=r['qa']; deband=f"{r['finishing']['debanded_area']:.0%}" if r['finishing'] else '未处理'
            lines.append(f"| {key} | {m['sharpness']} | {m['clipped_shadows']:.2%} | {m['clipped_highlights']:.2%} | {deband} |")
        lines += ['','死黑/溢出超过1%需目视检查。清晰度只适合同一主题前后对比，不是绝对分数。色带没有可靠的自动指标，请在 qa/detail-100pct.jpg 的“flattest”抽查块里目视确认（每张壁纸取细节最多、最平坦和中心三块，100%原尺寸）。']
        lines += ['', f'{len(preview_names)} 张效果图为1080 × 1440的小红书展示图，本来就不是4K壁纸。', 'Lanczos仅插值，不恢复缺失的真实细节。源图即使像素足够，也可能曾被放大，不能只凭尺寸声称原生4K。']
        used=', '.join(sorted({a['model'] for a in ai_info.values()}))
        lines.append(f'本套使用了本地 AI 超分（{used}）：细节由模型推测补出，分辨率达标，但不是原生拍摄/生成的4K细节。交付前请按100%比例目视检查 qa/detail-100pct.jpg。' if ai_info else '本流程没有执行生成式超分辨率。放大版不能作为原生4K画质通过验收。')
        (records_dir/'quality-report.md').write_text('\n'.join(lines),encoding='utf-8')
        (folder/upload_info.FILENAME).write_text(upload_info.build(args.title,upload_info.paragraphs(args.post_intro),[args.post_tags or ''],records,bool(ai_info),upload_info.split_lines(args.post_use_case)),encoding='utf-8')
        for r in records.values():
            with Image.open(folder/r['file']) as check:
                check.load()
                assert check.size==tuple(r['output_pixels'])
        assert {p.name for p in folder.iterdir() if p.name!='.DS_Store'}=={*preview_names,upload_info.FILENAME,*(r['file'] for r in records.values())}
        for name in preview_names:
            with Image.open(folder/name) as check:
                check.load()
                assert check.size==PREVIEW_SIZE
        # On Quark Drive the wallpapers go into 高清壁纸/<collection_id>/.
        manifest['cloud_delivery']=cloud_delivery.delivery_info(collection_id,records)
        (records_dir/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    except Exception:
        # Only remove the new incomplete directories made by this invocation.
        shutil.rmtree(folder)
        if not records_existed and records_dir.exists():
            shutil.rmtree(records_dir)
        if not any(day.iterdir()):
            day.rmdir()
        raise
    # Only a complete, verified cloud delivery finishes the workflow.
    if args.no_quark_upload:
        cloud=['状态：未上传（导出时用了 --no-quark-upload）']
        upload_info.set_cloud_address(folder/upload_info.FILENAME,cloud)
    else:
        cloud=quark_upload.publish_into_upload_info(folder,args.title)
    print('网盘: '+' | '.join(cloud),file=sys.stderr)
    if cloud[0]=='状态：上传成功':
        for p in cleanup_workfiles.finalize(records_dir/'manifest.json',records_root=args.records_dir):
            print(f'Cleaned: {p}',file=sys.stderr)
    else:
        print('流程未完成：保留本套临时数据，上传核验成功后自动清理。',file=sys.stderr)
    print(str(folder))


if __name__=='__main__':
    main()
