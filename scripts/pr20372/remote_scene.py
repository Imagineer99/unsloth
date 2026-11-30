"""Compare the actual settings card through a disposable loopback connector."""
import argparse
import contextlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from urllib.parse import urlsplit
from urllib.request import urlopen

parser = argparse.ArgumentParser()
parser.add_argument("checkout", type=Path)
parser.add_argument("bundle", type=Path)
parser.add_argument("out", type=Path)
parser.add_argument("side", choices=("base","head"))
parser.add_argument("--safari", action="store_true")
args = parser.parse_args()
args.out.mkdir(parents=True, exist_ok=True)
bundle = args.bundle.resolve()
revision = subprocess.check_output(["git","-C",str(args.checkout),"rev-parse","HEAD"],text=True).strip()
assert (bundle/"revision.txt").read_text().strip() == revision
sys.path.insert(0,str(args.checkout.resolve()/"studio/backend"))
import cloudflare_tunnel as tunnel
import utils.remote_access_settings as remote

def serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1",0), handler)
    threading.Thread(target=server.serve_forever,kwargs={"poll_interval":.02},daemon=True).start()
    return server

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def reply(self,code,data,content_type):
        with contextlib.suppress(OSError):
            self.send_response(code)
            self.send_header("Content-Type",content_type)
            self.send_header("Content-Length",str(len(data)))
            self.end_headers()
            self.wfile.write(data)

class Origin(Handler):
    def do_GET(self):
        path=urlsplit(self.path).path
        if path=="/api/settings/remote-access":
            self.reply(200,json.dumps(remote.remote_access_status(state)).encode(),"application/json")
            return
        file=(bundle/(path.strip("/") or "index.html")).resolve()
        if bundle in file.parents and file.is_file():
            self.reply(200,file.read_bytes(),mimetypes.guess_type(str(file))[0] or "application/octet-stream")
        else:
            self.reply(404,b"","text/plain")

    def do_POST(self):
        if self.path=="/api/settings/remote-access/restart" and args.side=="head":
            result=remote.restart_remote_access(state)
        elif self.path=="/api/settings/remote-access/stop":
            release=remote.acquire_remote_access_stop_response()
            try:
                result=remote.stop_remote_access(state)
                result.update(state="off",url=None,error=None,managed_by=None,can_start=False,can_stop=False)
                self.reply(200,json.dumps(result).encode(),"application/json")
            finally:
                if release: release()
            return
        else:
            self.reply(404,b"","text/plain")
            return
        self.reply(200,json.dumps(result).encode(),"application/json")

class Connector:
    def __init__(self,port,binary,*,protocol,origin_host):
        self.port=port
        self.origin_host=origin_host
        self.lock=threading.Lock()
        self.connections=set()
    def start(self):
        owner=self
        class Proxy(Handler):
            def forward(self):
                with owner.lock: owner.connections.add(self.connection)
                origin=http.client.HTTPConnection("127.0.0.1",owner.port,timeout=35)
                try:
                    origin.request(self.command,self.path)
                    response=origin.getresponse()
                    self.reply(response.status,response.read(),response.getheader("Content-Type"))
                except OSError: pass
                finally:
                    origin.close()
                    with owner.lock: owner.connections.discard(self.connection)
            do_GET=do_POST=forward
        self.server=serve(Proxy)
    def wait_for_ready(self,timeout):
        return f"http://127.0.0.1:{self.server.server_port}"
    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        with self.lock:
            for connection in list(self.connections):
                with contextlib.suppress(OSError): connection.shutdown(socket.SHUT_RDWR)
        return True
    def is_running(self):
        return True

def wait(fn):
    deadline=time.monotonic()+25
    while time.monotonic()<deadline:
        value=fn()
        if value:return value
        time.sleep(.1)
    raise AssertionError("Timed out waiting for "+str(fn))

origin=serve(Origin)
local=f"http://127.0.0.1:{origin.server_port}"
state=SimpleNamespace(remote_access_ready=True,remote_access_intent="unset",remote_access_port=origin.server_port,server_request_host="127.0.0.1",remote_access_is_colab=False,remote_access_launch_managed=False)
def independent_status():
    with urlopen(local+"/api/settings/remote-access",timeout=5) as response:
        return json.load(response)
remote._admin_password_ready=lambda:True
remote.get_remote_access_auto_start=lambda:False
tunnel.ensure_cloudflared=lambda:"loopback-scene"
tunnel.CloudflareTunnel=Connector
tunnel.verify_public_url=lambda url:urlopen(url,timeout=2).status==200

read_card="""const card=document.querySelector('section[data-settings-label="Remote access"]'); if (!card) return null;
return {buttons:[...card.querySelectorAll('button')].map(b=>b.textContent.trim()),url:card.querySelector('code')?.textContent??null,highlight:[...card.querySelectorAll('span')].some(s=>s.textContent==='New remote URL')};"""
facts={"revision":revision,"side":args.side,"pid":os.getpid(),"origin":local,"home":os.environ.get("UNSLOTH_STUDIO_HOME"),"cases":[]}
try:
    with contextlib.ExitStack() as stack:
        if args.safari:
            from selenium import webdriver
            browser=webdriver.Safari()
            stack.callback(browser.quit)
            browser.set_window_size(850,800)
            navigate=browser.get
            read=lambda:browser.execute_script(read_card)
            def click(label):
                browser.find_element("xpath",f"//button[normalize-space()='{label}']").click()
            def shot(name): pass
            facts["browser"]=browser.capabilities.get("browserName")
            facts["browser_version"]=browser.capabilities.get("browserVersion")
        else:
            from playwright.sync_api import sync_playwright
            pw=stack.enter_context(sync_playwright())
            browser=pw.chromium.launch()
            stack.callback(browser.close)
            page=browser.new_page(viewport={"width":850,"height":800},device_scale_factor=1)
            page.on("pageerror",lambda error:print("PAGE ERROR",error,flush=True))
            navigate=page.goto
            read=lambda:page.evaluate("() => {"+read_card+"}")
            def click(label):page.get_by_role("button",name=label,exact=True).click()
            def shot(name):
                page.locator("section[data-settings-label='Remote access']").screenshot(path=str(args.out/(name+".png")),animations="disabled",timeout=10000)
            facts["browser"]="Chromium"
            facts["browser_version"]=browser.version
        for route in (["same","local"] if args.side=="head" else ["same"]):
            tunnel.open_studio_tunnel_lifecycle()
            remote.start_remote_access(state)
            old=wait(lambda:independent_status()["url"])
            navigate(old if route=="same" else local)
            wait(lambda:(read() or {}).get("url")==old)
            before=read()
            assert ("Restart" in before["buttons"]) == (args.side=="head")
            assert "Stop" in before["buttons"]
            shot(route+"-before-click")
            action="Restart" if args.side=="head" else "Stop"
            click(action)
            if args.side=="head":
                wait(lambda:(new:=independent_status()["url"]) and new!=old)
            else:
                wait(lambda:independent_status()["state"]=="off")
            live=independent_status()
            if route=="local":wait(lambda:read()["url"]==live["url"] and read()["highlight"])
            # Wait for the action and one full normal status poll to settle.
            time.sleep(6)
            after=read()
            shot(route+"-after-click")
            observed=dict(route=route,action=action,old_url=old,active_url=live["url"],backend=live["state"],before=before,after=after)
            print(json.dumps(observed),flush=True)
            facts["cases"].append(observed)
            tunnel.stop_studio_tunnel()
finally:
    (args.out/"meta.json").write_text(json.dumps(facts,indent=2))
    tunnel.stop_studio_tunnel()
    origin.shutdown()
if args.side=="head":
    same=next(c for c in facts["cases"] if c["route"]=="same")
    assert same["after"]["url"]==same["active_url"], "Replacement URL was not delivered to the browser that requested Restart."
