"""Local page rendering and review-only OCR for image-only estimates."""
import csv
import hashlib
import io
import os
import statistics
import subprocess
from collections import defaultdict
from pypdf import PdfReader
from pydantic import BaseModel, Field, StrictInt
from . import tables


class Confirmation(BaseModel):
    reviewer: str = Field(min_length=1,max_length=80)
    pages: list[str] = Field(min_length=1,max_length=5)
    version: StrictInt
    columns: list[str] | None = Field(default=None,max_length=64)


def read_pdf(data):
    try:
        pdf = PdfReader(io.BytesIO(data))
        if not pdf.is_encrypted and 0 < len(pdf.pages) <= 50:
            return pdf
    except Exception:
        pass
    raise ValueError('Select a readable, unencrypted PDF with 1–50 pages.')


def tool(args,source):
    try:
        return subprocess.run(args,input=source,capture_output=True,check=True,timeout=25,
                              env={k:os.environ[k] for k in ('PATH','HOME','TESSDATA_PREFIX','SystemRoot','TMPDIR') if k in os.environ}).stdout
    except FileNotFoundError:
        raise ValueError(f'Install {args[0]} on the server and add it to PATH.')
    except (OSError,subprocess.SubprocessError):
        raise ValueError(f'{args[0]} could not process this page within the limits.')


def render(data,page):
    return tool(['pdftoppm','-f',str(page),'-l',str(page),'-scale-to','2200','-singlefile','-png','-'],data)


def layout(tsv):
    groups = defaultdict(list)
    scores = []
    for word in csv.DictReader(io.StringIO(tsv),delimiter='\t',quoting=csv.QUOTE_NONE):
        if word['level']!='5' or not word['text'].strip():
            continue
        groups[word['block_num'],word['par_num'],word['line_num']].append(word)
        scores.append(float(word['conf']))
    if not scores or len(scores)>4000:
        raise ValueError('No readable words or page too dense. Try a clearer scan or CSV.')
    lines = []
    for words in groups.values():
        gap = statistics.median(int(w['height']) for w in words)
        right = None
        text = ''
        for w in words:
            x = int(w['left'])
            if right is not None:
                text += ' | ' if x-right > gap else ' '
            text += w['text']
            right = x+int(w['width'])
        lines.append(dict(text=text,confidence=round(min(float(w['conf']) for w in words)),
                          top=min(int(w['top']) for w in words)))
    return dict(text='\n'.join(line['text'] for line in lines),lines=lines,
                confidence=round(statistics.mean(scores)))


def recognize(data):
    pdf = read_pdf(data)
    if len(pdf.pages)>5:
        raise ValueError('OCR supports up to five scanned pages per estimate.')
    try:
        has_text = any((p.extract_text() or '').strip() for p in pdf.pages)
    except Exception as exc:
        raise ValueError('Unable to inspect PDF text. Export a clear scan.') from exc
    if has_text:
        raise ValueError('Use Run comparison for text PDFs. OCR accepts image-only pages.')
    pages = []
    for i in range(1,len(pdf.pages)+1):
        output = tool(['tesseract','stdin','stdout','-l','eng','--psm','6','tsv'],render(data,i))
        pages.append(layout(output.decode()))
    return pages


def reviewed(data,side,name,doc):
    if doc['digest']!=hashlib.sha256(data).hexdigest() or not doc.get('confirmed'):
        raise ValueError('Confirm the transcription against the original PDF first.')
    pages = doc['confirmed']
    if len(pages)!=len(doc['pages']) or any(not p.strip() or len(p)>40000 for p in pages):
        raise ValueError('Provide one nonempty transcription per page, up to 40,000 characters each.')
    if doc.get('method')=='vision':
        rows,cov=tables.parse(data,side,name,'vision',pages,columns=doc.get('columns'))
        cov['model']=doc['model']
        cov['needs_visual_review']=True
        return rows,cov
    rows,cov = tables.parse(data,side,name,'ocr',pages,columns=doc.get('columns'))
    cov['ocr_confidence'] = [p['confidence'] for p in doc['pages']]
    return rows,cov
