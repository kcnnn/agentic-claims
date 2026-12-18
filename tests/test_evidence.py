import json
import unittest
from unittest.mock import patch
from backend import app as service
import test_system


class EvidenceTests(unittest.TestCase):
    setUp = test_system.ApiTests.setUp
    tearDown = test_system.ApiTests.tearDown

    def start(self, case):
        cid = self.client.post(f'/api/samples/{case}').json()['id']
        self.url = '/api/claims/' + cid
        self.endpoint = self.url + '/findings/F001/evidence'
        return self.client.post(self.url + '/run').json()

    def check(self):
        response = self.client.post(self.endpoint)
        self.assertEqual(response.status_code, 200)
        return response.json()['evidence_reviews']['F001']

    def test_support(self):
        for case, status, rows in [(1,'corroborated',2),(5,'one-sided',1),
                                   (18,'description conflict',2),(4,'values differ',2),
                                   (8,'grouped',3),(11,'unit conflict',2)]:
            with self.subTest(case=case):
                self.start(case)
                result = self.check()
                self.assertEqual(result['status'], status)
                self.assertEqual(len(result['citations']), rows)
                self.assertTrue(all(c['page']==1 and c['line']>0 for c in result['citations']))

    def test_existing_decision(self):
        claim = self.start(4)
        claim["result"]["findings"][0]["decision"] = {"decision":"accepted"}
        service.save(claim)
        self.assertEqual(self.check()["status"], "values differ")
        self.assertEqual(self.client.get(self.url).json()["result"], claim["result"])

    def test_changed_citation(self):
        claim = self.start(1)
        claim['result']['findings'][0]['left'][0]['evidence']['line'] += 1
        service.save(claim)
        self.assertEqual(self.check()['status'], 'unverified')

    def test_ai_citations(self):
        original = self.start(18)
        local = self.check()
        refs = [c['ref'] for c in local['citations']]
        with patch.dict(service.os.environ, OPENAI_API_KEY='test'), patch('backend.semantic.request_structured') as model:
            def ask(ids):
                model.return_value = json.dumps(dict(refs=ids, question='Do the product specifications confirm equivalent grades?'))
                return self.client.post(self.endpoint+'?ai=true')
            saved = ask(refs).json()
            self.assertEqual(saved['result'], original['result'])
            self.assertEqual(saved['evidence_reviews']['F001']['ai']['refs'], refs)
            for bad in ([],['unknown'],refs[:1],refs*2):
                self.assertEqual(ask(bad).status_code,502)
            self.assertEqual(self.client.get(self.url).json(),saved)
            self.assertNotIn('sha256',json.dumps(model.call_args.args[0]))
