"""Optional browser smoke; run ONLY against the synthetic demo server."""
import os
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    opts={"headless":True,"args":["--no-sandbox"]}
    if os.environ.get("CHROMIUM_PATH"):opts["executable_path"]=os.environ["CHROMIUM_PATH"]
    browser=p.chromium.launch(**opts)
    for width,height in [(360,800),(1280,800)]:
        page=browser.new_page(viewport={"width":width,"height":height})
        page.goto("http://127.0.0.1:8091")
        page.locator("#secret").fill(os.environ["CHATBOT_TOKEN"])
        page.locator("#login-form button").click()
        page.locator("#chat").wait_for(state="visible")
        page.locator('nav button[data-command="list tasks"]').click()
        page.get_by_text("MCP returned the following data.").wait_for()
        page.locator("#message").fill("schedule task | Browser synthetic | 2027-02-01T10:00")
        page.locator("#send").click()
        page.get_by_role("button",name="Confirm",exact=True).wait_for()
        page.get_by_role("button",name="Cancel",exact=True).click()
        page.get_by_text("Cancelled. Nothing was written.").wait_for()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        print("BROWSER SMOKE OK",width,height)
        page.close()
    browser.close()
