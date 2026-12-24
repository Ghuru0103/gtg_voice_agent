"""Run against the explicit local demo launcher. Tests mobile and desktop, no audio fixture."""
import os
from playwright.sync_api import sync_playwright
URL=os.getenv("VOICE_TEST_URL","http://127.0.0.1:8765")
with sync_playwright() as p:
    browser=p.chromium.launch(headless=True,executable_path=os.getenv("CHROMIUM_EXECUTABLE") or None,args=["--no-sandbox"])
    for size in [{"width":360,"height":800},{"width":800,"height":360},{"width":768,"height":1024},{"width":1366,"height":768}]:
        page=browser.new_page(viewport=size)
        errors=[]
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.goto(URL)
        page.locator("#token").fill(os.environ["VOICE_AGENT_TOKEN"])
        page.locator("#connect").click()
        page.get_by_text("Demo · no speech").wait_for()
        assert page.locator("#mic").is_disabled()
        page.locator("#question").fill("வணக்கம்")
        page.locator("#send").click()
        page.get_by_text("வணக்கம்! இது ஒரு டெமோ. எப்படி உதவட்டும்?").wait_for(timeout=20000)
        page.locator("#language").select_option("en")
        page.locator("#question").fill("status")
        page.locator("#send").click()
        page.get_by_text("The demo service is open.").wait_for(timeout=20000)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.locator("#reset").click()
        page.get_by_text("New session",exact=True).first.wait_for()
        assert page.locator(".bubble").count()==0
        assert not errors,errors
        print(size,"PASS")
        page.close()
    browser.close()
