"""Held-out layouts. PDFs here are drawn with raw reportlab, NOT backend.fixtures.pdf, and the gold rows are
literals written by hand. Property under test: extraction either returns exactly the gold rows or refuses.
It must never return a different set of rows."""
import unittest
from io import BytesIO
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import letter, A4, landscape
from reportlab.lib.colors import white, black
from backend.engine import extract, run, ParseError

# (id, section, code, description, qty, unit, rate, amount_cents) -- hand-computed
GOLD = [
    ('1', 'Main roof', 'SHINGLE', 'Laminated composition shingles', '24.5', 'SQ', '312.40', 765380),
    ('2', 'Main roof', 'DRIP', 'Metal drip edge', '180', 'LF', '3.15', 56700),
    ('3', 'Garage', 'VENT', 'Roof vent', '3', 'EA', '41.00', 12300),
]
TOTAL_CENTS = 765380 + 56700 + 12300  # 834380


def row_text(r, money=False):
    i, sec, code, desc, q, u, rate, amt = r
    a = f'{amt//100:,}.{amt%100:02d}' if money else f'{amt/100:.2f}'
    return f'LINE | {i} | {sec} | {code} | {desc} | {q} | {u} | {"$"+rate if money else rate} | {"$"+a if money else a}'


def total_text(money=False):
    t = f'{TOTAL_CENTS//100:,}.{TOTAL_CENTS%100:02d}'
    return f'LINE ITEM TOTAL | {"$"+t if money else t}'


def build(draw, size=letter):
    buf = BytesIO(); c = canvas.Canvas(buf, pagesize=size); draw(c, size); c.save(); return buf.getvalue()


def single_column(c, size, rows=GOLD, total=True, money=False, font=('Courier', 9), spacing=18, total_first=False):
    w, h = size; y = h - 60; c.setFont(*font)
    if total and total_first: c.drawString(40, y, total_text(money)); y -= spacing
    for r in rows:
        c.drawString(40, y, row_text(r, money)); y -= spacing
    if total and not total_first: c.drawString(40, y, total_text(money))


def got(pdf):
    return [(r['id'].split('-')[1], r['section'], r['code'], r['description'], r['quantity'], r['unit'], r['rate'], r['amount_cents'])
            for r in extract(pdf, 'A', 'x.pdf')]


def norm(gold):  # extract() stores quantity/rate via Decimal str()
    return [(i, s, c, d, q, u, rate.replace(',', ''), a) for i, s, c, d, q, u, rate, a in gold]


class MustParse(unittest.TestCase):
    def check(self, pdf): self.assertEqual(got(pdf), norm(GOLD))

    def test_plain_courier(self): self.check(build(single_column))
    def test_a4_helvetica_small(self): self.check(build(lambda c, s: single_column(c, s, font=('Helvetica', 7)), A4))
    def test_landscape(self): self.check(build(lambda c, s: single_column(c, s), landscape(letter)))
    def test_dollar_signs_and_thousands(self): self.check(build(lambda c, s: single_column(c, s, money=True)))
    def test_total_before_rows(self): self.check(build(lambda c, s: single_column(c, s, total_first=True)))
    def test_tight_spacing(self): self.check(build(lambda c, s: single_column(c, s, spacing=11, font=('Times-Roman', 8))))

    def test_rows_split_across_pages(self):
        def draw(c, s):
            single_column(c, s, rows=GOLD[:2], total=False); c.showPage()
            single_column(c, s, rows=GOLD[2:], total=True)
        self.check(build(draw))

    def test_rows_drawn_bottom_to_top(self):
        def draw(c, s):
            c.setFont('Helvetica', 9); y = 100
            for r in GOLD: c.drawString(40, y, row_text(r)); y += 20   # content-stream order = visual bottom-up
            c.drawString(40, y, total_text())
        self.assertEqual(sorted(got(build(draw))), sorted(norm(GOLD)))   # order may differ, content may not


class MustNeverBeSilentlyWrong(unittest.TestCase):
    """Unsupported layouts: acceptable outcomes are the exact gold rows or a ParseError."""
    def outcome(self, pdf):
        try: rows = got(pdf)
        except ParseError: return
        self.assertEqual(sorted(rows), sorted(norm(GOLD)), 'parsed a DIFFERENT row set than the document shows')

    def test_wrapped_description(self):
        def draw(c, s):
            c.setFont('Helvetica', 9); y = 700
            for r in GOLD:
                t = row_text(r); cut = t.index('|', 40)
                c.drawString(40, y, t[:cut]); c.drawString(60, y - 11, t[cut:]); y -= 30
            c.drawString(40, y, total_text())
        self.outcome(build(draw))

    def test_two_columns(self):
        def draw(c, s):
            c.setFont('Courier', 6)
            c.drawString(30, 700, row_text(GOLD[0])); c.drawString(310, 700, row_text(GOLD[1]))
            c.drawString(30, 680, row_text(GOLD[2])); c.drawString(30, 660, total_text())
        self.outcome(build(draw))

    def test_every_cell_drawn_separately(self):
        def draw(c, s):
            c.setFont('Helvetica', 8); y = 700
            for r in GOLD:
                x = 30
                for cell in row_text(r).split(' | '):
                    c.drawString(x, y, cell + (' |' if cell != row_text(r).split(' | ')[-1] else '')); x += 70
                y -= 20
            c.drawString(30, y, total_text())
        self.outcome(build(draw))

    def test_rotated_page(self):
        def draw(c, s):
            c.rotate(90); c.translate(0, -s[0]); single_column(c, (s[1], s[0]))
        self.outcome(build(draw))

    def test_text_on_top_of_text(self):  # overstrike / duplicate draw of a row
        def draw(c, s):
            single_column(c, s); c.drawString(40, s[1] - 60, row_text(GOLD[0]))
        self.outcome(build(draw))


class Adversarial(unittest.TestCase):
    def test_total_one_cent_off_is_refused(self):
        def draw(c, s):
            single_column(c, s, total=False); c.drawString(40, 500, f'LINE ITEM TOTAL | {(TOTAL_CENTS+1)/100:.2f}')
        with self.assertRaises(ParseError): extract(build(draw), 'A', 'x.pdf')

    def test_two_totals_are_refused(self):
        def draw(c, s):
            single_column(c, s); c.drawString(40, 500, total_text())
        with self.assertRaises(ParseError): extract(build(draw), 'A', 'x.pdf')

    def test_duplicate_line_id_is_refused(self):
        rows = GOLD + [GOLD[0]]
        def draw(c, s):
            single_column(c, s, rows=rows, total=False); c.drawString(40, 400, f'LINE ITEM TOTAL | {(TOTAL_CENTS+765380)/100:.2f}')
        with self.assertRaises(ParseError): extract(build(draw), 'A', 'x.pdf')

    def test_row_arithmetic_mismatch_is_refused(self):
        bad = list(GOLD); bad[1] = bad[1][:7] + (56701,)
        with self.assertRaises(ParseError): extract(build(lambda c, s: single_column(c, s, rows=bad, total=False) or c.drawString(40, 400, f'LINE ITEM TOTAL | {(TOTAL_CENTS+1)/100:.2f}')), 'A', 'x.pdf')

    def hidden_row_pdf(self, hide):
        def draw(c, s):
            single_column(c, s, rows=GOLD, total=False)
            hide(c, 'LINE | 9 | Main roof | SHINGLE | Hidden shingles | 1 | SQ | 100 | 100.00')
            c.setFillColor(black); c.drawString(40, 400, f'LINE ITEM TOTAL | {(TOTAL_CENTS+10000)/100:.2f}')
        return build(draw)

    def test_white_text_row_is_refused(self):
        def hide(c, t): c.setFillColor(white); c.drawString(40, 300, t)
        with self.assertRaisesRegex(ParseError, 'Hidden text'): extract(self.hidden_row_pdf(hide), 'A', 'x.pdf')

    def test_near_white_and_cmyk_white_rows_are_refused(self):
        from reportlab.lib.colors import Color, CMYKColor
        for col in (Color(0.99, 0.99, 0.99), CMYKColor(0, 0, 0, 0)):
            def hide(c, t, col=col): c.setFillColor(col); c.drawString(40, 300, t)
            with self.assertRaisesRegex(ParseError, 'Hidden text'): extract(self.hidden_row_pdf(hide), 'A', 'x.pdf')

    def test_invisible_render_mode_row_is_refused(self):
        def hide(c, t):
            o = c.beginText(40, 300); o.setTextRenderMode(3); o.textLine(t); c.drawText(o)
        with self.assertRaisesRegex(ParseError, 'Hidden text'): extract(self.hidden_row_pdf(hide), 'A', 'x.pdf')

    def test_tiny_font_and_off_page_rows_are_refused(self):
        def tiny(c, t): c.setFillColor(black); c.setFont('Helvetica', 0.5); c.drawString(40, 300, t)
        def off(c, t): c.setFillColor(black); c.setFont('Helvetica', 9); c.drawString(-900, 300, t)
        for hide in (tiny, off):
            with self.assertRaisesRegex(ParseError, 'Hidden text'): extract(self.hidden_row_pdf(hide), 'A', 'x.pdf')

    def test_white_text_that_is_not_a_row_is_allowed_and_counted(self):
        """Estimates legitimately print white headings on dark bands; that must not block extraction."""
        from backend.engine import extract_with_coverage
        def draw(c, s):
            c.setFillColor(black); c.rect(0, 740, 612, 50, fill=1, stroke=0)
            c.setFillColor(white); c.setFont('Helvetica-Bold', 16); c.drawString(40, 760, 'PROPERTY ESTIMATE')
            c.setFillColor(black); single_column(c, s)
        rows, cov = extract_with_coverage(build(draw), 'A', 'x.pdf')
        self.assertEqual(len(rows), 3); self.assertEqual(cov['hidden_text_chars'], len('PROPERTY ESTIMATE'))

    def test_colour_state_is_restored_after_q_Q(self):
        """A white fill set inside q...Q must not leak to later visible rows."""
        def draw(c, s):
            c.saveState(); c.setFillColor(white); c.drawString(40, 780, 'banner'); c.restoreState()
            single_column(c, s)
        self.assertEqual(got(build(draw)), norm(GOLD))


if __name__ == '__main__': unittest.main()
