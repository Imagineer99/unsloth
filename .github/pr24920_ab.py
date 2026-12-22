"""Compare the shipped thread renderer and frame styles on two pinned builds."""
import functools
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from playwright.sync_api import sync_playwright


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def inspect_chat(browser, side, desktop):
    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=side + "-build"))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    origin = f"http://127.0.0.1:{server.server_port}"
    options = {"viewport": {"width": 490, "height": 800}}
    if desktop:
        options["user_agent"] = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/605.1.15 Version/26.0 Safari/605.1.15"
    ctx = browser.new_context(**options)
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/*", lambda r: r.continue_() if r.request.url.startswith(origin + "/") and "/api/" not in r.request.url else r.abort())
    page.goto(origin + "/smoke-code-block-flicker.html")
    page.wait_for_function("!!window.__flicker")
    if desktop:
        page.evaluate("document.documentElement.classList.add('tauri','render-linux')")
    page.evaluate("__flicker.run({fences:8, linesPerFence:48, chunkChars:4000, gapMs:12})")
    page.wait_for_function("__flicker.results().done")
    assert not page.evaluate("__flicker.results().error")
    page.evaluate("""() => {
      window.v = document.querySelector('.aui-thread-viewport');
      window.blocks = () => [...v.querySelectorAll('[data-streamdown=code-block-body]')];
      window.parked = () => blocks().filter(x => x.hasAttribute('data-scroller-parked'));
      v.style.scrollBehavior = 'auto';
    }""")
    page.wait_for_function("blocks().length === 8")
    page.wait_for_timeout(1200)
    changed = desktop and side == "head"
    heights = []
    for width, bottom in [(490, False), (490, True), (490, False), (1250, True), (490, True), (490, False)]:
        page.set_viewport_size({"width": width, "height": 800})
        page.evaluate("v.scrollTop=" + ("v.scrollHeight" if bottom else "0"))
        page.wait_for_timeout(650)
        height, count, hidden, visible_ok, first_hidden = page.evaluate("""() => {
          const rect = v.getBoundingClientRect();
          const hidden = x => getComputedStyle(x).overflowY === 'hidden';
          const visible = blocks().filter(x => x.getBoundingClientRect().bottom > rect.top &&
            x.getBoundingClientRect().top < rect.bottom);
          return [v.scrollHeight, parked().length, blocks().filter(hidden).length,
            visible.length > 0 && visible.every(x => !hidden(x)), hidden(blocks()[0])];
        }""")
        print(side, width, bottom, height, count, hidden, visible_ok, first_hidden)
        assert visible_ok and count == hidden and (count > 0) == changed
        assert first_hidden == (changed and bottom)
        if not heights:
            page.evaluate("() => { blocks()[0].scrollTop = 140; blocks()[0].scrollLeft = 65; }")
        if len(heights) <= 2:
            assert page.evaluate("[blocks()[0].scrollTop, blocks()[0].scrollLeft]") == [140, 65]
        heights.append(height)
    assert max(heights[:3]) - min(heights[:3]) <= 1
    if desktop:
        masks = page.evaluate("""() => {
          const h = document.documentElement, host = v.parentElement;
          host.dataset.wallpaperReady = host.dataset.chatContentRoot = '';
          return ['welcome','compare','scroll','chat'].map(mode => {
            h.toggleAttribute('data-chat-compare', mode === 'compare');
            host.toggleAttribute('data-thread-scrolled', mode === 'scroll');
            h.toggleAttribute('data-chat-welcome', mode !== 'chat');
            return getComputedStyle(v).maskImage !== 'none';
          });
        }""")
        frames = page.evaluate("""() => {
          const h = document.documentElement, f = document.createElement('div');
          h.dataset.chatWallpaperWorkspaceReady = '';
          h.dataset.glass = 'frosted';
          f.dataset.slot = 'sidebar-container';
          f.dataset.windowsGlassFrame = '';
          f.style = 'position:fixed;inset:0;--sidebar-width:240px;--studio-custom-titlebar-height:38px;--radius-md:12px;--glass-blur:24px';
          document.body.append(f);
          return ['normal','dock','lens','legacy'].map(mode => {
            f.toggleAttribute('data-run-settings-docked',mode === 'dock');
            f.toggleAttribute('data-glass-lens-host',mode === 'lens');
            h.classList.toggle('webkit-legacy-compositor',mode === 'legacy');
            const a = getComputedStyle(f,'::before'), b = getComputedStyle(f,'::after');
            return [parseFloat(a.width), a.maskImage !== 'none', a.clipPath !== 'none', b.content !== 'none'];
          });
        }""")
        print(side, masks, frames)
        assert masks == [not changed, True, True, True]
        full = [490, True, False, False]
        assert frames == [[336, False, True, True] if changed else full] + [full] * 3
    assert not errors, errors
    ctx.close()
    server.shutdown()
    server.server_close()
    return heights


with sync_playwright() as pw:
    for engine in [pw.webkit, pw.chromium, pw.firefox]:
        browser = engine.launch()
        print(engine.name, browser.version)
        before, after = [inspect_chat(browser, side, engine.name == "webkit") for side in ("base", "head")]
        assert all(abs(a - b) <= 1 for a, b in zip(before, after)), (before, after)
        browser.close()
        print("PASS", engine.name)
