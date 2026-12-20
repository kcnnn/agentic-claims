from io import BytesIO
import hashlib
import unittest
from openpyxl import Workbook
from reportlab.pdfgen import canvas
from backend.engine import extract, ParseError, run
import test_system

CSV = b'Area,Description,Qty,UOM,Unit Price,Extended Price\nRoof,Metal drip edge,20,LF,$3.15,63.00\nSubtotal,,,,,63.00\n'
TABLE = [['Description','Unit','Quantity','Rate','Amount','Section'],
         ['Metal drip edge','LF',22,'3.25','71.50','Roof'],
         ['Total','','','','71.50','']]


def workbook(rows=TABLE):
    wb = Workbook()
    for cells in rows:
        wb.active.append(cells)
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def estimate_pdf(lines):
    out = BytesIO()
    c = canvas.Canvas(out)
    c.setFont('Courier', 9)
    for i, line in enumerate(lines):
        c.drawString(25, 725-20*i, line)
    c.save()
    return out.getvalue()


class Imports(unittest.TestCase):
    def test_mixed_sources(self):
        result = run(CSV, workbook(), 'a.csv', 'b.xlsx')
        self.assertEqual(result['totals']['delta_cents'], 850)
        self.assertEqual(len(result['findings']), 1)
        self.assertEqual(result['left_rows'][0]['evidence']['sha256'], hashlib.sha256(CSV).hexdigest())
        self.assertEqual(result['right_rows'][0]['evidence']['line'], 2)
        self.assertEqual(result['coverage']['contractor']['format'], 'xlsx')

    def test_pdf_columns(self):
        for sep in (' | ', '    '):
            data = estimate_pdf([sep.join(map(str,r)) for r in TABLE[:2]]+['Subtotal   $71.50'])
            row, = extract(data,'A','x.pdf')
            self.assertEqual((row['description'],row['unit'],row['amount_cents']),('Metal drip edge','LF',7150))

    def test_invalid_tables(self):
        for bad in [CSV.replace(b'20,', b'21,'),CSV.replace(b'Qty',b'Rate'),
                    CSV.split(b'Subtotal')[0],CSV+b'Fee,5.00',CSV.replace(b'63.00',b'63.001'),
                    CSV.replace(b'Subtotal',b'Unknown')]:
            with self.assertRaises(ParseError):
                extract(bad,'A','a.csv')
        with self.assertRaises(ParseError):
            extract(workbook([TABLE[0],['Hidden','LF',22,'3.25','=C2*D2','Roof'],TABLE[2]]),'A','a.xlsx')


class Upload(unittest.TestCase):
    setUp = test_system.ApiTests.setUp
    tearDown = test_system.ApiTests.tearDown

    def test_upload_run_and_download(self):
        cid = self.client.post('/api/claims',data={'title':'Synthetic'},files={
            'carrier':('a.csv',CSV,'text/csv'),'contractor':('b.xlsx',workbook())}).json()['id']
        url = '/api/claims/'+cid
        result = self.client.post(url+'/supervise').json()
        self.assertEqual(result['result']['totals']['delta_cents'],850)
        self.assertEqual(result['evidence_reviews']['F001']['status'],'unverified')
        self.assertEqual(self.client.get(url+'/source/carrier').content,CSV)
        self.assertIn('spreadsheetml',self.client.get(url+'/source/contractor').headers['content-type'])

class MoreLayouts(unittest.TestCase):
    def test_pdf_single_spaces(self):
        pdf = estimate_pdf(['Description Qty Unit Unit Price Amount',
                            'Synthetic underlayment 10 SQ $23.45 $234.50', 'Total $234.50'])
        row, = extract(pdf,'A','roof.pdf')
        self.assertEqual((row['description'], row['amount_cents']), ('Synthetic underlayment',23450))

    def test_pdf_hidden_table_row(self):
        out = BytesIO()
        c = canvas.Canvas(out)
        c.drawString(30,700,'Description | Qty | Unit | Rate | Amount')
        c.setFillGray(1)
        c.drawString(30,680,'Metal drip edge | 20 | LF | 3.15 | 63.00')
        c.setFillGray(0)
        c.drawString(30,660,'Total | 63.00')
        c.save()
        with self.assertRaisesRegex(ParseError,'Hidden'):
            extract(out.getvalue(),'A','roof.pdf')

    def test_hidden_rows_and_extra_sheets(self):
        for mode in ('hidden','second'):
            wb = Workbook()
            for cells in TABLE:
                wb.active.append(cells)
            if mode=='hidden':
                wb.active.row_dimensions[2].hidden=True
            else:
                wb.create_sheet()
            buf = BytesIO()
            wb.save(buf)
            with self.assertRaises(ParseError):
                extract(buf.getvalue(),'A','roof.xlsx')
