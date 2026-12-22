"""Create first local administrator. Run once; no default passwords."""
import getpass, os
from pathlib import Path
from shutil import copyfile
from dotenv import load_dotenv
ROOT=Path(__file__).resolve().parent
if not (ROOT/'.env').exists():copyfile(ROOT/'.env.example',ROOT/'.env')
load_dotenv(ROOT/'.env')
import storage
if storage.MODE!='local':raise SystemExit('Use APP_MODE=local on the main computer')
storage.init_local()
if storage.local_members():
    print('Local users already exist. Manage users in the dashboard. No account overwritten.')
    raise SystemExit(0)
email=input('Admin email: ').strip()
name=input('Display name: ').strip() or 'Admin'
pw=getpass.getpass('Password (10+ characters): ')
confirm=getpass.getpass('Confirm password: ')
if pw!=confirm:raise SystemExit('Passwords do not match.')
try:storage.set_member(email,name,'admin',True,pw)
except ValueError as e:raise SystemExit(str(e))
print('Local administrator created. Start with python run.py')
