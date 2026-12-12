from pathlib import Path
import functools, http.server, json, subprocess, sys, threading
from playwright.sync_api import sync_playwright, expect

side, checkout, sha = sys.argv[1:4]
out = Path(sys.argv[4]) if len(sys.argv)>4 else None
assert subprocess.check_output(['git','-C',checkout,'rev-parse','HEAD'],text=True).strip()==sha
dist=Path(checkout)/'studio/frontend/probe-dist'
assert (dist/'revision.txt').read_text().strip()==sha
class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self,*args): pass
server=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Quiet,directory=str(dist)))
threading.Thread(target=server.serve_forever,daemon=True).start()
url=f'http://127.0.0.1:{server.server_port}'
facts={'revision':sha,'side':side,'port':server.server_port}
checks={}
with sync_playwright() as pw:
    browser=pw.chromium.launch()
    ctx=browser.new_context(viewport={'width':840,'height':720},locale='en-US',timezone_id='UTC')
    threads=[dict(id=k,title='Chat '+k,modelType='text',createdAt=1,updatedAt=1,projectId='p') for k in ['A','B']]
    def api(r):
        path=r.request.url.split('?')[0]
        r.fulfill(json={'projects':[dict(id='p',name='Example project',createdAt=1,updatedAt=1)]} if path.endswith('/projects') else {'threads':threads} if path.endswith('/threads') else {})
    ctx.route('**/api/**',api)
    p=ctx.new_page()
    p.set_default_timeout(15000)
    assert p.request.get(url+'/revision.txt').text().strip()==sha
    btn=lambda n:p.get_by_role('button',name=n,exact=True)
    txt=lambda n:p.get_by_text(n,exact=True)
    menu=lambda n:p.get_by_role('menuitem',name=n,exact=True)
    def load():
        p.goto(url+'/probe.html');btn('Show chats').click()
    def save(name):
        p.get_by_role('dialog').get_by_role('textbox').fill(name);btn('Save').click()
    def move():
        txt('Chat A').locator('xpath=ancestor::div[@class and contains(@class,"group/chat-row")][1]').get_by_role('button',name='Chat options').click()
        menu('Move to folder').hover()
    def capture():
        facts['visible_folder_rows']=btn('Folder options').count()
        facts['visible_chats']=[s for s in ['Chat A','Chat B'] if txt(s).is_visible()]
        if out:
            out.mkdir(parents=True,exist_ok=True)
            p.mouse.move(0,0)
            p.locator('[data-tour="projects-list"]').screenshot(path=str(out/(side+'.png')),animations='disabled')
    load();expect(txt('Chat A')).to_be_visible();expect(txt('Chat B')).to_be_visible()
    if side=='before':
        checks['flat project']=btn('New folder').count()==0 and btn('Folder options').count()==0
        capture()
    else:
        move();menu('New folder').click();save('Research');expect(btn('Research')).to_be_visible()
        # Explicitly collapse even if a later implementation opens a folder on creation.
        if btn('Research').get_attribute('aria-expanded')=='true':btn('Research').click()
        checks['first move hides only A when collapsed']=not txt('Chat A').is_visible() and txt('Chat B').is_visible()
        btn('Research').click();expect(txt('Chat A')).to_be_visible()
        load();expect(btn('Research')).to_be_visible()
        checks['first move survives reload']=not txt('Chat A').is_visible() and txt('Chat B').is_visible()
        btn('Research').click();expect(txt('Chat A')).to_be_visible()
        btn('Folder options').click();menu('New subfolder').click();save('Notes')
        move();menu('Notes').click();expect(btn('Notes')).to_be_visible()
        if btn('Notes').get_attribute('aria-expanded')=='true':btn('Notes').click()
        expect(txt('Chat A')).to_have_count(0);expect(txt('Chat B')).to_be_visible()
        facts['collapsed_notes_visible_chats']=['Chat B']
        btn('Notes').click();expect(txt('Chat A')).to_be_visible();capture()
        threads.clear();load()
        p.wait_for_function("""() => [...document.querySelectorAll('p,button')].some(e => ['No chats','Research'].includes(e.textContent.trim()))""")
        checks['empty project retains folder']=btn('Research').is_visible()
        checks['empty project allows creation']=btn('New folder').is_visible()
    browser.close()
facts['checks']=checks
print(json.dumps(facts),flush=True)
if out:(out/(side+'.json')).write_text(json.dumps(facts,indent=2))
sys.exit(int(not all(checks.values())))
