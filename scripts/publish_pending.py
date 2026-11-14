"""Resume cloud delivery of an already verified batch; never regenerate artwork."""
import argparse,json
from pathlib import Path
import quark_upload
import cleanup_workfiles


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('record',type=Path,help='Batch production-record.json')
    args=ap.parse_args();batch=args.record.resolve();state=json.loads(batch.read_text())
    verification=json.loads((batch.parent/'verification-record.json').read_text())
    if not verification.get('local_complete'):
        raise RuntimeError('Complete local verification before publishing.')
    pp=batch.parent/'publication-record.json';pub=json.loads(pp.read_text())
    ids = [job['collection_id'] for job in state['jobs']]
    if len(set(ids)) != len(ids):
        raise ValueError('Batch collection IDs must be unique')
    completed=set()
    for j in state['jobs']:
        cid=j['collection_id']
        lines=quark_upload.publish(j['folder'],j['title'])
        pub.setdefault(cid,{}).update(cloud_status=lines,published=lines[0]==quark_upload.upload_info.CLOUD_SUCCESS)
        pp.write_text(json.dumps(pub,ensure_ascii=False,indent=2))
        if lines[0]==quark_upload.upload_info.CLOUD_SUCCESS:completed.add(cid)
        print(j['title']+' | '+' | '.join(lines),flush=True)
        if '空间已达上限' in lines[0]:break
    count=len(completed)
    print(f'Uploaded and verified: {count}/{len(state["jobs"])}',flush=True)
    if state['jobs'] and all(j['collection_id'] in completed for j in state['jobs']):
        finish_batch(batch, state, pp)


def finish_batch(batch, state, publication):
    root = cleanup_workfiles.ROOT.resolve()
    if not batch.parent.is_relative_to(root) or batch.parent == root:
        if state.get('work_paths'):
            raise ValueError('Batch work must be inside a dedicated output directory')
        return
    protected = [Path(job['folder']).resolve() for job in state['jobs']]
    for record in root.glob('records/*/manifest.json'):
        pending = json.loads(record.read_text())
        protected.extend(Path(path).resolve() for path in pending.get('work_paths', []))
        protected.extend([record.parent.resolve(), Path(pending['collection_folder']).resolve()])
    metadata = [batch, batch.parent/'verification-record.json', publication]
    targets = cleanup_workfiles.checked_paths(
        [*(batch.parent/path for path in state.get('work_paths', [])), *metadata],
        [batch.parent],
    )
    cleanup_workfiles.remove_work(targets, [batch.parent], protected)

if __name__=='__main__':main()
