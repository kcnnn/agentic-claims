import unittest
from io import BytesIO
from reportlab.pdfgen import canvas
from backend.engine import extract_with_coverage, run, ParseError
from backend.fixtures import pdf, line


def raw_pdf(lines):
    buf = BytesIO(); c = canvas.Canvas(buf); y = 800
    for text in lines:
        c.drawString(36, y, text); y -= 20
    c.save(); return buf.getvalue()


ROW = 'LINE | 1 | Main roof | SHINGLE | Laminated composition shingles | 10 | SQ | 100 | 1000.00'
TOTAL = 'LINE ITEM TOTAL | 1000.00'


class CoverageTests(unittest.TestCase):
    def test_counts_for_a_clean_pdf(self):
        rows, cov = extract_with_coverage(pdf('T', 'Carrier', [line(), line('DRIP', '20', '5', 'LF')]), 'A', 'a.pdf')
        self.assertEqual((cov['row_lines'], cov['parsed_rows'], cov['total_lines']), (2, len(rows), 1))
        self.assertEqual(cov['ignored_with_amounts'], [])
        self.assertGreater(cov['ignored_lines'], 0)  # header and footer text is skipped but counted

    def test_row_like_lines_are_refused_not_skipped(self):
        for bad in ['Line | 1 | Main roof | SHINGLE | Laminated composition shingles | 10 | SQ | 100 | 1000.00',
                    'LINE| 1 | Main roof | SHINGLE | Laminated composition shingles | 10 | SQ | 100 | 1000.00',
                    '2 | Main roof | DRIP | Metal drip edge | 20 | LF | 5 | 100.00 | extra']:
            with self.assertRaises(ParseError, msg=bad):
                extract_with_coverage(raw_pdf([ROW, bad, 'LINE ITEM TOTAL | 1000.00']), 'A', 'a.pdf')

    def test_skipped_text_with_amounts_is_recorded_and_blocks_the_report(self):
        a = raw_pdf([ROW, 'Overhead and profit 250.00', TOTAL])
        _, cov = extract_with_coverage(a, 'A', 'a.pdf')
        self.assertEqual(cov['ignored_with_amounts'][0]['raw'], 'Overhead and profit 250.00')
        self.assertEqual(cov['ignored_with_amounts'][0]['page'], 1)
        with self.assertRaisesRegex(ValueError, 'Verification failed'):
            run(a, raw_pdf([ROW, TOTAL]), 'a.pdf', 'b.pdf')

    def test_report_carries_coverage_for_both_sides(self):
        r = run(raw_pdf([ROW, TOTAL]), raw_pdf([ROW, TOTAL]), 'a.pdf', 'b.pdf')
        self.assertEqual(r['coverage']['carrier']['parsed_rows'], 1)
        self.assertEqual(r['coverage']['contractor']['row_lines'], 1)
        self.assertTrue(r['verification']['checks']['No skipped text carries amounts'])


if __name__ == '__main__':
    unittest.main()
