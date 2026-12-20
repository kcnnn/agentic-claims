"""Header-driven estimate tables. Preserve the uploaded bytes and source coordinates."""
import csv
import hashlib
import json
import re
from decimal import Decimal
from io import BytesIO, StringIO
from pathlib import Path
from zipfile import ZipFile

from defusedxml.ElementTree import iterparse
from openpyxl import load_workbook

MIME = {'pdf':'application/pdf', 'csv':'text/csv',
        'xlsx':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'}
FIELDS = {
    'id': ('id','line','line id','line number','no','#'),
    'section': ('section','area','room','location'),
    'code': ('code','item code','sku','activity code'),
    'description': ('description','item','item description','work description','service'),
    'quantity': ('quantity','qty','count'),
    'unit': ('unit','uom','units','unit of measure'),
    'rate': ('rate','unit price','unit cost','price','price per unit'),
    'amount': ('amount','total','line total','extended','extended price','rcv','cost'),
}
LABELS = {alias:key for key,names in FIELDS.items() for alias in names}
TOTALS = {'subtotal','sub total','line item total','total','grand total'}
NUMBER = re.compile(r'(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]{1,6})?')


def file_type(name, data):
    kind = Path(name).suffix.lower().lstrip('.')
    if kind == 'pdf' and data.startswith(b'%PDF-'):
        return kind
    if kind == 'xlsx' and data.startswith(b'PK\x03\x04'):
        return kind
    if kind == 'csv' and data and not data.startswith(b'%PDF-') and b'\0' not in data:
        data.decode('utf-8-sig')
        return kind
    raise ValueError('Use a text PDF, UTF-8 CSV or Excel .xlsx file with the correct extension.')


def spreadsheet(data):
    with ZipFile(BytesIO(data)) as archive:
        if len(archive.infolist()) > 500 or sum(i.file_size for i in archive.infolist()) > 25000000:
            raise ValueError('Workbook exceeds the unpacked size limit.')
        for path in archive.namelist():
            if path.lower().endswith('vbaproject.bin'):
                raise ValueError('Macros are unsupported.')
            if path.startswith('xl/worksheets/') and path.endswith('.xml'):
                with archive.open(path) as stream:
                    for _,node in iterparse(stream):
                        if node.get('hidden') in ('1','true') or node.tag.endswith('}f'):
                            raise ValueError('Export visible rows and columns as values without formulas.')
                        node.clear()
    book = load_workbook(BytesIO(data), read_only=True, keep_links=False)
    try:
        if len(book.sheetnames)!=1 or not book.worksheets or book.active.sheet_state!='visible':
            raise ValueError('Provide one visible worksheet.')
        sheet = book.active
        sheet.reset_dimensions()
        for i, row in enumerate(sheet.iter_rows(),1):
            if i>5000 or len(row)>64 or any(c.data_type in ('f','e') for c in row):
                raise ValueError('Use a values-only sheet of up to 5,000 rows and 64 columns.')
            yield 1,i,['' if c.value is None else str(c.value) for c in row],None
    finally:
        book.close()


def csv_rows(data):
    text = data.decode('utf-8-sig')
    reader = csv.reader(StringIO(text,newline=''),strict=True)
    for cells in reader:
        yield 1,reader.line_num,cells,None


COMPACT = re.compile(
    r'(?:description|item description) (?:qty|quantity) (?:unit|uom) '
    r'(?:unit price|unit cost|price|rate) (?:amount|line total|total|rcv)', re.I)


def pdf_rows(pages):
    compact = False
    for page,body in enumerate(pages,1):
        for i,line in enumerate(body.splitlines(),1):
            raw = line.strip()
            cells = raw.split('|') if '|' in raw else re.split(r'\s{2,}|\t',raw)
            if len(cells)==1 and COMPACT.fullmatch(raw):
                compact = True
                cells = ['description','quantity','unit','rate','amount']
            elif len(cells)==1 and compact:
                parts = raw.rsplit(None,1)
                if len(parts)==2 and parts[0].lower().rstrip(':') in TOTALS:
                    cells = parts
                else:
                    cells = raw.rsplit(None,4)
            yield page,i,cells,raw


def number(value, monetary=True):
    if monetary:
        value = value.removeprefix('$').strip()
    if len(value)>24 or not NUMBER.fullmatch(value):
        raise ValueError('Invalid number or currency format.')
    n = Decimal(value.replace(',',''))
    if n>100000000:
        raise ValueError('Value exceeds supported range.')
    return n


def parse(data,side,name,kind,pages=None):
    from .engine import ParseError, cents, normalize
    records = pdf_rows(pages) if pages else spreadsheet(data) if kind=='xlsx' else csv_rows(data)
    digest = hashlib.sha256(data).hexdigest()
    rows,seen,header = [],set(),None
    total = None
    lines = 0
    position = name
    try:
        for page,i,fields,raw in records:
            position = f'{name}, page {page}, line {i}' if pages else f'{name}, row {i}'
            cells = [v.strip() for v in fields]
            filled = [v for v in cells if v]
            if not filled:
                continue
            lines += 1
            if lines>5000 or len(cells)>64 or any(len(v)>500 or '\n' in v or '\r' in v for v in cells):
                raise ValueError('Table or cell exceeds supported limits.')
            if total is not None:
                raise ValueError('Unexpected data after the total.')
            if kind=='xlsx':
                while cells and not cells[-1]:
                    cells.pop()
            labels = [LABELS.get(v.lower().replace('_',' ').rstrip('.')) for v in cells]
            if not header or labels==header:
                if not header and pages and len(filled)==1 and not re.search(r'[0-9$]',filled[0]):
                    continue
                if None in labels or len(set(labels))!=len(labels) or not {'description','quantity','unit','rate','amount'}<=set(labels):
                    raise ValueError('Expected unique columns for description, quantity, unit, rate and amount. See CSV template.')
                header = labels
                continue
            if len(filled)==2 and filled[0].lower().rstrip(':') in TOTALS:
                total = number(filled[1])
                continue
            if len(header)!=len(cells):
                raise ValueError('Column count differs from the header.')
            obj = dict(zip(header,cells))
            rid = obj.get('id',str(len(rows)+1))
            section = obj.get('section','General')
            desc,unit = obj['description'],obj['unit'].upper()
            code = obj.get('code') or 'DESC:'+ ' '.join(desc.upper().split())
            if not rid or rid in seen or not normalize(section) or not desc or not unit:
                raise ValueError('Duplicate ID or missing item details.')
            seen.add(rid)
            qty = number(obj['quantity'],False)
            rate,amount = number(obj['rate']),number(obj['amount'])
            if not qty or amount*100!=cents(qty*rate):
                raise ValueError('Check quantity, unit rate and extended amount.')
            rows.append(dict(id=f'{side}-{rid}',section=section,code=code,description=desc,
                             quantity=str(qty),unit=unit,rate=str(rate),amount_cents=cents(amount),
                             evidence=dict(side=side,file=name,page=page,line=i,format=kind,
                                           raw=raw or json.dumps(fields,ensure_ascii=False),sha256=digest)))
        if not rows or total is None or total*100!=sum(r['amount_cents'] for r in rows):
            raise ValueError('Provide line items and one final subtotal matching their sum.')
    except (ValueError,csv.Error) as exc:
        raise ParseError(f'{position} — {exc}') from exc
    except Exception as exc:
        raise ParseError(f'{position} — unable to read table. Export as UTF-8 CSV.') from exc
    return rows,dict(format=kind,pages=len(pages or [1]),text_lines=lines,parsed_rows=len(rows),
                     row_lines=len(rows),total_lines=1,ignored_lines=lines-len(rows)-1,
                     ignored_with_amounts=[],hidden_text_chars=0)
