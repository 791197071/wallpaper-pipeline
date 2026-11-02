"""Refresh publishing posters from exported wallpapers without altering wallpaper bytes or IDs."""
from pathlib import Path
from datetime import datetime
import hashlib,json,shutil
from PIL import Image
from export_collection import find_cjk_font
from render_previews import render_previews
from render_specs import add_parameter_details,TEMPLATE_VERSION

def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def rerender(manifest_path):
    path=Path(manifest_path);m=json.loads(path.read_text());folder=Path(m['collection_folder']);font=find_cjk_font();stamp=datetime.fromisoformat(m['created_at'])
    wallpaper_paths={k:folder/r['file'] for k,r in m['wallpapers'].items()};before={k:digest(p) for k,p in wallpaper_paths.items()};info_before=digest(folder/'上传信息.txt')
    walls={k:Image.open(p).convert('RGB') for k,p in wallpaper_paths.items()}
    first,second,third=render_previews(walls,font,stamp,m['collection_type']);first=add_parameter_details(first,m['title'],m['collection_id'],m['wallpapers'],font,stamp)
    images={'04-phone-specs.png':first,'05-phone-preview.png' if m['collection_type']=='phone-only' else '05-all-devices.png':second}
    if third is not None:images['06-lock-home-comparison.png']=third
    backup=path.parent/'previous-posters'/m.get('template_version','previous')/datetime.now().strftime('%Y%m%d-%H%M%S-%f');backup.mkdir(parents=True,exist_ok=True);changes=[]
    for name,image in images.items():
        dst=folder/name;old_hash=digest(dst)
        if not (backup/name).exists():shutil.copy2(dst,backup/name)
        assert image.size==(1080,1440);image.save(dst)
        with Image.open(dst) as check:check.load();assert check.size==(1080,1440)
        if digest(dst)!=old_hash:changes.append(name)
    assert before=={k:digest(p) for k,p in wallpaper_paths.items()};assert info_before==digest(folder/'上传信息.txt')
    record={'template_version':TEMPLATE_VERSION,'old_template':m.get('template_version'),'collection_id':m['collection_id'],'title':m['title'],'changed_posters':changes,'wallpaper_sha256':before,'wallpapers_unchanged':True,'upload_info_unchanged':True,'backup':str(backup),'visual_qa':'pending'}
    (path.parent/'poster-refresh.json').write_text(json.dumps(record,ensure_ascii=False,indent=2));m['template_version']=TEMPLATE_VERSION;m['parameter_poster']='Unboxed dark 33px parameter headings with fine dividers, proportional floating phone, translucent mist-white 4K badge';m['preview_image_generation_calls']=0;path.write_text(json.dumps(m,ensure_ascii=False,indent=2))
    return record

if __name__=='__main__':
    import argparse
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('manifests',nargs='+');args=ap.parse_args()
    for p in args.manifests:print(json.dumps(rerender(p),ensure_ascii=False))
