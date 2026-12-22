"""AdsAof Report V3.5: full offline and online editor, owner-scoped APIs."""
import os, secrets, hashlib, json, time, threading, uuid, re, calendar
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from collections import defaultdict
from functools import wraps
from dotenv import load_dotenv
from flask import Flask, request, session, jsonify, render_template, g, send_file
import sqlite3
import storage as store
import io
from reports import parse_report, KINDS, num, integer, day, sub, roll, describe, blank

load_dotenv(Path(__file__).parent/".env")
if store.MODE=="local":store.init_local()
app=Flask(__name__)
app.config.update(SECRET_KEY=(os.getenv("FLASK_SECRET_KEY") or store.local_secret()) if store.MODE=="local" else os.getenv("FLASK_SECRET_KEY"),MAX_CONTENT_LENGTH=11*1024*1024,
    SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE="Lax",SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE")=="1",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),SESSION_REFRESH_EACH_REQUEST=False)
TZ=ZoneInfo("Asia/Bangkok")
MODE=store.MODE
def ready():
    if not app.secret_key or len(app.secret_key)<32:return False
    if MODE=="local":return store.DB.is_file()
    return store.cloud_login_ready() and app.config["SESSION_COOKIE_SECURE"]
def today():return datetime.now(TZ).date()
def db():
    if "db" not in g:
        g.db=store.connect(store.DB)
        g.db.execute("BEGIN IMMEDIATE" if request.method=="POST" else "BEGIN")
    return g.db
@app.teardown_appcontext
def close(error):
    try:
        c=g.pop("db",None)
        if c:c.close()
    finally:
        if g.pop("data_lock",False):store.DATA_LOCK.release()
def adapt_params(params):return tuple(store.adapt(v) for v in params)
def translate(sql):return sql.replace("shoopy.","").replace("%s","?")
def q(sql,params=()):return db().execute(translate(sql),adapt_params(params)).fetchall()
def one(sql,params=()):return db().execute(translate(sql),adapt_params(params)).fetchone()
def execute(sql,params=()):return db().execute(translate(sql),adapt_params(params))
def commit():
    db().execute("UPDATE meta SET revision=revision+1 WHERE id=1")
    db().commit()
    if MODE=="cloud":store.cloud_publish()
    else:store.WAKE.set()
def csrf():
    if not session.get("csrf"):session["csrf"]=secrets.token_urlsafe(32)
    return session["csrf"]
def user():
    uid=session.get("uid")
    if not uid:return None
    m=store.get_member(uid)
    if m and m.pop("auth_version")==session.get("auth_version"):return m
    return None
def auth(admin=False):
    def wrap(fn):
        @wraps(fn)
        def inner(*a,**kw):
            if not ready():return jsonify(error="ตั้งค่าโปรแกรมก่อนใช้งาน"),503
            g.member=user()
            if not g.member:return jsonify(error="โปรดเข้าสู่ระบบใหม่"),401
            if admin and g.member["role"]!="admin":return jsonify(error="เฉพาะผู้ดูแลระบบ"),403
            return fn(*a,**kw)
        return inner
    return wrap
@app.before_request
def guard():
    if request.method in ("POST","PUT","DELETE"):
        if not session.get("csrf") or not secrets.compare_digest(request.headers.get("X-CSRF-Token",""),session["csrf"]):return jsonify(error="เซสชันหมดอายุ โปรดรีเฟรชหน้า"),403
    if request.path.startswith("/api/") and request.path!="/api/logout":
        if not ready():return jsonify(error="ตั้งค่าโปรแกรมก่อนใช้งาน"),503
        store.DATA_LOCK.acquire();g.data_lock=True
        if MODE=="cloud":store.refresh_cloud()

@app.after_request
def headers(r):
    r.headers["X-Content-Type-Options"]="nosniff";r.headers["X-Frame-Options"]="DENY";r.headers["Referrer-Policy"]="same-origin"
    r.headers["Content-Security-Policy"]="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'self'"
    if request.path.startswith("/api") or request.path=="/":r.headers["Cache-Control"]="no-store"
    return r
@app.errorhandler(ValueError)
def bad(e):return jsonify(error=str(e)),400
@app.errorhandler(413)
def too_big(e):return jsonify(error="ไฟล์ใหญ่เกิน 10 MB"),413
@app.errorhandler(Exception)
def failure(e):
    from werkzeug.exceptions import HTTPException
    if isinstance(e,HTTPException):return jsonify(error=e.description),e.code
    app.logger.error("Request failed: %s",type(e).__name__)
    return jsonify(error="ระบบทำงานไม่สำเร็จ กรุณาตรวจสอบฐานข้อมูลและการตั้งค่า"),500
@app.get("/")
def index():
    # No real data or credentials are embedded in the HTML.
    if not app.secret_key:return "Missing FLASK_SECRET_KEY in .env",503
    return render_template("index.html",csrf=csrf(),configured=ready(),today=today().isoformat(),mode=MODE)
attempts={}; guard_lock=threading.Lock()
@app.post("/api/login")
def login():
    if not ready():return jsonify(error="ตั้งค่าโปรแกรมก่อนใช้งาน"),503
    b=request.get_json() or {};email=str(b.get("email","")).strip().lower();pwd=str(b.get("password",""))
    if not email or not pwd or len(email)>254 or len(pwd)>1024:raise ValueError("กรอกอีเมลและรหัสผ่าน")
    now=time.monotonic();ip=request.remote_addr or "unknown"
    with guard_lock:
        for k in list(attempts):
            if now-attempts[k][0]>300:del attempts[k]
        for k,limit in [(("email",email),5),(("ip",ip),30)]:
            t,n=attempts.get(k,(now,0))
            if n>=limit:return jsonify(error="ลองใหม่ในอีก 5 นาที"),429
        for k in (("email",email),("ip",ip)):
            t,n=attempts.get(k,(now,0));attempts[k]=(t,n+1)
    m=store.verify_local(email,pwd)
    if not m:return jsonify(error="อีเมลหรือรหัสผ่านไม่ถูกต้อง"),401
    with guard_lock:
        attempts.pop(("email",email),None)
        t,n=attempts.get(("ip",ip),(now,0));attempts[("ip",ip)]=(t,max(0,n-1))
    session.clear();session.permanent=True;session["uid"]=m["id"];session["auth_version"]=m["auth_version"]
    return jsonify(csrf=csrf())
@app.post("/api/logout")
def logout():
    session.clear();return jsonify(csrf=csrf())
def owner_scope():
    if g.member["role"]!="admin":return g.member["id"]
    return getattr(g,"scope_owner",None)
def scope_sql(column="account"):
    owner=owner_scope()
    if owner is None:return "",()
    return f" and {column} in (select id from accounts where owner_id=%s)",(owner,)
def account_id(v,all_ok=False,active=True):
    if all_ok and v=="all":return None
    try:key=str(uuid.UUID(str(v)))
    except:raise ValueError("กรุณาเลือกบัญชี")
    w,p=scope_sql("id")
    if not one("select id from accounts where id=%s"+(" and active=1" if active and g.member["role"]!="admin" else "")+w,(key,*p)):
        from werkzeug.exceptions import Forbidden
        raise Forbidden("ไม่พบบัญชีที่มีสิทธิ์ใช้งาน")
    return key
def date_range(start,end):
    a=date.fromisoformat(day(start));b=date.fromisoformat(day(end))
    if a>b or (b-a).days>365:raise ValueError("ช่วงวันที่ต้องไม่เกิน 366 วัน และเริ่มก่อนสิ้นสุด")
    return a,b
def params_for(a,b,account):
    w,p=scope_sql()
    return ((" and account=%s" if account else "")+w,(a,b,*((account,) if account else ()),*p))
def data_range(a,b,account):
    wh,p=params_for(a,b,account)
    rows=q("""select account,day,kind,slot,sub1,sub2,order_id,canceled,confirmed,gmv,commission,shopee,seller,spend,fb_clicks,clicks
      from shoopy.report_rows where day between %s and %s"""+wh+" limit 250001",p)
    if len(rows)>250000:raise ValueError("ข้อมูลเกิน 250,000 แถวในช่วงนี้ กรุณาลดช่วงวันหรือเลือกบัญชี")
    vs=q("select account,day,sub1,vst from shoopy.visitors where day between %s and %s"+wh,p)
    return rows,vs
def metrics(rows,vs,rates,key,extra=Decimal(0)):
    groups=roll(rows,vs,key); vat,fee,tax=rates
    # Dates/accounts with each source. Missing data must not be interpreted as zero.
    coverage=defaultdict(set)
    for r in rows:coverage[r["kind"]].add((r["account"],r["day"]))
    def decorate(g):
        m=describe(g,vat,fee,tax,extra)
        if coverage["ads"]!=coverage["clicks"] or not coverage["ads"]:m["shopee_fb"]=None
        if coverage["ads"]!=coverage["orders"] or not coverage["ads"]:m["order_cost_pct"]=None;m["roi"]=None
        return m
    return groups,decorate,coverage
def recommendation(m):
    if m["roi"] is None:return "ข้อมูลไม่ครบ"
    if m["roi"]>=0:return "กำไร / ติดตาม"
    if m["roi"]>=-20:return "ดี"
    if m["roi"]>=-50:return "เฝ้าระวัง"
    return "ควรพิจารณาหยุด"
@app.get("/api/bootstrap")
@auth()
def bootstrap():
    m=g.member; w,p=scope_sql("a.id")
    ac=q("select a.id,a.name,a.active,a.owner_id,coalesce(u.display_name,'(ยังไม่ได้กำหนดเจ้าของ)') as owner_name from accounts a left join access_members u on u.id=a.owner_id where 1=1"+w+" order by a.name,a.id",p)
    # User receives their own accounts only. Admin can see ownership and filter by member.
    if m["role"]!="admin":
        for row in ac:row.pop("owner_name",None);row.pop("owner_id",None)
    rates=one("select vat,fee,tax from shoopy.settings where id=1")
    w,p=scope_sql()
    latest=one("select max(day) as day from shoopy.report_rows where 1=1"+w,p)
    members=store.local_members() if m["role"]=="admin" else []
    owners=q("select id,display_name,email,active from access_members order by display_name") if m["role"]=="admin" else []
    return jsonify(member=m,accounts=ac,rates=rates,latest=latest["day"].isoformat() if latest["day"] else None,members=members,owners=owners,mode=MODE,sync=visible_sync())
@app.get("/api/dashboard")
@auth()
def dashboard():
    owner=request.args.get("owner","all")
    if owner!="all" and g.member["role"]=="admin":
        try:g.scope_owner=str(uuid.UUID(owner))
        except ValueError:raise ValueError("รหัสเจ้าของไม่ถูกต้อง")
    a,b=date_range(request.args.get("start"),request.args.get("end"));account=account_id(request.args.get("account"),True)
    wh,p=params_for(a,b,account);rates=one("select vat,fee,tax from shoopy.settings where id=1");rates=tuple(rates[k] for k in ("vat","fee","tax"))
    rows,vs=data_range(a,b,account)
    aw,ap=scope_sql("a.id")
    accounts={r["id"]:r["name"]+(" · "+r["owner_name"] if g.member["role"]=="admin" else "") for r in q("select a.id,a.name,coalesce(u.display_name,'ยังไม่ได้กำหนดเจ้าของ') as owner_name from accounts a left join access_members u on u.id=a.owner_id where 1=1"+aw,ap)}
    incomes=q("select id,account,day,name,amount,status,note from shoopy.income where day between %s and %s"+wh+" order by day,id",p)
    notes=q("select account,day,sub1,sub2,note from shoopy.notes where day between %s and %s"+wh+" order by day",p)
    extra=sum((r["amount"] for r in incomes),Decimal(0))
    allg,dec,cov=metrics(rows,vs,rates,lambda r:0,extra)
    total=dec(allg.get(0,blank()))
    total["paid_extra"]=float(sum((r["amount"] for r in incomes if r["status"]=="paid"),Decimal(0)))
    def groups_table(key,labels,with_vst=True):
        gg=roll(rows,vs if with_vst else [],key)
        result=[]
        for k,gp in gg.items():
            if not isinstance(k,tuple):k=(k,)
            m=describe(gp,*rates)
            # Group comparison valid only when sources align for each date/account in scope.
            if cov["ads"]!=cov["clicks"] or not cov["ads"]:m["shopee_fb"]=None
            if cov["ads"]!=cov["orders"] or not cov["ads"]:m["roi"]=None;m["order_cost_pct"]=None
            item=dict(zip(labels,k));item.update(m);item["recommendation"]=recommendation(m)
            result.append(item)
        return result
    daily=groups_table(lambda r:(r["day"],r["account"]),("day","account"))
    for r in daily:
        key=(r["account"],r["day"])
        r["sources"]=[k for k in KINDS if key in cov[k]]
        if "ads" in r["sources"] and "clicks" in r["sources"] and r["fb_clicks"]:
            r["shopee_fb"]=r["clicks"]/r["fb_clicks"]*100
        else:r["shopee_fb"]=None
        if "ads" in r["sources"] and "orders" in r["sources"] and r["cost"]:
            r["roi"]=r["profit"]/r["cost"]*100;r["order_cost_pct"]=r["orders"]/r["cost"]*100
        else:r["roi"]=None;r["order_cost_pct"]=None
        r["account_name"]=accounts.get(r["account"],"")
    s1=groups_table(lambda r:(r["account"],r["sub1"]),("account","sub1"))
    s2=groups_table(lambda r:(r["account"],r["sub1"],r["sub2"]),("account","sub1","sub2"),False)
    for r in s1+s2:r["account_name"]=accounts.get(r["account"],"")
    for r in s2:
        r["note_count"]=sum(1 for n in notes if (n["account"],n["sub1"],n["sub2"])==(r["account"],r["sub1"],r["sub2"]))
    month=date.fromisoformat((request.args.get("month") or b.isoformat()[:7])+"-01")
    last=month.replace(day=calendar.monthrange(month.year,month.month)[1])
    goalrows,goalvs=(rows,vs) if (a,b)==(month,last) else data_range(month,last,account)
    gr=roll(goalrows,goalvs,lambda r:(r["account"],1 if r["day"].day<=15 else 2,r["sub1"]))
    gw,pp=params_for(month,month,account)
    existing=q("select account,month,half,sub1,spend,orders,vst from shoopy.goals where month between %s and %s"+gw,pp)
    gg={(r["account"],r["half"],r["sub1"]):r for r in existing}
    goaldata=[]
    for k in sorted(set(gr)|set(gg),key=lambda x:(x[1],str(x[0]),x[2])):
        m=describe(gr.get(k,blank()),*rates);t=gg.get(k,{})
        goaldata.append(dict(account=k[0],account_name=accounts.get(k[0],""),half=k[1],sub1=k[2],saved=k in gg,actual={x:m[x] for x in ("spend","orders","vst")},target={x:float(t.get(x,0)) for x in ("spend","orders","vst")}))
    # File history is independent of the report date range. Deleted files are
    # retained as tombstones for two-way sync/audit, but not in the active list.
    hw,hp=scope_sql()
    query=" where status='imported'"+(" and account=%s" if account else "")+hw
    params=(*((account,) if account else ()),*hp)
    search=str(request.args.get("history_search","")).strip()[:240]
    if search:
        query+=" and instr(lower(filename), lower(%s))>0"
        params=(*params,search)
    page=max(1,min(100000,int(request.args.get("history_page",1))))
    size=25
    history_total=one("select count(*) as total from imports"+query,params)["total"]
    pages=max(1,(history_total+size-1)//size)
    page=min(page,pages)
    history=q("select id,account,kind,slot,filename,dates,row_count,status,created_at,archive_path is not null as archived from imports"+query+" order by created_at desc,id desc limit %s offset %s",(*params,size,(page-1)*size))
    ids=[x["id"] for x in history]
    counts={}
    if ids:
        counts={r["import_id"]:r["cnt"] for r in q("select import_id,count(*) as cnt from report_rows where import_id in ("+",".join(["%s"]*len(ids))+") group by import_id",ids)}
    for x in history:
        x["account_name"]=accounts.get(x["account"],"")
        x["active_rows"]=counts.get(x["id"],0)
    for x in incomes+notes+vs:x["account_name"]=accounts.get(x["account"],"")
    # Serialize day explicitly; Flask otherwise uses HTTP-date.
    for x in daily+incomes+notes+vs:x["day"]=x["day"].isoformat()
    for x in history:x["dates"]=[str(d) for d in x["dates"]];x["created_at"]=x["created_at"].astimezone(TZ).strftime("%Y-%m-%d %H:%M")
    return jsonify(total=total,daily=sorted(daily,key=lambda r:r["day"],reverse=True),sub1=sorted(s1,key=lambda r:r["spend"],reverse=True),sub2=sorted(s2,key=lambda r:r["spend"],reverse=True),goals=goaldata,visitors=sorted(vs,key=lambda x:x["day"],reverse=True),month=month.strftime("%Y-%m"),incomes=incomes,notes=notes,history=history,history_total=history_total,history_page=page,history_pages=pages,coverage={k:len(cov[k]) for k in KINDS},aligned=(cov["ads"]==cov["orders"]==cov["clicks"] and bool(cov["ads"])),profit_aligned=(cov["ads"]==cov["orders"] and bool(cov["ads"])))
def import_file(account,kind,slot,filename,data,actor,archive=True):
    if kind not in KINDS or slot not in (1,2,3) or (kind!="ads" and slot!=1):raise ValueError("ประเภทหรือช่องรายงานไม่ถูกต้อง")
    if not data or len(data)>10*1024*1024:raise ValueError("ขนาดไฟล์ต้องไม่เกิน 10 MB")
    parsed=parse_report(data,filename,kind)
    dates=sorted({r["day"] for r in parsed})
    upload_id=str(uuid.uuid4());ext=Path(filename).suffix.lower()
    path=f"{today().isoformat()}/{account}/{kind}/{upload_id}{ext}"
    # Archive locally BEFORE DB transaction commits. No network dependency.
    store.write_archive(path,data)
    execute("""insert into imports(id,account,kind,slot,filename,archive_path,sha256,dates,row_count,status,actor)
      values(%s,%s,%s,%s,%s,%s,%s,%s,%s,'imported',%s)""",(upload_id,account,kind,slot,filename,path,hashlib.sha256(data).hexdigest(),dates,len(parsed),actor))
    placeholders=",".join(["%s"]*len(dates))
    execute("delete from report_rows where account=%s and kind=%s and slot=%s and day in ("+placeholders+")",(account,kind,slot,*dates))
    fields=("order_id","canceled","confirmed","gmv","commission","shopee","seller","spend","fb_clicks","clicks")
    defaults=("",False,False,0,0,0,0,0,0,0)
    records=[adapt_params((account,r["day"],kind,slot,upload_id,r["sub1"],r["sub2"],*(r.get(f,d) for f,d in zip(fields,defaults)),r["raw"])) for r in parsed]
    db().executemany("""insert into report_rows(account,day,kind,slot,import_id,sub1,sub2,order_id,canceled,confirmed,gmv,commission,shopee,seller,spend,fb_clicks,clicks,raw)
          values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",records)
    commit()
    return dict(rows=len(parsed),dates=dates,filename=filename)
@app.post("/api/upload")
@auth()
def upload():
    ac=account_id(request.form.get("account"));kind=request.form.get("kind");slot=int(request.form.get("slot",1))
    if request.form.get("confirmed")!="yes":raise ValueError("ยืนยันว่าไฟล์เป็นข้อมูลครบทั้งวันก่อน")
    f=request.files.get("file")
    if not f or not f.filename:raise ValueError("เลือกไฟล์")
    name=Path(f.filename.replace("\\","/")).name[:240]
    return jsonify(import_file(ac,kind,slot,name,f.read(),g.member["id"]))
@app.get("/api/archive/<uuid:uid>")
@auth()
def archive(uid):
    w,p=scope_sql()
    item=one("select filename,archive_path,sha256 from shoopy.imports where id=%s and status='imported'"+w,(uid,*p))
    if not item or not item["archive_path"]:raise ValueError("ไม่พบไฟล์ต้นฉบับ")
    data=store.get_archive(item["archive_path"],item["sha256"])
    return send_file(io.BytesIO(data),as_attachment=True,download_name=item["filename"],mimetype="application/octet-stream")
@app.post("/api/reprocess")
@auth(admin=True)
def reprocess():
    b=request.get_json();item=one("select * from shoopy.imports where id=%s",(str(uuid.UUID(b["id"])),))
    if not item or item["status"]!="imported" or not item["archive_path"] or b.get("confirm")!="REPLACE":raise ValueError("ต้องยืนยันการแทนที่")
    ac=account_id(item["account"])
    data=store.get_archive(item["archive_path"],item["sha256"])
    return jsonify(import_file(ac,item["kind"],item["slot"],item["filename"],data,g.member["id"]))
@app.post("/api/import-delete")
@auth()
def delete_import():
    b=request.get_json() or {}
    try:uid=str(uuid.UUID(str(b.get("id",""))))
    except (ValueError,TypeError):raise ValueError("รหัสไฟล์ไม่ถูกต้อง")
    if b.get("confirm")!="DELETE":raise ValueError("กรุณายืนยันการลบไฟล์")
    w,p=scope_sql()
    item=one("select id,account,status from imports where id=%s"+w,(uid,*p))
    if not item or item["status"]!="imported":raise ValueError("ไม่พบไฟล์ที่มีสิทธิ์ลบ หรือไฟล์ถูกลบแล้ว")
    account_id(item["account"])
    # Do not delete by day: a newer upload may have replaced some/all dates.
    # Keep a tombstone and original archive for sync, audit and recovery.
    count=execute("delete from report_rows where import_id=%s and account=%s",(uid,item["account"])).rowcount
    execute("update imports set status='deleted' where id=%s",(uid,))
    commit()
    return jsonify(rows=count,id=uid)

@app.post("/api/delete-day")
@auth(admin=True)
def delete_day():
    b=request.get_json();ac=account_id(b.get("account"));d=day(b.get("day"));k=b.get("kind");s=int(b.get("slot",1))
    if k not in KINDS or s not in (1,2,3) or (k!="ads" and s!=1) or b.get("confirm")!="DELETE":raise ValueError("ยืนยันการลบให้ถูกต้อง")
    count=execute("delete from shoopy.report_rows where account=%s and day=%s and kind=%s and slot=%s",(ac,d,k,s)).rowcount
    execute("insert into imports(id,account,kind,slot,filename,dates,row_count,status,actor) values(%s,%s,%s,%s,%s,%s,%s,'deleted',%s)",(str(uuid.uuid4()),ac,k,s,"ลบข้อมูลรายวัน",[d],count,g.member["id"]));commit()
    return jsonify(rows=count)
def clean(v,maxlen=200,required=True):
    x=str(v or "").strip()
    if (required and not x) or len(x)>maxlen:raise ValueError("ข้อความไม่ถูกต้องหรือยาวเกินกำหนด")
    return x
def nonnegative(v):
    x=num(v,False)
    if x<0:raise ValueError("จำนวนเงินต้องไม่ติดลบ")
    return x
@app.post("/api/visitor")
@auth()
def visitor():
    j=request.get_json();ac=account_id(j.get("account"));d=day(j.get("day"));s=sub(j.get("sub1"));n=integer(j.get("vst"))
    execute("insert into shoopy.visitors(account,day,sub1,vst) values(%s,%s,%s,%s) on conflict(account,day,sub1) do update set vst=excluded.vst",(ac,d,s,n));commit();return jsonify(ok=True)
@app.post("/api/visitor-delete")
@auth(admin=True)
def visitor_delete():
    j=request.get_json();ac=account_id(j.get("account"),active=False)
    if j.get("confirm")!="DELETE":raise ValueError("โปรดยืนยันการลบ VST")
    count=execute("delete from visitors where account=%s and day=%s and sub1=%s",(ac,day(j.get("day")),sub(j.get("sub1")))).rowcount
    if not count:raise ValueError("ไม่พบรายการ VST")
    commit();return jsonify(ok=True)
@app.post("/api/income")
@auth()
def income():
    j=request.get_json();ac=account_id(j.get("account"));d=day(j.get("day"));name=clean(j.get("name"));amt=nonnegative(j.get("amount"));st=j.get("status");note=clean(j.get("note"),500,False)
    if st not in ("pending","paid"):raise ValueError("สถานะไม่ถูกต้อง")
    if j.get("id"):
        if not execute("update shoopy.income set day=%s,name=%s,amount=%s,status=%s,note=%s where id=%s and account=%s",(d,name,amt,st,note,str(uuid.UUID(j["id"])),ac)).rowcount:raise ValueError("ไม่พบรายการ")
    else:execute("insert into income(id,account,day,name,amount,status,note) values(%s,%s,%s,%s,%s,%s,%s)",(str(uuid.uuid4()),ac,d,name,amt,st,note))
    commit();return jsonify(ok=True)
@app.post("/api/income-delete")
@auth()
def income_delete():
    j=request.get_json();w,p=scope_sql()
    if not execute("delete from shoopy.income where id=%s"+w,(str(uuid.UUID(j["id"])),*p)).rowcount:raise ValueError("ไม่พบรายการที่มีสิทธิ์")
    commit();return jsonify(ok=True)
@app.post("/api/goal")
@auth()
def goal():
    j=request.get_json();ac=account_id(j.get("account"));m=date.fromisoformat(j["month"]+"-01");h=int(j["half"])
    if h not in (1,2):raise ValueError("รอบไม่ถูกต้อง")
    execute("""insert into shoopy.goals(account,month,half,sub1,spend,orders,vst) values(%s,%s,%s,%s,%s,%s,%s)
      on conflict(account,month,half,sub1) do update set spend=excluded.spend,orders=excluded.orders,vst=excluded.vst""",(ac,m,h,sub(j["sub1"]),nonnegative(j["spend"]),integer(j["orders"]),integer(j["vst"])));commit();return jsonify(ok=True)
@app.post("/api/goal-delete")
@auth(admin=True)
def goal_delete():
    j=request.get_json();ac=account_id(j.get("account"),active=False);m=date.fromisoformat(j["month"]+"-01");h=int(j["half"])
    if h not in (1,2) or j.get("confirm")!="DELETE":raise ValueError("โปรดยืนยันการลบเป้าหมาย")
    count=execute("delete from goals where account=%s and month=%s and half=%s and sub1=%s",(ac,m,h,sub(j["sub1"]))).rowcount
    if not count:raise ValueError("ไม่พบเป้าหมายที่บันทึก")
    commit();return jsonify(ok=True)
@app.post("/api/note")
@auth()
def note():
    j=request.get_json();ac=account_id(j.get("account"));d=day(j.get("day"));s1=sub(j.get("sub1"));s2=sub(j.get("sub2"));n=clean(j.get("note"),1000,False)
    if n:execute("insert into shoopy.notes(account,day,sub1,sub2,note) values(%s,%s,%s,%s,%s) on conflict(account,day,sub1,sub2) do update set note=excluded.note",(ac,d,s1,s2,n))
    else:execute("delete from shoopy.notes where account=%s and day=%s and sub1=%s and sub2=%s",(ac,d,s1,s2))
    commit();return jsonify(ok=True)
@app.post("/api/account")
@auth()
def account():
    j=request.get_json();name=clean(j.get("name"),80);admin=g.member["role"]=="admin"
    owner=g.member["id"]
    if j.get("id"):
        key=account_id(j["id"],active=False)
        old=one("select owner_id from accounts where id=%s",(key,))
        owner=old["owner_id"]
        if admin and j.get("owner_id"):owner=str(uuid.UUID(j["owner_id"]))
        if owner!=old["owner_id"] and j.get("transfer_confirm")!="TRANSFER":raise ValueError("ยืนยันการย้ายข้อมูลทั้งบัญชี")
        if owner!=old["owner_id"] and not one("select id from access_members where id=%s and active=1",(owner,)):raise ValueError("เจ้าของใหม่ต้องเป็นสมาชิกที่ใช้งาน")
        execute("update accounts set name=%s,active=%s,owner_id=%s where id=%s",(name,bool(j.get("active",True)),owner,key))
    else:
        if admin and j.get("owner_id"):owner=str(uuid.UUID(j["owner_id"]))
        if not one("select id from access_members where id=%s and active=1",(owner,)):raise ValueError("เจ้าของต้องเป็นสมาชิกที่ใช้งาน")
        execute("insert into accounts(id,name,owner_id) values(%s,%s,%s)",(str(uuid.uuid4()),name,owner))
    commit();return jsonify(ok=True)
def backup_before_delete():
    # Local backups are immutable per operation (daily backups may be overwritten later).
    # Cloud already has an immutable encrypted previous snapshot in Supabase.
    if MODE=="local":
        stamp=datetime.now(TZ).strftime("%Y%m%d-%H%M%S-%f")
        path=store.BACKUPS/f"pre-delete-{stamp}-{uuid.uuid4().hex[:8]}.db"
        try:store.backup_db(store.DB,path)
        except Exception:
            path.unlink(missing_ok=True)
            raise ValueError("สำรองข้อมูลก่อนลบไม่สำเร็จ จึงยังไม่ได้ลบ กรุณาตรวจพื้นที่จัดเก็บ")

def remove_account(key):
    # Keep originals on disk/in private encrypted storage; remove all live rows atomically.
    # Child tables must be removed before their parent (FK checks remain enabled).
    for table in ("report_rows","imports","visitors","income","goals","notes"):
        execute(f"delete from {table} where account=%s",(key,))
    execute("delete from accounts where id=%s",(key,))

@app.post("/api/account-delete")
@auth()
def account_delete():
    j=request.get_json() or {}
    if j.get("confirm")!="DELETE_ACCOUNT":raise ValueError("กรุณายืนยันการลบบัญชี Shopee")
    key=account_id(j.get("id"),active=False)
    backup_before_delete()
    remove_account(key)
    commit()
    return jsonify(ok=True,id=key)

@app.post("/api/member-delete")
@auth(admin=True)
def member_delete():
    j=request.get_json() or {}
    if j.get("confirm")!="DELETE_USER_WITH_ACCOUNTS":raise ValueError("กรุณายืนยันการลบสมาชิกพร้อมบัญชีและข้อมูล")
    try:uid=str(uuid.UUID(str(j.get("id",""))))
    except (ValueError,TypeError):raise ValueError("รหัสสมาชิกไม่ถูกต้อง")
    target=one("select id,role from members where id=%s",(uid,))
    if not target:raise ValueError("ไม่พบสมาชิก")
    if uid==g.member["id"] or target["role"]!="user":
        from werkzeug.exceptions import Forbidden
        raise Forbidden("ลบได้เฉพาะสมาชิก User ไม่สามารถลบ Admin")
    accounts=q("select id from accounts where owner_id=%s",(uid,))
    # Confirm the same set of accounts the Admin saw; don't delete newly added/transferred-in accounts silently.
    expected=j.get("account_ids")
    if not isinstance(expected,list) or any(not isinstance(x,str) for x in expected) or sorted(expected)!=sorted(a["id"] for a in accounts):
        return jsonify(error="บัญชีของสมาชิกเปลี่ยนแปลง กรุณาโหลดข้อมูลและยืนยันใหม่"),409
    backup_before_delete()
    for a in accounts:remove_account(a["id"])
    execute("delete from access_members where id=%s",(uid,))
    execute("delete from members where id=%s",(uid,))
    commit()
    return jsonify(ok=True,accounts=len(accounts))

@app.post("/api/settings")
@auth(admin=True)
def settings():
    j=request.get_json();v=[nonnegative(j.get(k)) for k in ("vat","fee","tax")]
    if any(x>100 for x in v):raise ValueError("อัตราต้องไม่เกิน 100%")
    execute("update shoopy.settings set vat=%s,fee=%s,tax=%s where id=1",v);commit();return jsonify(ok=True)
@app.post("/api/member")
@auth(admin=True)
def member():
    j=request.get_json();uid=str(uuid.UUID(j["id"])) if j.get("id") else None
    store.set_member(j.get("email",""),j.get("display_name",""),j.get("role","user"),bool(j.get("active")),j.get("password",""),uid,g.member["id"])
    if MODE=="cloud":store.cloud_publish()
    return jsonify(ok=True)
def visible_sync():
    status=store.sync_status()
    if g.member["role"]!="admin":
        for k in ("local_revision","remote_revision","pending","last_backup"):status.pop(k,None)
        if status.get("status")=="conflict":status["message"]="พบข้อมูลชนกัน กรุณาติดต่อผู้ดูแลระบบ"
    return status
@app.get("/api/sync-status")
@auth()
def sync_status():return jsonify(visible_sync())
@app.post("/api/sync-now")
@auth(admin=True)
def sync_now():
    store.WAKE.set()
    return jsonify(ok=True)
@app.errorhandler(store.RemoteError)
def remote_failure(e):return jsonify(error=str(e)+(" · หากบันทึกไม่แน่ชัด ให้โหลดข้อมูลใหม่ก่อนลองอีกครั้ง" if MODE=="cloud" and request.method=="POST" else "")),503
@app.errorhandler(store.MergeConflict)
def conflict_failure(e):return jsonify(error=str(e)+" · โหลดข้อมูลใหม่ก่อนทำรายการอีกครั้ง"),409
@app.errorhandler(sqlite3.IntegrityError)
def integrity(e):return jsonify(error="ข้อมูลซ้ำหรือไม่ถูกต้อง กรุณาตรวจสอบชื่อบัญชี/อีเมล"),400
if __name__=="__main__":
    if not ready():raise SystemExit("Set .env first (see INSTALL_TH.md)")
    if MODE=="local":store.start_worker()
    app.run(host="127.0.0.1",port=8080,debug=False)
