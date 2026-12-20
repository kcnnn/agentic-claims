import io
import shutil
import unittest
from unittest.mock import patch
from PIL import Image, ImageDraw, ImageFont
from backend import documents
import test_system

HEADER = 'Description | Qty | Unit | Rate | Amount'
BODY = HEADER+'\nRoof vent | 2 | EA | 35.00 | 70.00\nTotal | 70.00'


def scan():
    image = Image.new('RGB',(1600,1100),'white')
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=36)
    for y,values in [(100,['Description','Qty','Unit','Rate','Amount']),
                     (190,['Roof vent','2','EA','35.00','70.00']),
                     (280,['Total','','','','70.00'])]:
        for x,value in zip([80,600,820,1020,1280],values):
            draw.text((x,y),value,fill='black',font=font)
    buf=io.BytesIO()
    image.save(buf,format='PDF',resolution=150)
    return buf.getvalue()


class Documents(unittest.TestCase):
    tearDown = test_system.ApiTests.tearDown

    def setUp(self):
        test_system.ApiTests.setUp(self)
        self.source=scan()
        csv=b'Description,Qty,Unit,Rate,Amount\nRoof vent,3,EA,35.00,105.00\nTotal,,,,105.00'
        self.url='/api/claims/'+self.client.post('/api/claims',data={'title':'Synthetic scan'},
            files={'carrier':('scan.pdf',self.source),'contractor':('b.csv',csv)}).json()['id']
        self.path=self.url+'/documents/carrier'

    @unittest.skipUnless(shutil.which('pdftoppm') and shutil.which('tesseract'),'Local OCR tools missing')
    def test_real_scan(self):
        preview=self.client.get(self.path+'/pages/1')
        self.assertEqual(preview.headers['content-type'],'image/png')
        self.assertEqual(self.client.get(self.path+'/pages/2').status_code,422)
        page=self.client.post(self.path+'/ocr').json()['documents']['carrier']['pages'][0]
        self.assertIn('Roof vent',page['text'])
        self.assertIn('70.00',page['text'])
        self.assertTrue(0<=page['confidence']<=100)

    def test_review_gate_and_original(self):
        with patch.object(documents,'recognize',return_value=[dict(text=BODY.replace('35.00','85.00'),confidence=68,lines=[])]):
            state=self.client.post(self.path+'/ocr').json()
        self.assertEqual(self.client.post(self.url+'/run').status_code,409)
        data=dict(version=state['_v'],reviewer='Lee',pages=[BODY])
        self.assertEqual(self.client.post(self.path+'/confirm',json=dict(data,pages=['bad'])).status_code,422)
        self.assertEqual(self.client.post(self.path+'/confirm',json=data).status_code,200)
        self.assertEqual(self.client.post(self.path+'/confirm',json=data).status_code,409)
        done=self.client.post(self.url+'/supervise').json()
        self.assertEqual(done['result']['totals']['delta_cents'],3500)
        self.assertEqual(done['result']['left_rows'][0]['evidence']['page'],1)
        self.assertEqual(done['evidence_reviews']['F001']['status'],'unverified')
        self.assertEqual(self.client.get(self.url+'/source/carrier').content,self.source)
        self.assertEqual(self.client.post(self.path+'/ocr').status_code,409)


class SpreadsheetCheck(unittest.TestCase):
    def test_secondary_readers(self):
        from test_imports import workbook, CSV
        from backend.engine import run
        result = run(CSV, workbook(), 'a.csv','b.xlsx')
        for side in ('carrier','contractor'):
            self.assertEqual(result['coverage'][side]['row_check'],'confirmed')

    def test_changed_value_stops_comparison(self):
        from test_imports import CSV
        from backend.engine import run, ParseError
        altered = [['Area','Description','Qty','UOM','Unit Price','Extended Price'],
                   ['Roof','Metal drip edge','21','LF','$3.00','63.00'],['Total','63.00']]
        with patch('backend.sheetcheck.read_grid',return_value=altered):
            with self.assertRaisesRegex(ParseError,'Independent'):
                run(CSV,CSV,'a.csv','b.csv')
