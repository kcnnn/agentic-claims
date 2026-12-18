"""Twenty deliberately constructed synthetic cases. Gold expectations are authored separately from comparison engine."""
from pathlib import Path
from io import BytesIO
from decimal import Decimal
from reportlab.pdfgen import canvas
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import letter
from .engine import cents, money

def line(code='SHINGLE',qty='10',rate='100',unit='SQ',section='Main roof',desc=None):
    descriptions={'SHINGLE':'Laminated composition shingles','DRIP':'Metal drip edge','PIPE':'Pipe jack flashing','VENT':'Roof vent','RIDGE':'Ridge cap shingles','STARTER':'Starter course','UNDERLAY':'Synthetic underlayment','TEAROFF':'Remove composition shingles','ICE':'Ice water barrier'}
    return (section,code,desc or descriptions.get(code,code),str(qty),unit,str(rate))

S=line(); D=line('DRIP','20','5','LF'); V=line('VENT','2','40','EA')
# name, carrier, contractor, expected delta cents, expected groups, expected discrepancy kinds
CASES=[
 ('Identical estimates',[S,D],[S,D],0,2,[]),
 ('Quantity increase',[S],[line(qty='12')],20000,1,['quantity']),
 ('Price increase',[S],[line(rate='110')],10000,1,['pricing']),
 ('Quantity and rate',[S],[line(qty='12',rate='110')],32000,1,['quantity','pricing']),
 ('Contractor added flashing',[S],[S,D],10000,2,['scope']),
 ('Carrier-only vent',[S,V],[S],-8000,2,['scope']),
 ('Curated equivalent label',[S],[line('RFG123',desc='Architectural asphalt shingles')],0,1,['alias']),
 ('One to many',[S],[line(qty='4'),line(qty='6')],0,1,['grouped']),
 ('Many to one',[line(qty='4'),line(qty='6')],[S],0,1,['grouped']),
 ('Different sections',[S],[line(section='Garage')],0,2,['scope']),
 ('Different units',[S],[line(unit='SF')],0,2,['scope']),
 ('Quantity reduction',[S],[line(qty='7')],-30000,1,['quantity']),
 ('Price reduction',[S],[line(rate='90')],-10000,1,['pricing']),
 ('Fractional units',[line(qty='1.25',rate='81.23')],[line(qty='1.50',rate='81.23')],2031,1,['quantity']),
 ('Reordered rows',[S,D,V],[V,D,S],0,3,[]),
 ('Offsetting scope',[line('VENT','1','100','EA')],[line('PIPE','1','100','EA')],0,2,['scope']),
 ('Grouped mixed rates',[S],[line(qty='5',rate='90'),line(qty='5',rate='110')],0,1,['grouped']),
 ('Same code differing description',[S],[line(desc='Shingles premium grade')],0,1,['description review']),
 ('Unknown code no fuzzy match',[line('CUSTOM1',desc='Special flashing')],[line('CUSTOM2',desc='Special flashing')],0,2,['scope']),
 ('Mixed reconciliation',[S,D,V],[line(qty='11',rate='105'),D,line('PIPE','1','90','EA')],16500,4,['quantity','pricing','scope']),
]

def pdf(title, side, lines):
    buf=BytesIO(); c=canvas.Canvas(buf,pagesize=letter)
    c.setTitle(title+' - '+side)
    def header(page):
        c.setFillColor(HexColor('#12263a')); c.rect(0,702,612,90,fill=1,stroke=0)
        c.setFillColor(HexColor('#ffffff')); c.setFont('Helvetica-Bold',20); c.drawString(36,750,'PROPERTY ESTIMATE')
        c.setFont('Helvetica',11); c.drawString(36,729,f'{side}  |  {title}')
        c.setFillColor(HexColor('#44566c')); c.setFont('Helvetica',9); c.drawString(36,680,'Synthetic line-item estimate - not a Verisk document or real customer record')
        c.drawString(36,659,'ID  |  SECTION  |  CODE  |  DESCRIPTION  |  QTY  |  UNIT  |  RATE  |  AMOUNT')
        c.setStrokeColor(HexColor('#d8dfe8')); c.line(36,647,576,647)
        c.setFont('Helvetica',8); c.drawString(36,35,f'SYNTHETIC DATA  /  Page {page}')
    page=1; header(page); y=624; total=0
    for i,(section,code,desc,q,u,r) in enumerate(lines,1):
        if y<85: c.showPage(); page+=1; header(page); y=624
        amt=cents(Decimal(q)*Decimal(r)); total+=amt
        c.setFillColor(HexColor('#12263a')); c.setFont('Helvetica',8)
        c.drawString(36,y,f'LINE | {i} | {section} | {code} | {desc} | {q} | {u} | {r} | {money(amt)}')
        c.setStrokeColor(HexColor('#e4e9ef')); c.line(36,y-10,576,y-10); y-=28
    c.setFillColor(HexColor('#12263a')); c.setFont('Helvetica-Bold',11); c.drawString(36,y-12,f'LINE ITEM TOTAL | {money(total)}')
    c.save(); return buf.getvalue()

def sample(i):
    title,a,b,*_=CASES[i-1]
    return pdf(title,'Carrier',a),pdf(title,'Contractor',b)

def generate(target):
    target=Path(target); target.mkdir(parents=True,exist_ok=True)
    for i in range(1,21):
        a,b=sample(i)
        (target/f'{i:02d}-carrier.pdf').write_bytes(a); (target/f'{i:02d}-contractor.pdf').write_bytes(b)
if __name__=='__main__': generate(Path(__file__).resolve().parents[1]/'samples')
