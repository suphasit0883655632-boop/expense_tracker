"""Waitress runner. Local binds to localhost; cloud host must provide HTTPS."""
import os
from app import app,ready,MODE
import storage
from waitress import serve
if not ready():raise SystemExit('Missing configuration; read INSTALL_HYBRID_TH.md')
if MODE=='local':
    import threading,webbrowser
    storage.start_worker()
    timer=threading.Timer(2.0,lambda:webbrowser.open("http://127.0.0.1:8080"));timer.daemon=True;timer.start()
    print('AdsAof Report local: http://127.0.0.1:8080')
    serve(app,host='127.0.0.1',port=8080,threads=6,max_request_body_size=11*1024*1024)
else:
    print('AdsAof Report cloud editor (full access by role)')
    serve(app,host='0.0.0.0',port=int(os.getenv('PORT','8080')),threads=6,max_request_body_size=11*1024*1024)
