"""One saved conversation before, two independent panes after."""

import os
from uuid import uuid4
from pathlib import Path
from playwright.async_api import async_playwright
from pr_ui_scenes._common import api_post
from pr_ui_scenes.chat_export_filename import _put
from studio_test_kit.auth import seed_init_script

CHATS = [
    (
        "route",
        "Coastal itinerary",
        "Where should we stop on our way north?",
        "Start at the lighthouse, then take the cliff path to the harbor.",
    ),
    (
        "bag",
        "Packing list",
        "What should we pack for the walk?",
        "Bring a windbreaker, water and a paper map. The trail is exposed.",
    ),
    ("train", "Train schedule", "When is the next train?", "The train leaves at noon."),
]

CHATS = [(key + "-" + uuid4().hex, title, q, a) for key, title, q, a in CHATS]
route, bag, train = [chat[0] for chat in CHATS]


async def drive(session, out_dir: Path, label, **kwargs):
    for i, (key, title, question, answer) in enumerate(CHATS):
        stamp = 1783300000000 - i * 5000
        api_post(
            session,
            "/api/chat/threads",
            dict(
                id = key,
                title = title,
                modelType = "base",
                modelId = "unsloth/Gemma-4-26B-A4B",
                createdAt = stamp,
                updatedAt = stamp,
            ),
        )
        for j, (role, content) in enumerate([("user", question), ("assistant", answer)]):
            mid = key + str(j)
            _put(
                session,
                f"/api/chat/threads/{key}/messages/{mid}",
                dict(
                    id = mid,
                    threadId = key,
                    parentId = key + "0" if j else None,
                    role = role,
                    content = [dict(type = "text", text = content)],
                    createdAt = stamp + j + 1,
                ),
            )
    facts = {}
    async with async_playwright() as pw:
        for engine in os.getenv("SPLIT_BROWSERS", "chromium").split(","):
            browser = await getattr(pw, engine if engine != "msedge" else "chromium").launch(
                **({"channel": "msedge"} if engine == "msedge" else {})
            )
            page = await browser.new_page(
                viewport = {"width": 1500, "height": 800},
                record_video_dir = out_dir / "video" if engine == "chromium" else None,
            )
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)[:180]))
            await page.add_init_script(seed_init_script(session, []))
            page.set_default_timeout(12000)
            try:
                await page.goto(
                    session.base_url + f"/chat?thread={route}", wait_until = "domcontentloaded"
                )
                await page.get_by_text("Start at the lighthouse", exact = False).first.wait_for(
                    timeout = 60000
                )
                row = page.locator(f'[data-thread-id="{bag}"]:visible').first
                await row.click(button = "right")
                await page.get_by_role("menuitem").first.wait_for()
                action = page.get_by_role("menuitem", name = "Open in split view", exact = True)
                available = await action.count()
                assert available == int(label == "AFTER"), (engine, available)
                facts[engine + "_menu"] = available
                if available:
                    await action.click()
                    await page.get_by_text("Bring a windbreaker", exact = False).first.wait_for()
                else:
                    await page.keyboard.press("Escape")
                await page.mouse.move(20, 770)
                await page.wait_for_timeout(800)
                editor = page.locator(".aui-composer-input:visible")
                facts[engine + "_composers"] = await editor.count()
                assert await editor.count() == 1 + available
                assert f"thread={route}" in page.url
                if engine == "chromium":
                    shot = out_dir / "chats.png"
                    await page.screenshot(path = shot)
                if available:
                    pane = page.locator("[data-split-chat-pane]")
                    await editor.last.click()
                    await page.locator("[data-split-chat-pane][data-focused=true]").wait_for()
                    await editor.first.click()
                    await page.locator("[data-split-chat-pane][data-focused=true]").wait_for(
                        state = "detached"
                    )
                    await row.click()
                    await page.locator("[data-split-chat-pane][data-focused=true]").wait_for()
                    await page.get_by_test_id("split-pane-close").click()
                    await pane.wait_for(state = "detached")
                    await page.locator(f'[data-thread-id="{route}"]:visible').first.click(
                        button = "right"
                    )
                    assert await action.is_disabled()
                    await page.keyboard.press("Escape")
                    box = await row.bounding_box()
                    await page.mouse.move(box["x"] + 42, box["y"] + 12)
                    await page.mouse.down()
                    await page.mouse.move(1220, 400, steps = 14)
                    await page.get_by_test_id("split-drop-zone").wait_for()
                    await page.mouse.up()
                    await pane.get_by_text("Bring a windbreaker", exact = False).first.wait_for()
                    facts[engine + "_drag"] = True
                    await page.set_viewport_size({"width": 520, "height": 820})
                    await pane.wait_for(state = "hidden")
                    await page.set_viewport_size({"width": 1500, "height": 800})
                    await pane.wait_for()
                    await page.reload(wait_until = "domcontentloaded")
                    await page.get_by_text("Start at the lighthouse", exact = False).first.wait_for(
                        timeout = 60000
                    )
                    assert await pane.count() == 0
                assert not errors, errors[:3]
                print(label, engine, facts, flush = True)
            except Exception:
                print(
                    "Failed",
                    label,
                    engine,
                    facts,
                    errors[:3],
                    (await page.locator("body").inner_text())[:600],
                    flush = True,
                )
                await page.screenshot(path = out_dir / f"{engine}_failed.png")
                raise
            finally:
                await browser.close()
    return [shot], facts
