import json
import os
import sqlite3
import threading
import unittest
from contextlib import closing
from unittest.mock import patch
from fastapi import HTTPException
from backend import app as service
import test_system


class StoreBase(unittest.TestCase):
    setUp = test_system.ApiTests.setUp
    tearDown = test_system.ApiTests.tearDown

    def new_claim(self, case=20, run=True):
        cid = self.client.post(f'/api/samples/{case}').json()['id']
        if run: self.client.post(f'/api/claims/{cid}/run')
        return cid

    def sql(self, query, *args):
        with closing(sqlite3.connect(service.DB)) as c, c:
            return c.execute(query, args).fetchall()


class AuditTable(StoreBase):
    def test_events_live_in_their_own_table_not_in_the_blob(self):
        cid = self.new_claim()
        api = self.client.get(f'/api/claims/{cid}').json()
        self.assertGreater(len(api['audit']), 5)
        self.assertNotIn('audit', json.loads(self.sql('SELECT state FROM claims WHERE id=?', cid)[0][0]))
        rows = self.sql('SELECT seq,action FROM audit_events WHERE claim_id=? ORDER BY seq', cid)
        self.assertEqual([(e['seq'], e['action']) for e in api['audit']], rows)

    def test_chain_verifies_and_sql_edits_are_blocked(self):
        cid = self.new_claim()
        v = self.client.get(f'/api/claims/{cid}/audit/verify').json()
        self.assertEqual((v['ok'], v['broken_at'], v['keyed']), (True, None, False))
        self.assertEqual(v['events'], len(self.client.get(f'/api/claims/{cid}').json()['audit']))
        for stmt in ("UPDATE audit_events SET detail='x'", 'DELETE FROM audit_events'):
            with self.assertRaisesRegex(sqlite3.DatabaseError, 'append-only'): self.sql(stmt)

    def test_edits_made_after_removing_the_triggers_are_detected(self):
        cid = self.new_claim()
        seqs = [r[0] for r in self.sql('SELECT seq FROM audit_events WHERE claim_id=? ORDER BY seq', cid)]
        self.sql('DROP TRIGGER audit_no_update'); self.sql('DROP TRIGGER audit_no_delete')
        self.sql("UPDATE audit_events SET detail='Report approved by someone else' WHERE seq=?", seqs[3])
        v = self.client.get(f'/api/claims/{cid}/audit/verify').json()
        self.assertEqual((v['ok'], v['broken_at']), (False, seqs[3]))

    def test_deleted_event_is_detected(self):
        cid = self.new_claim()
        seqs = [r[0] for r in self.sql('SELECT seq FROM audit_events WHERE claim_id=? ORDER BY seq', cid)]
        self.sql('DROP TRIGGER audit_no_delete'); self.sql('DELETE FROM audit_events WHERE seq=?', seqs[2])
        v = self.client.get(f'/api/claims/{cid}/audit/verify').json()
        self.assertEqual((v['ok'], v['broken_at']), (False, seqs[3]))

    def test_keyed_chain_cannot_be_recomputed_without_the_key(self):
        with patch.dict(os.environ, AUDIT_HMAC_KEY='secret-one'):
            cid = self.new_claim()
            self.assertTrue(self.client.get(f'/api/claims/{cid}/audit/verify').json()['keyed'])
            self.assertTrue(self.client.get(f'/api/claims/{cid}/audit/verify').json()['ok'])
        self.assertFalse(self.client.get(f'/api/claims/{cid}/audit/verify').json()['ok'])          # no key: cannot validate
        with patch.dict(os.environ, AUDIT_HMAC_KEY='secret-two'):
            self.assertFalse(self.client.get(f'/api/claims/{cid}/audit/verify').json()['ok'])      # wrong key

    def test_each_claim_has_its_own_chain_and_unknown_claim_is_404(self):
        a, b = self.new_claim(), self.new_claim(4)
        for cid in (a, b): self.assertTrue(self.client.get(f'/api/claims/{cid}/audit/verify').json()['ok'])
        self.assertEqual(self.client.get('/api/claims/CLM-NOPE/audit/verify').status_code, 404)


class LegacyMigration(StoreBase):
    def make_v1(self):
        with closing(sqlite3.connect(service.DB)) as c, c:
            c.execute('CREATE TABLE claims (id TEXT PRIMARY KEY, state TEXT NOT NULL, carrier BLOB NOT NULL, contractor BLOB NOT NULL)')
            state = dict(id='CLM-LEGACY1', title='Old claim', created='2026-01-01T00:00:00+00:00', status='ready', files=['a.pdf', 'b.pdf'],
                         tasks=[], result=None, error=None, audit=[
                             dict(at='2026-01-01T00:00:00+00:00', action='Created', detail='Two source documents saved locally'),
                             dict(at='2026-01-01T00:01:00+00:00', action='Run started', detail='Six worker stages')])
            c.execute('INSERT INTO claims VALUES (?,?,?,?)', ('CLM-LEGACY1', json.dumps(state), b'%PDF-a', b'%PDF-b'))

    def test_v1_database_is_upgraded_in_place_and_idempotently(self):
        self.make_v1()
        got = self.client.get('/api/claims/CLM-LEGACY1').json()
        self.assertEqual([(e['action'], e['at']) for e in got['audit']], [('Created', '2026-01-01T00:00:00+00:00'), ('Run started', '2026-01-01T00:01:00+00:00')])
        self.assertEqual(self.client.get('/api/claims/CLM-LEGACY1/audit/verify').json()['ok'], True)
        row = self.sql('SELECT state,title,status,created FROM claims')[0]
        self.assertNotIn('audit', json.loads(row[0])); self.assertEqual(row[1:], ('Old claim', 'ready', '2026-01-01T00:00:00+00:00'))
        for _ in range(3): self.client.get('/api/claims')
        self.assertEqual(self.sql('SELECT COUNT(*) FROM audit_events')[0][0], 2)

    def test_upgraded_claim_keeps_working(self):
        self.make_v1()
        s = self.client.get('/api/claims/CLM-LEGACY1').json(); s['audit'].append(dict(at='2026-02-01T00:00:00+00:00', action='Note', detail='after upgrade'))
        service.save(s)
        self.assertEqual(len(self.client.get('/api/claims/CLM-LEGACY1').json()['audit']), 3)
        self.assertTrue(self.client.get('/api/claims/CLM-LEGACY1/audit/verify').json()['ok'])


class Versioning(StoreBase):
    def test_stale_state_cannot_overwrite_a_newer_save(self):
        cid = self.new_claim()
        first, _, _ = service.load(cid); second, _, _ = service.load(cid)
        first['title'] = 'edited by first'; service.save(first)
        second['title'] = 'edited by second'
        with self.assertRaises(HTTPException) as ctx: service.save(second)
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(service.load(cid)[0]['title'], 'edited by first')

    def test_rejected_save_writes_nothing_including_audit_events(self):
        cid = self.new_claim()
        first, _, _ = service.load(cid); stale, _, _ = service.load(cid)
        service.save(first)
        before = self.sql('SELECT COUNT(*) FROM audit_events')[0][0]
        service.event(stale, 'Should not persist', 'stale writer')
        with self.assertRaises(HTTPException): service.save(stale)
        self.assertEqual(self.sql('SELECT COUNT(*) FROM audit_events')[0][0], before)

    def test_version_advances_on_every_save_and_fresh_state_saves_repeatedly(self):
        cid = self.new_claim(run=False)
        s, _, _ = service.load(cid); v = s['_v']
        for i in range(3): service.save(s); self.assertEqual(s['_v'], v + i + 1)

    def test_state_without_a_version_still_saves(self):
        cid = self.new_claim(run=False)
        s, _, _ = service.load(cid); s.pop('_v'); s['title'] = 'legacy caller'
        service.save(s); self.assertEqual(service.load(cid)[0]['title'], 'legacy caller')

    def test_concurrent_reviews_in_one_process_all_persist(self):
        cid = self.new_claim()
        flagged = [f['id'] for f in self.client.get(f'/api/claims/{cid}').json()['result']['findings'] if f['review_required']]
        self.assertGreaterEqual(len(flagged), 3)
        codes = []
        def review(fid): codes.append(self.client.post(f'/api/claims/{cid}/findings/{fid}/review', json=dict(reviewer='t', decision='accepted')).status_code)
        threads = [threading.Thread(target=review, args=(f,)) for f in flagged]
        for t in threads: t.start()
        for t in threads: t.join()
        self.assertEqual(codes, [200] * len(flagged))
        done = [f for f in self.client.get(f'/api/claims/{cid}').json()['result']['findings'] if f['decision']]
        self.assertEqual(len(done), len(flagged))
        self.assertTrue(self.client.get(f'/api/claims/{cid}/audit/verify').json()['ok'])


class SummaryList(StoreBase):
    def test_summary_reads_columns_without_parsing_any_claim(self):
        a, b = self.new_claim(), self.new_claim(4, run=False)
        with patch.object(service.json, 'loads', wraps=service.json.loads) as loads:
            response = self.client.get('/api/claims?summary=true')   # decode the body after the patch: .json() itself calls loads
        self.assertEqual(loads.call_count, 0)
        rows = response.json()
        with patch.object(service.json, 'loads', wraps=service.json.loads) as loads:
            self.client.get('/api/claims')
        self.assertGreaterEqual(loads.call_count, 2)   # the full list does parse every claim
        self.assertEqual([r['id'] for r in rows], [b, a])
        self.assertEqual(set(rows[0]), {'id', 'title', 'status', 'created', 'version'})
        self.assertEqual({r['id']: r['status'] for r in rows}, {a: 'review', b: 'ready'})

    def test_summary_status_tracks_saves_and_default_list_is_unchanged(self):
        cid = self.new_claim()
        full = self.client.get('/api/claims').json()
        self.assertEqual(full[0]['id'], cid); self.assertIn('result', full[0]); self.assertIn('audit', full[0])
        self.assertEqual(self.client.get('/api/claims?summary=true').json()[0]['status'], 'review')


if __name__ == '__main__':
    unittest.main()
