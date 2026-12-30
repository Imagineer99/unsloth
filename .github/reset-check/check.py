import sys,os,json,traceback,tempfile
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
import pytest
from test_device_sync_settings import client,settings_db,sync
url="http://localhost:39256/review.html"
api="/api/settings/client-preferences"
dist=Path(sys.argv[1]+"/studio/frontend/"+sys.argv[2]).resolve()
def go(engine):
 with tempfile.TemporaryDirectory() as d,pytest.MonkeyPatch.context() as m,engine.launch() as browser:
  root=Path(d)
  import test_backup_restore as br
  fixture=br.root.__wrapped__(root,m)
  home=next(fixture)
  db=home/"studio.db"
  br._setting("backup")
  sync.update_client_preferences(dict(globalSystemPrompt=dict(systemPrompt="Restored",systemVariables=""),interfaceScale=125))
  made=br._back_up(home)
  c=client.__wrapped__(m,root,db)
  ctx=browser.new_context()
  ctx.set_default_timeout(3500)
  held=[]
  def route(r):
   req=r.request
   path=urlsplit(req.url).path
   if path==api:
    if req.method=="GET" and sync.get_client_preferences().get("restoreId") and faults >= 0 and not held:
     held.append(r);print("Holding first restore read");return
    if req.method=="GET" and 1<=len(held)<=faults:
     held.append(r);print("Transient 503");return r.fulfill(status=503,json={})
    res=c.request(req.method,path,content=req.post_data,headers={'Content-Type':'application/json'})
    if req.method=="PUT": print(req.post_data[:300],res.status_code)
    return r.fulfill(status=res.status_code,json=res.json())
   f=(dist/path[1:]).resolve()
   if f.is_relative_to(dist) and f.is_file(): return r.fulfill(path=f)
   return r.fulfill(json={})
  ctx.route("**/*",route)
  ctx.on("page",lambda p:p.on("pageerror",lambda e:print("ERROR",str(e)[:150])))
  def seed(value,**kw):sync._write(sync.CLIENT_PREFERENCES_KEY,dict(globalSystemPrompt=dict(systemPrompt=value,systemVariables=""),**kw))
  seed("Original")
  a,b=ctx.new_page(),ctx.new_page()
  br.restore.stage(made)
  assert br._restart()["ok"]
  print("BACKUP",sync.get_client_preferences())
  a.goto(url+"?general");a.wait_for_timeout(200)
  print("RESTORE",a.evaluate("localStorage.unsloth_global_system_prompt"),a.locator("body").inner_text()[-200:])
  if faults < 0:
   a.wait_for_function("localStorage.unsloth_global_system_prompt?.includes('Restored')")
   assert sync.get_client_preferences()["interfaceScale"] == 125
   print("PASS healthy restore", flush=True)
   next(fixture,None)
   return
  assert len(held)==1
  a.get_by_text("Reset preferences",exact=True).click()
  a.evaluate("window.resetProbe=true")
  a.get_by_text("Reset and reload",exact=True).click()
  a.wait_for_timeout(3000)
  reloaded = not a.evaluate("window.resetProbe")
  result=sync.get_client_preferences()
  values=(reloaded,result["globalSystemPrompt"]["systemPrompt"],result["interfaceScale"])
  print("observed",side,faults,values,flush=True)
  assert len(held)==faults+1
  held[0].abort()
  next(fixture,None)
  if side=="base" and faults==1:
   assert values==(True,"Restored",125)
   print("EXPECTED FAIL: reload lost reset after one 503")
  elif faults==2:
   assert values==(False,"Restored",125)
   print("PASS double failure aborted before reload")
  else:
   assert values==(True,"",100)
   print("PASS persisted reset",faults)
side=sys.argv[3]
with sync_playwright() as pw:
 for faults in ([-1,0,1] if side=="base" else [-1,0,1,2]):
  go(pw.chromium)
