"""AdsAof Report V3.1 — encrypted snapshots, atomic cloud CAS, local three-way sync."""
import os, sqlite3, uuid, json, secrets, hashlib, gzip, tempfile, shutil, time, threading, io, re
from contextlib import closing
from pathlib import Path
from datetime import datetime, date, timezone
from decimal import Decimal
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from zoneinfo import ZoneInfo
from dotenv import load_dotenv
from werkzeug.security import generate_password_hash, check_password_hash
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from merge import merge_snapshots,MergeConflict

ROOT=Path(__file__).resolve().parent
load_dotenv(ROOT/'.env')
MODE=os.environ.get('APP_MODE','local').lower()
if MODE not in ('local','cloud'):raise RuntimeError('APP_MODE must be local or cloud')
DATA=Path(os.getenv('SHOOPY_DATA_DIR') or (ROOT/'data')).expanduser().resolve()
DB=DATA/'shoopy.db'
AUTH=DATA/'accounts_private.db' # V2 migration source only
UPLOADS=DATA/'uploads';BACKUPS=DATA/'backups';STATE=DATA/'sync_v3_state.json'
BASES=DATA/'sync_base_v3'
BUCKET='shoopy-hybrid-v3'
MAX_SNAPSHOT=45*1024*1024
MAX_DB=300*1024*1024
TZ=ZoneInfo('Asia/Bangkok')
DECIMALS={'vat','fee','tax','gmv','commission','shopee','seller','spend','amount'}
DATE_FIELDS={'day','month'}
DATA_LOCK=threading.RLock()
SYNC_LOCK=threading.Lock()
STATE_LOCK=threading.RLock()
WAKE=threading.Event()
STARTED=False
CLOUD_HEAD=None
CLOUD_DIRTY=True
state={'status':'disabled','message':'ยังไม่ได้ตั้งค่า Supabase','last_sync':None,'remote_revision':None,'last_backup':None}
def iso_now():return datetime.now(timezone.utc).isoformat()
def row_factory(cur,row):
    out={}
    for col,val in zip(cur.description,row):
        k=col[0]
        if val is not None:
            if k in DECIMALS:val=Decimal(str(val))
            elif k in DATE_FIELDS:val=date.fromisoformat(val)
            elif k in ('created_at','last_login'):val=datetime.fromisoformat(val)
            elif k=='dates':val=json.loads(val)
        out[k]=val
    return out
def adapt(v):
    if isinstance(v,(Decimal,uuid.UUID)):return str(v)
    if isinstance(v,(datetime,date)):return v.isoformat()
    if isinstance(v,(list,dict)):return json.dumps(v,ensure_ascii=False,separators=(',',':'))
    return v
def connect(path=DB,readonly=False):
    p=Path(path)
    c=sqlite3.connect(p.as_uri()+'?mode=ro' if readonly else str(p),uri=readonly,timeout=20)
    c.row_factory=row_factory
    c.execute('PRAGMA busy_timeout=20000')
    c.execute('PRAGMA foreign_keys=ON')
    if readonly:
        c.execute('PRAGMA query_only=ON')
        c.execute('PRAGMA trusted_schema=OFF')
    return c
def init_dirs():
    DATA.mkdir(parents=True,exist_ok=True)
    for p in (UPLOADS,BACKUPS,BASES):p.mkdir(exist_ok=True)
def rebuild_directory(c,create_default=False):
    c.execute('DELETE FROM access_members')
    c.execute('INSERT INTO access_members(id,email,display_name,role,active) SELECT id,email,display_name,role,active FROM members')
    admin=c.execute("SELECT id FROM members WHERE role='admin' AND active=1 ORDER BY id LIMIT 1").fetchone()
    if admin:
        c.execute('UPDATE accounts SET owner_id=? WHERE owner_id IS NULL',(admin['id'],))
        if create_default and not c.execute('SELECT 1 FROM accounts LIMIT 1').fetchone():c.execute('INSERT INTO accounts(id,name,owner_id) VALUES(?,?,?)',(str(uuid.uuid4()),'MAIN',admin['id']))
def backup_db(source,target):
    with closing(sqlite3.connect(Path(source).resolve().as_uri()+'?mode=ro',uri=True)) as src, closing(sqlite3.connect(target)) as dst:
        src.backup(dst);dst.execute('PRAGMA journal_mode=DELETE');dst.commit()
def init_local():
    if MODE!='local':raise RuntimeError('Local setup only')
    init_dirs()
    with DATA_LOCK:
        with closing(connect(DB)) as c:
            exists=c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone()
            meta=c.execute('SELECT * FROM meta WHERE id=1').fetchone() if exists else None
            if meta and meta['schema_version']==1:raise RuntimeError('Please upgrade V1 to V2 before V3.')
            if meta and meta['schema_version'] not in (2,3):raise RuntimeError('Unsupported database schema')
            if meta and meta['schema_version']==2:
                if not AUTH.is_file() and c.execute('SELECT 1 FROM access_members LIMIT 1').fetchone():raise RuntimeError('Missing accounts_private.db; restore the V2 private database before migration.')
                stamp=datetime.now(TZ).strftime('%Y%m%d-%H%M%S-%f')
                backup_db(DB,BACKUPS/f'pre-v3-business-{stamp}.db')
                if AUTH.is_file():backup_db(AUTH,BACKUPS/f'pre-v3-private-{stamp}.db')
            c.execute('PRAGMA journal_mode=DELETE')
            c.executescript((ROOT/'local_schema.sql').read_text(encoding='utf-8'))
            c.execute('BEGIN IMMEDIATE')
            try:
                if meta and meta['schema_version']==2:
                    if AUTH.is_file():
                        with closing(connect(AUTH,True)) as a:
                            members=a.execute('SELECT id,email,display_name,password_hash,role,active,last_login,auth_version FROM members').fetchall()
                        c.executemany('INSERT INTO members(id,email,display_name,password_hash,role,active,last_login,auth_version) VALUES(?,?,?,?,?,?,?,?)',[tuple(adapt(r[k]) for k in ('id','email','display_name','password_hash','role','active','last_login','auth_version')) for r in members])
                    rebuild_directory(c,create_default=True)
                    c.execute('UPDATE meta SET schema_version=3,revision=revision+1 WHERE id=1')
                else:c.execute('INSERT OR IGNORE INTO meta(id,instance_id,revision,schema_version) VALUES(1,?,0,3)',(str(uuid.uuid4()),))
                c.commit()
            except Exception:c.rollback();raise
def local_members():
    with closing(connect(DB,True)) as c:return c.execute('SELECT id,email,display_name,role,active,last_login FROM members ORDER BY display_name').fetchall()
def get_member(uid):
    with closing(connect(DB,True)) as c:return c.execute('SELECT id,email,display_name,role,active,last_login,auth_version FROM members WHERE id=? AND active=1',(str(uid),)).fetchone()
def verify_local(email,password):
    with closing(connect(DB,True)) as c:
        r=c.execute('SELECT * FROM members WHERE email=? AND active=1',(email,)).fetchone()
        if not r or not check_password_hash(r['password_hash'],password):return None
        return {k:r[k] for k in ('id','email','display_name','role','auth_version')}
def encryption_key():
    try:k=bytes.fromhex(os.getenv('SYNC_ENCRYPTION_KEY',''))
    except ValueError:k=b''
    if len(k)!=32:raise RemoteError('ตั้งค่า SYNC_ENCRYPTION_KEY เป็น hex 64 ตัวอักษรให้เหมือนกันทั้งสองฝั่ง')
    return k
def valid_cloud():
    u=os.getenv('SUPABASE_URL','').strip();k=(os.getenv('SUPABASE_SECRET_KEY') or os.getenv('SUPABASE_SERVICE_ROLE_KEY','')).strip()
    try:encryption_key()
    except RemoteError:return False
    return bool(u and k and urlparse(u).scheme=='https' and urlparse(u).hostname)
def cloud_login_ready():return valid_cloud()
def local_secret():
    p=DATA/'session.key';DATA.mkdir(parents=True,exist_ok=True)
    if not p.exists():
        try:
            fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            with os.fdopen(fd,'w') as f:f.write(secrets.token_hex(48))
        except FileExistsError:pass
    return p.read_text().strip()
def set_member(email,name,role,active,password='',uid=None,actor=None):
    email=str(email).strip().lower();name=str(name).strip()
    if not email or '@' not in email or len(email)>254 or not name or len(name)>80 or role not in ('admin','user'):raise ValueError('ข้อมูลสมาชิกไม่ถูกต้อง')
    if uid and uid==str(actor) and (role!='admin' or not active):raise ValueError('ไม่สามารถถอดสิทธิ์ตัวเองได้')
    if (password and len(password)<10) or len(password)>1024:raise ValueError('รหัสผ่านต้องมีอย่างน้อย 10 ตัวอักษร')
    with closing(connect(DB)) as c, c:
        c.execute("BEGIN IMMEDIATE")
        first_member=not c.execute("SELECT 1 FROM members LIMIT 1").fetchone()
        existing=c.execute('SELECT id,email,role,active FROM members WHERE id=?',(uid,)).fetchone() if uid else None
        if uid and not existing:raise ValueError('ไม่พบสมาชิก')
        if existing:
            if existing['email']!=email:raise ValueError('ไม่สามารถเปลี่ยนอีเมลรหัสเดิมได้ เพื่อป้องกันการสลับเจ้าของข้อมูล ให้สร้างรหัสใหม่และย้ายบัญชีโดย Admin')
            if password:
                c.execute('UPDATE members SET email=?,display_name=?,role=?,active=?,password_hash=?,auth_version=auth_version+1 WHERE id=?',(email,name,role,int(active),generate_password_hash(password),uid))
            else:c.execute('UPDATE members SET email=?,display_name=?,role=?,active=?,auth_version=auth_version+1 WHERE id=?',(email,name,role,int(active),uid))
        else:
            if not password:raise ValueError('ตั้งรหัสผ่านอย่างน้อย 10 ตัวอักษร')
            c.execute('INSERT INTO members(id,email,display_name,role,active,password_hash) VALUES(?,?,?,?,?,?)',(str(uuid.uuid4()),email,name,role,int(active),generate_password_hash(password)))
        rebuild_directory(c,create_default=first_member)
        c.execute("UPDATE meta SET revision=revision+1 WHERE id=1")
    WAKE.set()
class RemoteError(RuntimeError):
    def __init__(self,msg,code=None):super().__init__(msg);self.code=code
def remote(path,method='GET',payload=None,admin=True,content_type='application/json',headers=None,limit=MAX_SNAPSHOT+1024):
    if not valid_cloud():raise RemoteError('ยังไม่ได้ตั้งค่า Supabase')
    key=(os.getenv('SUPABASE_SECRET_KEY') or os.getenv('SUPABASE_SERVICE_ROLE_KEY','')).strip()
    h={'apikey':key,'Content-Type':content_type}
    if not key.startswith('sb_secret_'):h['Authorization']='Bearer '+key
    h.update(headers or {})
    body=json.dumps(payload,ensure_ascii=False).encode() if isinstance(payload,dict) else payload
    req=Request(os.environ['SUPABASE_URL'].rstrip('/')+path,data=body,method=method,headers=h)
    try:
        with urlopen(req,timeout=7 if path.startswith('/rest/v1/') else 25) as r:
            value=r.read(limit+1)
            if len(value)>limit:raise RemoteError('ไฟล์จากระบบออนไลน์เกินข้อจำกัด')
            return value
    except HTTPError as e:
        code=e.code
        if code==400:
            try:
                payload=json.loads(e.read(8192))
                if str(payload.get('statusCode'))=='404' or str(payload.get('error','')).lower() in ('not_found','nosuchkey') or str(payload.get('message','')).lower()=='object not found':code=404
            except Exception:pass
        raise RemoteError('Supabase ตอบกลับ '+str(code),code) from None
    except URLError:raise RemoteError('เชื่อมต่อ Supabase ไม่ได้') from None
def get_object(path,limit=MAX_SNAPSHOT+1024):
    return remote('/storage/v1/object/authenticated/'+BUCKET+'/'+quote(path,safe='/'),limit=limit)
def put_object(path,data,ctype='application/octet-stream'):
    return remote('/storage/v1/object/'+BUCKET+'/'+quote(path,safe='/'),'POST',data,content_type=ctype,headers={'x-upsert':'true','cache-control':'0'})
def encrypt(data,aad):
    nonce=secrets.token_bytes(12)
    return nonce+AESGCM(encryption_key()).encrypt(nonce,data,aad.encode())
def decrypt(blob,aad):
    try:return AESGCM(encryption_key()).decrypt(blob[:12],blob[12:],aad.encode())
    except Exception as e:raise RemoteError('ถอดรหัสข้อมูลไม่ได้ ตรวจ SYNC_ENCRYPTION_KEY และความสมบูรณ์ของไฟล์') from e
def get_head():
    rows=json.loads(remote('/rest/v1/shoopy_v3_head?id=eq.1&select=pointer',limit=65536))
    if not isinstance(rows,list) or len(rows)!=1:raise RemoteError('ยังไม่ได้รัน cloud_setup_v3.sql')
    p=rows[0]['pointer']
    if p is None:return None
    try:
        if p['schema']!=3 or str(uuid.UUID(p['instance_id']))!=p['instance_id']:raise ValueError()
        if str(uuid.UUID(p['token']))!=p['token'] or type(p['revision']) is not int or p['revision']<0:raise ValueError()
        if p['path']!=f"snapshots/{p['instance_id']}/{p['token']}.enc":raise ValueError()
        if not re.fullmatch('[0-9a-f]{64}',p['sha256']):raise ValueError()
        if type(p['size']) is not int or not 28<p['size']<=MAX_SNAPSHOT:raise ValueError()
    except (KeyError,ValueError,TypeError):raise RemoteError('ตัวชี้ฐานออนไลน์ V3 ไม่ถูกต้อง') from None
    return p
def cas_head(expected,p):
    value=json.loads(remote('/rest/v1/rpc/shoopy_v3_publish','POST',{'expected_token':expected,'next_pointer':p},limit=1024))
    if value is not True:raise MergeConflict(['เวอร์ชันออนไลน์เปลี่ยนระหว่างบันทึก กรุณาโหลดข้อมูลใหม่'])
def token(p):return p['token'] if p else None
def local_meta(path=None):
    with closing(connect(path or DB,True)) as c:return c.execute('SELECT * FROM meta WHERE id=1').fetchone()
def validate_db(path):
    with closing(connect(path,True)) as c:
        m=c.execute('select * from meta where id=1').fetchone()
        if not m or m['schema_version']!=3 or c.execute('PRAGMA quick_check').fetchone()['quick_check']!='ok' or c.execute('PRAGMA foreign_key_check').fetchone():raise RemoteError('ฐานข้อมูล V3 ไม่สมบูรณ์')
        if not c.execute("select 1 from members where role='admin' and active=1").fetchone():raise RemoteError('ไม่พบ Admin ที่ใช้งาน')
        return m
def snapshot_file(target):
    backup_db(DB,target)
    return validate_db(target)
def archive_path(path):
    p=(UPLOADS/path).resolve()
    if not p.is_relative_to(UPLOADS.resolve()):raise ValueError('ตำแหน่งไฟล์ไม่ถูกต้อง')
    return p
def safe_archive(path):
    p=archive_path(path)
    if not p.is_file():raise RuntimeError('ไม่พบต้นฉบับในเครื่อง')
    return p
def write_archive(path,data):
    p=archive_path(path);p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_name(p.name+'.'+uuid.uuid4().hex+'.tmp');tmp.write_bytes(data);os.replace(tmp,p)
    return p
def archive_key(instance,path):return f'archives/{instance}/{path}.enc'
def archives(path):
    with closing(connect(path,True)) as c:
        return {r['archive_path']:r['sha256'] for r in c.execute('SELECT archive_path,sha256 FROM imports WHERE archive_path IS NOT NULL')}
def ensure_archive(path,sha,instance):
    p=archive_path(path)
    if p.is_file():
        value=p.read_bytes()
        if hashlib.sha256(value).hexdigest()==sha:return value
        raise RemoteError('ไฟล์ต้นฉบับในเครื่อง checksum ไม่ตรง กรุณาสำรองและตรวจสอบ')
    if not valid_cloud():raise RemoteError('ยังไม่มีไฟล์ต้นฉบับในเครื่อง')
    key=archive_key(instance,path)
    value=decrypt(get_object(key,11*1024*1024),key)
    if hashlib.sha256(value).hexdigest()!=sha:raise RemoteError('ไฟล์ต้นฉบับออนไลน์ไม่สมบูรณ์')
    write_archive(path,value)
    return value
def get_archive(path,sha):
    return ensure_archive(path,sha,local_meta()['instance_id'])
def download_snapshot(p,dst):
    enc=get_object(p['path'],MAX_SNAPSHOT)
    if len(enc)!=p['size'] or hashlib.sha256(enc).hexdigest()!=p['sha256']:raise RemoteError('checksum สำเนาไม่ถูกต้อง')
    blob=decrypt(enc,p['path'])
    size=0
    with gzip.GzipFile(fileobj=io.BytesIO(blob)) as z,open(dst,'wb') as f:
        while block:=z.read(1024*1024):
            size+=len(block)
            if size>MAX_DB:raise RemoteError('ฐานข้อมูลขยายขนาดเกินกำหนด')
            f.write(block)
    m=validate_db(dst)
    if m['instance_id']!=p['instance_id'] or m['revision']!=p['revision']:raise RemoteError('สำเนาไม่ตรงกับเวอร์ชัน')
    return dst
def prepare_publish(candidate,remote_db=None):
    m=validate_db(candidate)
    if candidate.stat().st_size>MAX_DB:raise RemoteError('ฐานข้อมูลเกิน 300 MiB')
    known=archives(remote_db) if remote_db else {}
    for path,sha in archives(candidate).items():
        if known.get(path)==sha:continue
        key=archive_key(m['instance_id'],path)
        value=ensure_archive(path,sha,m['instance_id'])
        put_object(key,encrypt(value,key))
    p={'schema':3,'instance_id':m['instance_id'],'revision':m['revision'],'token':str(uuid.uuid4()),'published_at':iso_now()}
    p['path']=f"snapshots/{p['instance_id']}/{p['token']}.enc"
    blob=encrypt(gzip.compress(candidate.read_bytes(),compresslevel=5,mtime=0),p['path'])
    if len(blob)>MAX_SNAPSHOT:raise RemoteError('สำเนาเข้ารหัสเกิน 45 MiB; ข้อมูลในเครื่องยังอยู่ครบ')
    p.update(sha256=hashlib.sha256(blob).hexdigest(),size=len(blob))
    put_object(p['path'],blob)
    return p
def install_db(source):
    # Called with DATA_LOCK and all foreground DB handles closed. Never replace WAL blindly.
    validate_db(source);init_dirs()
    if DB.exists():
        with closing(sqlite3.connect(DB,timeout=20)) as c:
            c.execute('PRAGMA journal_mode=DELETE')
    target=DATA/('install-'+uuid.uuid4().hex+'.tmp')
    try:
        shutil.copyfile(source,target)
        os.replace(target,DB)
    finally:target.unlink(missing_ok=True)
def read_state():
    try:return json.loads(STATE.read_text(encoding='utf-8'))
    except (OSError,ValueError):return {}
def write_state(s):
    t=STATE.with_name('sync_v3_state.tmp');t.write_text(json.dumps(s,ensure_ascii=False),encoding='utf-8');os.replace(t,STATE)
def base_path(head):return BASES/(head['token']+'.db')
def set_base(head,src):
    # Immutable base, then atomic state pointer. If process crashes before this, the old
    # common ancestor is still available and a subsequent merge will not discard changes.
    target=base_path(head)
    if not target.exists():
        tmp=target.with_suffix('.tmp');shutil.copyfile(src,tmp);os.replace(tmp,target)
    write_state({'head':head,'project':os.environ.get('SUPABASE_URL','').rstrip('/')})
def state_update(**v):
    with STATE_LOCK:state.update(v)
def local_backup():
    d=datetime.now(TZ).date().isoformat();p=BACKUPS/f'shoopy-v3-{d}.db'
    if p.exists():
        try:
            if local_meta(p)['revision']==local_meta()['revision']:return
        except Exception:pass
    t=p.with_suffix('.tmp');t.unlink(missing_ok=True);backup_db(DB,t);os.replace(t,p)
    state_update(last_backup=d)
def sync_once():
    """Local worker. Slow network work occurs without DATA_LOCK; CAS and installation
    occur only if the local revision still equals the captured snapshot revision."""
    if MODE!='local' or not SYNC_LOCK.acquire(blocking=False):return False
    try:
        with DATA_LOCK:
            try:local_backup()
            except Exception:state_update(last_backup='สำรองในเครื่องไม่สำเร็จ')
        if not valid_cloud():state_update(status='disabled',message='ใช้งานออฟไลน์ · ตั้งค่า Supabase และคีย์ซิงก์ก่อน');return False
        state_update(status='syncing',message='กำลังตรวจเวอร์ชันและซิงก์สองทาง')
        with tempfile.TemporaryDirectory(dir=DATA) as td:
            td=Path(td);local=td/'local.db';remote_db=td/'cloud.db';merged=td/'merged.db'
            with DATA_LOCK:
                lm=snapshot_file(local);existing=read_state()
                base=existing.get('head')
                seed_pending=existing.get('seed_pending')
                if base and existing.get('project')!=os.environ['SUPABASE_URL'].rstrip('/'):raise MergeConflict(['เปลี่ยนโปรเจกต์ออนไลน์'])
            head=get_head()
            if head and head['instance_id']!=lm['instance_id']:raise MergeConflict(['ฐานออนไลน์เป็นคนละชุด ไม่เขียนทับ'])
            if base and not head:raise MergeConflict(['ตัวชี้ออนไลน์หาย ไม่เขียนทับโดยอัตโนมัติ'])
            if head and not base and seed_pending and token(seed_pending)==token(head) and base_path(head).is_file() and existing.get('project')==os.environ['SUPABASE_URL'].rstrip('/'):
                base=head # first publish committed but the response/state update was interrupted
            if head and not base:raise MergeConflict(['ไม่มีจุดซิงก์ร่วม กรุณากู้คืนฐาน V3 หรือเรียกผู้ดูแล'])
            if base and not base_path(base).is_file():raise MergeConflict(['สำเนาจุดร่วมสูญหาย'])
            local_dirty=(base is None or lm['revision']!=base['revision'])
            remote_dirty=token(head)!=token(base)
            if base and not local_dirty and not remote_dirty:
                if existing.get('head') is None:
                    with DATA_LOCK:set_base(head,base_path(head))
                state_update(status='synced',message='ข้อมูลตรงกัน',remote_revision=head['revision'],last_sync=head.get('published_at'));return True
            if head:
                if token(head)==token(base):shutil.copyfile(base_path(base),remote_db)
                else:download_snapshot(head,remote_db)
            if not local_dirty:
                candidate=remote_db;new_head=head;publish=False
            elif remote_dirty and head:
                candidate=merge_snapshots(base_path(base),local,remote_db,merged);publish=True
            else:candidate=local;publish=True
            # Download missing originals needed by pulled or merged state before install.
            for path,sha in archives(candidate).items():ensure_archive(path,sha,lm['instance_id'])
            if publish:new_head=prepare_publish(candidate,remote_db if head else None)
            with DATA_LOCK:
                if local_meta()['revision']!=lm['revision']:
                    state_update(status='pending',message='มีการบันทึกเพิ่มระหว่างซิงก์ จะลองใหม่');return False
                if publish:
                    if head is None:
                        # Persist the exact first snapshot; safe recovery on an uncertain CAS response.
                        target=base_path(new_head);tmp=target.with_suffix('.tmp');shutil.copyfile(candidate,tmp);os.replace(tmp,target)
                        write_state({'head':None,'seed_pending':new_head,'project':os.environ['SUPABASE_URL'].rstrip('/')})
                    cas_head(token(head),new_head)
                elif token(get_head())!=token(head):return False
                # Apply only the captured/merged revision, with no live SQLite handles.
                if candidate!=local:install_db(candidate)
                set_base(new_head,candidate)
            state_update(status='synced',message='ซิงก์ข้อมูลสองทางสำเร็จ',remote_revision=new_head['revision'],last_sync=new_head.get('published_at'))
            return True
    except MergeConflict as e:
        state_update(status='conflict',message=str(e)+' · เก็บข้อมูลทั้งสองฝั่งไว้แล้ว ให้ Admin ตรวจสอบ');return False
    except Exception as e:
        state_update(status='pending',message=str(e) if isinstance(e,RemoteError) else 'ซิงก์ยังไม่สำเร็จ · ข้อมูลในเครื่องยังคงอยู่');return False
    finally:SYNC_LOCK.release()
def refresh_cloud():
    """Before each online API request. Network/authorization failures fail closed."""
    global CLOUD_HEAD,CLOUD_DIRTY
    init_dirs();head=get_head()
    if not head:raise RemoteError('ยังไม่มีฐาน V3 ออนไลน์ ให้คอมหลักซิงก์ครั้งแรก')
    if token(head)==token(CLOUD_HEAD) and not CLOUD_DIRTY and DB.is_file():return
    with tempfile.TemporaryDirectory(dir=DATA) as td:
        dst=Path(td)/'remote.db';download_snapshot(head,dst);install_db(dst)
    CLOUD_HEAD=head;CLOUD_DIRTY=False
def cloud_publish():
    """Called after the local transaction commits on the cloud worker, before responding.
    On error, mark cache dirty; next request reloads current committed head."""
    global CLOUD_HEAD,CLOUD_DIRTY
    if MODE!='cloud':return
    old=CLOUD_HEAD;CLOUD_DIRTY=True
    if not old:raise RemoteError('ไม่มีเวอร์ชันออนไลน์ที่ยืนยันแล้ว')
    with tempfile.TemporaryDirectory(dir=DATA) as td:
        candidate=Path(td)/'new.db';prior=Path(td)/'previous.db'
        snapshot_file(candidate);download_snapshot(old,prior)
        p=prepare_publish(candidate,prior)
        cas_head(token(old),p)
    CLOUD_HEAD=p;CLOUD_DIRTY=False
def drive_copy_pending():
    root=os.getenv('DRIVE_BACKUP_DIR','').strip()
    if not root or not Path(root).is_dir():return
    try:
        with DATA_LOCK:
            with closing(connect(DB,True)) as c:rows=c.execute('SELECT archive_path,sha256,filename FROM imports WHERE archive_path IS NOT NULL').fetchall()
        for r in rows:
            path=r['archive_path'];dest=Path(root)/path.split('/')[0];dest.mkdir(exist_ok=True)
            name=Path(path).name+'_'+''.join(x if x.isalnum() or x in '._- ' else '_' for x in r['filename'])[:100]
            target=dest/name
            if target.exists():continue
            source=archive_path(path)
            if source.exists():
                t=target.with_suffix('.tmp');shutil.copyfile(source,t);os.replace(t,target)
    except Exception:pass
def start_worker():
    global STARTED
    if MODE!='local' or STARTED:return
    STARTED=True
    def loop():
        try:interval=max(20,min(3600,int(os.getenv('SYNC_INTERVAL_SECONDS','60'))))
        except ValueError:interval=60
        while True:
            sync_once();drive_copy_pending();WAKE.wait(interval);WAKE.clear()
    threading.Thread(target=loop,daemon=True,name='shoopy-sync').start()
def sync_status():
    if MODE=='cloud':
        return {'mode':'cloud','status':'synced' if CLOUD_HEAD and not CLOUD_DIRTY else 'pending','message':'บันทึกออนไลน์ลง Supabase · คอมหลักจะรับเมื่อเชื่อมต่อ','last_sync':CLOUD_HEAD.get('published_at') if CLOUD_HEAD else None,'remote_revision':CLOUD_HEAD.get('revision') if CLOUD_HEAD else None,'configured':valid_cloud()}
    m=local_meta();base=read_state().get('head')
    with STATE_LOCK:info=dict(state)
    pending=not base or base['revision']!=m['revision']
    info.update(mode='local',local_revision=m['revision'],pending=pending,configured=valid_cloud())
    if base and info['remote_revision'] is None:info['remote_revision']=base['revision']
    if info['status']=='synced' and pending:info.update(status='pending',message='บันทึกในเครื่องแล้ว รอซิงก์')
    return info
