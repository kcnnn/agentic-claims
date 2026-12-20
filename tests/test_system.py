import unittest,tempfile
from pathlib import Path
from fastapi.testclient import TestClient
from backend import app as service
from backend.engine import run,extract,ParseError,verify
from backend.fixtures import CASES,sample,pdf,line

class EngineTests(unittest.TestCase):
    def test_twenty_gold_cases(self):
        for i,(title,a,b,delta,groups,kinds) in enumerate(CASES,1):
            with self.subTest(case=title):
                result=run(*sample(i),'carrier.pdf','contractor.pdf')
                self.assertEqual(result['totals']['delta_cents'],delta)
                self.assertEqual(len(result['findings']),groups)
                self.assertEqual(len(result['left_rows']),len(a))
                self.assertEqual(len(result['right_rows']),len(b))
                self.assertEqual(sorted(set(k for f in result['findings'] for k in f['kinds'])),sorted(kinds))
                self.assertTrue(result['verification']['passed'])
    def test_invalid_pdf(self):
        with self.assertRaises(ParseError): extract(b'not pdf','A','x.pdf')
    def test_no_rows(self):
        with self.assertRaises(ParseError): extract(pdf('Empty','Carrier',[]),'A','x.pdf')
    def test_verifier_detects_missing_rows(self):
        r=run(*sample(20),'a.pdf','b.pdf')
        self.assertFalse(verify(r['left_rows'],r['right_rows'],r['findings'][1:])['passed'])
    def test_zero_cost_scope_still_flagged(self):
        a=pdf('Zero','Carrier',[line()]); b=pdf('Zero','Contractor',[line(),line('VENT','1','0','EA')])
        r=run(a,b,'a','b')
        self.assertTrue(any(g['review_required'] and g['scope']=='contractor only' for g in r['findings']))

class ApiTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.original=service.DB
        service.DB=Path(self.temp.name)/'test.db'; self.client=TestClient(service.app)
    def tearDown(self):
        service.DB=self.original; self.temp.cleanup()
    def test_full_review_workflow(self):
        c=self.client.post('/api/samples/20').json(); cid=c['id']
        self.assertEqual(c['status'],'ready')
        r=self.client.post(f'/api/claims/{cid}/run').json()
        self.assertEqual(r['status'],'review'); self.assertTrue(all(t['status']=='complete' for t in r['tasks']))
        self.assertEqual(self.client.post(f'/api/claims/{cid}/approve',json={'reviewer':'test'}).status_code,409)
        for f in r['result']['findings']:
            if f['review_required']:
                path=f'/api/claims/{cid}/findings/{f["id"]}/review'
                self.assertEqual(self.client.post(path,json={'reviewer':'test','decision':'rejected'}).status_code,400)
                self.assertEqual(self.client.post(path,json={'reviewer':'test','decision':'accepted'}).status_code,200)
        self.assertEqual(self.client.post(f'/api/claims/{cid}/approve',json={'reviewer':'test'}).json()['status'],'approved')
        self.assertEqual(self.client.get(f'/api/claims/{cid}/report').json()['status'],'approved')
        self.assertIn('text/csv',self.client.get(f'/api/claims/{cid}/csv').headers['content-type'])
        self.assertEqual(self.client.post(f'/api/claims/{cid}/run').status_code,409)
        self.assertEqual(self.client.get('/api/claims').json()[0]['id'],cid)
    def test_csv_amounts_stay_numeric_and_text_is_escaped(self):
        import csv,io
        cid=self.client.post('/api/samples/20').json()['id']
        r=self.client.post(f'/api/claims/{cid}/run').json()
        credit=next(f for f in r['result']['findings'] if f['delta_cents']<0)
        self.client.post(f'/api/claims/{cid}/findings/{credit["id"]}/review',
                         json={'reviewer':'test','decision':'needs_review','note':'=HYPERLINK("http://x")'})
        rows=list(csv.DictReader(io.StringIO(self.client.get(f'/api/claims/{cid}/csv').text)))
        row=next(x for x in rows if x['Finding']==credit['id'])
        self.assertEqual(row['Delta USD'],f"{credit['delta_cents']/100:.2f}")   # credit stays a plain negative number
        self.assertFalse(row['Delta USD'].startswith("'"))
        self.assertEqual(row['Reviewer note'],"'=HYPERLINK(\"http://x\")")       # free text is neutralised
        self.assertEqual(row['Unit'],credit['key'][1]); self.assertEqual(row['Code'],credit['key'][2])
    def test_upload_and_extract(self):
        a,b=sample(2)
        r=self.client.post('/api/claims',data={'title':'Uploaded'},files={'carrier':('a.pdf',a,'application/pdf'),'contractor':('b.pdf',b,'application/pdf')})
        self.assertEqual(r.status_code,200); cid=r.json()['id']
        self.assertEqual(self.client.get(f'/api/claims/{cid}/source/carrier').content,a)
        self.assertEqual(self.client.post(f'/api/claims/{cid}/run').json()['result']['totals']['delta_cents'],20000)
    def test_failed_unsupported_pdf(self):
        r=self.client.post('/api/claims',data={'title':'Bad'},files={'carrier':('a.pdf',b'%PDF-bogus','application/pdf'),'contractor':('b.pdf',sample(1)[1],'application/pdf')})
        cid=r.json()['id']; c=self.client.post(f'/api/claims/{cid}/run').json()
        self.assertEqual(c['status'],'failed'); self.assertIsNone(c['result'])
        self.assertEqual(c['tasks'][0]['status'],'failed')
    def test_eval_endpoint(self):
        result=self.client.post('/api/evals').json()
        self.assertEqual(result['passed'],20)


class SemanticTests(unittest.TestCase):
    setUp = ApiTests.setUp
    tearDown = ApiTests.tearDown

    def test_advisory_only(self):
        from unittest.mock import patch
        from backend import semantic
        cid = self.client.post('/api/samples/19').json()['id']
        url = '/api/claims/' + cid
        original = self.client.post(url + '/run').json()['result']
        self.assertEqual([f['method'] for f in original['findings']], ['unmatched'] * 2)
        with patch.dict(service.os.environ, OPENAI_API_KEY='test'), patch.object(semantic, 'request_matches') as model:
            model.return_value = '{"matches":[{"pair":0,"reason":"Both describe special flashing."}]}'
            self.assertEqual(self.client.post(url + '/suggest').status_code, 200)
            saved = self.client.get(url).json()
            self.assertEqual(saved['result'], original)
            self.assertEqual(saved['semantic']['matches'][0]['ids'], ['F001','F002'])
            self.assertEqual(model.call_args.args[0][0]['carrier'], ['Special flashing'])
            model.return_value = '{"matches":[{"pair":9,"reason":"Invented"}]}'
            self.assertEqual(self.client.post(url + '/suggest').status_code, 502)
            self.assertEqual(self.client.get(url).json()['result'], original)

    def test_incompatible_pairs_excluded(self):
        from backend.semantic import candidates
        for i in (10,11):
            self.assertEqual(candidates(run(*sample(i),'a','b')['findings']), [])

class ScopeTests(unittest.TestCase):
    setUp = ApiTests.setUp
    tearDown = ApiTests.tearDown

    def test_scope_evidence_and_guardrails(self):
        import json
        from unittest.mock import patch
        cid = self.client.post('/api/samples/5').json()['id']
        url = '/api/claims/' + cid
        original = self.client.post(url + '/run').json()['result']
        # Sample 5 has shingles on both estimates and drip edge only on contractor.
        with patch.dict(service.os.environ, OPENAI_API_KEY='test'), patch('backend.semantic.httpx.post') as post:
            def check(*items):
                content = json.dumps({'checks': items})
                post.return_value.json.return_value = {'choices':[{'message':{'content':content}}]}
                return self.client.post(url + '/scope')
            item = dict(section=0, activity='DRIP', reason='Check whether edge metal is bundled.')
            saved = check(item).json()['scope_review']
            self.assertEqual(saved['checks'][0]['sides'], ['carrier'])
            self.assertEqual(saved['checks'][0]['evidence'], ['F001','F002'])
            payload = post.call_args.kwargs['json']
            self.assertFalse(payload['store'])
            self.assertNotIn('amount_cents', payload['messages'][1]['content'])
            for bad in (dict(item,section=8),dict(item,activity='SHINGLE'),dict(item,activity='UNKNOWN')):
                self.assertEqual(check(bad).status_code,502)
            self.assertEqual(check(item,item).status_code,502)
            self.assertEqual(self.client.get(url).json()['scope_review'], saved)
            missing = check(dict(item,activity='UNDERLAY')).json()['scope_review']
            self.assertEqual(missing['checks'][0]['sides'], ['carrier','contractor'])
            self.assertEqual(check().json()['scope_review']['checks'], [])
            self.assertEqual(self.client.get(url).json()['result'], original)


class ExplanationTests(unittest.TestCase):
    setUp = ApiTests.setUp
    tearDown = ApiTests.tearDown

    def test_quantity_and_rate(self):
        import json
        from unittest.mock import patch
        cid = self.client.post('/api/samples/4').json()['id']
        url = '/api/claims/' + cid
        original = self.client.post(url + '/run').json()['result']
        endpoint = url + '/findings/F001/explain'
        parts = [
            dict(driver='quantity', explanation='The contractor lists more shingles. Check roof measurements.'),
            dict(driver='pricing', explanation='The contractor uses a higher unit rate. Compare included labor.'),
        ]
        with patch.dict(service.os.environ, OPENAI_API_KEY='test'), patch('backend.semantic.request_structured') as model:
            model.return_value = json.dumps(dict(parts=parts))
            state = self.client.post(endpoint).json()
            # 10 x 100 vs 12 x 110: two extra squares plus 10 more per new square.
            saved = state['explanations']['F001']
            self.assertEqual([p['cents'] for p in saved['parts']], [20000,12000])
            self.assertEqual(saved['delta_cents'],32000)
            self.assertEqual(state['result'], original)
            payload = json.dumps(model.call_args.args[0])
            for private in ('evidence','decision','rate','amount_cents','sha256'):
                self.assertNotIn(private, payload)
            for bad in (parts[:1], parts*2, parts+[dict(driver='scope',explanation='Extra')],
                        [parts[0],dict(driver='pricing',explanation='Pay $900')]):
                model.return_value = json.dumps(dict(parts=bad))
                self.assertEqual(self.client.post(endpoint).status_code,502)
            self.assertEqual(self.client.get(url).json()['explanations']['F001'], saved)

    def test_no_key_or_no_difference(self):
        from unittest.mock import patch
        with patch.dict(service.os.environ, OPENAI_API_KEY=''), patch('backend.semantic.request_structured') as model:
            for case, status in [(1,422),(4,503)]:
                url = '/api/claims/' + self.client.post(f'/api/samples/{case}').json()['id']
                self.client.post(url + '/run')
                self.assertEqual(self.client.post(url + '/findings/F001/explain').status_code,status)
            model.assert_not_called()

if __name__=='__main__': unittest.main()
