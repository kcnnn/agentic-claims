"""Independent row checks for the constrained, one-line-per-record import format."""
from decimal import Decimal
from io import BytesIO
from python_calamine import CalamineWorkbook
from .crosscheck import to_cents, stored


def csv_line(line,sep=','):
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
            end = line.find(sep,i)
            if end<0:
                end = len(line)
            cells.append(line[i:end])
            i = end
        if i<len(line) and line[i]!=sep:
            raise ValueError('Unexpected character after cell')
        i += 1
        if i==len(line):
            cells.append('')
    return cells


def read_grid(data,kind):
    if kind=='csv':
        lines = data.decode('utf-8-sig').splitlines()
        for line in lines[:12]:
            for sep in (',',';','\t','|'):
                if line.count(sep)>=4:
                    try:
                        if len(csv_line(line,sep))>=5:
                            return [csv_line(text,sep) for text in lines]
                    except ValueError:
                        continue
        raise ValueError('No spreadsheet delimiter')
    with CalamineWorkbook.from_filelike(BytesIO(data)) as book:
        sheet = book.get_sheet_by_index(0)
        if sheet.width>64 or sheet.height>5000:
            raise ValueError('Sheet outside supported dimensions')
        return sheet.to_python(skip_empty_area=False)


def cell(value):
    if isinstance(value,float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def agrees(data,kind,rows,side,columns=None):
    # Separate header vocabulary and positional mapping, independent of tables.parse.
    names = [
        ('id','line','line id','line number','no','#','line no','item no'),
        ('section','room','location','area','room name','zone','building'),
        ('code','item code','activity code','sku','trade code','product code'),
        ('description','work description','service','item description','item','scope of work','task','work performed','item name','material description'),
        ('quantity','qty','count','qnty','estimated qty'), ('unit','unit of measure','uom','units','u/m','measure'),
        ('rate','price per unit','unit price','unit cost','price','price each','unit rate','price/unit','cost per unit'),
        ('amount','line total','total','rcv','extended','extended price','cost','ext price','extended amount','line amount','total cost')]
    aliases = {alias:group[0] for group in names for alias in group}
    grid = [[cell(v) for v in line] for line in read_grid(data,kind)]
    grid = [line for line in grid if any(line)]
    while grid and len([v for v in grid[0] if v])==1 and not any(ch.isdigit() or ch=='$' for ch in ''.join(grid[0])):
        grid.pop(0)
    def label(value):
        value = value.lower().removesuffix('(usd)').removesuffix('($)')
        for sep in '_.-':
            value = value.replace(sep,' ')
        return aliases[' '.join(value.split())]
    header = columns or [label(x) for x in grid[0]]
    grid = grid[:1]+[r for r in grid[1:] if r!=grid[0]]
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
