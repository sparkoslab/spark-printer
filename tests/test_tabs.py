"""Every tab has its own address, so a refresh, Back, Forward and a shared link keep your place. In Chromium, Firefox and WebKit, as a phone and as a
desktop; a browser that Playwright hasn't installed is skipped."""
import unittest

from test_app import start

try:
    from playwright.sync_api import Error, sync_playwright
except ImportError:
    sync_playwright = None

SIZES = ((390, 844), (1280, 800))
TABS = ("now", "safety", "private")


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class Tabs(unittest.TestCase):
    def shown(self, p, tab):
        p.wait_for_selector("#%s:not([hidden])" % tab)
        p.wait_for_selector("#tabs [data-tab=%s][aria-selected=true]" % tab)

    def refresh(self, p):
        with p.expect_navigation():
            p.evaluate("location.reload()")                  # the page's own refresh: Playwright's adds a step in Firefox

    def walk(self, p, url):
        bad, opened = [], lambda tab: url + "/#" + tab
        p.on("pageerror", lambda e: bad.append(str(e)))
        p.goto(url)
        self.shown(p, TABS[0])
        for tab in TABS[1:]:
            p.click("#tabs [data-tab=%s]" % tab)
            self.shown(p, tab)
            self.assertEqual(p.url, opened(tab))
            self.refresh(p)
            self.shown(p, tab)
        steps = p.evaluate("history.length")
        p.click("#tabs [data-tab=%s]" % TABS[-1])      # the tab you are on is no new step
        self.assertEqual(p.evaluate("history.length"), steps)
        for tab in TABS[-2::-1]:
            p.go_back()
            self.shown(p, tab)
        for tab in TABS[1:]:
            p.go_forward()
            self.shown(p, tab)
        for address, tab in ((opened(TABS[-1]), TABS[-1]), (url + "/#nonsense", TABS[0])):
            p.goto("about:blank")
            p.goto(address)
            self.shown(p, tab)
        self.assertEqual(bad, [])

    def test_refresh_back_forward_and_links(self):
        port = start(self)[1]
        with sync_playwright() as pw:
            for name in ("chromium", "firefox", "webkit"):
                with self.subTest(browser=name):
                    try:
                        browser = getattr(pw, name).launch()
                    except Error as e:
                        self.skipTest("no %s: %s" % (name, str(e)[:80]))
                    self.addCleanup(lambda b=browser: b.is_connected() and b.close())
                    for width, height in SIZES:
                        with self.subTest(browser=name, width=width):
                            p = browser.new_page(viewport={"width": width, "height": height})
                            p.set_default_timeout(10000)
                            self.walk(p, "http://localhost:%d" % port)
                            p.context.close()
                    browser.close()


if __name__ == "__main__":
    unittest.main()
