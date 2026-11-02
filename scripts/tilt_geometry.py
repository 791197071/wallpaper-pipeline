"""Perspective calibration for bundled phone-layout.png (1080x1440)."""
from PIL import Image,ImageDraw

QUAD=((535,190),(980,165),(980,1277),(535,1250))


def coefficients(quad,size):
    """Solve destination-to-source homography without third-party linear algebra."""
    w,h=size;source=[(0,0),(w,0),(w,h),(0,h)];rows=[]
    for (x,y),(u,v) in zip(quad,source):
        rows.extend([[x,y,1,0,0,0,-u*x,-u*y,u],[0,0,0,x,y,1,-v*x,-v*y,v]])
    for col in range(8):
        pivot=max(range(col,8),key=lambda r:abs(rows[r][col]));rows[col],rows[pivot]=rows[pivot],rows[col]
        scale=rows[col][col]
        rows[col]=[x/scale for x in rows[col]]
        for r in range(8):
            if r!=col:
                factor=rows[r][col];rows[r]=[a-factor*b for a,b in zip(rows[r],rows[col])]
    return tuple(row[-1] for row in rows)


def warp(screen,size=(1080,1440)):
    return screen.transform(size,Image.Transform.PERSPECTIVE,coefficients(QUAD,screen.size),Image.Resampling.BICUBIC)


def screen_mask():
    mask=Image.new('L',(666,1474));ImageDraw.Draw(mask).rounded_rectangle((0,0,665,1473),radius=94,fill=255)
    return warp(mask)


def body_mask():
    points=[]
    def curve(p0,p1,p2,p3):
        for i in range(41):
            t=i/40;s=1-t
            points.append((s**3*p0[0]+3*s*s*t*p1[0]+3*s*t*t*p2[0]+t**3*p3[0],s**3*p0[1]+3*s*s*t*p1[1]+3*s*t*t*p2[1]+t**3*p3[1]))
    curve((609,172),(710,165),(840,156),(917,153))
    curve((917,153),(981,148),(1018,177),(1018,244))
    curve((1018,244),(1018,540),(1018,985),(1018,1205))
    curve((1018,1205),(1018,1264),(992,1290),(946,1286))
    curve((946,1286),(820,1279),(700,1273),(595,1266))
    curve((595,1266),(548,1265),(522,1238),(522,1181))
    curve((522,1181),(522,920),(522,502),(522,274))
    curve((522,274),(522,212),(550,181),(609,172))
    mask=Image.new('L',(1080,1440));ImageDraw.Draw(mask).polygon(points,fill=255);return mask
