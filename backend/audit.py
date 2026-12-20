"""Tamper-evident audit chain. Each event's hash covers the previous event's hash, so editing, deleting or reordering
a stored event breaks every hash after it. Set AUDIT_HMAC_KEY (kept outside the database) so that someone who can
rewrite the database file cannot also recompute a valid chain. Without a key it detects accidental or naive edits
only, because anyone can recompute plain SHA-256 from the genesis value."""
import hashlib
import hmac
import os

GENESIS = '0' * 64


def digest(prev, claim_id, at, action, detail):
    message = '\x1f'.join((prev, claim_id, at, action, detail)).encode()
    key = os.getenv('AUDIT_HMAC_KEY')
    if key:
        return hmac.new(key.encode(), message, hashlib.sha256).hexdigest()
    return hashlib.sha256(message).hexdigest()


def verify(claim_id, rows):
    """rows: (seq, at, action, detail, prev, hash) in seq order. Returns (ok, broken_at_seq, head)."""
    prev = GENESIS
    for seq, at, action, detail, stored_prev, stored_hash in rows:
        expected = digest(prev, claim_id, at, action, detail)
        if stored_prev != prev or not hmac.compare_digest(stored_hash, expected):
            return False, seq, prev
        prev = stored_hash
    return True, None, prev
