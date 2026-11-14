"""generate_video.py offline: request shape, task outcomes and resuming, with the Wan API mocked."""
import base64
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
import generate_video as gv


class Reply(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def replies(*items):
    """urlopen stand-in: returns the items in order (dict -> JSON body, bytes -> raw body) and records the requests."""
    queue, seen = list(items), []

    def urlopen(request, timeout=None):
        seen.append(request)
        item = queue.pop(0)
        return Reply(item if isinstance(item, bytes) else json.dumps(item).encode())
    return urlopen, seen


class GenerateVideoTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)
        self.image = self.dir/'定稿.png'
        Image.new('RGBA', (2160, 4784), (200, 120, 80, 128)).save(self.image)

    def run_main(self, *argv, urlopen):
        with patch.object(sys, 'argv', ['generate_video.py', *argv, '--destination', str(self.dir/'out')]), \
             patch.dict('os.environ', {'DASHSCOPE_API_KEY': 'test-key'}), \
             patch('urllib.request.urlopen', urlopen), patch('time.sleep', lambda s: None), \
             patch('builtins.print'):
            gv.main()

    def test_payload_sends_a_downscaled_opaque_first_frame(self):
        body = gv.payload(self.image, '揉眼睛', '1080P', 5, model='wan3.0-video')
        self.assertEqual(body['model'], 'wan3.0-video')
        self.assertEqual(body['parameters'], {'resolution': '1080P', 'ratio': 'adaptive', 'duration': 5,
                                              'audio': False, 'watermark': False})
        media, = body['input']['media']
        self.assertEqual(media['type'], 'first_frame')
        head, data = media['url'].split(',', 1)
        self.assertEqual(head, 'data:image/jpeg;base64')
        frame = Image.open(io.BytesIO(base64.b64decode(data)))
        self.assertEqual((frame.size, frame.mode), ((1080, 2392), 'RGB'))

    def test_older_model_takes_the_first_frame_as_img_url(self):
        body = gv.payload(self.image, '揉眼睛', '720P', 3, model='wan2.6-i2v-flash')
        self.assertEqual(body['model'], 'wan2.6-i2v-flash')
        self.assertEqual(body['parameters'], {'resolution': '720P', 'duration': 3, 'audio': False, 'watermark': False,
                                              'prompt_extend': False})
        self.assertTrue(body['input']['img_url'].startswith('data:image/jpeg;base64,'))
        self.assertNotIn('media', body['input'])

    def test_resolution_the_model_lacks_creates_no_task(self):
        urlopen, seen = replies()
        with self.assertRaises(SystemExit), patch('sys.stderr', io.StringIO()):
            self.run_main(str(self.image), '--prompt', 'x', '--resolution', '480P', urlopen=urlopen)
        self.assertEqual(seen, [])

    def test_default_run_is_three_seconds_on_the_cheap_model(self):
        urlopen, seen = replies({'output': {'task_id': 't', 'task_status': 'PENDING'}},
                                {'output': {'task_status': 'SUCCEEDED', 'video_url': 'https://x/v.mp4'}}, b'mp4')
        self.run_main(str(self.image), '--prompt', 'x', urlopen=urlopen)
        body = json.loads(seen[0].data)
        self.assertEqual((body['model'], body['parameters']['duration'], body['parameters']['resolution']),
                         ('wan2.6-i2v-flash', 3, '1080P'))

    def test_duration_cannot_be_changed_from_the_command_line(self):
        urlopen, seen = replies()
        with self.assertRaises(SystemExit), patch('sys.stderr', io.StringIO()):
            self.run_main(str(self.image), '--prompt', 'x', '--duration', '10', urlopen=urlopen)
        self.assertEqual(seen, [])

    def test_no_model_is_ever_asked_for_a_visible_watermark(self):
        for model in gv.MODELS:
            self.assertIs(gv.payload(self.image, 'x', '1080P', 3, model=model)['parameters']['watermark'], False)
        urlopen, seen = replies()
        with self.assertRaises(SystemExit), patch('sys.stderr', io.StringIO()):
            self.run_main(str(self.image), '--prompt', 'x', '--watermark', urlopen=urlopen)
        self.assertEqual(seen, [])

    def test_small_still_is_not_enlarged(self):
        Image.new('RGB', (600, 1200)).save(self.image)
        data = gv.payload(self.image, 'x', '1080P', 5)['input']['img_url'].split(',', 1)[1]
        self.assertEqual(Image.open(io.BytesIO(base64.b64decode(data))).size, (600, 1200))

    def test_creates_waits_downloads_and_records(self):
        urlopen, seen = replies({'output': {'task_id': 'task-1234', 'task_status': 'PENDING'}},
                                {'output': {'task_status': 'RUNNING'}},
                                {'output': {'task_status': 'SUCCEEDED', 'video_url': 'https://cdn.example/v.mp4'},
                                 'usage': {'duration': 5.0}},
                                b'mp4-bytes')
        self.run_main(str(self.image), '--prompt', '揉眼睛', urlopen=urlopen)
        create, poll = seen[0], seen[1]
        self.assertTrue(create.full_url.endswith('/services/aigc/video-generation/video-synthesis'))
        self.assertEqual(create.get_header('X-dashscope-async'), 'enable')
        self.assertEqual(create.get_header('Authorization'), 'Bearer test-key')
        self.assertTrue(poll.full_url.endswith('/tasks/task-1234'))
        self.assertEqual(poll.get_method(), 'GET')
        video, = (self.dir/'out').glob('*.mp4')
        self.assertEqual(video.read_bytes(), b'mp4-bytes')
        info = json.loads(video.with_suffix('.json').read_text(encoding='utf-8'))
        self.assertEqual((info['task_id'], info['prompt'], info['video']), ('task-1234', '揉眼睛', video.name))
        self.assertNotIn('test-key', video.with_suffix('.json').read_text(encoding='utf-8'))
        self.assertEqual(list((self.dir/'out').glob('*.part')), [])

    def test_failed_task_reports_the_reason_and_keeps_the_record(self):
        urlopen, _ = replies({'output': {'task_id': 'task-9', 'task_status': 'PENDING'}},
                             {'output': {'task_status': 'FAILED', 'code': 'DataInspectionFailed', 'message': '内容不合规'}})
        with self.assertRaisesRegex(RuntimeError, 'FAILED: 内容不合规'):
            self.run_main(str(self.image), '--prompt', 'x', urlopen=urlopen)
        record, = (self.dir/'out').glob('*.json')
        self.assertEqual(json.loads(record.read_text(encoding='utf-8'))['task_id'], 'task-9')
        self.assertEqual(list((self.dir/'out').glob('*.mp4')), [])

    def test_timeout_names_the_task_to_resume(self):
        urlopen, _ = replies({'output': {'task_status': 'RUNNING'}})
        with patch('urllib.request.urlopen', urlopen), self.assertRaisesRegex(TimeoutError, '--task-id task-7'):
            gv.wait('k', 'task-7', timeout=0, sleep=lambda s: None)

    def test_task_id_resumes_without_creating_a_task(self):
        out = self.dir/'out'
        out.mkdir()
        (out/'earlier.json').write_text(json.dumps({'task_id': 'task-1234', 'prompt': '揉眼睛'}), encoding='utf-8')
        urlopen, seen = replies({'output': {'task_status': 'SUCCEEDED', 'video_url': 'https://cdn.example/v.mp4'}},
                                b'mp4-bytes')
        self.run_main('--task-id', 'task-1234', urlopen=urlopen)
        self.assertEqual(len(seen), 2)  # one poll, one download: no create call
        self.assertEqual((out/'earlier.mp4').read_bytes(), b'mp4-bytes')
        self.assertEqual(json.loads((out/'earlier.json').read_text(encoding='utf-8'))['prompt'], '揉眼睛')

    def test_missing_key_stops_before_any_request(self):
        urlopen, seen = replies()
        with patch.object(sys, 'argv', ['generate_video.py', str(self.image), '--prompt', 'x']), \
             patch.dict('os.environ', {}, clear=True), patch('urllib.request.urlopen', urlopen), \
             patch('sys.stderr', io.StringIO()), self.assertRaises(SystemExit):
            gv.main()
        self.assertEqual(seen, [])



class LockScreenWindowTests(unittest.TestCase):
    def test_short_segment_holds_its_first_frame_instead_of_repeating_frames_inside_the_motion(self):
        import numpy as np
        import live_photo as lp
        frames = np.stack([np.full((4, 4, 3), v, np.uint8) for v in range(51)])   # 1.7 s at 30 fps, value = frame number
        order = lp.lock_screen_timeline(frames, 23)[:lp.STILL+1, 0, 0, 0].astype(int)
        moving = order[order > 0]
        self.assertTrue((np.diff(moving) >= 1).all(), order.tolist())               # no frame shown twice once it moves
        self.assertEqual((order[lp.STILL-lp.LOCK_FRAMES], order[lp.STILL]), (27, 50))
        long = np.stack([np.full((4, 4, 3), v, np.uint8) for v in range(90)])
        order = lp.lock_screen_timeline(long, 23)[:lp.STILL+1, 0, 0, 0].astype(int)
        self.assertEqual((order[0], order[lp.STILL]), (0, 89))                      # a long segment is still shown whole

    def test_window_share_drops_when_the_clip_rests_on_the_cover_pose(self):
        import numpy as np
        import live_photo as lp
        moving = np.stack([np.full((16, 16, 3), v, np.uint8) for v in np.linspace(0, 200, 30)])
        resting = np.concatenate([moving, np.repeat(moving[-1:], 45, axis=0)])
        self.assertGreater(lp.window_share(moving, 27), lp.WINDOW_SHARE_MIN)
        self.assertLess(lp.window_share(resting, 36), lp.WINDOW_SHARE_MIN)


class PlaybackProfileTests(unittest.TestCase):
    def test_motion_compensation_follows_fractional_positions_and_preserves_endpoints(self):
        import numpy as np
        import live_photo as lp
        frames = np.zeros((23, 64, 64, 3), np.uint8)
        for i in range(23):
            frames[i, 20:35, 5+i:16+i] = 255
        positions = 22*np.linspace(0, 1, 14)**1.7
        result = lp.resample_motion(frames, positions)
        self.assertEqual(len(result), 14)
        np.testing.assert_array_equal(result[0], frames[0])
        np.testing.assert_array_equal(result[-1], frames[-1])
        centroid = lambda im: (im[..., 0].sum(0)*np.arange(64)).sum()/im[..., 0].sum()
        np.testing.assert_allclose([centroid(im) for im in result], 10+positions, atol=0.3)

    def test_profile_compensates_observed_easing_without_requiring_three_second_source(self):
        import numpy as np
        import live_photo as lp
        frames = np.zeros((23, 64, 64, 3), np.uint8)  # 源动作不足一秒也可封装为三秒实况。
        for i in range(23):
            frames[i, 20:35, 5+i:16+i] = 255
        profile = {'video_frame_indexes': list(range(33, 47)), 'observed_elapsed_seconds': np.linspace(0, 1, 14).tolist()}
        result = lp.lock_screen_timeline(frames, 22, profile=profile)
        self.assertEqual(len(result), lp.FRAMES)
        np.testing.assert_array_equal(result[33], frames[0])
        np.testing.assert_array_equal(result[lp.STILL], frames[-1])

    def test_motion_distance_retiming_removes_source_hesitation(self):
        import numpy as np
        import live_photo as lp
        # 明确在中段停两帧的源片，用真实运动位置而不是帧号检验是否改善。
        x = [0, 2, 4, 4, 4, 6, 8, 10]
        frames = np.zeros((len(x), 64, 64, 3), np.uint8)
        for i, at in enumerate(x):
            frames[i, 20:35, 5+at:16+at] = 255
        sampled = lp.resample_by_motion(frames, np.linspace(0, 1, 14), (0, 0, 64, 64))
        centroid = lambda im: (im[..., 0].sum(0)*np.arange(64)).sum()/im[..., 0].sum()
        steps = np.diff([centroid(im) for im in sampled])
        self.assertGreater(steps.min(), .3)
        self.assertLess(steps.std()/steps.mean(), .25)
        with self.assertRaises(ValueError):
            lp.motion_progress(np.zeros_like(frames), (0, 0, 64, 64))

    def test_bad_profile_and_bad_positions_are_rejected(self):
        import numpy as np
        import live_photo as lp
        with self.assertRaises(ValueError):
            lp.playback_profile({'video_frame_indexes': [33, 34, 46], 'observed_elapsed_seconds': [0, 1, 2]})
        with self.assertRaises(ValueError):
            lp.resample_motion(np.zeros((3, 64, 64, 3), np.uint8), [0, 2, 1])


class VerifiedWorkflowTests(unittest.TestCase):
    def test_live_zip_contains_all_three_products_and_keeps_pair_bytes(self):
        import live_set as ls
        import zipfile
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp)/'20261114-160000-123_live.pvt';package.mkdir()
            expected = {'live.mov': b'video', 'live.jpg': b'photo', 'metadata.plist': b'pair'}
            for name, data in expected.items():
                (package/name).write_bytes(data)
            (package/'.DS_Store').write_bytes(b'finder')
            (Path(tmp)/ls.VIDEO_NAME).write_bytes(b'mp4')
            (Path(tmp)/ls.STILL_NAME).write_bytes(b'static')
            (Path(tmp)/'01-实况预览.jpg').write_bytes(b'preview')
            (Path(tmp)/'01-实况预览.mp4').write_bytes(b'animated preview')
            (Path(tmp)/'02-锁屏预览.pvt').mkdir()
            archive = ls.archive_live_collection(Path(tmp))
            with zipfile.ZipFile(archive) as zipped:
                self.assertEqual(set(zipped.namelist()), {package.name+'/'+name for name in expected} | {ls.VIDEO_NAME, ls.STILL_NAME})
                self.assertEqual(zipped.read(ls.VIDEO_NAME), b'mp4')
                self.assertEqual(zipped.read(ls.STILL_NAME), b'static')
                for name, data in expected.items():
                    self.assertEqual(zipped.read(package.name+'/'+name), data)
            before = archive.read_bytes()
            self.assertEqual(ls.archive_live_collection(Path(tmp)).read_bytes(), before)
            (package/'metadata.plist').unlink()
            with self.assertRaisesRegex(ValueError, '完整包含'):
                ls.archive_live_collection(Path(tmp))

    def test_previews_carry_shop_signature_readable_on_bright_and_dark(self):
        import numpy as np
        import live_preview as v
        for level, ink in ((250, (0x85, 0x85, 0x8b)), (40, (255, 255, 255))):
            posters = np.full((2, v.SIZE[1], v.SIZE[0], 3), level, np.uint8)
            signed = v.signed(posters)
            self.assertEqual(signed.shape, posters.shape)
            band = signed[:, 1400-24:1400+24]
            self.assertTrue((band == ink).all(axis=-1).any(), '署名颜色应与背景拉开')
            self.assertTrue((signed[0] == signed[1]).all(), '整段一个颜色，不闪')
            outside = np.delete(signed, np.s_[1400-24:1400+24], axis=1)
            self.assertTrue((outside == level).all(), '署名以外不改画面')
        self.assertEqual(v.PREVIEW_NAMES, ('01-实况预览', '02-锁屏预览', '03-全屏预览'))

    def test_full_preview_is_plain_wallpaper_cropped_around_the_subject(self):
        import numpy as np
        import live_preview as v
        frames = np.full((2, 2120, 978, 3), 250, np.uint8)
        frames[:, 1500:1900, 300:700] = (40, 160, 200)   # 主体偏下
        frames[:, 1500:1900:20, 300:700] = (10, 10, 10)
        out = v.full_frames(frames)
        self.assertEqual(out.shape, (2, v.SIZE[1], v.SIZE[0], 3))
        subject = (np.abs(out[-1].astype(int)-250).sum(axis=2) > 60)
        rows = np.flatnonzero(subject.any(axis=1))
        self.assertGreater(rows[0], 200); self.assertLess(rows[-1], v.SIZE[1]-200)   # 主体完整留在画面里
        self.assertTrue((out[0, 0, 0] == 250).all())   # 没有手机、圆角或界面，四角就是壁纸

    def test_finish_local_moves_original_video_out_and_reupload_still_works(self):
        import zipfile
        import live_photo as lp
        import live_set as ls
        import quark_upload as quark
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as records, patch.object(lp, 'RECORDS', Path(records)):
            folder = Path(tmp)/'主题实况_20261114';folder.mkdir()
            for pvt in ('20261114-160000-123_live.pvt', '01-实况预览.pvt', '02-锁屏预览.pvt', '03-全屏预览.pvt'):
                (folder/pvt).mkdir()
                for name in ('live.mov', 'live.jpg', 'metadata.plist'):
                    (folder/pvt/name).write_bytes((pvt+name).encode())
            (folder/ls.VIDEO_NAME).write_bytes(b'mp4')
            (folder/ls.STILL_NAME).write_bytes(b'static')
            (folder/'上传信息.txt').write_text('文案', encoding='utf-8')
            report = ls.finish_local(folder)
            # 本地八项；原视频只留在整套ZIP和工作源里。
            self.assertEqual(set(report['files']), {'20261114-160000-123.zip', '20261114-160000-123_live.pvt', ls.STILL_NAME,
                                                    '01-实况预览.pvt', '02-锁屏预览.pvt', '03-全屏预览.pvt', '预览.zip', '上传信息.txt'})
            self.assertEqual((Path(records)/folder.name/lp.WORK_SOURCE/ls.VIDEO_NAME).read_bytes(), b'mp4')
            with zipfile.ZipFile(folder/'20261114-160000-123.zip') as zipped:
                self.assertEqual(zipped.read(ls.VIDEO_NAME), b'mp4')
            before = (folder/'20261114-160000-123.zip').read_bytes()
            self.assertEqual(ls.finish_local(folder)['files'], report['files'])   # 可重复运行
            _, files = quark.wallpapers(folder)                                    # 收尾后补传仍能找到整套ZIP
            self.assertEqual(files[0].read_bytes(), before)
            (Path(records)/folder.name/lp.WORK_SOURCE/ls.VIDEO_NAME).unlink()
            with self.assertRaisesRegex(ValueError, '缺少原视频'):
                ls.archive_live_collection(folder)

    def test_timestamp_package_identification_excludes_previews(self):
        import live_photo as lp
        import quark_upload as quark
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in ('01-实况预览.pvt', '02-锁屏预览.pvt'):
                (folder/name).mkdir()
            self.assertIsNone(lp.primary_live_package(folder))
            package = folder/'20261114-160000-123_live.pvt';package.mkdir()
            self.assertEqual(lp.primary_live_package(folder), package)
            self.assertEqual(quark.live_package(folder), package)
            (folder/'实况壁纸.pvt').mkdir()
            with self.assertRaisesRegex(ValueError, '只能保留一份'):
                lp.primary_live_package(folder)

    def test_colour_gate_rejects_wrong_video_tags_and_image_curve(self):
        import live_photo as lp
        from types import SimpleNamespace
        good = ('Video: h264, yuvj420p(pc, bt709/bt709/iec61966-2-1)\n'
                'colour_primaries 00000001 = 1\ntransfer_characteristics 00001101 = 13\n'
                'matrix_coefficients 00000001 = 1\n')
        metrics = {'mean_rgb': [0, 0, 0], 'tile_mean_max': 0, 'midtones_mae': 0}
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            package = folder/'实况壁纸.pvt'; package.mkdir()
            for p in [folder/'原视频.mp4', package/'live.mov']:
                p.touch()
            for p in [folder/'静态.jpg', package/'live.jpg']:
                Image.new('RGB', (8, 8), (120, 140, 160)).save(p, icc_profile=lp.RGB_ICC)
            with patch.object(lp, 'run', return_value=SimpleNamespace(stderr=good)), patch.object(lp, 'cover_vs_video', return_value=metrics):
                self.assertEqual(lp.verify_colour_set(folder, '静态.jpg', '原视频.mp4')['status'], 'passed')
                Image.new('RGB', (8, 8)).save(folder/'静态.jpg', icc_profile=(ROOT/'scripts/assets/rec709_hdtv.icc').read_bytes())
                with self.assertRaisesRegex(RuntimeError, 'ICC不是统一sRGB'):
                    lp.verify_colour_set(folder, '静态.jpg', '原视频.mp4')
            for bad in [good.replace('= 13', '= 1'), good.replace('bt709/bt709/iec61966-2-1', 'bt709'), good.replace('matrix_coefficients 00000001 = 1', 'matrix_coefficients 00000010 = 2')]:
                with patch.object(lp, 'run', return_value=SimpleNamespace(stderr=bad)):
                    with self.assertRaisesRegex(RuntimeError, '容器/码流'):
                        lp.verify_colour_set(folder, '静态.jpg', '原视频.mp4')

    def test_local_colour_jump_cannot_hide_in_global_mean(self):
        import numpy as np
        import live_photo as lp
        still = np.full((120, 120, 3), 254, np.uint8)
        still[40:80, 30:90] = 120
        video = still.copy()
        video[40:60, 30:90] -= 10
        video[60:80, 30:90] += 10
        bad = lp.colour_match_metrics(video, still)
        self.assertLess(max(map(abs, bad['mean_rgb'])), .01)
        self.assertEqual(bad['midtones_mae'], 10)
        with self.assertRaisesRegex(RuntimeError, '局部明暗'):
            lp.validate_colour_match(bad)
        lp.validate_colour_match(lp.colour_match_metrics(still, still))
        self.assertGreaterEqual(bad['tile_mean_max'], 10)
        self.assertEqual(lp.colour_match_metrics(still, still)['midtones_mae'], 0)

    def test_still_preserves_subject_aspect_ratio(self):
        import numpy as np
        import live_set as ls
        from PIL import ImageDraw
        source = Image.new('RGB', (160, 90), 'white')
        ImageDraw.Draw(source).ellipse((60, 25, 100, 65), fill='red')
        def upscale(image, size):
            return image.resize(size), {'model': 'test'}
        with tempfile.TemporaryDirectory() as tmp, patch.object(ls, 'STILL_SIZE', (216, 478)), patch.object(ls.ai_upscale, 'upscale', side_effect=upscale), patch.object(ls.lp, 'run'):
            path = Path(tmp)/'still.jpg'
            info = ls.write_still(np.asarray(source), path)
            with Image.open(path) as image:
                output = np.asarray(image).copy()
            y, x = np.where((output[:, :, 0] > 180) & (output[:, :, 1] < 100))
            self.assertAlmostEqual((x.max()-x.min())/(y.max()-y.min()), 1, delta=.06)
            self.assertEqual(output.shape[:2], (478, 216))
            self.assertGreater(info['canvas_padding'][1], 0)

    def test_durable_profile_and_reference_integrity(self):
        import live_photo as lp
        import hashlib
        p = lp.load_playback_profile()
        self.assertEqual(p['status'], 'user_verified_workflow')
        indexes, curve = lp.playback_profile(p)
        self.assertEqual((indexes[0], indexes[-1], len(indexes)), (33, 46, 14))
        self.assertEqual((curve[0], curve[-1]), (0, 1))
        baseline = lp.ROOT/p['accepted_reference']['path']
        self.assertEqual(hashlib.sha256((baseline/'live.mov').read_bytes()).hexdigest(), p['accepted_reference']['video_sha256'])
        self.assertEqual(hashlib.sha256((baseline/'live.jpg').read_bytes()).hexdigest(), p['accepted_reference']['cover_sha256'])
        self.assertIsNone(lp.load_playback_profile('legacy'))

    def test_reference_recipe_applies_only_to_identical_source_and_respects_explicit_options(self):
        import live_photo as lp
        from types import SimpleNamespace
        p = lp.load_playback_profile()
        source = lp.ROOT/p['reference_recipe']['source_video_asset']
        a = SimpleNamespace(video=str(source), mode=None, start=None, seconds=None, colour_reference=None)
        self.assertTrue(lp.resolve_input_settings(a, p))
        self.assertEqual((a.mode, a.start, a.seconds), ('reverse', 1.3, 1.7))
        a = SimpleNamespace(video=str(source), mode='once', start=0, seconds=.7, colour_reference='own.png')
        lp.resolve_input_settings(a, p)
        self.assertEqual((a.mode, a.start, a.seconds, a.colour_reference), ('once', 0, .7, 'own.png'))
        with tempfile.TemporaryDirectory() as temp:
            other = Path(temp)/'other.mp4'; other.write_bytes(b'other source')
            a = SimpleNamespace(video=str(other), mode=None, start=None, seconds=None, colour_reference=None)
            self.assertFalse(lp.resolve_input_settings(a, p))
            self.assertEqual((a.mode, a.start, a.seconds, a.colour_reference), ('once', 0, None, None))

    def test_automatic_region_follows_different_objects_instead_of_reference_coordinates(self):
        import live_photo as lp
        import numpy as np
        for ox, oy in [(20, 30), (130, 150)]:
            frames = np.full((12, 280, 260, 3), 245, np.uint8)
            for i in range(12):
                frames[i, oy:oy+25, ox+i*3:ox+i*3+25] = (0, 150, 210)
            x0, y0, x1, y1 = lp.detect_motion_region(frames)
            self.assertLessEqual(x0, ox)
            self.assertGreaterEqual(x1, ox+58)
            self.assertLessEqual(y0, oy)
            self.assertGreaterEqual(y1, oy+25)
            self.assertEqual(lp.validate_source_frames(frames)['frames'], 12)
        with self.assertRaises(ValueError):
            lp.detect_motion_region(np.full((8, 64, 64, 3), 245, np.uint8))

    def test_action_window_uses_displacement_not_saturated_pixel_difference(self):
        import live_photo as lp
        import numpy as np
        frames = np.full((30, 160, 192, 3), 245, np.uint8)
        for i in range(30):
            x = 12+round(i/29*80)
            frames[i, 60:82, x:x+22] = (0, 145, 215)
        region = lp.detect_motion_region(frames)
        burst = lp.burst_frames(frames, 24, window_frames=13, region=region)
        self.assertGreaterEqual(burst, 27)
        arc = lp.motion_progress(frames, region)
        self.assertGreater(1-arc[len(frames)-1-burst], .94)

    def test_black_flash_and_cut_are_rejected_before_packaging(self):
        import live_photo as lp
        import numpy as np
        frames = np.full((8, 64, 64, 3), 245, np.uint8)
        frames[4] = 0
        with self.assertRaisesRegex(ValueError, '全黑'):
            lp.validate_source_frames(frames)
        frames[:4] = (240, 20, 20); frames[4:] = (20, 20, 240)
        with self.assertRaisesRegex(ValueError, '切镜'):
            lp.validate_source_frames(frames)

    def test_qa_sheet_supports_source_shorter_than_output_and_includes_both_endpoints(self):
        import live_photo as lp
        import numpy as np
        from PIL import Image
        before = np.stack([np.full((64, 64, 3), v, np.uint8) for v in range(30)])
        after = np.stack([np.full((64, 64, 3), v, np.uint8) for v in range(47)])
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'qa.jpg'
            lp.qa_sheet(before, after, path)
            image = np.asarray(Image.open(path))
            self.assertEqual(image.shape, (360, 1080, 3))
            self.assertAlmostEqual(float(image[90, 1000].mean()), 29, delta=2)
            self.assertAlmostEqual(float(image[270, 1000].mean()), 46, delta=2)

    def test_encoded_structure_rejects_wrong_frame_count_and_black_frame(self):
        import live_photo as lp
        from types import SimpleNamespace
        with patch.object(lp, 'probe', return_value=(1080, 1920, 30)), patch.object(lp, 'run', return_value=SimpleNamespace(stdout=bytes([254])*3*89)):
            with self.assertRaises(RuntimeError):
                lp.verify_encoded_structure('test.mov')
        data = bytes([254])*3*45+bytes(3)+bytes([254])*3*44
        with patch.object(lp, 'probe', return_value=(1080, 1920, 30)), patch.object(lp, 'run', return_value=SimpleNamespace(stdout=data)):
            with self.assertRaisesRegex(RuntimeError, '全黑'):
                lp.verify_encoded_structure('test.mov')


class ColourReferenceTests(unittest.TestCase):
    def test_fixed_monotone_mapping_restores_brightness_without_temporal_changes(self):
        import numpy as np
        import live_photo as lp
        reference = np.repeat(np.arange(16, 240, dtype=np.uint8)[None, :, None], 12, axis=0)
        reference = np.repeat(reference, 3, axis=2)
        source = np.clip(reference.astype(int)-12, 0, 255).astype(np.uint8)
        lut = lp.reference_lut(source, reference)
        fixed = lp.apply_reference_lut(np.stack([source, source]), lut)
        self.assertLess(np.abs(fixed[0].astype(float)-reference).mean(), 1)
        np.testing.assert_array_equal(fixed[0], fixed[1])
        self.assertTrue((np.diff(lut.astype(int), axis=1) >= 0).all())

    def test_invalid_reference_and_flat_frame_are_rejected(self):
        import numpy as np
        import live_photo as lp
        frame = np.zeros((16, 16, 3), np.uint8)
        with self.assertRaises(ValueError):
            lp.reference_lut(frame, frame[:8])
        with self.assertRaises(ValueError):
            lp.reference_lut(frame, frame)


if __name__ == '__main__':
    unittest.main()
