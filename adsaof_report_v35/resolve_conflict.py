"""Owner-only offline conflict intervention. Stop start_windows.bat first."""
import socket, tempfile, shutil, sqlite3
from pathlib import Path
from datetime import datetime
from contextlib import closing
import storage as s
from merge import merge_snapshots,MergeConflict
if s.MODE!='local' or not s.DB.is_file():raise SystemExit('Run on the main computer only.')
try:
    with socket.create_connection(('127.0.0.1',8080),timeout=1):raise SystemExit('Stop the running local website (Ctrl+C) before resolving.')
except OSError:pass
s.init_dirs()
head=s.get_head();base=s.read_state().get('head')
if not head:raise SystemExit('No online V3 snapshot. Nothing overwritten.')
lm=s.local_meta()
if lm['instance_id']!=head['instance_id']:raise SystemExit('Different database instance; refusing to overwrite.')
folder=s.BACKUPS/('conflict-'+datetime.now(s.TZ).strftime('%Y%m%d-%H%M%S-%f'));folder.mkdir()
local=folder/'offline.db';cloud=folder/'online.db';candidate=folder/'resolved.db'
s.snapshot_file(local);s.download_snapshot(head,cloud)
for p in (local,cloud):
    for path,sha in s.archives(p).items():s.ensure_archive(path,sha,head['instance_id'])
print('Private backups saved:',folder)
print('LOCAL revision',lm['revision'],'CLOUD revision',head['revision'])
if base and s.base_path(base).exists():
    shutil.copyfile(s.base_path(base),folder/'common-base.db')
    try:merge_snapshots(folder/'common-base.db',local,cloud,candidate);print('No conflicting group at the moment; normal sync may succeed.')
    except MergeConflict as e:print(str(e))
else:print('No common base. Select entire branch only after review.')
print('Inspect backups before proceeding. MERGE LOCAL/CLOUD selects preference ONLY for conflicting business groups; ACL conflicts still refused.')
print('KEEP LOCAL/CLOUD selects an ENTIRE branch and may discard changes on the other side from the live DB; backups remain.')
choice=input('Type MERGE LOCAL / MERGE CLOUD / KEEP LOCAL / KEEP CLOUD, or press Enter to cancel: ').strip()
if choice not in ('MERGE LOCAL','MERGE CLOUD','KEEP LOCAL','KEEP CLOUD'):raise SystemExit('Cancelled. Both backups retained.')
if input('Confirm you reviewed the separate backups and understand this changes live data. Type RESOLVE: ')!='RESOLVE':raise SystemExit('Cancelled')
if choice.startswith('MERGE'):
    if not (folder/'common-base.db').exists():raise SystemExit('No common base; cannot merge safely.')
    merge_snapshots(folder/'common-base.db',local,cloud,candidate,prefer=choice.split()[1].lower())
else:
    shutil.copyfile(local if choice=='KEEP LOCAL' else cloud,candidate)
    with closing(sqlite3.connect(candidate)) as c,c:c.execute('UPDATE meta SET revision=? WHERE id=1',(max(lm['revision'],head['revision'])+1,))
for path,sha in s.archives(candidate).items():s.ensure_archive(path,sha,head['instance_id'])
p=s.prepare_publish(candidate,cloud)
with s.DATA_LOCK:
    if s.local_meta()['revision']!=lm['revision']:raise SystemExit('Local database changed, no overwrite.')
    s.cas_head(head['token'],p)
    s.install_db(candidate);s.set_base(p,candidate)
print('Resolution published:',p['revision'],'Backup folder:',folder)
