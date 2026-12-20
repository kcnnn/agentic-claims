"""Disposable loopback API for the document UI smoke test. Never calls OpenAI."""
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch
import httpx
import uvicorn
from backend import app as service


def reply(url, **options):
    payload=options['json']
    assert payload['store'] is False
    schema=payload['response_format']['json_schema']['name']
    if schema=='Estimate':
        assert 'image_url' in str(payload['messages'])
        item=dict(section='General',code='',description='Roof vent',quantity='2',
                  unit='EA',rate='35.00',amount='70.00',confidence='low')
        data=dict(pages=[dict(page=1,items=[item])],subtotal='70.00')
    else:
        assert schema=='Advice'
        data=dict(columns=['section','description','unit','quantity','rate','amount','ignore'],uncertain=[4])
    return httpx.Response(200,request=httpx.Request('POST',url),json=dict(
        choices=[dict(finish_reason='stop',message=dict(content=json.dumps(data)))],
        usage=dict(prompt_tokens=230,completion_tokens=120)))


if __name__=='__main__':
    with tempfile.TemporaryDirectory() as folder, patch.object(httpx,'post',reply):
        service.DB=Path(folder)/'smoke.sqlite3'
        os.environ['OPENAI_API_KEY']='offline-test'
        uvicorn.run(service.app,host='127.0.0.1',port=8766)
