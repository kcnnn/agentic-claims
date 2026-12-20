"""Independent second reading of the source PDFs.

evidence.compare used to rerun engine.extract on the same bytes and compare the output to itself, which only proves
determinism. This module re-reads the PDFs with a different text extractor (pdfminer.six, not pypdf) and a separate
row parser that shares no code with engine.py, then checks that the stored rows agree. It cannot prove a document is
genuine or complete; it catches extractor and parser disagreement. Any disagreement fails closed."""
import re
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pdfminer.high_level import extract_text

ROW = re.compile(r'^[ \t]*LINE[ \t]*\|(.*)$', re.M)
TOTAL = re.compile(r'^[ \t]*LINE[ \t]+ITEM[ \t]+TOTAL[ \t]*\|(.*)$', re.M)


def to_cents(text):
    """Dollar string to integer cents by string handling only. None when it cannot be read exactly."""
    t = text.strip().replace('$', '').replace(',', '').strip()
    whole, dot, frac = t.partition('.')
    if not whole.isdigit() or (dot and not frac.isdigit()) or (frac[2:].strip('0')):
        return None
    return int(whole) * 100 + int((frac + '00')[:2])


def rows(data, side):
    """{row id: (section, code, description, quantity, unit, rate, cents)} plus the declared total in cents."""
    text = extract_text(BytesIO(data))
    out = {}
    for m in ROW.finditer(text):
        f = [x.strip() for x in m.group(1).split('|')]
        if len(f) != 8 or f'{side}-{f[0]}' in out:
            raise ValueError('Independent reader could not parse a row')
        rid, section, code, desc, qty, unit, rate, amount = f
        try:
            out[f'{side}-{rid}'] = (section, code, ' '.join(desc.split()), Decimal(qty), unit.upper(),
                                    Decimal(rate.replace('$', '').replace(',', '')), to_cents(amount))
        except InvalidOperation:
            raise ValueError('Independent reader could not parse a number')
    totals = [to_cents(m.group(1)) for m in TOTAL.finditer(text)]
    if not out or len(totals) != 1 or totals[0] != sum(v[6] or 0 for v in out.values()) or any(v[6] is None for v in out.values()):
        raise ValueError('Independent reader found missing or inconsistent totals')
    return out


def stored(row):
    return (row['section'], row['code'], ' '.join(row['description'].split()), Decimal(row['quantity']),
            row['unit'].upper(), Decimal(row['rate']), row['amount_cents'])


def check(result, carrier, contractor):
    """Compare stored rows with the independent reading.
    mismatched: stored row ids the second reader read differently or not at all.
    extra: row ids only the second reader found (the primary parser may have dropped them).
    error: the second reader failed, so nothing can be confirmed."""
    if any(c.get('format') for c in result.get('coverage', {}).values()):
        return dict(error=True, unsupported=True, mismatched=set(), extra=set())
    mismatched, extra = set(), set()
    try:
        for side, data, key in (('A', carrier, 'left_rows'), ('B', contractor, 'right_rows')):
            other = rows(data, side)
            mine = {r['id']: stored(r) for r in result[key]}
            mismatched |= {i for i, v in mine.items() if other.get(i) != v}
            extra |= set(other) - set(mine)
    except Exception:
        return dict(error=True, mismatched=set(), extra=set())
    return dict(error=False, mismatched=mismatched, extra=extra)
