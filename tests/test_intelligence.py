import json
import os
import unittest
from unittest.mock import patch
import test_system
from test_imports import CSV, estimate_pdf
from backend.fixtures import sample

ITEM = dict(section='Roof',code='DRIP',description='Metal drip edge',quantity='22',
            unit='LF',rate='3.25',amount='71.50',confidence='low')
DOCUMENT = dict(pages=[dict(page=1,items=[ITEM])],subtotal='71.50')
AUTH = dict(allow_openai=True,version=1)


class Intelligence(unittest.TestCase):
    setUp = test_system.ApiTests.setUp
    tearDown = test_system.ApiTests.tearDown

    def start(self, pdf=None):
        pdf = pdf or estimate_pdf(['Material and labour','Metal drip edge 22 LF 3.25 71.50','Total 71.50'])
        c=self.client.post('/api/claims',data={'title':'Synthetic'},files={
            'carrier':('a.pdf',pdf),'contractor':('b.csv',CSV)}).json()
        self.url='/api/claims/'+c['id']
        self.path=self.url+'/documents/carrier/intelligence'
        return pdf

    def mock(self,post,data):
        post.return_value.json.return_value=dict(choices=[dict(finish_reason='stop',message=dict(content=json.dumps(data)))],
                                                  usage=dict(prompt_tokens=200,completion_tokens=100))

    @patch.dict(os.environ,OPENAI_API_KEY='fake')
    @patch('backend.intelligence.httpx.post')
    def test_fallback_review_and_totals(self,post):
        original=self.start()
        self.mock(post,DOCUMENT)
        state=self.client.post(self.path,json=AUTH).json()
        doc=state['documents']['carrier']
        self.assertEqual(doc['pages'][0]['lines'][0]['confidence'],'low')
        self.assertEqual(state['document_usage'][0]['input_tokens'],200)
        request=post.call_args.kwargs['json']
        self.assertFalse(request['store'])
        self.assertTrue(request['response_format']['json_schema']['strict'])
        self.assertIn('data:image/png;base64,',str(request['messages']))
        self.assertEqual(self.client.post(self.url+'/run').status_code,409)
        body=dict(reviewer='Kim',version=state['_v'],pages=[doc['pages'][0]['text']])
        confirm=self.url+'/documents/carrier/confirm'
        self.assertEqual(self.client.post(confirm,json=dict(body,pages=[body['pages'][0].replace('3.25','4.25')])).status_code,422)
        self.assertEqual(self.client.post(confirm,json=body).status_code,200)
        result=self.client.post(self.url+'/run').json()['result']
        self.assertEqual(result['totals']['delta_cents'],-850)
        self.assertEqual(result['coverage']['carrier']['format'],'vision')
        self.assertEqual(self.client.get(self.url+'/source/carrier').content,original)
        post.assert_called_once()

    @patch('backend.intelligence.httpx.post')
    def test_local_and_missing_key(self,post):
        self.start(sample(1)[0])
        self.assertEqual(self.client.post(self.path,json=AUTH).json()['method'],'local')
        self.start()
        with patch.dict(os.environ,OPENAI_API_KEY=''):
            self.assertEqual(self.client.post(self.path,json=AUTH).status_code,503)
        self.assertEqual(self.client.post(self.path,json=dict(AUTH,allow_openai=False)).status_code,403)
        self.assertEqual(self.client.post(self.path,json=dict(AUTH,version=8)).status_code,409)
        post.assert_not_called()

    @patch.dict(os.environ,OPENAI_API_KEY='fake')
    @patch('backend.intelligence.httpx.post')
    def test_invalid_pages_rejected(self,post):
        self.start()
        self.mock(post,dict(DOCUMENT,pages=[dict(page=2,items=[ITEM])]))
        self.assertEqual(self.client.post(self.path,json=AUTH).status_code,502)
        self.assertNotIn('documents',self.client.get(self.url).json())

    @patch.dict(os.environ,OPENAI_API_KEY='fake')
    @patch('backend.intelligence.httpx.post')
    def test_mapping_never_applies_itself(self,post):
        self.start()
        path=self.url+'/mapping/contractor/ai'
        cols=['section','description','quantity','unit','rate','amount']
        self.mock(post,dict(columns=cols,uncertain=[3]))
        state=self.client.post(path,json=AUTH).json()
        self.assertNotIn('mappings',state)
        self.assertEqual(state['column_advice']['contractor']['columns'],cols)
        self.assertNotIn('Metal drip edge',str(post.call_args.kwargs['json']))
        self.mock(post,dict(columns=cols[:-1],uncertain=[]))
        self.assertEqual(self.client.post(path,json=dict(AUTH,version=state['_v'])).status_code,502)

    @patch.dict(os.environ,OPENAI_API_KEY='fake')
    @patch('backend.intelligence.httpx.post')
    def test_source_arithmetic_never_falls_back(self,post):
        self.start(estimate_pdf(['Description | Qty | Unit | Rate | Amount',
                                 'Metal drip edge | 20 | LF | 3.15 | 99.00','Total | 99.00']))
        self.assertEqual(self.client.post(self.path,json=AUTH).status_code,422)
        post.assert_not_called()

    @patch.dict(os.environ,OPENAI_API_KEY='fake',DOCUMENT_INPUT_USD_PER_MILLION='1',
                DOCUMENT_OUTPUT_USD_PER_MILLION='4',OPENAI_DOCUMENT_MODEL='test-model')
    @patch('backend.intelligence.httpx.post')
    def test_cost_and_refusal(self,post):
        self.start()
        path=self.url+'/mapping/contractor/ai'
        self.mock(post,dict(columns=['section','description','quantity','unit','rate','amount'],uncertain=[]))
        post.return_value.json.return_value['choices'][0]['message']['refusal']='refusal'
        self.assertEqual(self.client.post(path,json=AUTH).status_code,502)
        self.assertEqual(self.client.get(self.url).json()['_v'],1)
        self.mock(post,dict(columns=['section','description','quantity','unit','rate','amount'],uncertain=[]))
        usage=self.client.post(path,json=AUTH).json()['document_usage'][0]
        self.assertEqual(usage['estimated_usd'],'0.000600')
        self.assertEqual(usage['model'],'test-model')

    @patch.dict(os.environ,OPENAI_API_KEY='fake')
    @patch('backend.intelligence.httpx.post')
    def test_discard_preserves_original_and_usage(self,post):
        original=self.start()
        self.mock(post,DOCUMENT)
        draft=self.client.post(self.path,json=AUTH).json()
        path=self.url+'/documents/carrier/discard-vision?version='
        self.assertEqual(self.client.post(path+'1').status_code,409)
        state=self.client.post(path+str(draft['_v'])).json()
        self.assertNotIn('carrier',state['documents'])
        self.assertEqual(state['document_usage'],draft['document_usage'])
        self.assertEqual(self.client.get(self.url+'/source/carrier').content,original)
