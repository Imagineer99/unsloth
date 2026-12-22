import test_llama_cpp_connection_effort as t
import test_provider_model_capabilities as r
import asyncio,json
from fastapi import FastAPI
from fastapi.testclient import TestClient
p=r.providers_route
app=FastAPI()
app.include_router(p.router,prefix='/api/providers')
app.dependency_overrides[p.get_current_subject]=lambda:'test'
app.dependency_overrides[p.authenticated_via_api_key]=lambda:False
template="""{% set reasoning_effort = reasoning_effort|default('high') %}{% if reasoning_effort not in ['no_think','high'] %}{{ raise_exception('no') }}{% endif %}{{reasoning_effort}}"""
class H(t._Handler):
 def do_GET(self):
  print(self.path)
  body=json.dumps({'chat_template':template} if '/props' in self.path else {'data':[{'id':'my-tune'}]}).encode()
  self.send_response(200); self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
with t._Server(handler=H) as s, TestClient(app) as c:
 url=next(x.path for x in p.router.routes if x.path.endswith('/model-capabilities'))
 a=c.post('/api/providers'+url,json={'provider_type':'llama_cpp','base_url':s.base_url})
 print(a.status_code,a.text)
import os
after=os.environ["SIDE"]=="after"
assert a.status_code==200
if after:
    row,=a.json()
    assert row["id"]=="my-tune" and row["reasoning"]["supported_efforts"]==["high"] and not row["reasoning"]["mandatory"]
else:
    assert a.json()==[]
off=t._sent(template,'none')
assert off['chat_template_kwargs']['enable_thinking'] is False
assert off.get('reasoning_effort')==('no_think' if after else None)
assert t._sent(t.QWEN4_TEMPLATE,'high')['reasoning_effort']=='high'
print('PASS capability, off and known model',os.environ['SIDE'],flush=True)
if not after: exit()
import test_llama_cpp_connection_effort as t
from urllib.parse import urlsplit,parse_qs
import json
class Router(t._Handler):
 resident='A'
 def do_GET(self):
  if '/props' in self.path:
   q=parse_qs(urlsplit(self.path).query)
   if q.get('autoload',['true'])[0]=='true': self.__class__.resident=q['model'][0]
   print('probe',self.path,'resident after query',self.resident)
   data={'chat_template':t.PLAIN_TEMPLATE}
  else:
   data={'data':[{'id':x,'status':{'value':'loaded' if self.resident==x else 'unloaded'}} for x in 'AB']}
   self.__class__.resident='B'
   print('switched A to B immediately after list')
  b=json.dumps(data).encode(); self.send_response(200); self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
with t._Server(handler=Router) as s:
 async def go():
  print(await t.ExternalProviderClient('llama_cpp',s.base_url,'').served_model_capabilities())
 t._run(go)
assert Router.resident=='B', 'Background discovery reloaded A after B became resident'
