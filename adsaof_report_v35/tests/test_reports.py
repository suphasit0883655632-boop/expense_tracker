"""Unit tests with synthetic data (no customer data distributed)."""
import unittest, csv, io
from decimal import Decimal
from reports import HEADERS,parse_report,roll,describe
def fixture(kind,rows):
    f=io.StringIO();w=csv.writer(f);w.writerow(HEADERS[kind]);w.writerows([[r.get(i,"") for i in range(len(HEADERS[kind]))] for r in rows]);return f.getvalue().encode("utf-8-sig")
def normalized(kind,rows):
    return [dict({"kind":kind,"account":"MAIN","canceled":False,"confirmed":False,"order_id":"","gmv":0,"commission":0,"shopee":0,"seller":0,"spend":0,"fb_clicks":0,"clicks":0},**r) for r in rows]
class ReportsTest(unittest.TestCase):
    def test_orders(self):
        r={0:"ABC",1:"สำเร็จ",2:"251397663263273",3:"2026-12-19 10:10:00",9:"P1",11:"M1",21:"200.5",28:"2",29:"3",36:"5",37:"สำเร็จ",41:"A",42:"G1"}
        x=dict(r);x[9]="P2";x[36]="7";x[21]="100"
        y=dict(r);y[0]="DEF";y[1]="ยกเลิก";y[37]="ยกเลิก"
        rows=parse_report(fixture("orders",[r,x,y,r]),"test.csv","orders")
        self.assertEqual(len(rows),3);self.assertEqual(rows[0]["raw"][HEADERS["orders"][2]],"251397663263273")
        agg=roll(normalized("orders",rows),[],lambda r:r["day"])
        m=describe(agg["2026-12-19"],Decimal(7),Decimal(1),Decimal(3))
        self.assertEqual(m["orders"],1);self.assertEqual(m["commission"],12);self.assertEqual(m["confirmed_commission"],12)
    def test_ads_click(self):
        r={0:"2026-12-19",1:"2026-12-19",2:"A-G1",5:"100",6:"actions:link_click",10:"100.50"}
        ads=parse_report(fixture("ads",[r]),"x.csv","ads")
        click=parse_report(fixture("clicks",[{0:"click1",1:"2026-12-19 01:02:03",3:"A-G1---"}]),"x.csv","clicks")
        self.assertEqual(ads[0]["sub2"],click[0]["sub2"])
        g=roll(normalized("ads",ads)+normalized("clicks",click),[],lambda r:r["day"])
        m=describe(g["2026-12-19"],Decimal(7),Decimal(1),Decimal(3))
        self.assertAlmostEqual(m["cost"],107.535);self.assertEqual(m["shopee_fb"],1)
    def test_ad_reject_multiday_or_wrong_metric(self):
        r={0:"2026-12-19",1:"2026-12-20",2:"A-G1",5:"100",6:"actions:link_click",10:"100"}
        with self.assertRaisesRegex(ValueError,"แยกรายวัน"):parse_report(fixture("ads",[r]),"x.csv","ads")
        r[1]=r[0];r[6]="impressions"
        with self.assertRaisesRegex(ValueError,"Link Click"):parse_report(fixture("ads",[r]),"x.csv","ads")
    def test_duplicate_click_conflict(self):
        r={0:"xyz",1:"2026-12-19 11:11:22",3:"A-B"}
        r2=dict(r);r2[3]="A-C"
        with self.assertRaisesRegex(ValueError,"รหัสคลิกซ้ำ"):parse_report(fixture("clicks",[r,r2]),"x.csv","clicks")
if __name__=="__main__":unittest.main()
