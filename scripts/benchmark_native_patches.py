"""Practical native-input checks supplement reduced-reference experiments."""
import sys,math,time,json
from pathlib import Path
from PIL import Image,ImageDraw
sys.path.insert(0,str(Path(__file__).resolve().parent))
from ai_upscale import ROOT,MODELS_DIR,_seedvr2_pass
base=Path.home()/'.codex/generated_images/01a114af-a95f-7652-bc93-cd0dab3061ab'
outdir=ROOT/'benchmarks/2026-10-09'
cases=[('native-stars','exec-3b712664-be42-4569-b7bb-e6fdd42caf46.png',(680,120,936,568),4),('native-cloud','exec-d55adaca-49b7-4f3e-adb5-19970d67aa0f.png',(560,300,1040,572),3)]
records=[]
for name,file,box,scale in cases:
 folder=outdir/name;folder.mkdir(exist_ok=True)
 im=Image.open(base/file).convert('RGB').crop(box);im.save(folder/'input.png')
 record={'case':name,'box':box,'input':im.size,'scale':scale,'methods':{}}
 for passes in [1,2]:
  print(f'START {name} {passes}',flush=True);start=time.monotonic();out=im
  for i in range(1,passes+1):
   short=math.ceil(min(im.size)*scale**(i/passes)/16)*16
   out=_seedvr2_pass(ROOT/'.venv/bin/mflux-upscale-seedvr2',MODELS_DIR/'seedvr2-7b-q8',out,short)
  out.save(folder/f'{passes}-pass.png');record['methods'][str(passes)]={'size':out.size,'seconds':time.monotonic()-start}
  print(f'DONE {name} {passes} {record["methods"][str(passes)]}',flush=True)
 records.append(record);(outdir/'native-results.json').write_text(json.dumps(records,indent=2))
 a=Image.open(folder/'1-pass.png');b=Image.open(folder/'2-pass.png')
 # Grid/aspect rounding can differ slightly; center-crop both to identical pixels.
 assert abs(a.width-b.width)<=16 and abs(a.height-b.height)<=16
 common=(min(a.width,b.width),min(a.height,b.height))
 def common_crop(img):
  x=(img.width-common[0])//2;y=(img.height-common[1])//2
  return img.crop((x,y,x+common[0],y+common[1]))
 a,b=common_crop(a),common_crop(b)
 a.save(folder/'1-pass-common.png');b.save(folder/'2-pass-common.png')
 record['common_size']=common
 (outdir/'native-results.json').write_text(json.dumps(records,indent=2))
 left=max(0,a.width//2-256);top=max(0,a.height//2-256)
 sheet=Image.new('RGB',(1024,550),'#eeeeee');draw=ImageDraw.Draw(sheet)
 for j,(label,img) in enumerate([('One pass',a),('Two passes',b)]):
  draw.text((j*512+12,10),label,fill='black');sheet.paste(img.crop((left,top,left+512,top+512)),(j*512,38))
 sheet.save(folder/'comparison-100pct.png')
print('ALL COMPLETE',flush=True)
