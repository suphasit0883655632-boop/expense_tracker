"""Parse original Shopee/Meta exports without changing IDs or inventing metrics."""
import csv, io, re, zipfile
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from collections import defaultdict
from pathlib import Path
import openpyxl
import xlrd

KINDS = {"orders":"AffiliateCommissionReport","clicks":"WebsiteClickReport","ads":"Worksheet"}
HEADERS = {
"orders": ("รหัสการสั่งซื้อ|สถานะการสั่งซื้อ|เลขที่คำสั่งซื้อ|เวลาที่สั่งซื้อ|เวลาที่สั่งซื้อสำเร็จ|เวลาคลิก|ชื่อร้านค้า|ID ร้านค้า|ประเภทของร้านค้า|รหัสรายการสินค้า|ชื่อรายการสินค้า|เลขที่ โมเดล|ประเภทสินค้า|เลขที่โปรโมชั่น|L1 หมวดหมู่สากล|L2 หมวดหมู่สากล|L3 หมวดหมู่สากล|ราคา(฿)|จำนวน|ประเภทข้อเสนอ|พาร์ทเนอร์ในแคมเปญ|มูลค่าซื้อ(฿)|จำนวนเงินคืน(฿)|อัตราคอมมิชชั่นช้อปปี้ของสินค้า|ค่าคอมมิชชั่นของช้อปปี้ต่อชิ้น(฿)|อัตราคอมมิชชั่นร้านค้าของสินค้า|ค่าคอมมิชชั่นของแบรนด์์ต่อชิ้น(฿)|คอมมิชชั่นสินค้าโดยรวม(฿)|คอมมิชชั่นคำสั่งซื้อจาก Shopee(฿)|คอมมิชชั่นคำสั่งซื้อจากผู้ขาย(฿)|คอมมิชชั่นคำสั่งซื้อโดยรวม(฿)|ชื่อ MCN ที่ผูกไว้|รหัสสัญญา MCN|อัตราค่าบริการ MCN|ค่าบริการ MCN(฿)|อัตราค่าคอมมิชชั่นของพาร์ทเนอร์ตามข้อตกลง|ค่าคอมมิชชั่นสุทธิ(฿)|สถานะสินค้า Affiliate|หมายเหตุสินค้า|ประเภทการแจกจ่าย|สถานะของผู้ซื้อ|Sub_id1|Sub_id2|Sub_id3|Sub_id4|Sub_id5|ช่องทาง|Content Type").split("|"),
"clicks":"รหัสคลิก|เวลาคลิก|ภาคที่คลิก|Sub_id|อ้างอิqง".split("|"),
"ads":"เริ่มการรายงาน|สิ้นสุดการรายงาน|ชื่อแคมเปญ|การแสดงแคมเปญ|การตั้งค่าการระบุที่มา|ผลลัพธ์|ตัวระบุผลลัพธ์|ต้นทุนต่อผลลัพธ์|งบประมาณของชุดโฆษณา|ประเภทงบประมาณของชุดโฆษณา|จำนวนเงินที่ใช้จ่ายไป (THB)|อิมเพรสชัน|การเข้าถึง|สิ้นสุด|ผลลัพธ์ (เบื้องต้น)|ตัวบ่งชี้ผลลัพธ์ (เบื้องต้น)".split("|")}
MAX_ROWS=50000
def txt(v):
    if v is None: return ""
    if isinstance(v,(datetime,date)): return v.isoformat(sep=" ") if isinstance(v,datetime) else v.isoformat()
    if isinstance(v,float) and v.is_integer(): return str(int(v))
    return str(v).strip()
def norm(v): return re.sub(r"[\s_\ufeff]+","",txt(v)).lower()
def sub(v): return txt(v).upper() or "ไม่ระบุ"
def split_sub(v):
    p=txt(v).split("-")
    return sub(p[0]),sub(p[1] if len(p)>1 else "")
def day(v):
    if isinstance(v,datetime): return v.date().isoformat()
    if isinstance(v,date): return v.isoformat()
    s=txt(v).split("T")[0].split(" ")[0]
    for f in ("%Y-%m-%d","%d/%m/%Y","%d-%m-%Y","%Y/%m/%d"):
        try:
            d=datetime.strptime(s,f).date()
            if d.year>=2400: d=d.replace(year=d.year-543)
            return d.isoformat()
        except ValueError: pass
    raise ValueError("วันที่ไม่ถูกต้อง: "+s[:40])
def num(v,allow_blank=True):
    s=txt(v).replace(",","").replace("฿","")
    if s in ("","--","-") and allow_blank:return Decimal(0)
    try:
        n=Decimal(s)
        if not n.is_finite() or abs(n)>Decimal("1e12"):raise ValueError
        return n
    except (InvalidOperation,ValueError):raise ValueError("ตัวเลขไม่ถูกต้อง: "+s[:40])
def integer(v):
    n=num(v)
    if n<0 or n!=n.to_integral_value(): raise ValueError("จำนวนต้องเป็นจำนวนเต็มไม่ติดลบ")
    return int(n)
def read_tables(data,name):
    ext=Path(name).suffix.lower()
    if ext==".csv":
        for enc in ("utf-8-sig","cp874"):
            try:s=data.decode(enc);break
            except UnicodeDecodeError:continue
        else: raise ValueError("CSV ต้องเป็น UTF-8 หรือ Windows-874")
        try: delim=csv.Sniffer().sniff(s[:4096],delimiters=",;\t").delimiter
        except csv.Error:delim=","
        yield "CSV",csv.reader(io.StringIO(s),delimiter=delim)
    elif ext==".xlsx":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(x.file_size for x in z.infolist())>150_000_000:raise ValueError("Excel ขยายขนาดมากเกินกำหนด")
        w=openpyxl.load_workbook(io.BytesIO(data),read_only=True,data_only=True)
        try:
            for ws in w:
                if ws.max_column and ws.max_column>200:raise ValueError("Excel มีคอลัมน์มากเกินกำหนด")
                yield ws.title,ws.values
        finally:w.close()
    elif ext==".xls":
        w=xlrd.open_workbook(file_contents=data,on_demand=True)
        try:
            for ws in w.sheets():
                if ws.ncols>200:raise ValueError("Excel มีคอลัมน์มากเกินกำหนด")
                def rows():
                    for i in range(ws.nrows):
                        yield [xlrd.xldate_as_datetime(c.value,w.datemode) if c.ctype==xlrd.XL_CELL_DATE else c.value for c in ws.row(i)]
                yield ws.name,rows()
        finally:w.release_resources()
    else:raise ValueError("รองรับ CSV, XLSX, XLS เท่านั้น")
def parse_report(data,name,kind):
    if kind not in KINDS:raise ValueError("ประเภทไฟล์ไม่ถูกต้อง")
    expected=HEADERS[kind]; required={"orders":[0,1,2,3,9,11,21,28,29,36,37,41,42],"clicks":[0,1,3],"ads":[0,1,2,5,6,10]}[kind]
    result=None
    for sheet,rows in read_tables(data,name):
        rows=iter(rows); mapping=None
        for line,row in enumerate(rows,1):
            if line>10:break
            h=[norm(v) for v in row]
            if all(norm(expected[i]) in h for i in required):
                mapping=[h.index(norm(k)) if norm(k) in h else -1 for k in expected];break
        if mapping is None:continue
        if result is not None:raise ValueError("พบหลายชีตที่ตรงกัน กรุณาแยกเป็นไฟล์ละหนึ่งชีต")
        result=[]; seen=set(); ids=set()
        for line,row in enumerate(rows,line+1):
            if line>MAX_ROWS+10:raise ValueError("ไฟล์เกิน 50,000 แถว กรุณาแบ่งตามวัน")
            if not any(txt(x) for x in row):continue
            values=[row[i] if 0<=i<len(row) else None for i in mapping]
            v=[txt(x) for x in values]
            try:
                raw=dict(zip(expected,v)); fingerprint=tuple(v)
                if fingerprint in seen:continue
                seen.add(fingerprint)
                if kind=="orders":
                    if not v[0] or not v[1]:raise ValueError("ไม่พบรหัสหรือสถานะคำสั่งซื้อ")
                    d=day(values[3]); a,b=sub(v[41]),sub(v[42])
                    canceled=("ยกเลิก" in v[1] or "ยกเลิก" in v[37] or "cancel" in (v[1]+v[37]).lower())
                    confirmed=not canceled and (v[37] in ("สำเร็จ","completed","Completed") or (not v[37] and v[1]=="สำเร็จ"))
                    obj=dict(day=d,sub1=a,sub2=b,order_id=v[0],canceled=canceled,confirmed=confirmed,gmv=num(v[21]),commission=num(v[36]),shopee=num(v[28]),seller=num(v[29]))
                elif kind=="clicks":
                    if not v[0]:raise ValueError("ไม่พบรหัสคลิก")
                    if v[0] in ids:raise ValueError("รหัสคลิกซ้ำแต่ข้อมูลไม่ตรงกัน")
                    ids.add(v[0]);a,b=split_sub(v[3]);obj=dict(day=day(values[1]),sub1=a,sub2=b,clicks=1)
                else:
                    d=day(values[0]);end=day(values[1])
                    if d!=end:raise ValueError("Facebook Ads ต้องแยกรายวัน (วันที่เริ่มและสิ้นสุดต้องตรงกัน)")
                    if not v[2]:raise ValueError("ชื่อแคมเปญว่าง")
                    if v[5] not in ("","--","-","0") and v[6].lower() not in ("actions:link_click","link_click","link clicks","คลิกลิงก์","การคลิกลิงก์"):raise ValueError("ผลลัพธ์ Facebook ต้องเป็น Link Click ไม่ใช่ metric อื่น")
                    a,b=split_sub(v[2]);cost=num(v[10],False)
                    if cost<0:raise ValueError("ค่าแอดติดลบ")
                    obj=dict(day=d,sub1=a,sub2=b,spend=cost,fb_clicks=integer(v[5]))
                obj["raw"]=raw;result.append(obj)
            except ValueError as exc:raise ValueError(f"ชีต {sheet} แถว {line}: {exc}") from exc
    if not result:raise ValueError("ไม่พบหัวตารางที่ตรงกันหรือไม่มีข้อมูล กรุณาตรวจชนิดรายงาน")
    if len({x["day"] for x in result})>366:raise ValueError("ไฟล์มีช่วงวันที่เกิน 366 วัน")
    return result

FIELDS=("spend","fb_clicks","clicks","vst","gmv","commission","shopee","seller","confirmed_commission","canceled_rows")
def blank():
    return {**{x:Decimal(0) for x in FIELDS},"order_ids":set(),"vst_entries":0}
def roll(rows,visitors,key):
    groups=defaultdict(blank)
    for r in rows:
        g=groups[key(r)]
        if r["kind"]=="orders":
            if r["canceled"]:g["canceled_rows"]+=1;continue
            g["order_ids"].add((r["account"],r["day"],r["order_id"]))
            for f in ("gmv","commission","shopee","seller"):g[f]+=r[f]
            if r["confirmed"]:g["confirmed_commission"]+=r["commission"]
        elif r["kind"]=="clicks":g["clicks"]+=r["clicks"]
        else:
            g["spend"]+=r["spend"];g["fb_clicks"]+=r["fb_clicks"]
    for r in visitors:
        g=groups[key(r)];g["vst"]+=r["vst"];g["vst_entries"]+=1
    return groups
def describe(g,vat,fee,tax,extra=Decimal(0)):
    v={k:float(g[k]) for k in FIELDS}; orders=len(g["order_ids"]);cost=g["spend"]*(1+vat/100)
    income=g["commission"]+extra;prof=income-cost
    service=g["commission"]*fee/100;withhold=g["commission"]*tax/100
    ratio=lambda a,b:float(a/b*100) if b else None
    return dict(v, orders=orders,cost=float(cost),extra=float(extra),income=float(income),profit=float(prof),roi=ratio(prof,cost),fee=float(service),withholding=float(withhold),net=float(prof-service-withhold),order_cost_pct=ratio(Decimal(orders),cost),shopee_fb=ratio(g["clicks"],g["fb_clicks"]),vst_fb=ratio(g["vst"],g["fb_clicks"]) if g["vst_entries"] else None,cost_vst=float(cost/g["vst"]) if g["vst"] else None,vst_entries=g["vst_entries"])
