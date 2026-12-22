"""Recovery to a NEW directory. Stop the old master before using this recovered copy."""
import os,sys
from pathlib import Path
target=Path(sys.argv[1]).resolve() if len(sys.argv)==2 else None
if not target or (target.exists() and any(target.iterdir())):raise SystemExit('Usage: python restore_cloud.py NEW_EMPTY_DIRECTORY')
os.environ['SHOOPY_DATA_DIR']=str(target);os.environ['APP_MODE']='local'
import storage as s
print('This downloads V3 business data AND salted password hashes. Use a private disk.')
if input(f'Restore into {target}? Type RECOVER: ')!='RECOVER':raise SystemExit('Cancelled')
s.init_dirs();head=s.get_head()
if not head:raise SystemExit('No V3 snapshot published')
tmp=target/'restore.partial'
s.download_snapshot(head,tmp)
for path,sha in s.archives(tmp).items():s.ensure_archive(path,sha,head['instance_id'])
s.install_db(tmp);s.set_base(head,tmp);tmp.unlink()
print('Recovery complete:',target)
print('Set SHOOPY_DATA_DIR to this directory in .env. Existing V3 user credentials are preserved. Never run two local masters unintentionally.')
