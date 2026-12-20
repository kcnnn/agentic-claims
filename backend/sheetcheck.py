"""Independent row checks for the constrained, one-line-per-record import format."""
from decimal import Decimal
from io import BytesIO
from python_calamine import CalamineWorkbook
from .crosscheck import to_cents, stored


def csv_line(line):
    # Independent of the standard csv.reader used for comparison.
    cells = []
    i = 0
    while i < len(line):
        if line[i] == '"':
            parts = []
            i += 1
            while True:
                end = line.index('"',i)
                parts.append(line[i:end])
                i = end+1
                if line[i:i+1]!='"':
                    break
                parts.append('"')
                i += 1
            cells.append(''.join(parts))
        else:
            end = line.find(',',i)
            if end<0:
                end = len(line)
            cells.append(line[i:end])
            i = end
        if i<len(line) and line[i]!=',':
            raise ValueError('Unexpected character after cell')
        i += 1
        if i==len(line):
            cells.append('')
    return cells


def read_grid(data,kind):
    if kind=='csv':
        return [csv_line(line) for line in data.decode('utf-8-sig').splitlines()]
    with CalamineWorkbook.from_filelike(BytesIO(data)) as book:
        sheet = book.get_sheet_by_index(0)
        if sheet.width>64 or sheet.height>5000:
            raise ValueError('Sheet outside supported dimensions')
        return sheet.to_python(skip_empty_area=False)


def cell(value):
    if isinstance(value,float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def agrees(data,kind,rows,side):
    # Separate header vocabulary and positional mapping, independent of tables.parse.
    names = [
        ('id','line','line id','line number','no','#'),
        ('section','room','location','area'),
        ('code','item code','activity code','sku'),
        ('description','work description','service','item description','item'),
        ('quantity','qty','count'), ('unit','unit of measure','uom','units'),
        ('rate','price per unit','unit price','unit cost','price'),
        ('amount','line total','total','rcv','extended','extended price','cost')]
    aliases = {alias:group[0] for group in names for alias in group}
    grid = [[cell(v) for v in line] for line in read_grid(data,kind)]
    grid = [line for line in grid if any(line)]
    header = [aliases[x.lower().replace('_',' ').rstrip('.')] for x in grid[0]]
    amounts = [v for v in grid[-1] if v]
    if len(amounts)!=2 or amounts[0].lower().rstrip(':') not in ('total','subtotal','sub total','grand total','line item total'):
        return False
    if len(grid)!=len(rows)+2:
        return False
    for i,(cells,row) in enumerate(zip(grid[1:-1],rows),1):
        fields = dict(zip(header,cells,strict=True))
        desc = ' '.join(fields['description'].split())
        expected = (fields.get('section','General'), fields.get('code') or 'DESC:'+desc.upper(),
                    desc, Decimal(fields['quantity'].replace(',','')), fields['unit'].upper(),
                    Decimal(fields['rate'].replace(',','').replace('$','')),to_cents(fields['amount']))
        if stored(row)!=expected or row['id']!=side+'-'+fields.get('id',str(i)):
            return False
    return to_cents(amounts[-1])==sum(r['amount_cents'] for r in rows)
