"""Upload a collection to Quark Drive and share only its wallpaper folder.

Quark layout (the <collection_id> folder exists only there; locally the wallpapers sit in the collection folder):

    高清壁纸/<title>_<date>/
        <collection_id>/<collection_id>_pc.jpg ...    ← the only shared folder
        04-phone-specs.png, 05-*.png, 06-*.png, 上传信息.txt

上传信息.txt gets 【网盘地址】 (status, shared folder, short intro + link) before it is uploaded.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import upload_info

CLI = Path(os.environ.get('QUARK_DRIVE_CLI', Path.home()/'.claude'/'skills'/'quarkclouddrive'/'scripts'/'quark-drive.cjs'))
TARGET = '高清壁纸'
# <collection_id>\t<share url> per shared set; Quark Drive itself is checked for what still needs uploading.
LOG = Path(__file__).resolve().parent.parent/'output'/'records'/'quark-uploaded.tsv'
WALLPAPER = re.compile(r'(\d{8}-\d{6}-\d{3})_(pc|phone|ipad)\.jpg')
# 1 = public link, 2 = private link with an extraction code; --expired-type 1 = never expires.
URL_TYPE = '1'
DEVICES = [('pc', '电脑'), ('ipad', '平板'), ('phone', '手机')]


# The CLI writes full listings into its working directory; keep them out of the collection folders.
WORKDIR = LOG.parent/'quark-cli'

# The CLI keeps a separate login per agent it detects from the environment; always present as Claude Code
# so runs from Codex reuse the one authorization in claudecode/config.json.
CLI_ENV = {k: v for k, v in os.environ.items() if not k.startswith('CODEX_') and k != 'AI_AGENT'}
CLI_ENV['CLAUDECODE'] = '1'


def run(*args, listing=False):
    if not CLI.is_file():
        raise RuntimeError('没有安装夸克网盘技能')
    WORKDIR.mkdir(parents=True, exist_ok=True)
    out = subprocess.run(['node', str(CLI), *args], capture_output=True, text=True, timeout=1800, cwd=WORKDIR, env=CLI_ENV)
    lines = [json.loads(l) for l in out.stdout.splitlines() if l.startswith('{')]
    if listing:
        # The result line previews only 5 entries; the complete list is the artifact file.
        artifact = next((l for l in lines if l.get('type') == 'artifact'), None)
        if not artifact:
            # Small listings (e.g. an empty folder) may come without one; the preview is then complete.
            data = next((l.get('data') or {} for l in lines if l.get('type') == 'result' and l.get('code') == 0), {})
            if 'file_list' in data and data.get('total', 0) <= len(data['file_list']):
                return data['file_list']
            raise RuntimeError('夸克网盘工具没有返回完整文件列表')
        path = Path(artifact['data']['file_path'])
        rows = [json.loads(x) for x in path.read_text(encoding='utf-8').splitlines() if x.strip()]
        path.unlink()
        return rows
    result = next((l for l in reversed(lines) if l.get('type') == 'result'), None)
    if not result:
        last = next((l.strip() for l in reversed((out.stderr or out.stdout).splitlines()) if l.strip()), '无输出')
        raise RuntimeError(f'夸克网盘工具没有返回结果：{last[:120]}')
    if result.get('code') != 0:
        raise RuntimeError(result.get('msg') or f"错误码 {result.get('code')}")
    return result['data']


def child_dir(parent_fid, name):
    found = [f for f in browse(parent_fid)
             if f.get('filename') == name and f.get('category') == 0 and not f.get('size')]
    if len(found) != 1:
        raise RuntimeError(f'网盘里找到 {len(found)} 个「{name}」文件夹，应为 1 个')
    return found[0]['fid']


def make_dir(parent_fid, name):
    # create-folder returns the existing folder when it is already there, so a retry never makes a second one.
    return run('create-folder', '--dir-path', name, '--parent-fid', parent_fid)['fid']


def wallpapers(collection):
    """Return (collection_id, [wallpaper files]) found directly in a collection folder."""
    files = sorted(p for p in Path(collection).iterdir() if WALLPAPER.fullmatch(p.name))
    ids = {WALLPAPER.fullmatch(p.name)[1] for p in files}
    if len(ids) != 1:
        raise ValueError(f'{Path(collection).name} 里没有找到唯一编号的壁纸')
    return ids.pop(), files


def extras(collection):
    """Posters and 上传信息.txt: everything in the collection folder except the wallpapers."""
    return sorted(p for p in Path(collection).iterdir()
                  if p.is_file() and not p.name.startswith('.') and not WALLPAPER.fullmatch(p.name))


def intro(title, files):
    devices = {WALLPAPER.fullmatch(p.name)[2] for p in files}
    return f"{title}｜4K高清壁纸（{'+'.join(name for key, name in DEVICES if key in devices)}）"


def records():
    """<collection_id> -> share URL from earlier runs."""
    if not LOG.is_file():
        return {}
    rows = [line.split('\t') for line in LOG.read_text(encoding='utf-8').splitlines() if '\t' in line]
    return {row[0]: row[1] for row in rows}


def save(cid, url):
    rows = {**records(), cid: url}
    LOG.parent.mkdir(parents=True, exist_ok=True)
    LOG.write_text(''.join(f'{k}\t{v}\n' for k, v in rows.items()), encoding='utf-8')


def browse(fid):
    try:
        return run('browse', '--parent-fid', fid, '--all', listing=True)
    except RuntimeError:
        # The full listing is occasionally missing; one retry has been enough.
        return run('browse', '--parent-fid', fid, '--all', listing=True)


def names(fid):
    return {f['filename'] for f in browse(fid)}


def verify(collection, top, cid, url):
    """Raise unless Quark Drive matches the local collection and the link shares exactly the <id> folder."""
    cloud = {f['filename']: f for f in browse(top)}
    _, files = wallpapers(collection)
    missing = [p.name for p in extras(collection) if p.name not in cloud]
    if cid not in cloud:
        missing.append(cid)
    else:
        have = names(cloud[cid]['fid'])
        missing += [p.name for p in files if p.name not in have]
    if missing:
        raise RuntimeError(f"网盘缺少 {'、'.join(missing)}")
    if len(cloud) != len(extras(collection)) + 1:
        raise RuntimeError(f"网盘作品文件夹里有多余文件：{'、'.join(sorted(set(cloud) - {cid, *(p.name for p in extras(collection))}))}")
    detail = run('share-detail', '--url', url.split()[0])
    token = detail['token_info']
    if str(token['url_type']) != URL_TYPE or str(token['expired_type']) != '1':
        raise RuntimeError('分享链接不是公开永久链接')
    if [f.get('filename') for f in detail['files']] != [cid]:
        raise RuntimeError('分享链接没有只指向编号文件夹')
    got = Path(run('download', '--fid', cloud[upload_info.FILENAME]['fid'], '--overwrite')['filePath'])
    same = got.read_bytes() == (Path(collection)/upload_info.FILENAME).read_bytes()
    got.unlink()
    if not same:
        # Quark cannot overwrite a file, so an outdated copy has to be deleted by hand first.
        raise RuntimeError('网盘里的上传信息和本地不一致，请在网盘里删除它后运行补传')


def publish_into_upload_info(collection, title):
    """Make Quark Drive match the local collection, uploading only what is missing there.

    Never raises: a failed step is recorded in 上传信息.txt so the rest of the pipeline continues.
    """
    collection = Path(collection).resolve()
    info = collection/upload_info.FILENAME
    retry = f"可稍后运行 python3 scripts/quark_upload.py '{collection}' 补传"
    try:
        cid, files = wallpapers(collection)
        top = make_dir(child_dir('0', TARGET), collection.name)
        top_names = names(top)
        # A missing <id> folder means a new folder, so any earlier link no longer shows these wallpapers.
        fresh = cid not in top_names
        fid = make_dir(top, cid)
        have = set() if fresh else names(fid)
        missing = [p for p in files if p.name not in have]
        if missing:
            run('upload', *map(str, missing), '--parent-fid', fid)
        url = None if fresh else records().get(cid)
        if not fresh and not url and info.is_file():
            urls = re.findall(r'https://pan\.quark\.cn/s/[A-Za-z0-9]+', info.read_text(encoding='utf-8'))
            url = urls[-1] if urls else None
        if not url:
            # Pass both explicitly: the service's own default was a private link expiring in 7 days.
            share = run('share', fid, '--title', cid, '--url-type', URL_TYPE, '--expired-type', '1')
            url = share['share_url'] + (f"  提取码：{share['passcode']}" if share.get('passcode') else '')
            save(cid, url)
    except Exception as error:
        lines = [f"状态：上传失败（{' '.join(str(error).split())}）", retry]
        upload_info.set_cloud_address(info, lines)
        return lines
    lines = ['状态：上传成功', f'文件夹：{TARGET}/{collection.name}/{cid}', f'{intro(title, files)}：{url}']
    # Written before uploading so the copy on Quark Drive carries the link too.
    upload_info.set_cloud_address(info, lines)
    try:
        missing = [p for p in extras(collection) if p.name not in top_names]
        if missing:
            run('upload', *map(str, missing), '--parent-fid', top)
    except Exception as error:
        lines = [f"状态：壁纸已上传并分享，参数图、对比图和上传信息上传失败（{' '.join(str(error).split())}）", *lines[1:], retry]
        upload_info.set_cloud_address(info, lines)
        return lines
    try:
        verify(collection, top, cid, url)
    except Exception as error:
        # The cloud copy keeps the success text; only the local file records the failed check.
        lines = [f"状态：已上传，但核对未通过（{' '.join(str(error).split())}）", *lines[1:], retry]
        upload_info.set_cloud_address(info, lines)
    return lines


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('collections', nargs='+', help='Collection folders <date>/<title>_<date>/')
    args = ap.parse_args()
    for c in args.collections:
        # Folder names are <title>_<date> or <title>-2_<date>.
        title = re.sub(r'(-\d+)?_\d{8}$', '', Path(c).resolve().name)
        lines=publish_into_upload_info(c, title)
        print(f'{Path(c).name}: ' + ' | '.join(lines))
        if lines[0]=='状态：上传成功':
            from cleanup_workfiles import ROOT, finalize, clean_project_output
            cid,_=wallpapers(c)
            manifest=ROOT/'records'/cid/'manifest.json'
            if manifest.is_file():
                finalize(manifest)
            else:
                clean_project_output(c)
