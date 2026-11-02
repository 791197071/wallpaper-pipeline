"""Resume cloud delivery of an already verified batch; never regenerate artwork."""
import argparse,json
from pathlib import Path
import quark_upload


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('record',type=Path,help='Batch production-record.json')
    args=ap.parse_args();batch=args.record.resolve();state=json.loads(batch.read_text())
    verification=json.loads((batch.parent/'verification-record.json').read_text())
    if not verification.get('local_complete'):
        raise RuntimeError('Complete local verification before publishing.')
    pp=batch.parent/'publication-record.json';pub=json.loads(pp.read_text())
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
        from cleanup_workfiles import ROOT
        if batch.parent != ROOT.resolve() and batch.parent.is_relative_to(ROOT.resolve()):
            for path in [batch, batch.parent/'verification-record.json', pp]:path.unlink()
            if not any(batch.parent.iterdir()):batch.parent.rmdir()

if __name__=='__main__':main()
