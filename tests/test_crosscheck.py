import copy
import inspect
import unittest
from unittest.mock import patch
from backend import crosscheck, evidence, supervisor
from backend.engine import run
from backend.fixtures import CASES, sample
from backend import app as service
import test_system


class CrossCheckUnit(unittest.TestCase):
    def setUp(self):
        self.a, self.b = sample(20)
        self.result = run(self.a, self.b, 'a.pdf', 'b.pdf')

    def test_independent_reader_agrees_on_every_fixture(self):
        for i in range(1, len(CASES) + 1):
            with self.subTest(case=CASES[i - 1][0]):
                a, b = sample(i)
                c = crosscheck.check(run(a, b, 'a.pdf', 'b.pdf'), a, b)
                self.assertEqual((c['error'], c['mismatched'], c['extra']), (False, set(), set()))

    def test_module_shares_no_code_with_the_primary_parser(self):
        import ast
        tree = ast.parse(inspect.getsource(crosscheck))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import): imported |= {a.name.split('.')[0] for a in node.names}
            if isinstance(node, ast.ImportFrom):
                imported.add(('.' * node.level) + (node.module or '') if node.level else node.module.split('.')[0])
        self.assertTrue(imported.isdisjoint({'pypdf', '.engine', '.', 'backend'}), imported)
        self.assertIn('pdfminer', imported)

    def test_changed_stored_value_is_caught(self):
        for field, value in (('amount_cents', 1), ('quantity', '99'), ('rate', '1.00'), ('description', 'x'), ('code', 'ZZZ')):
            with self.subTest(field=field):
                r = copy.deepcopy(self.result); r['left_rows'][0][field] = value
                self.assertEqual(crosscheck.check(r, self.a, self.b)['mismatched'], {r['left_rows'][0]['id']})

    def test_row_the_primary_parser_dropped_is_caught(self):
        r = copy.deepcopy(self.result); dropped = r['right_rows'].pop()
        self.assertEqual(crosscheck.check(r, self.a, self.b)['extra'], {dropped['id']})

    def test_unreadable_pdf_fails_closed(self):
        self.assertTrue(crosscheck.check(self.result, self.a, b'%PDF-1.4 garbage')['error'])

    def test_to_cents_is_exact_or_refuses(self):
        for text, want in (('1,250.00', 125000), ('$80', 8000), ('0.5', 50), ('3.10', 310), ('2.500', 250)):
            self.assertEqual(crosscheck.to_cents(text), want)
        for text in ('1.005', 'abc', '1.2.3', '-5.00', ''):
            self.assertIsNone(crosscheck.to_cents(text))


class CrossCheckInReview(unittest.TestCase):
    def setUp(self):
        self.a, self.b = sample(4)
        self.result = run(self.a, self.b, 'a.pdf', 'b.pdf')
        self.finding = self.result['findings'][0]

    def test_clean_review_records_independent_confirmation(self):
        review = evidence.assess(self.finding, self.a, self.b, ['a.pdf', 'b.pdf'])
        self.assertEqual((review['status'], review['independent']), ('values differ', 'confirmed'))

    def test_disagreement_makes_the_finding_unverified_even_though_it_reproduces(self):
        """The old check passes here: same parser, same bytes, same output. The second reader is what catches it."""
        forged = {'error': False, 'mismatched': {self.finding['left'][0]['id']}, 'extra': set()}
        self.assertEqual(evidence.compare(self.finding, self.result)['status'], 'values differ')
        review = evidence.compare(self.finding, self.result, forged)
        self.assertEqual(review['status'], 'unverified')
        self.assertIn('read these rows differently', ' '.join(review['notes']))

    def test_other_rows_disagreeing_does_not_taint_an_unrelated_finding(self):
        r = run(*sample(20), 'a.pdf', 'b.pdf')
        f1, f2 = r['findings'][0], r['findings'][1]
        cross = {'error': False, 'mismatched': {x['id'] for x in f2['left'] + f2['right']}, 'extra': set()}
        self.assertNotEqual(evidence.compare(f1, r, cross)['status'], 'unverified')
        self.assertEqual(evidence.compare(f2, r, cross)['status'], 'unverified')

    def test_extra_or_failed_reading_blocks_every_finding(self):
        for cross in ({'error': True, 'mismatched': set(), 'extra': set()}, {'error': False, 'mismatched': set(), 'extra': {'B-9'}}):
            self.assertEqual(evidence.compare(self.finding, self.result, cross)['status'], 'unverified')

    def test_supervisor_screening_uses_the_second_reader(self):
        claim = dict(files=['a.pdf', 'b.pdf'], result=self.result)
        target = self.result['left_rows'][0]['id']

        def tampered(data, side):
            out = _real_rows(data, side)
            if side == 'A':
                v = list(out[target]); v[3] += 1; out[target] = tuple(v)
            return out
        with patch.object(crosscheck, 'rows', side_effect=tampered):
            reviews, _ = supervisor.screen(claim, self.a, self.b)
        self.assertEqual(reviews[self.finding['id']]['status'], 'unverified')


_real_rows = crosscheck.rows


class CrossCheckApi(unittest.TestCase):
    setUp = test_system.ApiTests.setUp
    tearDown = test_system.ApiTests.tearDown

    def test_endpoint_reports_unverified_when_second_reader_disagrees(self):
        cid = self.client.post('/api/samples/4').json()['id']
        self.client.post(f'/api/claims/{cid}/run')
        url = f'/api/claims/{cid}/findings/F001/evidence'
        self.assertEqual(self.client.post(url).json()['evidence_reviews']['F001']['independent'], 'confirmed')

        def tampered(data, side):
            out = _real_rows(data, side); k = next(iter(out)); v = list(out[k]); v[6] += 1; out[k] = tuple(v); return out
        with patch.object(crosscheck, 'rows', side_effect=tampered):
            review = self.client.post(url).json()['evidence_reviews']['F001']
        self.assertEqual(review['status'], 'unverified')


if __name__ == '__main__':
    unittest.main()
