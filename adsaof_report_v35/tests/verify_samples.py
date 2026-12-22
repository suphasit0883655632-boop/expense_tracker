"""Run locally with paths to your actual files, no data uploaded. Usage:
python tests/verify_samples.py <Affiliate CSV> <Ads XLSX> <Click CSV>
"""
import sys
from pathlib import Path
from decimal import Decimal
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from reports import parse_report,roll,describe
if len(sys.argv)!=4:raise SystemExit(__doc__)
rows=[]
for path,kind in zip(sys.argv[1:],("orders","ads","clicks")):
    p=Path(path);r=parse_report(p.read_bytes(),p.name,kind)
    print(kind,p.name,len(r),"rows, dates:",sorted({x["day"] for x in r}))
    for x in r:
        x.update(kind=kind,account="MAIN")
        for f,v in dict(canceled=False,confirmed=False,order_id="",gmv=0,commission=0,shopee=0,seller=0,spend=0,fb_clicks=0,clicks=0).items():x.setdefault(f,v)
        rows.append(x)
for d,g in sorted(roll(rows,[],lambda r:r["day"]).items()):
    m=describe(g,Decimal(7),Decimal(1),Decimal(3))
    print(d,{k:m[k] for k in ("spend","cost","orders","gmv","commission","confirmed_commission","clicks","fb_clicks","profit","net","roi")})
