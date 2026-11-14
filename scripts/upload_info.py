"""Xiaohongshu upload copy for an exported collection: wallpaper title, body and hashtags in the approved template.

The wallpaper title uses 4K高清壁纸 followed directly by visual style and subject, at most 20 characters. Titles contain only Han characters, ASCII letters and digits. Device support belongs in the body. The agent writes the theme-specific parts (intro lines, theme tags). Sizes, the 4K wording and the fixed
structure come from the export itself, so the copy never claims more than the manifest records.
"""
import re

FILENAME = '上传信息.txt'
BASE_TAGS = ['手机壁纸', '电脑壁纸', '平板壁纸', '4K壁纸']
DEVICES = [('desktop', '💻 电脑'), ('phone', '📱 手机'), ('tablet', '📲 平板')]
CLOSING = '喜欢的话点个❤️收藏，下次更新不迷路～'


def split_lines(text):
    return [line.strip() for line in (text or '').replace('\\n', '\n').splitlines() if line.strip()]


def paragraphs(text):
    # Like split_lines, but keeps single empty lines between paragraphs.
    out = []
    for line in (text or '').replace('\\n', '\n').splitlines():
        line = line.strip()
        if line or (out and out[-1]):
            out.append(line)
    return out[:-1] if out and not out[-1] else out


def clean_tags(text):
    tags = [t.lstrip('#') for t in re.split(r'[\s,，、]+', text or '') if t.lstrip('#')]
    return list(dict.fromkeys(tags))


def wallpaper_title(title, phone_only, dynamic=False):
    """Format the agent-selected visual-style title; device type only affects the body."""
    prefix = '4K高清动态壁纸' if dynamic else '4K高清壁纸'
    theme = re.sub(r'[^A-Za-z0-9\u3400-\u4dbf\u4e00-\u9fff]', '', title)
    for known in ('4K高清动态壁纸', '4K高清壁纸'):
        if theme.startswith(known):
            theme = theme[len(known):]
            break
    if dynamic:
        theme = theme.removeprefix('动态壁纸').removeprefix('动态')
    return prefix + theme[:20-len(prefix)]


def build(title, intro, tags, records, ai_used, use_case=()):
    """Return the upload file text. records: manifest wallpaper records keyed desktop/phone/tablet."""
    label = '，4K'
    phone_only = set(records) == {'phone'}
    body = [*intro, '', f'✨ 手机壁纸{label}：' if phone_only else f'✨ 一套三张，同系列{label}：']
    body += [f"{name} {records[key]['output_pixels'][0]}×{records[key]['output_pixels'][1]}" for key, name in DEVICES if key in records]
    body += ['', *use_case, CLOSING]
    base_tags = ['手机壁纸', '4K壁纸'] if phone_only else BASE_TAGS
    theme_tags = clean_tags(' '.join(tags))
    if phone_only:
        theme_tags = [t for t in theme_tags if t not in ('电脑壁纸','平板壁纸')]
    hashtags = ' '.join('#'+t for t in dict.fromkeys([*theme_tags, *base_tags]))
    text = '\n'.join(body)+'\n\n'+hashtags
    out = ['【壁纸标题】', wallpaper_title(title, phone_only), '', '【正文】（整段复制）', text]
    return '\n'.join(out)+'\n'


CLOUD_HEADER = '【网盘地址】'
CLOUD_SUCCESS = '状态：上传成功'


def set_cloud_address(path, lines):
    """Write or replace the 【网盘地址】 section (upload status, folder, link) at the end of the upload file."""
    text = path.read_text(encoding='utf-8') if path.is_file() else ''
    if CLOUD_HEADER in text:
        head, rest = text.split(CLOUD_HEADER, 1)
        # The section runs to the next 【...】 header or the end of the file.
        nxt = re.search(r'^【', rest, re.M)
        text = head + (rest[nxt.start():] if nxt else '')
    text = text.rstrip('\n')
    path.write_text((text + '\n\n' if text else '') + CLOUD_HEADER + '\n' + '\n'.join(lines) + '\n', encoding='utf-8')
