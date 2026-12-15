import sys,json,time
from playwright.sync_api import sync_playwright
url=sys.argv[1]; q=sys.argv[2]; subj=sys.argv[3]; track=sys.argv[4]
tag=sys.argv[5] if len(sys.argv)>5 else "run"
INK="""() => { const cv=document.getElementById('sceneCanvas');
  if(!cv) return -1; if(cv.classList.contains('hidden')) return -2;
  const c=cv.getContext('2d'); const d=c.getImageData(0,0,cv.width,cv.height).data; let n=0;
  for(let i=0;i<d.length;i+=4){ if(d[i+3]>10 && (d[i]<245||d[i+1]<245||d[i+2]<245)) n++; } return n; }"""
STAT="""() => { const s=document.getElementById('lesson-status'); const e=document.getElementById('lesson-err');
  return (s?s.textContent:'') + ' || ' + (e && !e.classList.contains('hidden') ? e.textContent : ''); }"""
with sync_playwright() as p:
    b=p.chromium.launch(executable_path="/usr/bin/google-chrome",args=["--no-sandbox","--autoplay-policy=no-user-gesture-required"])
    ctx=b.new_context(**p.devices["iPhone 13"])
    pg=ctx.new_page(); errs=[]
    pg.on("pageerror",lambda e:errs.append(str(e)))
    pg.goto(url,wait_until="load",timeout=90000)
    pg.wait_for_timeout(2000)
    pg.evaluate("([q,s,t])=>{ window.Board.lesson.runLesson(q,{subject:s,track:t}); }",[q,subj,track])
    t0=time.time(); marks=[]; first=None
    for target in (3,6,10,15,20,25,30,35,40,45,50,55,60):
        while time.time()-t0 < target: pg.wait_for_timeout(100)
        ink=pg.evaluate(INK); st=pg.evaluate(STAT)
        marks.append([round(time.time()-t0,1), ink, st])
        if first is None and ink and ink>0: first=round(time.time()-t0,2)
        if target in (20,35,45,60): pg.screenshot(path="/tmp/shot-%s-%ds.png"%(tag,target))
    pg.screenshot(path="/tmp/shot-%s.png"%tag, full_page=False)
    print(json.dumps({"marks":marks,"first_ink_at":first,"errors":errs[:3]},ensure_ascii=False))
    b.close()
