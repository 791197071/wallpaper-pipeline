"""Upload a collection to Quark Drive and share only its wallpaper folder.

Quark layout (the <collection_id> folder exists only there; locally the wallpapers sit in the collection folder):

    高清壁纸/<title>_<date>/
        <collection_id>/<collection_id>_pc.jpg ...    ← the only shared folder
        04-phone-specs.png, 05-*.png, 06-*.png, 上传信息.txt

动态作品使用并列的动态高清壁纸总目录，外层只放整套ZIP、预览.zip（三份动态预览）和上传信息；只分享包含PVT、MP4、JPEG的整套ZIP。

上传信息.txt gets 【网盘地址】 (status, shared folder, short intro + link) before it is uploaded.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path

import upload_info

CLI = Path(os.environ.get('QUARK_DRIVE_CLI', Path.home()/'.claude'/'skills'/'quarkclouddrive'/'scripts'/'quark-drive.cjs'))
TARGET = '高清壁纸'
DYNAMIC_TARGET = '动态高清壁纸'
RETIRED = '待删除'  # 网盘根目录：被换下的旧文件，等用户手动删（工具不能删除或覆盖）
NOTICE_TEXTS = []
WALLPAPER = re.compile(r'(\d{8}-\d{6}-\d{3})_(pc|phone|ipad)\.jpg')
# 1 = public link, 2 = private link with an extraction code; --expired-type 1 = never expires.
URL_TYPE = '1'
DEVICES = [('pc', '电脑'), ('ipad', '平板'), ('phone', '手机')]


# The CLI keeps a separate login per agent it detects from the environment; always present as Claude Code
# so runs from Codex reuse the one authorization in claudecode/config.json.
CLI_ENV = {k: v for k, v in os.environ.items() if not k.startswith('CODEX_') and k != 'AI_AGENT'}
CLI_ENV['CLAUDECODE'] = '1'


def run(*args, listing=False, download=False):
    # Listings and downloaded verification copies never survive a CLI invocation.
    with tempfile.TemporaryDirectory(prefix='wallpaper-quark-') as workdir:
        return _run(args, listing, download, workdir)


def _run(args, listing, download, workdir):
    if not CLI.is_file():
        raise RuntimeError('没有安装夸克网盘技能')
    context = []
    for env, flag in [('QUARK_SESSION_INPUT', '--session-input'), ('QUARK_SESSION_ID', '--session-id')]:
        if os.environ.get(env):
            context.extend([flag, os.environ[env]])
    out = subprocess.run(['node', str(CLI), *args, *context], capture_output=True, text=True, timeout=1800, cwd=workdir, env=CLI_ENV)
    lines = [json.loads(l) for l in out.stdout.splitlines() if l.startswith('{')]
    result = next((l for l in reversed(lines) if l.get('type') == 'result'), None)
    notice = ((result or {}).get('notice') or {}).get('text')
    if notice and notice not in NOTICE_TEXTS:
        NOTICE_TEXTS.append(notice)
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
    if not result:
        last = next((l.strip() for l in reversed((out.stderr or out.stdout).splitlines()) if l.strip()), '无输出')
        raise RuntimeError(f'夸克网盘工具没有返回结果：{last[:120]}')
    if result.get('code') != 0:
        raise RuntimeError(result.get('msg') or f"错误码 {result.get('code')}")
    return Path(result['data']['filePath']).read_bytes() if download else result['data']


def child_dir(parent_fid, name):
    found = [f for f in browse(parent_fid)
             if f.get('filename') == name and f.get('category') == 0 and not f.get('size')]
    if len(found) != 1:
        raise RuntimeError(f'网盘里找到 {len(found)} 个「{name}」文件夹，应为 1 个')
    return found[0]['fid']


def make_dir(parent_fid, name):
    # create-folder returns the existing folder when it is already there, so a retry never makes a second one.
    return run('create-folder', '--dir-path', name, '--parent-fid', parent_fid)['fid']



def live_package(collection):
    from live_photo import primary_live_package
    return primary_live_package(collection)


def wallpapers(collection):
    """Return (collection_id, [wallpaper files]) found directly in a collection folder."""
    package = live_package(collection)
    if package:
        from live_set import archive_live_collection, write_production_video
        # 发布/补传只补齐缺失的本地生产视频；已有的不重做，免得覆盖手工处理过的版本（2026-11-15 去卡顿版）
        if not (Path(collection)/'生产视频.mp4').exists():
            write_production_video(collection)
        files = [archive_live_collection(collection)]
        if any(not p.exists() for p in files):
            raise ValueError('动态作品缺少实况包、原视频或静态壁纸')
        stamp = datetime.fromtimestamp((package/'live.mov').stat().st_mtime, ZoneInfo('Asia/Shanghai'))
        return stamp.strftime('%Y%m%d-%H%M%S-')+f'{stamp.microsecond//1000:03d}', files
    files = sorted(p for p in Path(collection).iterdir() if WALLPAPER.fullmatch(p.name))
    ids = {WALLPAPER.fullmatch(p.name)[1] for p in files}
    if len(ids) != 1:
        raise ValueError(f'{Path(collection).name} 里没有找到唯一编号的壁纸')
    return ids.pop(), files


def extras(collection):
    """Posters and 上传信息.txt: everything in the collection folder except the wallpapers."""
    if live_package(collection):
        from live_set import archive_previews
        previews = archive_previews(collection)
        return [Path(collection)/upload_info.FILENAME, *([previews] if previews else [])]
    return sorted(p for p in Path(collection).iterdir()
                  if p.is_file() and not p.name.startswith('.') and not WALLPAPER.fullmatch(p.name))


def intro(title, files):
    if any(p.suffix in ('.pvt', '.zip') for p in files):
        return f'{title}｜4K高清动态壁纸（实况+视频+静态）'
    devices = {WALLPAPER.fullmatch(p.name)[2] for p in files}
    return f"{title}｜4K高清壁纸（{'+'.join(name for key, name in DEVICES if key in devices)}）"


def browse(fid):
    try:
        return run('browse', '--parent-fid', fid, '--all', listing=True)
    except RuntimeError:
        # The full listing is occasionally missing; one retry has been enough.
        return run('browse', '--parent-fid', fid, '--all', listing=True)


def names(fid):
    return {f['filename'] for f in browse(fid)}


def retire_changed(top, paths, label):
    """夸克不能覆盖同名文件：网盘里与本地内容不同的旧文件移到根目录「待删除/<作品>-<时间>」，返回被换下的文件名。"""
    cloud = {row['filename']: row for row in browse(top)}
    stale = []
    for path in paths:
        row = cloud.get(path.name)
        if not row or not path.is_file():
            continue
        if row.get('size') == path.stat().st_size and run('download', '--fid', row['fid'], '--overwrite', download=True) == path.read_bytes():
            continue
        stale.append(row)
    if stale:
        stamp = datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y%m%d-%H%M%S')
        run('move', *(row['fid'] for row in stale), '--target-fid', make_dir(make_dir('0', RETIRED), f'{label}-{stamp}'))
        names_text = '、'.join(row['filename'] for row in stale)
        NOTICE_TEXTS.append(f'网盘里旧的 {names_text} 已移到「{RETIRED}/{label}-{stamp}」，需要手动删除')
    return [row['filename'] for row in stale]


def verify(collection, top, cid, url):
    """核对网盘成品及分享范围：静态编号目录，动态作品目录。"""
    cloud = {f['filename']: f for f in browse(top)}
    _, files = wallpapers(collection)
    if live_package(collection):
        verify_live_payload(top, [*files, *extras(collection)])
        detail = run('share-detail', '--url', url.split()[0])
        token = detail['token_info']
        if str(token['url_type']) != URL_TYPE or str(token['expired_type']) != '1':
            raise RuntimeError('分享链接不是公开永久链接')
        if [f.get('filename') for f in detail['files']] != [files[0].name]:
            raise RuntimeError('动态分享链接没有只指向整套ZIP')
        return
    missing = [p.name for p in extras(collection) if p.name not in cloud]
    if cid not in cloud:
        missing.append(cid)
    else:
        have = names(cloud[cid]['fid'])
        missing += [p.name for p in files if p.name not in have]
        unexpected = have - {p.name for p in files}
        if unexpected:
            raise RuntimeError(f'网盘壁纸文件夹里有多余文件：{"、".join(sorted(unexpected))}')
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
    got = run('download', '--fid', cloud[upload_info.FILENAME]['fid'], '--overwrite', download=True)
    same = got == (Path(collection)/upload_info.FILENAME).read_bytes()
    if not same:
        # Quark cannot overwrite a file, so an outdated copy has to be deleted by hand first.
        raise RuntimeError('网盘里的上传信息和本地不一致，请在网盘里删除它后运行补传')



def verify_live_payload(fid, local_paths):
    """动态作品目录与本地应上传的文件逐一对应；逐文件下载核对字节，多余或缺少都拒绝。"""
    cloud = {p['filename']: p for p in browse(fid)}
    if set(cloud) != {p.name for p in local_paths}:
        raise RuntimeError('动态分享目录包含多余文件或缺少成品')
    for path in local_paths:
        item = cloud[path.name]
        if path.is_dir():
            verify_live_payload(item['fid'], list(path.iterdir()))
        else:
            got = run('download', '--fid', item['fid'], '--overwrite', download=True)
            if hashlib.sha256(got).digest() != hashlib.sha256(path.read_bytes()).digest():
                raise RuntimeError(f'网盘成品与本地不同：{path.name}')


def publish_into_upload_info(collection, title):
    """Make Quark Drive match the local collection, uploading only what is missing there.

    Never raises: a failed step is recorded in 上传信息.txt so the rest of the pipeline continues.
    """
    collection = Path(collection).resolve()
    info = collection/upload_info.FILENAME
    retry = f"可稍后运行 python3 scripts/quark_upload.py '{collection}' 补传"
    try:
        cid, files = wallpapers(collection)
        target = DYNAMIC_TARGET if live_package(collection) else TARGET
        if live_package(collection):
            from live_photo import verify_colour_set
            from live_set import STILL_NAME, VIDEO_NAME
            verify_colour_set(collection, STILL_NAME, VIDEO_NAME)
        root = make_dir('0', target) if target == DYNAMIC_TARGET else child_dir('0', target)
        top = make_dir(root, collection.name)
        # 静态作品缺少编号目录时重建分享；动态作品直接分享作品这一层。
        dynamic = live_package(collection) is not None
        replaced = retire_changed(top, files, collection.name) if dynamic else []
        top_names = names(top)
        fresh = False if dynamic else cid not in top_names
        fid = top if dynamic else make_dir(top, cid)
        have = top_names if dynamic else set() if fresh else names(fid)
        missing = [p for p in files if p.name not in have]
        if missing:
            run('upload', *map(str, missing), '--parent-fid', fid)
        share_fid = (next(r['fid'] for r in browse(top) if r['filename'] == files[0].name)
                     if dynamic else fid)
        url = None
        if not fresh and not replaced and info.is_file():  # 换过整套ZIP时旧链接指向旧文件，重新分享
            urls = re.findall(r'https://pan\.quark\.cn/s/[A-Za-z0-9]+', info.read_text(encoding='utf-8'))
            url = urls[-1] if urls else None
            if dynamic and url:
                try:
                    detail = run('share-detail', '--url', url.split()[0])
                    if [f.get('filename') for f in detail.get('files', [])] != [files[0].name]:
                        url = None
                except RuntimeError:
                    url = None
        if not url:
            # Pass both explicitly: the service's own default was a private link expiring in 7 days.
            share = run('share', share_fid, '--title', files[0].name if dynamic else cid, '--url-type', URL_TYPE, '--expired-type', '1')
            url = share['share_url'] + (f"  提取码：{share['passcode']}" if share.get('passcode') else '')
    except Exception as error:
        lines = [f"状态：上传失败（{' '.join(str(error).split())}）", retry]
        upload_info.set_cloud_address(info, lines)
        return lines
    cloud_path = f'{target}/{collection.name}' + ('' if dynamic else f'/{cid}')
    # 补传时标题只能从文件夹名推出来；上传信息里已有同一链接的介绍行就原样保留，不用文件夹名覆盖。
    kept = re.search(r'^.+：'+re.escape(url)+r'$', info.read_text(encoding='utf-8'), re.M) if info.is_file() else None
    lines = [upload_info.CLOUD_SUCCESS, f'文件夹：{cloud_path}', kept.group(0) if kept else f'{intro(title, files)}：{url}']
    # Written before uploading so the copy on Quark Drive carries the link too.
    upload_info.set_cloud_address(info, lines)
    try:
        outer = extras(collection)
        if dynamic and retire_changed(top, outer, collection.name):
            top_names = names(top)
        missing = [p for p in outer if p.name not in top_names]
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


def publish(collection, title, records_root=None):
    """The shared export/retry/batch entry point: verify upload, then finish this set."""
    lines = publish_into_upload_info(collection, title)
    if lines[0] == upload_info.CLOUD_SUCCESS:
        from cleanup_workfiles import finish_collection
        finish_collection(collection, records_root)
    return lines


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('collections', nargs='+', help='Collection folders <date>/<title>_<date>/')
    args = ap.parse_args()
    for c in args.collections:
        title = re.sub(r'(-\d+)?_\d{8}$', '', Path(c).resolve().name)
        print(f'{Path(c).name}: ' + ' | '.join(publish(c, title)))
    for notice in NOTICE_TEXTS:
        print('\n'+notice)
