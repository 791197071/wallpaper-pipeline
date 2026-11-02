"""Paired offline SeedVR2 experiment; never changes collection artwork."""
import sys, math, time, json, hashlib
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ai_upscale import _seedvr2_pass, ROOT, MODELS_DIR

OUT = ROOT/'benchmarks'/'2026-10-09'
OUT.mkdir(parents=True, exist_ok=True)
CACHE = Path.home()/'.codex/generated_images/01a114af-a95f-7652-bc93-cd0dab3061ab'
cases = [
 ('stars', CACHE/'exec-3b712664-be42-4569-b7bb-e6fdd42caf46.png',768,3,'AI',(.5,.3)),
 ('cloud', CACHE/'exec-d55adaca-49b7-4f3e-adb5-19970d67aa0f.png',768,3,'AI',(.5,.45)),
 ('forest', CACHE/'exec-e07e596d-d72f-46cc-b69b-7148c3dbba27.png',768,3,'AI',(.5,.5)),
 ('rocks', CACHE/'exec-dc490f4b-f47a-4a0f-b8d1-db33ce6bc0ab.png',768,3,'AI',(.5,.5)),
 ('photo-mountain',ROOT/'output/gold-mountain-work/geology-reference.jpg',768,3,'photo',(.5,.5)),
 ('photo-people',Path.home()/'Desktop/壁纸作品/2026-10-08_时代少年团蓝灰合照_140849006520/source-reference-517x690.jpg',512,2,'photo',(.5,.4)),
 ('stars-4x', CACHE/'exec-3b712664-be42-4569-b7bb-e6fdd42caf46.png',768,4,'AI',(.5,.3)),
]

def metrics(img, ref, inp):
 a=np.asarray(img,dtype=np.float64); b=np.asarray(ref,dtype=np.float64)
 mse=np.mean((a-b)**2)
 # Standard local SSIM on grayscale, Gaussian 11x11 sigma 1.5, valid interior.
 weights=np.exp(-np.arange(-5,6,dtype=float)**2/(2*1.5**2)); weights/=weights.sum()
 def blur(v):
  p=np.pad(v,((0,0),(5,5)),mode='reflect')
  v=sum(w*p[:,i:i+v.shape[1]] for i,w in enumerate(weights))
  p=np.pad(v,((5,5),(0,0)),mode='reflect')
  return sum(w*p[i:i+v.shape[0],:] for i,w in enumerate(weights))
 x=a@np.array([.299,.587,.114]); y=b@np.array([.299,.587,.114])
 mx,my=blur(x),blur(y); vx,vy=blur(x*x)-mx*mx,blur(y*y)-my*my
 cov=blur(x*y)-mx*my
 ssim=((2*mx*my+6.5025)*(2*cov+58.5225))/((mx*mx+my*my+6.5025)*(vx+vy+58.5225))
 low=np.asarray(img.resize(inp.size,Image.Resampling.LANCZOS),dtype=float)
 return {'psnr_db':float(10*np.log10(255**2/max(mse,1e-12))), 'ssim':float(ssim[5:-5,5:-5].mean()),'rgb_mae':float(np.abs(a-b).mean()), 'input_consistency_mae':float(np.abs(low-np.asarray(inp,dtype=float)).mean())}

results=[]
for name,path,size,factor,kind,center in cases:
 folder=OUT/name;folder.mkdir(exist_ok=True)
 with Image.open(path) as im: src=im.convert('RGB')
 size=min(size,min(src.size)//16*16)
 left=max(0,min(src.width-size,round(src.width*center[0]-size/2)))
 top=max(0,min(src.height-size,round(src.height*center[1]-size/2)))
 ref=src.crop((left,top,left+size,top+size)); inp=ref.resize((size//factor,size//factor),Image.Resampling.LANCZOS)
 ref.save(folder/'reference.png');inp.save(folder/'input.png')
 record={'case':name,'kind':kind,'source':str(path),'source_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'box':[left,top,left+size,top+size],'input':inp.size,'target':ref.size,'factor':factor,'methods':{}}
 for passes in [1,2]:
  dst=folder/f'{passes}-pass.png'; log=folder/f'{passes}-pass.json'
  if dst.exists() and log.exists(): info=json.loads(log.read_text()); out=Image.open(dst).convert('RGB')
  else:
   print(f'START {name} {passes} pass(es)',flush=True);start=time.monotonic();out=inp
   for i in range(1,passes+1):
    short=math.ceil(inp.width*factor**(i/passes)/16)*16
    out=_seedvr2_pass(ROOT/'.venv/bin/mflux-upscale-seedvr2',MODELS_DIR/'seedvr2-7b-q8',out,short)
   if out.size != ref.size: raise RuntimeError(f'Unexpected output {out.size} != {ref.size}')
   out.save(dst);info={'seconds':time.monotonic()-start,'actual_size':out.size,**metrics(out,ref,inp)}
   log.write_text(json.dumps(info,indent=2))
  record['methods'][str(passes)]=info
  print(f'DONE {name} {passes}: {json.dumps(info)}',flush=True)
 baseline=inp.resize(ref.size,Image.Resampling.LANCZOS)
 record['lanczos_baseline']=metrics(baseline,ref,inp)
 results.append(record)
 (OUT/'results.json').write_text(json.dumps({'model':'SeedVR2-7b-q8','seed':42,'softness':0,'vae_tiling':True,'cache_gb':6,'cases':results},indent=2))
 # Equal-sized 100% central details, no visual sharpening, PNG.
 tile=min(384,size);start=(size-tile)//2
 sheet=Image.new('RGB',(tile*3,tile+36),'#eeeeee');draw=ImageDraw.Draw(sheet)
 for j,(label,img) in enumerate([('Reference',ref),('One pass',Image.open(folder/'1-pass.png')),('Two passes',Image.open(folder/'2-pass.png'))]):
  draw.text((j*tile+12,10),label,fill='black')
  sheet.paste(img.crop((start,start,start+tile,start+tile)),(j*tile,36))
 sheet.save(folder/'comparison-100pct.png')
print('ALL COMPLETE',flush=True)
