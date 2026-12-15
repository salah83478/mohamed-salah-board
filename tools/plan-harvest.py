import json,urllib.request,time,os,re,hashlib,sys
from concurrent.futures import ThreadPoolExecutor
B="https://mohamed-salah-board.onrender.com"
OUT="/tmp/board/server/seed/plans"
os.makedirs(OUT,exist_ok=True)
SCI="الشعبة العلمية - علوم"; RIA="الشعبة العلمية - رياضيات"
PHY="الفيزياء"; CHE="الكيمياء"; BIO="الأحياء"
JOBS=[]
def add(subj,track,q,al=None):
    JOBS.append((subj,track,q,al or []))
phys=["الفصل الأول: التيار الكهربي وقانون أوم وقانون كيرتشوف","الفصل الثاني: التأثير المغناطيسي والتيار الكهربي","الفصل الثالث: الحث الكهرومغناطيسي","الفصل الرابع: دوائر التيار المتردد","الفصل الخامس: ازدواجية الموجة والجسيم","الفصل السادس: الأطياف الذرية","الفصل السابع: الليزر","الفصل الثامن: الإلكترونيات الحديثة"]
chem=["الباب الأول: العناصر الانتقالية","الباب الثاني: التحليل الكيميائي","الباب الثالث: الاتزان الكيميائي","الباب الرابع: الكيمياء الكهربية","الباب الخامس: الكيمياء العضوية"]
bio=["الفصل الأول: الدعامة والحركة","الفصل الثاني: التنسيق الهرموني","الفصل الثالث: التكاثر","الفصل الرابع: المناعة","الفصل الخامس: الحمض النووي DNA","الفصل السادس: الأحماض النووية وتخليق البروتين","الفصل السابع: الأحياء وعلوم الأرض"]
for q in phys: add(PHY,SCI,q,[q.replace("الفصل ","")])
add(PHY,SCI,"قانون أوم",["قانون أوم","قانون كيرتشوف","المقاومة الكهربية"])
for q in chem: add(CHE,SCI,q,[q.replace("الباب ","")])
for q in bio: add(BIO,SCI,q,[q.replace("الفصل ","")])
add(BIO,SCI,"الخلية",["الخلية","الانقسام الميتوزي","DNA"])
add("الرياضيات البحتة",RIA,"1-1 نظرية ذات الحدين بأُس صحيح موجب",["نظرية ذات الحدين"])
add("الرياضيات البحتة",RIA,"1-2 الصورة المثلثية للعدد المركب",["الأعداد المركبة"])
add("الرياضيات البحتة",RIA,"1-3 النظام الإحداثي المتعامد في ثلاثة أبعاد",["المتجهات في الفراغ"])
add("الرياضيات التطبيقية",RIA,"1-1 عزم قوة بالنسبة لنقطة في نظام إحداثي ثنائي الإبعاد",["عزم القوة","الازدواج"])
add("اللغة العربية",SCI,"البلاغة: مفاهيم نقدية",["التجربة الشعرية"])
def one(job):
    subj,track,q,al=job
    body=json.dumps({"question":q,"subject":subj,"track":track}).encode()
    req=urllib.request.Request(B+"/plan-dump",data=body,headers={"Content-Type":"application/json"})
    t0=time.time()
    try:
        with urllib.request.urlopen(req,timeout=130) as f:
            d=json.loads(f.read().decode("utf-8"))
    except Exception as e:
        return "%s | ERR %s"%(q[:28],repr(e)[:70])
    segs=d.get("segments") or []
    if d.get("why") or not segs:
        return "%s | offline %s"%(q[:28],str(d.get("why"))[:50])
    tag="%s|%s|%s"%(subj,track,q)
    boxes=sum(len(b.get("boxes") or []) for s in segs for b in s["beats"])
    diagrams=sum(1 for s in segs for b in s["beats"] if b.get("diagram"))
    out={"tag":tag,"aliases":al,"segments":segs,
         "source":"plan-dump %s"%d.get("backend"),"at":time.strftime("%Y-%m-%d")}
    key=hashlib.sha1(re.sub(r"\s+"," ",tag).strip().lower().encode()).hexdigest()[:20]
    with open(os.path.join(OUT,key+".json"),"w",encoding="utf-8") as f:
        json.dump(out,f,ensure_ascii=False,indent=1)
    return "%s | ok %d segs %d boxes %d diagrams %.0fs"%(q[:28],len(segs),boxes,diagrams,time.time()-t0)
if __name__=="__main__":
    if len(sys.argv)>1 and "," in sys.argv[1]:
        sel=[int(x) for x in sys.argv[1].split(",")]
        w=int(sys.argv[2]) if len(sys.argv)>2 else 3
        print("retry %r"%sel, flush=True)
        with ThreadPoolExecutor(max_workers=w) as ex:
            for r in ex.map(one, [JOBS[i] for i in sel]):
                print(r, flush=True)
        raise SystemExit(0)
    a=int(sys.argv[1]) if len(sys.argv)>1 else 0
    b=int(sys.argv[2]) if len(sys.argv)>2 else len(JOBS)
    w=int(sys.argv[3]) if len(sys.argv)>3 else 8
    print("jobs %d..%d of %d"%(a,b,len(JOBS)), flush=True)
    with ThreadPoolExecutor(max_workers=w) as ex:
        for r in ex.map(one, JOBS[a:b]):
            print(r, flush=True)
