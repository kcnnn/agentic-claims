import unittest
from unittest.mock import patch
import test_system
from backend import app as service


class SupplementTests(unittest.TestCase):
    setUp = test_system.ApiTests.setUp
    tearDown = test_system.ApiTests.tearDown

    def prepare(self, reject=None):
        cid = self.client.post('/api/samples/20').json()['id']
        url = '/api/claims/' + cid
        self.path = url + '/supplement'
        state = self.client.post(url+'/run').json()
        self.assertEqual(self.client.post(self.path).status_code,409)
        for f in state['result']['findings']:
            if f['review_required']:
                decision = 'rejected' if f['id']==reject else 'accepted'
                self.client.post(url+'/findings/'+f['id']+'/review',
                                 json=dict(decision=decision,reviewer='Lee',note='Checked'))
        return self.client.post(url+'/approve',json=dict(reviewer='Lee')).json()

    def test_edit_approve_export(self):
        # Pipe +90, vent -80, shingles +155. Keep the credit.
        original = self.prepare()
        draft = self.client.post(self.path).json()['supplement']
        self.assertEqual(draft['net_cents'],16500)
        self.assertIn('-$80.00',draft['schedule'])
        self.assertIn('page 1, line',draft['schedule'])
        self.assertEqual(self.client.get(self.path).status_code,409)
        edit = dict(version=1,body='Please review these adjustments.')
        saved = self.client.post(self.path+'/edit',json=edit).json()
        self.assertEqual(saved['result'],original['result'])
        approve = dict(version=1,reviewer='Lee')
        self.assertEqual(self.client.post(self.path+'/approve',json=approve).status_code,409)
        approve['version']=2
        self.assertEqual(self.client.post(self.path+'/approve',json=approve).status_code,200)
        letter = self.client.get(self.path).text
        self.assertIn(edit['body'],letter)
        self.assertIn('$165.00',letter)
        self.assertEqual(self.client.post(self.path+'/edit',json=dict(edit,version=3)).status_code,409)

    def test_ai_and_rejection(self):
        self.prepare('F001')
        with patch('backend.semantic.request_structured') as model, patch.dict(service.os.environ,OPENAI_API_KEY='test'):
            model.return_value='{"body":"Pay $900"}'
            self.assertEqual(self.client.post(self.path+'?ai=true').status_code,502)
            model.return_value='{"body":"Please check the shingle quantities and credit for vent work."}'
            draft = self.client.post(self.path+'?ai=true').json()['supplement']
            self.assertEqual(draft['net_cents'],7500)
            self.assertNotIn('F001',draft['schedule'])
            self.assertNotIn('Pipe jack',str(model.call_args.args[0]))

    def test_tampering(self):
        state = self.prepare()
        state['result']['findings'][0]['right'][0]['evidence']['line'] += 1
        service.save(state)
        self.assertEqual(self.client.post(self.path).status_code,409)
