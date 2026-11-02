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
    for j in state['jobs']:
        cid=j['collection_id']
        if pub.get(cid,{}).get('published'):continue
        lines=quark_upload.publish_into_upload_info(j['folder'],j['title'])
        pub[cid].update(cloud_status=lines,published=lines[0]=='状态：上传成功')
        pp.write_text(json.dumps(pub,ensure_ascii=False,indent=2))
        mpath=Path(__file__).resolve().parents[1]/'output/records'/cid/'manifest.json'
        # Completed collections no longer retain a project manifest; the delivered upload info is authoritative.
        print(j['title']+' | '+' | '.join(lines),flush=True)
        if pub[cid]['published']:
            from cleanup_workfiles import finalize
            if mpath.is_file():finalize(mpath)
        if '空间已达上限' in lines[0]:break
    count=sum(j.get('published',False) for j in pub.values())
    print(f'Uploaded and verified: {count}/{len(state["jobs"])}',flush=True)

if __name__=='__main__':main()
