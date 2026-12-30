"""Check the action's HTML artifacts offline in the GitHub runner's Chrome."""

from pathlib import Path
import sys

from playwright.sync_api import sync_playwright


with sync_playwright() as playwright:
    browser = playwright.chromium.launch(channel="chrome")
    for source in sys.argv[1:]:
        for width, mode in ((320, "light"), (390, "dark"), (768, "light"), (1200, "dark")):
            page = browser.new_page(viewport={"width": width, "height": 900}, color_scheme=mode,
                                    offline=True, java_script_enabled=False)
            page.goto(Path(source).resolve().as_uri())
            assert page.locator("h1").is_visible()
            assert page.locator("article").count() >= 1
            assert page.locator("script, link, iframe, [src]").count() == 0
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), width
            assert page.evaluate("""[...document.querySelectorAll('section, td, .stat')].every(
                element => element.scrollWidth <= element.clientWidth + 1)"""), width
            page.close()
    browser.close()
