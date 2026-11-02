"""Deletion boundary and delivery-gate regressions."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import cleanup_workfiles as cw


class CleanupTests(unittest.TestCase):
    def fixture(self, base):
        root = base/'output'; work=root/'set-work'; work.mkdir(parents=True)
        (work/'draft.png').write_bytes(b'draft')
        (work/'record.md').write_text('temporary')
        other=root/'pending';other.mkdir();(other/'draft.png').write_bytes(b'pending')
        record=root/'records'/'set';record.mkdir(parents=True)
        folder=base/'delivery'/'2026-11-02'/'set';folder.mkdir(parents=True)
        Image.new('RGB',(8,16)).save(folder/'set_phone.jpg')
        Image.new('RGB',(4,6)).save(folder/'poster.png')
        (folder/'上传信息.txt').write_text('【网盘地址】\n状态：上传成功\n')
        manifest=record/'manifest.json'
        manifest.write_text(json.dumps({'collection_folder':str(folder),'wallpapers':{'phone':{'file':'set_phone.jpg','output_pixels':[8,16]}},'publishing_images':['poster.png'],'preview_pixels':[4,6],'work_paths':[str(work)]}))
        return root,work,other,manifest,folder

    def test_local_export_removes_all_production_data_and_preserves_final(self):
        with tempfile.TemporaryDirectory() as temp:
            root,work,other,record,folder=self.fixture(Path(temp))
            with patch.object(cw,'ROOT',root):cw.finalize(record,verified=True)
            self.assertFalse(work.exists());self.assertFalse(record.parent.exists())
            self.assertFalse(root.exists());self.assertEqual(len(list(folder.iterdir())),3)

    def test_cloud_failure_keeps_recovery_data(self):
        with tempfile.TemporaryDirectory() as temp:
            root,work,other,record,folder=self.fixture(Path(temp))
            (folder/'上传信息.txt').write_text('【网盘地址】\n状态：上传失败\n')
            with patch.object(cw,'ROOT',root):
                with self.assertRaises(ValueError):cw.finalize(record)
            self.assertTrue(root.exists());self.assertTrue(record.exists())

    def test_completed_set_preserves_another_unfinished_set(self):
        with tempfile.TemporaryDirectory() as temp:
            root,work,other,record,folder=self.fixture(Path(temp))
            pending=root/'records'/'unfinished';pending.mkdir()
            (pending/'manifest.json').write_text(json.dumps({'collection_folder':str(Path(temp)/'not-uploaded')}))
            with patch.object(cw,'ROOT',root):cw.finalize(record)
            self.assertFalse(work.exists());self.assertFalse(record.exists())
            self.assertTrue((other/'draft.png').exists());self.assertTrue((pending/'manifest.json').exists())

    def test_incomplete_local_export_keeps_work(self):
        with tempfile.TemporaryDirectory() as temp:
            root,work,other,record,folder=self.fixture(Path(temp))
            (folder/'poster.png').unlink()
            with patch.object(cw,'ROOT',root):
                with self.assertRaises(ValueError):cw.finalize(record)
            self.assertTrue(work.exists());self.assertTrue(record.exists())

    def test_all_paths_validated_before_deleting_anything(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);root,work,other,record,folder=self.fixture(base)
            with patch.object(cw,'ROOT',root):
                for invalid in [root,root/'records',folder,base/'external']:
                    with self.assertRaises(ValueError):cw.finalize(record,True,[invalid])
                    self.assertTrue(work.exists());self.assertTrue(record.exists())
                (work/'link').symlink_to(folder,target_is_directory=True)
                with self.assertRaises(ValueError):cw.finalize(record,True)
                self.assertTrue(record.exists())

if __name__=='__main__':unittest.main()
