import unittest
import test_system
from backend.engine import run, extract, ParseError
from test_imports import workbook, estimate_pdf, CSV

CUSTOM = b'Roof estimate\nTrade;Work performed;Measure;Volume;Each USD;Extension;Memo\nRoof;Metal drip edge;LF;20;3.15;63.00;East\nTotal;;;;;63.00;\n'
MAP = ['section','description','unit','quantity','rate','amount','ignore']


class Layouts(unittest.TestCase):
    def test_delimiters_preamble_and_repeat(self):
        for delimiter in (';','|','\t'):
            header = 'Scope of work;QTY.;U/M;Price Each;Ext. Price\n'
            text = ('Repair estimate\n'+header+'Roof vent;2;EA;15;30\n'+header+'Drip;10;LF;3.15;31.50\nTotal;;;;61.50').replace(';',delimiter)
            rows = extract(text.encode(),'A','a.csv')
            self.assertEqual([r['amount_cents'] for r in rows],[3000,3150])
            self.assertEqual(rows[1]['evidence']['line'],5)

    def test_table_pdf_and_xlsx(self):
        grid = [['Work','Counted','Basis','Unit USD','Total USD'],['Roof vent','2','EA','15','30'],['Total','30']]
        mapping = ['description','quantity','unit','rate','amount']
        result = run(estimate_pdf([' | '.join(r) for r in grid]), workbook(grid),'a.pdf','b.xlsx',
                     mappings={'carrier':mapping,'contractor':mapping})
        self.assertEqual(result['totals']['delta_cents'],0)
        self.assertEqual(result['coverage']['contractor']['row_check'],'confirmed')

    def test_amounts_cannot_be_discarded(self):
        for data in [CUSTOM.replace(b'East',b'$5.00'),CUSTOM.replace(b'Roof estimate',b'Extra 250.00'),
                     CUSTOM.replace(b'63.00;',b'62.00;')]:
            with self.assertRaises(ParseError):
                run(data,CSV,'a.csv','b.csv',mappings={'carrier':MAP})


class MappingApi(unittest.TestCase):
    setUp = test_system.ApiTests.setUp
    tearDown = test_system.ApiTests.tearDown

    def test_map_validate_replay(self):
        claim = self.client.post('/api/claims',data={'title':'Map'},files={
            'carrier':('a.csv',CUSTOM),'contractor':('b.csv',CSV)}).json()
        url = '/api/claims/'+claim['id']
        path = url+'/mapping/carrier'
        self.assertEqual(self.client.post(url+'/run').json()['status'],'failed')
        preview = self.client.get(path).json()
        self.assertEqual(preview['headers'][3],'Volume')
        self.assertEqual(preview['examples'][0][1],'Metal drip edge')
        payload = dict(version=preview['version'],columns=MAP)
        for bad in [MAP[:-1], MAP[:3]+['unit']+MAP[4:], ['ignore']*7]:
            self.assertEqual(self.client.post(path,json=dict(payload,columns=bad)).status_code,422)
        self.assertEqual(self.client.post(path+'/validate',json=payload).json()['total_cents'],6300)
        self.assertEqual(self.client.post(path,json=payload).status_code,200)
        self.assertEqual(self.client.post(path,json=payload).status_code,409)
        state = self.client.post(url+'/supervise').json()
        self.assertEqual(state['result']['totals']['delta_cents'],0)
        self.assertEqual(state['mappings']['carrier'],MAP)
        self.assertEqual(self.client.get(url+'/source/carrier').content,CUSTOM)
        self.assertEqual(self.client.post(path,json=dict(payload,version=state['_v'])).status_code,409)

class Integrity(unittest.TestCase):
    def test_auto_mapping_is_checked_independently(self):
        from unittest.mock import patch
        # Swapped qty and rate can give the same extended amount.
        with patch('backend.tables.suggest',return_value=['section','description','rate','unit','quantity','amount']):
            with self.assertRaises(ParseError):
                extract(CSV.replace(b'$',b''),'A','a.csv')

    def test_no_header_cannot_drop_first_item(self):
        data = b'Roof vent,2,EA,15,30\nMetal,1,LF,25,25\nTotal,,,,25'
        with self.assertRaises(ParseError):
            run(data,CSV,'a.csv','b.csv',mappings={'carrier':['description','quantity','unit','rate','amount']})

    def test_repeated_header_and_delimiter_in_quotes(self):
        data = b'Description;Qty;UOM;Unit Rate;Total Cost\n"Fascia; painted";2;LF;7;14\nTotal;;;;14'
        self.assertEqual(extract(data,'A','a.csv')[0]['description'],'Fascia; painted')
