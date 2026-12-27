"""EXPECT: Account shows 25,000 recorded API tokens on both builds. Only the
updated build can save a 100,000-token daily cap, show 25,000 used, and offer
one more reply in Chat after the cap is lowered to 25,000.
"""

import os
from pathlib import Path
import re
import subprocess
import urllib.error

from pr_ui_scenes._common import api_get
from studio_test_kit.auth import seed_init_script
from studio_test_kit.ui import open_chat


SEED = """
import os, time
from pathlib import Path
from storage.api_usage_db import ApiUsageReceipt, record_api_usage
from storage.studio_db import studio_db_path

assert studio_db_path().resolve().is_relative_to(Path(os.environ["UNSLOTH_STUDIO_HOME"]).resolve())
record_api_usage(ApiUsageReceipt(
    id="uidiff-16500", subject="unsloth", endpoint="/v1/chat/completions",
    model="Qwen3", status="completed", prompt_tokens=20000, completion_tokens=5000,
    total_tokens=25000, created_at=int(time.time()*1000), via_api_key=True,
))
"""


def seed(session, label):
    src = Path(os.environ["WORKSPACE"]) / "temp" / f"uidiff16500_{label.lower()}"
    backend = os.environ.get("TOKEN_SCENE_BACKEND", src / "studio/backend")
    subprocess.run(
        [session.home / "unsloth_studio/bin/python", "-c", SEED],
        cwd = backend,
        check = True,
        env = {**os.environ, "UNSLOTH_STUDIO_HOME": str(session.home)},
    )
    totals = api_get(session, "/api/profile/stats")["totals"]
    assert totals["apiTokens"] == totals["totalTokens"] == 25_000, totals
    return totals["apiTokens"]


async def account(page):
    await page.get_by_role("button", name = "Settings", exact = True).click()
    dialog = page.get_by_role("dialog")
    await dialog.get_by_test_id("settings-tab-profile").click()
    await dialog.get_by_role("heading", name = "Account", exact = True).wait_for()
    await dialog.get_by_role("button", name = "Export CSV", exact = True).wait_for()
    await dialog.get_by_text(re.compile(r"^25([,.]0)?[Kk]$|^25,000$")).first.wait_for()
    await page.evaluate("document.fonts.ready")
    return dialog


async def change(page, action):
    async with page.expect_response(
        lambda res: res.url.endswith("/api/token-limit") and res.request.method == "PUT"
    ) as result:
        await action.click()
    res = await result.value
    assert res.ok, res.status
    return await res.json()


async def drive(session, out_dir, label, **_):
    after = label == "AFTER"
    facts = {"profile_api_tokens": seed(session, label)}
    shots = [out_dir / f"{label.lower()}_{key}.png" for key in ("account", "override")]
    init = seed_init_script(session, [], connections_enabled = False)
    async with open_chat(session.base_url, init_scripts = [init], viewport = (1210, 1120)) as sp:
        p = sp.page
        try:
            dlg = await account(p)
            switch = dlg.get_by_role("switch", name = "Limit token usage", exact = True)
            if after:
                await switch.wait_for()
                if not await switch.is_checked():
                    status = await change(p, switch)
                    assert status["settings"]["enabled"]
                cap = dlg.get_by_label("Token cap", exact = True)
                save = dlg.locator('section[data-settings-label="Token usage limit"]').get_by_role(
                    "button", name = "Save", exact = True
                )
                await cap.fill("100000")
                if await save.is_enabled():
                    await change(p, save)
                await p.reload(wait_until = "domcontentloaded")
                dlg = await account(p)
                await dlg.get_by_text("25,000 of 100,000 tokens", exact = True).first.wait_for()
                status = api_get(session, "/api/token-limit/status")
                assert status["settings"]["enabled"] and status["settings"]["period"] == "day"
                assert status["used"] == 25_000 and status["settings"]["limit"] == 100_000
                assert not status["reached"] and await switch.is_checked()
                facts.update(used = status["used"], cap = status["settings"]["limit"])
            else:
                assert not await switch.count()
                try:
                    api_get(session, "/api/token-limit/status")
                except urllib.error.HTTPError as err:
                    assert err.code == 404
                else:
                    raise AssertionError("Unexpected token-limit route on base")
            facts["limit_controls"] = await switch.count()
            anchor = dlg.locator('[data-settings-label="Password"]').first
            await anchor.evaluate("el => el.scrollIntoView({block:'start', behavior:'instant'})")
            await dlg.locator("[data-settings-main-scroll]").evaluate("el => el.scrollTop -= 16")
            await p.mouse.move(1, 1)
            await dlg.screenshot(path = shots[0], animations = "disabled")
            if after:
                await cap.fill("25000")
                status = await change(p, save)
                assert status["used"] == 25_000 and status["reached"]
            await p.set_viewport_size({"width": 890, "height": 640})
            await p.reload(wait_until = "domcontentloaded")
            await p.locator("form:has(textarea) textarea").first.wait_for()
            dismiss = p.locator("[data-composer-announcement] button[aria-label]")
            if await dismiss.is_visible():
                await dismiss.click()
            notice = p.locator("[data-token-limit-notice]")
            if after:
                await notice.click()
                alert = p.get_by_role("alertdialog")
                await alert.get_by_text("25,000 of 25,000 tokens").wait_for()
                await alert.get_by_role(
                    "button", name = "Allow one more response", exact = True
                ).wait_for()
            else:
                assert not await notice.count()
            facts["override_dialog"] = await p.get_by_role("alertdialog").count()
            await p.evaluate("document.fonts.ready")
            await p.screenshot(path = shots[1], animations = "disabled")
        except Exception:
            await p.screenshot(path = out_dir / f"{label.lower()}_failure.png")
            raise
    return shots, facts
