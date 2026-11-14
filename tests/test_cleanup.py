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

    def test_success_removes_own_work_but_preserves_unregistered_preview(self):
        with tempfile.TemporaryDirectory() as temp:
            root,work,other,record,folder=self.fixture(Path(temp))
            with patch.object(cw,'ROOT',root):cw.finalize(record,verified=True)
            self.assertFalse(work.exists());self.assertFalse(record.parent.exists())
            self.assertTrue((other/'draft.png').exists());self.assertEqual(len(list(folder.iterdir())),3)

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

    def test_empty_work_containers_are_removed(self):
        with tempfile.TemporaryDirectory() as temp:
            root,work,other,record,folder=self.fixture(Path(temp))
            import shutil
            shutil.rmtree(other)
            with patch.object(cw,'ROOT',root):cw.finish_collection(folder)
            self.assertFalse(root.exists())
            with patch.object(cw,'ROOT',root):self.assertEqual(cw.finish_collection(folder),[])

    def test_shared_input_and_corrupt_pending_record_stop_cleanup_before_deletion(self):
        with tempfile.TemporaryDirectory() as temp:
            root,work,other,record,folder=self.fixture(Path(temp))
            pending=root/'records'/'unfinished';pending.mkdir()
            peer=pending/'manifest.json'
            for content in [json.dumps({'collection_folder':str(Path(temp)/'pending-final'),'work_paths':[str(work/'draft.png')]}),'broken json']:
                peer.write_text(content)
                with patch.object(cw,'ROOT',root):
                    with self.assertRaises(ValueError):cw.finalize(record)
                self.assertTrue(record.exists());self.assertTrue((work/'draft.png').exists())

    def test_custom_record_directory_still_protects_default_pending_inputs(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);root,work,other,record,folder=self.fixture(base)
            custom=base/'custom-records';custom.mkdir()
            record.parent.rename(custom/'set');record=custom/'set'/'manifest.json'
            pending=root/'records'/'unfinished';pending.mkdir()
            (pending/'manifest.json').write_text(json.dumps({'collection_folder':str(base/'pending-final'),'work_paths':[str(work/'draft.png')]}))
            with patch.object(cw,'ROOT',root):
                with self.assertRaises(ValueError):cw.finalize(record,records_root=custom)
            self.assertTrue(record.exists());self.assertTrue(work.exists())

    def test_upload_entry_point_cleans_only_after_successful_verification(self):
        import quark_upload
        with tempfile.TemporaryDirectory() as temp:
            root,work,other,record,folder=self.fixture(Path(temp))
            with patch.object(cw,'ROOT',root):
                with patch.object(quark_upload,'publish_into_upload_info',return_value=['状态：核验失败']):
                    quark_upload.publish(folder,'set')
                self.assertTrue(record.exists())
                with patch.object(quark_upload,'publish_into_upload_info',return_value=['状态：上传成功']):
                    quark_upload.publish(folder,'set')
                self.assertFalse(record.exists());self.assertTrue((other/'draft.png').exists())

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

class BatchPublishTests(unittest.TestCase):
    def run_batch(self, base, results, previous=None, work_path=None):
        import publish_pending
        import io
        from contextlib import redirect_stdout
        batch=base/'batch';batch.mkdir()
        record=batch/'production-record.json'
        (batch/'drafts').mkdir()
        (batch/'drafts'/'rejected.jpg').write_bytes(b'draft')
        record.write_text(json.dumps({'work_paths':[work_path] if work_path else [], 'jobs':[{'collection_id':cid,'folder':str(base/cid),'title':cid} for cid in ['one','two']]}))
        (batch/'verification-record.json').write_text(json.dumps({'local_complete':True}))
        (batch/'publication-record.json').write_text(json.dumps(previous or {}))
        # An unrelated file must never be swept up by batch bookkeeping cleanup.
        (batch/'other-preview.jpg').write_bytes(b'pending')
        with patch.object(cw,'ROOT',base), patch.object(publish_pending.quark_upload,'publish',side_effect=results) as upload, patch.object(sys,'argv',['publish_pending.py',str(record)]), redirect_stdout(io.StringIO()):
            publish_pending.main()
        return record,upload.call_count

    def test_success_removes_registered_drafts_and_metadata(self):
        with tempfile.TemporaryDirectory() as temp:
            record,calls=self.run_batch(Path(temp),[['状态：上传成功'],['状态：上传成功']],work_path='drafts')
            self.assertEqual(calls,2);self.assertFalse(record.exists())
            self.assertEqual([p.name for p in record.parent.iterdir()],['other-preview.jpg'])

    def test_interruption_preserves_batch_even_with_old_success_flags(self):
        with tempfile.TemporaryDirectory() as temp:
            record,calls=self.run_batch(Path(temp),[['状态：上传失败（空间已达上限）']],{'one':{'published':True},'two':{'published':True}},work_path='drafts')
            self.assertEqual(calls,1);self.assertTrue(record.exists())
            self.assertTrue((record.parent/'publication-record.json').exists())
            self.assertTrue((record.parent/'drafts'/'rejected.jpg').exists())

    def test_work_outside_batch_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            other = base/'other.jpg'
            other.write_bytes(b'pending')
            with self.assertRaises(ValueError):
                self.run_batch(base, [['状态：上传成功']]*2, work_path='../other.jpg')
            self.assertTrue(other.exists())
            self.assertTrue((base/'batch'/'production-record.json').exists())

if __name__=='__main__':unittest.main()
