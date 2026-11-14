"""Generate the motion clip for a Live Photo from an approved still with the Wan API (image-to-video, first frame = the still).

The clip lands in Desktop/壁纸作品/_图生视频/ next to a .json with the task id, prompt and parameters; hand the .mp4 to
scripts/live_photo.py. One run creates one paid task. If polling is interrupted, do not create it again: the task keeps
running on the server for 24 h, so fetch it with --task-id.

    export DASHSCOPE_API_KEY=...        (once, e.g. in ~/.zshrc)
    python scripts/generate_video.py 定稿.jpg --prompt '固定镜头，背景不动。她揉了揉眼睛，放下手，睁眼看向镜头'
    python scripts/generate_video.py --task-id <id>         # resume: wait for and download an existing task
"""
import argparse
import base64
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from PIL import Image, ImageOps

API = 'https://cn-beijing.maas.qianwenaiapi.com/api/v1'
# Resolutions each model offers. wan2.6-i2v-flash is the default (user, 2026-11-14: 0.75 yuan for 3 s at 1080P, about
# 30% of wan3.0-video); it has no 480P and takes the first frame as input.img_url instead of input.media.
# wan3.0-video-prime is the faster, dearer wan3.0 variant, worth using only on free quota.
MODELS = {'wan3.0-video': ('480P', '720P', '1080P'), 'wan3.0-video-prime': ('480P', '720P', '1080P'),
          'wan2.6-i2v-flash': ('720P', '1080P')}
MODEL = 'wan2.6-i2v-flash'
DURATION = 3  # seconds; fixed (user, 2026-11-14) - clips are billed per second
# The Live Photo is 1080x1920, so a larger first frame only makes the request bigger.
SHORT_SIDE = {'480P': 480, '720P': 720, '1080P': 1080}
POLL_SECONDS = 15  # the interval the API reference recommends; a clip usually takes 1-5 minutes
ENDED = {'SUCCEEDED', 'FAILED', 'CANCELED', 'UNKNOWN'}


def first_frame(image, resolution):
    """The still as a JPEG data URI, no larger than the output resolution (the API rejects alpha channels)."""
    with Image.open(image) as raw:
        im = ImageOps.exif_transpose(raw).convert('RGB')
    scale = SHORT_SIDE[resolution]/min(im.size)
    if scale < 1:
        im = im.resize((round(im.width*scale), round(im.height*scale)), Image.Resampling.LANCZOS)
    data = io.BytesIO()
    im.save(data, 'JPEG', quality=95)
    return 'data:image/jpeg;base64,' + base64.b64encode(data.getvalue()).decode()


def payload(image, prompt, resolution, duration, seed=None, model=MODEL):
    # No visible "AI生成" label, ever (user, 2026-11-14: the wallpapers are for personal use, not for sale).
    parameters = {'resolution': resolution, 'duration': duration, 'audio': False, 'watermark': False}
    frame = first_frame(image, resolution)
    if model.startswith('wan3.0'):
        parameters['ratio'] = 'adaptive'
        source = {'media': [{'type': 'first_frame', 'url': frame}]}
    else:
        parameters['prompt_extend'] = False  # the platform's rewrite changed the character's expression (2026-11-14)
        source = {'img_url': frame}
    if seed is not None:
        parameters['seed'] = seed
    return {'model': model, 'input': {'prompt': prompt, **source}, 'parameters': parameters}


def call(url, key, body=None):
    headers = {'Authorization': f'Bearer {key}'}
    if body is not None:
        headers.update({'Content-Type': 'application/json', 'X-DashScope-Async': 'enable'})
    request = urllib.request.Request(url, json.dumps(body).encode() if body is not None else None, headers)
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise RuntimeError(f'Wan API {error.code}: {error.read().decode(errors="replace")[:800]}') from None


def create(key, body):
    reply = call(f'{API}/services/aigc/video-generation/video-synthesis', key, body)
    task = (reply.get('output') or {}).get('task_id')
    if not task:
        raise RuntimeError(f'Wan API returned no task id: {json.dumps(reply, ensure_ascii=False)[:800]}')
    return task


def wait(key, task, timeout, sleep=time.sleep):
    deadline = time.monotonic() + timeout
    while True:
        reply = call(f'{API}/tasks/{task}', key)
        output = reply.get('output') or {}
        status = output.get('task_status')
        if status == 'SUCCEEDED' and output.get('video_url'):
            return output['video_url'], reply.get('usage')
        if status in ENDED:
            reason = output.get('message') or reply.get('message') or output.get('code') or reply.get('code') or ''
            raise RuntimeError(f'task {task} ended as {status}: {reason}')
        if time.monotonic() >= deadline:
            raise TimeoutError(f'task {task} is still {status} after {timeout}s; it keeps running - '
                               f'fetch it later with --task-id {task}')
        print(f'{status} ...', file=sys.stderr, flush=True)
        sleep(POLL_SECONDS)


def download(url, out):
    part = out.with_suffix('.part')
    with urllib.request.urlopen(url, timeout=300) as response, open(part, 'wb') as file:
        while chunk := response.read(1 << 20):
            file.write(chunk)
    part.replace(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('image', nargs='?', help='Approved still; becomes the first frame')
    ap.add_argument('--prompt', help='The motion: one complete action that ENDS on the pose to rest on, camera fixed')
    ap.add_argument('--model', choices=list(MODELS), default=MODEL)
    ap.add_argument('--resolution', choices=list(SHORT_SIDE), default='1080P',
                    help='1080P matches the Live Photo; on the default model a lower-resolution trial saves too little')
    ap.add_argument('--seed', type=int)
    ap.add_argument('--task-id', help='Fetch an existing task instead of creating (and paying for) a new one')
    ap.add_argument('--timeout', type=int, default=900, help='Seconds to wait for the task')
    ap.add_argument('--destination', default=str(Path.home()/'Desktop'/'壁纸作品'/'_图生视频'))
    a = ap.parse_args()
    key = os.environ.get('DASHSCOPE_API_KEY')
    if not key:
        ap.error('DASHSCOPE_API_KEY is not set')
    dest = Path(a.destination)
    if a.task_id:
        task = a.task_id
        known = [p for p in dest.glob('*.json') if json.loads(p.read_text(encoding='utf-8')).get('task_id') == task]
        record = known[0] if known else dest/f'{datetime.now():%Y-%m-%d_%H%M%S}_{task[:8]}.json'
        info = json.loads(record.read_text(encoding='utf-8')) if known else {'task_id': task}
    else:
        if not a.image or not a.prompt:
            ap.error('image and --prompt are required (or --task-id)')
        if not Path(a.image).is_file():
            ap.error(f'image not found: {a.image}')
        if a.resolution not in MODELS[a.model]:
            ap.error(f'{a.model} offers {"/".join(MODELS[a.model])}, not {a.resolution}')
        body = payload(a.image, a.prompt, a.resolution, DURATION, a.seed, a.model)
        task = create(key, body)
        record = dest/f'{datetime.now():%Y-%m-%d_%H%M%S}_{Path(a.image).stem[:40]}.json'
        info = {'task_id': task, 'model': a.model, 'image': str(Path(a.image).resolve()), 'prompt': a.prompt,
                'parameters': body['parameters']}
    # The record is written before waiting, so an interrupted run can always be resumed with --task-id.
    dest.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'task {task}', file=sys.stderr, flush=True)
    url, usage = wait(key, task, a.timeout)
    out = record.with_suffix('.mp4')
    download(url, out)  # the URL expires after 24 h
    info.update({'usage': usage, 'video': out.name})
    record.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding='utf-8')
    print(out)


if __name__ == '__main__':
    main()
