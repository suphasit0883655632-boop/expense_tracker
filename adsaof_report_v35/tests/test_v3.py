"""Real SQLite, Flask APIs, encrypted mock Supabase objects + atomic CAS."""
import os,tempfile,unittest,io,csv,json,contextlib,sqlite3,uuid,hashlib
from pathlib import Path
from unittest.mock import patch
TEMP=tempfile.TemporaryDirectory()
os.environ.update(SHOOPY_DATA_DIR=TEMP.name,APP_MODE='local',SUPABASE_URL='https://test.supabase.co',SUPABASE_SERVICE_ROLE_KEY='fake-test-key',SUPABASE_SECRET_KEY='',SYNC_ENCRYPTION_KEY='11'*32)
import storage as st
import app as web
from reports import HEADERS
from merge import merge_snapshots,MergeConflict

def ads(value='100',day='2026-12-19'):
    f=io.StringIO();w=csv.writer(f);w.writerow(HEADERS['ads']);d={0:day,1:day,2:'A-B',5:'123',6:'actions:link_click',10:value}
    w.writerow([d.get(i,'') for i in range(len(HEADERS['ads']))]);return f.getvalue().encode()
class MockBackend:
    def __init__(self):self.head=None;self.objects={};self.offline=False;self.reject=False
    def remote(self,path,method='GET',payload=None,**kw):
        if self.offline:raise st.RemoteError('offline')
        if path.startswith('/rest/v1/shoopy_v3_head'):return json.dumps([{'pointer':self.head}]).encode()
        if path=='/rest/v1/rpc/shoopy_v3_publish':
            if self.reject:return b'false'
            if payload['expected_token']!=st.token(self.head):return b'false'
            self.head=json.loads(json.dumps(payload['next_pointer']));return b'true'
        if '/storage/v1/object/' in path:
            key=path.split(st.BUCKET+'/',1)[1]
            if method=='GET':
                if key not in self.objects:raise st.RemoteError('missing object',404)
                return self.objects[key]
            self.objects[key]=payload;return b'{}'
        raise AssertionError(path)
class HybridV3(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.local=self.root/'local';self.cloud=self.root/'cloud'
        self.mock=MockBackend()
        self.remote_patch=patch('storage.remote',side_effect=self.mock.remote);self.remote_patch.start();self.addCleanup(self.remote_patch.stop)
        st.CLOUD_HEAD=None;st.CLOUD_DIRTY=True;web.attempts.clear()
        web.app.config.update(TESTING=True,SESSION_COOKIE_SECURE=False)
        with self.device('local'):
            st.init_local();st.set_member('admin@example.com','Admin','admin',True,'admin-password')
            st.set_member('one@example.com','One','user',True,'user-one-password')
            st.set_member('two@example.com','Two','user',True,'user-two-password')
            self.admin,self.ha=self.login()
            self.one,self.h1=self.login('one@example.com','user-one-password')
            self.two,self.h2=self.login('two@example.com','user-two-password')
            self.post(self.one,self.h1,'account',{'name':'SAME'})
            self.post(self.two,self.h2,'account',{'name':'SAME'})
            self.a=self.one.get('/api/bootstrap').json['accounts'][0]['id']
            self.b=self.two.get('/api/bootstrap').json['accounts'][0]['id']
    @contextlib.contextmanager
    def device(self,mode):
        d=self.local if mode=='local' else self.cloud
        with patch.multiple(st,MODE=mode,DATA=d,DB=d/'shoopy.db',AUTH=d/'accounts_private.db',UPLOADS=d/'uploads',BACKUPS=d/'backups',STATE=d/'sync_v3_state.json',BASES=d/'sync_base_v3'),patch('app.MODE',mode),patch('app.ready',return_value=True):
            yield
    def login(self,email='admin@example.com',pw='admin-password'):
        c=web.app.test_client();c.get('/')
        with c.session_transaction() as ss:t=ss['csrf']
        r=c.post('/api/login',json={'email':email,'password':pw},headers={'X-CSRF-Token':t})
        self.assertEqual(r.status_code,200,r.json);return c,{'X-CSRF-Token':r.json['csrf']}
    def post(self,c,h,endpoint,body,expected=200):
        r=c.post('/api/'+endpoint,json=body,headers=h);self.assertEqual(r.status_code,expected,r.json);return r
    def upload(self,c,h,account,value,day='2026-12-19',expected=200):
        r=c.post('/api/upload',data={'account':account,'kind':'ads','slot':1,'confirmed':'yes','file':(io.BytesIO(ads(value,day)),'ads.csv')},headers=h)
        self.assertEqual(r.status_code,expected,r.json)
    def dash(self,c,day='2026-12-19',account='all',status=200):
        r=c.get(f'/api/dashboard?start={day}&end={day}&month=2026-12&account={account}')
        self.assertEqual(r.status_code,status,r.json);return r.json
    def seed(self):
        with self.device('local'):self.assertTrue(st.sync_once(),st.sync_status())
    def test_full_cloud_crud_owner_auth(self):
        self.seed()
        with self.device('cloud'):
            one,h=self.login('one@example.com','user-one-password')
            admin,ha=self.login()
            self.upload(one,h,self.a,100)
            self.post(one,h,'visitor',{'account':self.a,'day':'2026-12-19','sub1':'A','vst':8})
            self.post(one,h,'income',{'account':self.a,'day':'2026-12-19','name':'bonus','amount':50,'status':'paid'})
            self.post(one,h,'note',{'account':self.a,'day':'2026-12-19','sub1':'A','sub2':'B','note':'mine'})
            self.post(one,h,'goal',{'account':self.a,'month':'2026-12','half':2,'sub1':'A','spend':80,'orders':4,'vst':9})
            d=self.dash(one);self.assertEqual(d['total']['spend'],100);self.assertEqual(d['total']['extra'],50)
            self.assertEqual(d['total']['vst'],8);self.assertEqual(d['notes'][0]['note'],'mine');self.assertEqual(d['goals'][0]['target']['orders'],4)
            self.assertEqual(one.get('/api/archive/'+d['history'][0]['id']).data,ads(100))
            two,h2=self.login('two@example.com','user-two-password')
            self.assertEqual(self.dash(two)['total']['spend'],0)
            self.dash(two,account=self.a,status=403)
            self.upload(two,h2,self.a,7,expected=403)
            self.assertEqual(two.get('/api/archive/'+d['history'][0]['id']).status_code,400)
            self.post(two,h2,'income-delete',{'id':d['incomes'][0]['id']},400)
            self.post(two,h2,'member',{'email':'fake@example.com'},403)
            self.post(admin,ha,'member',{'email':'new@example.com','display_name':'New','role':'user','active':True,'password':'new-password-123'})
            new,hn=self.login('new@example.com','new-password-123')
            self.post(new,hn,'account',{'name':'new'})
            self.assertEqual(len(admin.get('/api/bootstrap').json['members']),4)
            self.assertEqual(len(new.get('/api/bootstrap').json['accounts']),1)
        with self.device('local'):
            self.assertTrue(st.sync_once(),st.sync_status())
            self.assertEqual(self.dash(self.one)['total']['spend'],100)
            self.assertEqual(self.dash(self.one)['total']['extra'],50)
            d=self.dash(self.one);self.assertEqual(self.one.get('/api/archive/'+d['history'][0]['id']).data,ads(100))
            self.login('new@example.com','new-password-123')
    def test_offline_merge_separate_dates_and_users(self):
        self.seed()
        with self.device('local'):
            self.mock.offline=True;self.upload(self.one,self.h1,self.a,111,day='2026-12-19')
            self.assertFalse(st.sync_once());self.assertEqual(self.dash(self.one)['total']['spend'],111)
            self.mock.offline=False
        with self.device('cloud'):
            one,h=self.login('one@example.com','user-one-password');two,h2=self.login('two@example.com','user-two-password')
            self.upload(one,h,self.a,222,day='2026-12-20')
            self.upload(two,h2,self.b,333,day='2026-12-19')
        with self.device('local'):
            self.assertTrue(st.sync_once(),st.sync_status())
            self.assertEqual(self.dash(self.one)['total']['spend'],111)
            self.assertEqual(self.dash(self.one,'2026-12-20')['total']['spend'],222)
            self.assertEqual(self.dash(self.two)['total']['spend'],333)
            self.assertEqual(self.dash(self.admin)['total']['spend'],444)
        with self.device('cloud'):
            self.assertEqual(self.dash(one)['total']['spend'],111)
            self.assertEqual(self.dash(two)['total']['spend'],333)
    def test_same_partition_conflict_preserves_both(self):
        self.seed()
        with self.device('local'):self.upload(self.one,self.h1,self.a,101)
        with self.device('cloud'):
            one,h=self.login('one@example.com','user-one-password');self.upload(one,h,self.a,909)
            published=self.mock.head.copy()
        with self.device('local'):
            self.assertFalse(st.sync_once());self.assertEqual(st.sync_status()['status'],'conflict')
            self.assertEqual(self.dash(self.one)['total']['spend'],101)
            self.assertEqual(self.mock.head,published)
        with self.device('cloud'):self.assertEqual(self.dash(one)['total']['spend'],909)
    def test_cas_reject_no_false_success(self):
        self.seed()
        with self.device('cloud'):
            one,h=self.login('one@example.com','user-one-password')
            old=self.mock.head.copy();self.mock.reject=True
            self.upload(one,h,self.a,500,expected=409)
            self.assertEqual(self.mock.head,old)
            self.mock.reject=False
            self.assertEqual(self.dash(one)['total']['spend'],0)
            self.upload(one,h,self.a,600);self.assertEqual(self.dash(one)['total']['spend'],600)
    def test_revoked_cloud_user_and_offline_acl_conflict(self):
        self.seed()
        with self.device('local'):self.upload(self.one,self.h1,self.a,17)
        with self.device('cloud'):
            admin,ha=self.login();one,h=self.login('one@example.com','user-one-password')
            member=next(x for x in admin.get('/api/bootstrap').json['members'] if x['email']=='one@example.com')
            self.post(admin,ha,'member',{**{k:member[k] for k in ('id','email','display_name','role')},'active':False})
            self.assertEqual(one.get('/api/bootstrap').status_code,401)
        with self.device('local'):
            self.assertFalse(st.sync_once());self.assertEqual(st.sync_status()['status'],'conflict')
            self.assertEqual(self.dash(self.one)['total']['spend'],17)
    def test_encrypted_objects_and_tamper_fails_closed(self):
        self.seed()
        with self.device('cloud'):
            one,h=self.login('one@example.com','user-one-password');self.upload(one,h,self.a,123)
            head=self.mock.head;enc=self.mock.objects[head['path']]
            self.assertNotIn(b'SQLite format',enc);self.assertNotIn(b'admin@example.com',enc)
            archive=next(v for k,v in self.mock.objects.items() if k.startswith('archives/'))
            self.assertNotEqual(archive,ads(123)) # encrypted object, not plaintext CSV
            # Force cold cache and tamper with published object.
            st.CLOUD_DIRTY=True;self.mock.objects[head['path']]=enc[:-1]+bytes([enc[-1]^1])
            self.assertEqual(one.get('/api/bootstrap').status_code,503)
    def test_cloud_admin_reprocess_delete_settings(self):
        self.seed()
        with self.device('cloud'):
            admin,h=self.login();one,hu=self.login('one@example.com','user-one-password')
            self.upload(one,hu,self.a,100);first=self.dash(one)['history'][0]['id']
            self.upload(one,hu,self.a,200)
            self.post(admin,h,'reprocess',{'id':first,'confirm':'REPLACE'})
            self.assertEqual(self.dash(one)['total']['spend'],100)
            self.post(admin,h,'settings',{'vat':8,'fee':1,'tax':3})
            self.assertAlmostEqual(self.dash(one)['total']['cost'],108)
            self.post(one,hu,'settings',{'vat':0,'fee':0,'tax':0},403)
            self.post(admin,h,'delete-day',{'account':self.a,'day':'2026-12-19','kind':'ads','slot':1,'confirm':'DELETE'})
            self.assertEqual(self.dash(one)['total']['spend'],0)
    def test_delete_import_scope_and_replacement_local(self):
        with self.device('local'):
            self.upload(self.one,self.h1,self.a,100)
            old=self.dash(self.one)['history'][0]
            self.upload(self.one,self.h1,self.a,200)
            current=self.dash(self.one)['history'][0]
            self.upload(self.two,self.h2,self.b,300)
            self.post(self.two,self.h2,'import-delete',{'id':old['id'],'confirm':'DELETE'},400)
            self.post(self.one,self.h1,'import-delete',{'id':old['id'],'confirm':'NO'},400)
            self.assertEqual(self.post(self.one,self.h1,'import-delete',{'id':old['id'],'confirm':'DELETE'}).json['rows'],0)
            d=self.dash(self.one)
            self.assertEqual(d['total']['spend'],200)
            self.assertEqual([x['id'] for x in d['history']],[current['id']])
            self.assertEqual(self.one.get('/api/archive/'+old['id']).status_code,400)
            self.post(self.admin,self.ha,'reprocess',{'id':old['id'],'confirm':'REPLACE'},400)
            self.post(self.one,self.h1,'visitor',{'account':self.a,'day':'2026-12-19','sub1':'A','vst':9})
            self.assertEqual(self.post(self.admin,self.ha,'import-delete',{'id':current['id'],'confirm':'DELETE'}).json['rows'],1)
            d=self.dash(self.one)
            self.assertEqual(d['total']['spend'],0);self.assertEqual(d['total']['vst'],9)
            self.assertEqual(d['history'],[]);self.assertEqual(self.dash(self.two)['total']['spend'],300)
            with st.connect(st.DB) as conn:
                record=conn.execute('select status,archive_path from imports where id=?',(current['id'],)).fetchone()
                self.assertEqual(record['status'],'deleted');self.assertTrue(st.archive_path(record['archive_path']).is_file())
            self.post(self.one,self.h1,'import-delete',{'id':current['id'],'confirm':'DELETE'},400)
    def test_delete_import_cloud_and_sync(self):
        self.seed()
        with self.device('cloud'):
            one,h=self.login('one@example.com','user-one-password')
            self.upload(one,h,self.a,100)
            uid=self.dash(one)['history'][0]['id']
        with self.device('local'):
            self.assertTrue(st.sync_once())
            self.mock.offline=True
            self.post(self.one,self.h1,'import-delete',{'id':uid,'confirm':'DELETE'})
            self.assertEqual(self.dash(self.one)['total']['spend'],0)
            self.mock.offline=False
            self.assertTrue(st.sync_once())
        with self.device('cloud'):
            self.assertEqual(self.dash(one)['total']['spend'],0);self.assertEqual(self.dash(one)['history'],[])
            self.upload(one,h,self.a,200)
            uid2=self.dash(one)['history'][0]['id']
            self.post(one,h,'import-delete',{'id':uid2,'confirm':'DELETE'})
        with self.device('local'):
            self.assertTrue(st.sync_once())
            self.assertEqual(self.dash(self.one)['history'],[])
            self.assertEqual(self.dash(self.one)['total']['spend'],0)
    def test_history_pagination_and_search(self):
        with self.device('local'):
            for i in range(27):
                payload={'account':self.a,'kind':'ads','slot':1,'confirmed':'yes','file':(io.BytesIO(ads(i)),f'report-{i:02}.csv')}
                r=self.one.post('/api/upload',data=payload,headers=self.h1)
                self.assertEqual(r.status_code,200,r.json)
            q='/api/dashboard?start=2026-12-19&end=2026-12-19&month=2026-12&account=all'
            d=self.one.get(q).json;self.assertEqual(d['history_total'],27);self.assertEqual(len(d['history']),25)
            d=self.one.get(q+'&history_page=2').json;self.assertEqual(d['history_page'],2);self.assertEqual(len(d['history']),2)
            d=self.one.get(q+'&history_search=report-00').json;self.assertEqual(d['history_total'],1);self.assertEqual(d['history'][0]['filename'],'report-00.csv')
            self.assertEqual(self.two.get(q).json['history_total'],0)
    def test_delete_multiday_import_preserves_replaced_day(self):
        with self.device('local'):
            contents=ads(100,'2026-12-19')+ads(110,'2026-12-20').split(b'\r\n',1)[1]
            payload={'account':self.a,'kind':'ads','slot':1,'confirmed':'yes','file':(io.BytesIO(contents),'multi.csv')}
            r=self.one.post('/api/upload',data=payload,headers=self.h1)
            self.assertEqual(r.status_code,200,r.json)
            uid=self.dash(self.one)['history'][0]['id']
            self.upload(self.one,self.h1,self.a,300,day='2026-12-20')
            self.assertEqual(self.post(self.one,self.h1,'import-delete',{'id':uid,'confirm':'DELETE'}).json['rows'],1)
            self.assertEqual(self.dash(self.one)['total']['spend'],0)
            self.assertEqual(self.dash(self.one,'2026-12-20')['total']['spend'],300)
    def test_admin_all_users_including_suspended(self):
        self.seed()
        for mode in ('local','cloud'):
            with self.subTest(mode=mode), self.device(mode):
                admin,h=self.login()
                owners=admin.get('/api/bootstrap').json['owners']
                oid=next(x['id'] for x in owners if x['email']=='one@example.com')
                oid2=next(x['id'] for x in owners if x['email']=='two@example.com')
                one,hu=self.login('one@example.com','user-one-password')
                self.upload(admin,h,self.a,100)
                self.upload(admin,h,self.b,200)
                self.post(admin,h,'visitor',{'account':self.a,'day':'2026-12-19','sub1':'A','vst':12})
                self.post(admin,h,'goal',{'account':self.b,'month':'2026-12','half':2,'sub1':'A','spend':100,'orders':5,'vst':15})
                self.post(admin,h,'income',{'account':self.b,'day':'2026-12-19','name':'Admin bonus','amount':25,'status':'paid'})
                self.post(admin,h,'note',{'account':self.b,'day':'2026-12-19','sub1':'A','sub2':'B','note':'Admin note'})
                d=self.dash(admin);self.assertEqual(d['total']['spend'],300)
                self.assertEqual(d['visitors'][0]['vst'],12)
                self.assertEqual(d['total']['extra'],25)
                def owner_dash(owner):
                    r=admin.get('/api/dashboard?start=2026-12-19&end=2026-12-19&month=2026-12&account=all&owner='+owner)
                    self.assertEqual(r.status_code,200);return r.json
                self.assertEqual(owner_dash(oid)['total']['spend'],100)
                self.assertEqual(owner_dash(oid2)['total']['spend'],200)
                self.assertEqual(self.dash(one)['total']['spend'],100)
                forced=one.get('/api/dashboard?start=2026-12-19&end=2026-12-19&month=2026-12&account=all&owner='+oid2)
                self.assertEqual(forced.json['total']['spend'],100)
                self.post(one,hu,'visitor-delete',{'account':self.a,'day':'2026-12-19','sub1':'A','confirm':'DELETE'},403)
                self.post(one,hu,'goal-delete',{'account':self.b,'month':'2026-12','half':2,'sub1':'A','confirm':'DELETE'},403)
                self.post(admin,h,'account',{'id':self.a,'name':'SAME','active':False,'owner_id':oid})
                self.assertEqual(self.dash(admin,account=self.a)['total']['spend'],100)
                self.dash(one,account=self.a,status=403)
                self.post(admin,h,'visitor-delete',{'account':self.a,'day':'2026-12-19','sub1':'A','confirm':'DELETE'})
                self.post(admin,h,'goal-delete',{'account':self.b,'month':'2026-12','half':2,'sub1':'A','confirm':'DELETE'})
                self.assertEqual(self.dash(admin,account=self.a)['visitors'],[])
                self.assertFalse(any(x['saved'] for x in self.dash(admin,account=self.b)['goals']))
                self.post(admin,h,'income-delete',{'id':d['incomes'][0]['id']})
                self.post(admin,h,'note',{'account':self.b,'day':'2026-12-19','sub1':'A','sub2':'B','note':''})
                self.post(admin,h,'account',{'id':self.a,'name':'SAME','active':True,'owner_id':oid})
                if mode=='local':self.assertTrue(st.sync_once(),st.sync_status())
    def test_account_delete_scope_atomic_and_backup(self):
        with self.device('local'):
            self.upload(self.one,self.h1,self.a,101)
            self.upload(self.two,self.h2,self.b,202)
            self.post(self.one,self.h1,'visitor',{'account':self.a,'day':'2026-12-19','sub1':'A','vst':8})
            self.post(self.one,self.h1,'income',{'account':self.a,'day':'2026-12-19','name':'bonus','amount':50,'status':'paid'})
            self.post(self.one,self.h1,'note',{'account':self.a,'day':'2026-12-19','sub1':'A','sub2':'B','note':'mine'})
            self.post(self.one,self.h1,'goal',{'account':self.a,'month':'2026-12','half':2,'sub1':'A','spend':80,'orders':4,'vst':9})
            hist=self.dash(self.one)['history'][0]
            self.post(self.two,self.h2,'account-delete',{'id':self.a,'confirm':'DELETE_ACCOUNT'},403)
            self.post(self.one,self.h1,'account-delete',{'id':self.a},400)
            self.assertEqual(self.dash(self.one)['total']['spend'],101)
            self.post(self.one,self.h1,'account-delete',{'id':self.a,'confirm':'DELETE_ACCOUNT'})
            self.assertEqual(self.one.get('/api/bootstrap').json['accounts'],[])
            self.assertEqual(self.dash(self.one)['total']['spend'],0)
            self.assertEqual(self.dash(self.two)['total']['spend'],202)
            self.assertEqual(self.one.get('/api/archive/'+hist['id']).status_code,400)
            with sqlite3.connect(st.DB) as c:
                for t in ('report_rows','imports','visitors','income','goals','notes'):
                    self.assertEqual(c.execute(f"select count(*) from {t} where account=?",(self.a,)).fetchone()[0],0,t)
                self.assertEqual(c.execute("pragma foreign_key_check").fetchall(),[])
            backups=list(st.BACKUPS.glob('pre-delete-*.db'));self.assertEqual(len(backups),1)
            with sqlite3.connect(backups[0]) as c:
                path=c.execute("select archive_path from imports where id=?",(hist['id'],)).fetchone()[0]
                self.assertEqual(st.get_archive(path,hashlib.sha256(ads(101)).hexdigest()),ads(101))
                self.assertTrue(c.execute("select id from accounts where id=?",(self.a,)).fetchone())
            self.post(self.one,self.h1,'account',{'name':'SAME'})
            self.assertNotEqual(self.one.get('/api/bootstrap').json['accounts'][0]['id'],self.a)
            self.post(self.admin,self.ha,'account',{'id':self.b,'name':'SAME','active':False})
            self.post(self.admin,self.ha,'account-delete',{'id':self.b,'confirm':'DELETE_ACCOUNT'})
            self.assertEqual(self.two.get('/api/bootstrap').json['accounts'],[])

    def test_member_delete_admin_only_cascade_and_revoke(self):
        with self.device('local'):
            boot=self.admin.get('/api/bootstrap').json
            uid=next(x['id'] for x in boot['members'] if x['email']=='one@example.com')
            me=boot['member']['id']
            self.upload(self.one,self.h1,self.a,111)
            self.upload(self.two,self.h2,self.b,222)
            body={'id':uid,'account_ids':[self.a],'confirm':'DELETE_USER_WITH_ACCOUNTS'}
            self.post(self.two,self.h2,'member-delete',body,403)
            self.post(self.admin,self.ha,'member-delete',{**body,'id':me},403)
            self.post(self.admin,self.ha,'member-delete',{**body,'account_ids':[]},409)
            self.post(self.admin,self.ha,'member-delete',{**body,'confirm':'wrong'},400)
            self.post(self.admin,self.ha,'member-delete',body)
            self.assertEqual(self.one.get('/api/bootstrap').status_code,401)
            boot=self.admin.get('/api/bootstrap').json
            self.assertFalse(any(x['id']==uid for x in boot['owners']+boot['members']))
            self.assertFalse(any(x['id']==self.a for x in boot['accounts']))
            self.assertEqual(self.dash(self.two)['total']['spend'],222)
            self.assertIsNone(st.verify_local('one@example.com','user-one-password'))
            self.post(self.admin,self.ha,'member',{'email':'one@example.com','display_name':'New one','role':'user','active':True,'password':'new-one-password'})
            fresh,h=self.login('one@example.com','new-one-password')
            self.assertEqual(fresh.get('/api/bootstrap').json['accounts'],[])
            self.assertEqual(self.one.get('/api/bootstrap').status_code,401)

    def test_account_member_deletes_sync_both_directions(self):
        self.seed()
        with self.device('local'):
            self.mock.offline=True
            self.post(self.one,self.h1,'account-delete',{'id':self.a,'confirm':'DELETE_ACCOUNT'})
            self.assertFalse(st.sync_once())
            self.mock.offline=False
            self.assertTrue(st.sync_once(),st.sync_status())
        with self.device('cloud'):
            one,h=self.login('one@example.com','user-one-password')
            self.assertEqual(one.get('/api/bootstrap').json['accounts'],[])
            two,h2=self.login('two@example.com','user-two-password')
            admin,ha=self.login()
            uid=two.get('/api/bootstrap').json['member']['id']
            self.upload(two,h2,self.b,333)
            self.post(admin,ha,'member-delete',{'id':uid,'account_ids':[self.b],'confirm':'DELETE_USER_WITH_ACCOUNTS'})
            self.assertEqual(two.get('/api/bootstrap').status_code,401)
            self.assertEqual(self.dash(admin)['total']['spend'],0)
        with self.device('local'):
            self.assertTrue(st.sync_once(),st.sync_status())
            self.assertEqual(self.two.get('/api/bootstrap').status_code,401)
            self.assertFalse(any(x['id']==self.b for x in self.admin.get('/api/bootstrap').json['accounts']))

    def test_delete_concurrent_cloud_write_conflicts(self):
        self.seed()
        with self.device('local'):
            self.post(self.one,self.h1,'account-delete',{'id':self.a,'confirm':'DELETE_ACCOUNT'})
        with self.device('cloud'):
            one,h=self.login('one@example.com','user-one-password')
            self.upload(one,h,self.a,777)
        with self.device('local'):
            self.assertFalse(st.sync_once())
            self.assertEqual(st.sync_status()['status'],'conflict')
            self.assertEqual(self.one.get('/api/bootstrap').json['accounts'],[])
        with self.device('cloud'):
            self.assertEqual(self.dash(one)['total']['spend'],777)

    def test_first_publish_response_lost(self):
        original=self.mock.remote
        def uncertain(path,method='GET',payload=None,**kw):
            result=original(path,method,payload,**kw)
            if path=='/rest/v1/rpc/shoopy_v3_publish':raise st.RemoteError('response lost')
            return result
        with self.device('local'):
            with patch('storage.remote',side_effect=uncertain):
                self.assertFalse(st.sync_once())
            self.assertIsNotNone(self.mock.head)
            self.assertTrue(st.sync_once(),st.sync_status())
            self.assertEqual(st.read_state()['head']['token'],self.mock.head['token'])
    def test_selective_merge_resolution(self):
        self.seed()
        with self.device('local'):self.upload(self.one,self.h1,self.a,101)
        with self.device('cloud'):
            one,h=self.login('one@example.com','user-one-password');self.upload(one,h,self.a,909)
            self.upload(one,h,self.a,88,day='2026-12-20')
        with self.device('local'):
            self.assertFalse(st.sync_once())
            base=st.base_path(st.read_state()['head']);lp=self.root/'local-copy.db';rp=self.root/'remote-copy.db';out=self.root/'merged-copy.db'
            st.snapshot_file(lp);st.download_snapshot(self.mock.head,rp)
            merge_snapshots(base,lp,rp,out,prefer='local')
            with sqlite3.connect(out) as c:
                self.assertEqual(c.execute("select spend from report_rows where day='2026-12-19'").fetchone()[0],'101')
                self.assertEqual(c.execute("select spend from report_rows where day='2026-12-20'").fetchone()[0],'88')
    def test_v2_migration(self):
        # Version 2 data + separate private DB with same existing UUID.
        with self.device('local'):
            uid=self.admin.get('/api/bootstrap').json['member']['id']
            with sqlite3.connect(st.DB) as db,sqlite3.connect(st.AUTH) as auth:
                db.backup(auth)
                for t in ['members','access_members']: pass
                db.execute('drop table members');db.execute('update meta set schema_version=2')
            st.init_local()
            self.assertEqual(st.local_meta()['schema_version'],3)
            self.assertEqual(self.admin.get('/api/bootstrap').json['member']['id'],uid)
            self.assertEqual(self.one.get('/api/bootstrap').json['accounts'][0]['id'],self.a)
            self.assertTrue(list(st.BACKUPS.glob('pre-v3-business-*')))
if __name__=='__main__':unittest.main()
