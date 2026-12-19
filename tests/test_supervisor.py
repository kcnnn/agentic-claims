import unittest
from unittest.mock import patch
import test_system
from backend import app as service


class SupervisorTests(unittest.TestCase):
    setUp = test_system.ApiTests.setUp
    tearDown = test_system.ApiTests.tearDown

    def start(self, case):
        cid = self.client.post(f'/api/samples/{case}').json()['id']
        self.url = '/api/claims/' + cid
        self.path = self.url + '/supervise'

    def test_gates_and_resume(self):
        self.start(20)
        with patch('backend.semantic.request_structured') as remote:
            s = self.client.post(self.path).json()
            self.assertEqual(s['status'],'review')
            self.assertEqual(set(s['supervisor']['queue']),{'F001','F002','F004'})
            self.assertEqual(s['supervisor']['screening']['pairs'],1)
            self.assertEqual(s['supervisor']['screening']['sections'],1)
            self.assertEqual(len(s['evidence_reviews']),4)
            self.assertNotIn('supplement',s)
            self.assertEqual(self.client.post(self.url+'/approve',json={'reviewer':'Sam'}).status_code,409)
            for fid in s['supervisor']['queue']:
                self.client.post(self.url+'/findings/'+fid+'/review',json=dict(decision='accepted',reviewer='Sam'))
            self.assertEqual(self.client.post(self.url+'/approve',json={'reviewer':'Sam'}).status_code,200)
            done = self.client.post(self.path).json()
            self.assertEqual(done['supplement']['net_cents'],16500)
            self.assertEqual(done['supplement']['status'],'draft')
            self.assertEqual(self.client.post(self.path).json()['supplement'],done['supplement'])
            remote.assert_not_called()

    def test_failure_and_retry(self):
        self.start(4)
        with patch.dict(service.os.environ,OPENAI_API_KEY='test'), patch('backend.scope.analyze') as scope, patch('backend.explanation.explain') as explain:
            scope.side_effect = ValueError('private')
            explain.return_value = dict(parts=[],delta_cents=32000)
            path = self.path+'?ai=true'
            first = self.client.post(path).json()
            self.assertEqual(first['supervisor']['jobs']['scope']['status'],'failed')
            self.assertIn('F001',first['explanations'])
            self.assertNotIn('private',str(first['supervisor']))
            scope.side_effect = None
            scope.return_value = []
            retry = self.client.post(path).json()
            self.assertEqual(retry['supervisor']['jobs']['scope']['attempts'],2)
            self.assertEqual(retry['supervisor']['jobs']['scope']['status'],'complete')
            explain.assert_called_once()

    def test_new_scope_issue_requires_review(self):
        self.start(1)
        with patch.dict(service.os.environ,OPENAI_API_KEY='test'), patch('backend.scope.analyze',return_value=[dict(evidence=['F002'])]):
            s = self.client.post(self.path+'?ai=true').json()
            self.assertIn('F002',s['supervisor']['queue'])
            self.assertIsNone(s['result']['findings'][1]['decision'])
            self.assertEqual(self.client.post(self.url+'/approve',json={'reviewer':'Sam'}).status_code,409)

    def test_new_issue_preserves_decision_and_requires_recheck(self):
        self.start(4)
        self.client.post(self.path)
        review = self.url+'/findings/F001/review'
        body = dict(decision='accepted', reviewer='Sam')
        before = self.client.post(review,json=body).json()['result']
        with patch.dict(service.os.environ,OPENAI_API_KEY='test'), patch('backend.scope.analyze',return_value=[dict(evidence=['F001'])]):
            state = self.client.post(self.url+'/scope').json()
        self.assertEqual(state['result'],before)
        self.assertEqual(state['supervisor']['recheck'],['F001'])
        self.assertEqual(self.client.post(self.url+'/approve',json={'reviewer':'Sam'}).status_code,409)
        self.client.post(review,json=body)
        self.assertEqual(self.client.post(self.url+'/approve',json={'reviewer':'Sam'}).status_code,200)
