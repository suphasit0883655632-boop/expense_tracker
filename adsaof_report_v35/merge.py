"""Deterministic three-way merge. No last-writer-wins; conflicts leave both branches intact."""
import sqlite3
from pathlib import Path
from contextlib import closing

# report_rows are replacement snapshots per account/date/source/slot, not append-only records.
TABLES={
    'members':('id',),'accounts':('id',),'settings':('id',),'imports':('id',),
    'visitors':('account','day','sub1'),'income':('id',),
    'goals':('account','month','half','sub1'),'notes':('account','day','sub1','sub2'),
    'report_rows':('account','day','kind','slot'),
}
class MergeConflict(RuntimeError):
    def __init__(self,groups):
        self.groups=groups
        super().__init__('ข้อมูลเปลี่ยนพร้อมกัน: '+', '.join(groups[:5])+(f' (+{len(groups)-5})' if len(groups)>5 else ''))
def read_db(path):
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)) as c:
        c.execute('PRAGMA query_only=ON')
        meta=c.execute('select instance_id,revision,schema_version from meta where id=1').fetchone()
        if not meta or meta[2]!=3:raise RuntimeError('Invalid V3 database')
        tables={}
        for table,keys in TABLES.items():
            cols=[r[1] for r in c.execute(f'pragma table_info({table})')]
            if table=='report_rows':cols.remove('id')
            # Last login is device-local informational metadata, not a security mutation.
            if table=='members':cols.remove('last_login')
            positions=[cols.index(x) for x in keys]
            groups={}
            for row in c.execute(f"select {','.join(cols)} from {table}"):
                key=tuple(row[i] for i in positions)
                if table=='report_rows':groups.setdefault(key,[]).append(row)
                else:groups[key]=row
            if table=='report_rows':
                groups={k:tuple(sorted(v,key=repr)) for k,v in groups.items()}
            tables[table]=(cols,groups)
        return meta,tables
def changed(a,b):
    return {k for k in a.keys()|b.keys() if a.get(k)!=b.get(k)}
def acl_changed(table,base,branch,cols):
    if table=='members':return bool(changed(base,branch))
    if table=='accounts':
        # Creating new accounts does not revoke old access. Editing owners/active or
        # deleting old accounts requires conservative review against concurrent writes.
        ix=[cols.index('owner_id'),cols.index('active')]
        return any(k in base and (k not in branch or any(base[k][i]!=branch[k][i] for i in ix)) for k in changed(base,branch))
    return False
def merge_snapshots(base,local,cloud,target,prefer=None):
    """Return a merged SQLite file, or raise MergeConflict. Inputs are read-only."""
    bm,b=read_db(base);lm,l=read_db(local);cm,c=read_db(cloud)
    if len({bm[0],lm[0],cm[0]})!=1:raise MergeConflict(['คนละฐานข้อมูล'])
    conflicts=[];result={}
    local_changes=any(changed(b[t][1],l[t][1]) for t in TABLES)
    cloud_changes=any(changed(b[t][1],c[t][1]) for t in TABLES)
    equal=all(l[t][1]==c[t][1] for t in TABLES)
    if not equal and ((local_changes and any(acl_changed(t,b[t][1],c[t][1],b[t][0]) for t in TABLES)) or (cloud_changes and any(acl_changed(t,b[t][1],l[t][1],b[t][0]) for t in TABLES))):
        raise MergeConflict(['สิทธิ์สมาชิกหรือเจ้าของบัญชีเปลี่ยนระหว่างที่อีกฝั่งบันทึกข้อมูล'])
    for t in TABLES:
        cols,old=b[t];left=l[t][1];right=c[t][1]
        out={}
        for key in old.keys()|left.keys()|right.keys():
            a,x,y=old.get(key),left.get(key),right.get(key)
            if x==y:v=x
            elif x==a:v=y
            elif y==a:v=x
            elif prefer in ('local','cloud'):
                v=x if prefer=='local' else y
            else:
                conflicts.append(t+':'+('/'.join(map(str,key)) if t=='report_rows' else str(key[0])[:12]));continue
            if v is not None:out[key]=v
        result[t]=(cols,out)
    if conflicts:raise MergeConflict(conflicts)
    # Copy an intact schema then replace logical data in one transaction with FK checks.
    target=Path(target)
    if target.exists():target.unlink()
    with closing(sqlite3.connect(Path(cloud).resolve().as_uri()+'?mode=ro',uri=True)) as source, closing(sqlite3.connect(target)) as dest:
        source.backup(dest)
        dest.execute('PRAGMA foreign_keys=OFF')
        try:
            dest.execute('BEGIN IMMEDIATE')
            for t in reversed(TABLES):dest.execute('delete from '+t)
            for t,(cols,out) in result.items():
                values=(r for rows in out.values() for r in rows) if t=='report_rows' else iter(out.values())
                dest.executemany(f"insert into {t}({','.join(cols)}) values({','.join('?' for _ in cols)})",values)
            dest.execute('delete from access_members')
            dest.execute('insert into access_members(id,email,display_name,role,active) select id,email,display_name,role,active from members')
            dest.execute('update meta set revision=? where id=1',(max(lm[1],cm[1])+1,))
            if dest.execute('pragma foreign_key_check').fetchone():raise MergeConflict(['ความสัมพันธ์ของข้อมูลไม่ถูกต้อง'])
            if dest.execute("select 1 from report_rows r join imports i on i.id=r.import_id where i.status='deleted' limit 1").fetchone():raise MergeConflict(["ไฟล์ถูกลบแต่ยังมีข้อมูลอ้างถึง"])
            if not dest.execute("select 1 from members where role='admin' and active=1").fetchone():raise MergeConflict(['ไม่พบผู้ดูแลระบบ'])
            dest.commit()
        except sqlite3.IntegrityError as e:
            dest.rollback();raise MergeConflict(['ชื่อบัญชีหรืออีเมลซ้ำ / ความสัมพันธ์ข้อมูล']) from e
        except Exception:
            dest.rollback();raise
        dest.execute('PRAGMA journal_mode=DELETE')
    return target
