"""Create a local SQLite snapshot (includes salted password hashes; keep private)."""
from datetime import datetime
import storage as s
if s.MODE!='local':raise SystemExit('Local only')
s.init_local()
p=s.BACKUPS/('manual-v3-'+datetime.now(s.TZ).strftime('%Y%m%d-%H%M%S-%f')+'.db')
s.snapshot_file(p)
print('Private backup:',p)
print('Also back up the entire data/uploads and data/sync_base_v3 directories, .env and session.key safely.')
