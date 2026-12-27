"""Build one synthetic case and edit it offline. No network, scoring or model calls."""
import sys
sys.dont_write_bytecode = True
from pathlib import Path
from PIL import Image, ImageDraw
from caseio import digest, write, require
from edit import edit, quarter_turn
from typefit import Fonts, default_fonts
from verify import verify
from review import review


def demo(folder, english=False):
    root = folder.resolve()
    require(not root.exists() or not any(root.iterdir()), 'choose an empty demo directory')
    src,plan,out = root/'input',root/'plan.json',root/'export'
    src.mkdir(parents=True)
    paths = default_fonts()
    fonts = Fonts(paths)
    if not english:
        fonts.choose('中')
    ink,teal,rust = '#143659','#006c68','#a34627'
    im = Image.new('RGB',(1060,600),'white')
    pen = ImageDraw.Draw(im)
    pen.rectangle((0,0,15,599),fill=teal)
    pen.line((44,112,1016,112),fill='#b1c4cf',width=2)
    pen.line((44,438,1016,438),fill='#b1c4cf',width=2)
    for x,color,liquid,n in [(151,teal,'#d9f1ee',7),(686,rust,'#fae7d7',3)]:
        pen.rounded_rectangle((x,158,x+252,403),24,outline=color,width=3)
        pen.rounded_rectangle((x+14,261,x+238,388),14,fill=liquid)
        for dx,dy in [(55,302),(127,356),(184,313),(84,350),(162,288),(107,302),(202,351)][:n]:
            pen.ellipse((x+dx-8,dy-8,x+dx+8,dy+8),fill=color)
    pen.line((407,288,657,288),fill=ink,width=5)
    pen.polygon([(653,275),(681,288),(653,301)],fill=ink)
    pen.line((969,181,969,378),fill=ink,width=3)
    for y in [181,230,279,329,378]:
        pen.line((969,y,982,y),fill=ink,width=2)
    pen.line((631,464,631,570),fill='#b1c4cf',width=2)
    for x,color in [(735,teal),(900,rust)]:
        pen.ellipse((x-9,472,x+9,490),fill=color)
    pen.line((766,481,860,481),fill=ink,width=3)
    pen.polygon([(860,475),(874,481),(860,487)],fill=ink)
    labels = []
    terms = []
    def label(key,old,box,maximum,en=None,zh=None,angle=0,color=ink,**extra):
        x,y,w,h = box
        f = fonts.font(0,19)
        a,b,c,d = f.getbbox(old)
        tile = Image.new('RGB',(c-a+14,d-b+14),'white')
        ImageDraw.Draw(tile).text((7-a,7-b),old,font=f,fill=color)
        tile = quarter_turn(tile,angle)
        require(tile.width<=w and tile.height<=h,'old text too long')
        origin = (x+(w-tile.width)//2, y+(h-tile.height)//2)
        im.paste(tile,origin)
        row = dict(id=key,box=box,erase=[*origin,*tile.size],rotate=angle,ink=color,
                   min=16,max=maximum,**extra)
        if en:
            terms.append(dict(code=key,source=old,Chinese=zh,English=en))
            row['term'] = key
        else:
            row['old'] = old
        labels.append(row)
    label('title','Transfer studie',[107,8,860,96],34,'Transfer across a membrane','跨膜传质')
    label('axis','Fluxx',[43,154,82,253],24,'Net flux','净通量',270)
    label('left','Feeed',[167,173,220,78],26,'Feed','进料侧',color=teal)
    label('right','Recever',[702,173,220,78],26,'Receiver','接收侧',color=rust)
    label('unit','Flux value',[411,180,267,71],24,
          neutral='0.25 mg m^-2 s^-1' if english else '0.25 mg m⁻² s⁻¹')
    label('formula','Ion',[411,322,267,66],22,
          neutral='Na+ / K+' if english else 'Na⁺ / K⁺')
    label('note','Parameter',[139,451,395,132],24,
          'Temperature (25 °C) and equilibration time','温度（25 °C）与平衡时间',
          unbreakable=['25 °C','equilibration time'])
    label('remove','limit > 0.6',[710,503,215,64],21,delete=True)
    im.save(src/'original.png',dpi=(300,300))
    write(src/'terms.json',{'approved':terms})
    (src/'task.md').write_text('Synthetic exercise. Correct each mapped term, keep the units and '
        'ratio from the plan, remove the old limit. No experimental data.',encoding='utf-8')
    files = [dict(path='/input/'+p.name,bytes=p.stat().st_size,sha256=digest(p))
             for p in sorted(src.iterdir())]
    contract = {k:dict(type='path',required=True,value=name) for k,name in
                [('figure','figure.png'),('labels_check','labels_check.json')]}
    case = src/'case.json'
    write(case,dict(case_id='synthetic-transfer',task_file='/input/task.md',
                    input_files=files,output_contract=contract))
    write(plan,dict(case_id='synthetic-transfer',source='original.png',fonts=paths,
          language='en' if english else 'bilingual',labels=labels,
          glossary=dict(file='terms.json',rows=['approved'],key='code',require_all=True,
                        fields=dict(old='source',zh='Chinese',en='English')),
          protect=[[43,110,975,5],[43,436,975,5],[150,260,254,144],
                   [685,260,255,144],[406,273,277,31],[966,177,19,206]],
          limitations=['Synthetic illustration. The editable proof needs the same local fonts.']))
    edit(case,plan,out)
    verify(case,plan,out)
    review(case,plan,root/'proof',out)
    print('Open',out/'figure.png')


if __name__ == '__main__':
    demo(Path(sys.argv[1]),'--english' in sys.argv[2:])
