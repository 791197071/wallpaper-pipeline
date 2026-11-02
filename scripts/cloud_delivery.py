"""Name final wallpapers; on Quark Drive they go into 高清壁纸/<title>_<date>/<collection_id>/."""
import re

DEVICE_NAMES = {'phone': 'phone', 'desktop': 'pc', 'tablet': 'ipad'}


def validate_id(collection_id):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,100}', collection_id):
        raise ValueError('Collection ID must be a safe ASCII filename (letters, numbers, _ or -)')


def wallpaper_file(collection_id, device):
    """Final wallpaper file name, kept directly in the collection folder: <id>_<device>.jpg."""
    validate_id(collection_id)
    return f'{collection_id}_{DEVICE_NAMES[device]}.jpg'


def delivery_info(collection_id, wallpapers):
    validate_id(collection_id)
    if set(wallpapers) not in ({'phone'}, set(DEVICE_NAMES)):
        raise ValueError('Cloud delivery requires phone-only or PC + iPad + phone')
    return {'folder': f'高清壁纸/{collection_id}',
            'files': {key: wallpaper_file(collection_id, key) for key in wallpapers}}
