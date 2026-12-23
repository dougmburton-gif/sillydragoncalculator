import functools
import os
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlparse

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]
SCREENSHOTS = ROOT / "qa" / "de17"
CHROME = os.environ.get(
    "CHROME_EXECUTABLE",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
)


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, _format, *args):
        pass


class AnchorParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hrefs = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.hrefs.append(href)


def assert_true(condition, message):
    if not condition:
        raise AssertionError(message)


def main():
    assert_true(Path(CHROME).is_file(), f"Chrome executable not found: {CHROME}")
    SCREENSHOTS.mkdir(parents=True, exist_ok=True)

    handler = functools.partial(QuietHandler, directory=str(ROOT))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}/"
    blocked_requests = []
    blocked_local_media = []
    page_errors = []
    checks = []

    def check(name, condition):
        assert_true(condition, name)
        checks.append(name)

    page_paths = (
        "index.html",
        "basic.html",
        "scientific.html",
        "mortgage.html",
        "graphing.html",
        "es/index.html",
        "es/basic.html",
        "es/scientific.html",
        "es/mortgage.html",
        "es/graphing.html",
        "christmas.html",
    )
    broken_links = []
    for relative_path in page_paths:
        source = ROOT / relative_path
        parser = AnchorParser()
        parser.feed(source.read_text(encoding="utf-8"))
        for href in parser.hrefs:
            parsed = urlparse(href)
            if parsed.scheme or parsed.netloc or not parsed.path:
                continue
            destination = (source.parent / unquote(parsed.path)).resolve()
            if not destination.is_file():
                broken_links.append(f"{relative_path}: {href}")
    check("calculator and landing pages have no broken local link targets", not broken_links)

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=True,
                executable_path=CHROME,
            )
            context = browser.new_context(viewport={"width": 1280, "height": 800})

            def gate_request(route):
                if route.request.url.startswith(base_url):
                    if route.request.resource_type == "media":
                        blocked_local_media.append(route.request.url)
                        route.abort()
                    else:
                        route.continue_()
                else:
                    blocked_requests.append(route.request.url)
                    route.abort()

            context.route("**/*", gate_request)
            page = context.new_page()
            page.on("pageerror", lambda error: page_errors.append(str(error)))

            page.goto(base_url + "basic.html", wait_until="domcontentloaded")
            page.wait_for_timeout(500)
            animation_name = page.locator("#dragon .wing-near").evaluate(
                "element => getComputedStyle(element).animationName"
            )
            check("dragon wing animation remains active", animation_name != "none")
            page.locator('[data-k="2"]').click()
            page.locator('[data-k="+"]').click()
            page.locator('[data-k="3"]').click()
            page.locator('[data-k="="]').click()
            check("basic calculator: 2 + 3 = 5", page.locator("#b-res").inner_text() == "5")
            page.screenshot(path=str(SCREENSHOTS / "basic-1280x800.png"), full_page=True)
            page.locator("#sdc-tip-widget").wait_for()
            check(
                "calculator tip stays in document flow instead of overlaying controls",
                page.locator("#sdc-tip-widget").evaluate("element => getComputedStyle(element).position") == "relative",
            )
            check(
                "blog and share controls stay in document flow on calculator pages",
                page.locator("#blogQuickLink").evaluate("element => getComputedStyle(element).position") == "relative"
                and page.locator("#shareWidget").evaluate("element => getComputedStyle(element).position") == "relative",
            )
            operator_contrast = page.locator("button.op").first.evaluate(
                """element => {
                  const luminance = (color) => {
                    const channels = color.match(/[\\d.]+/g).slice(0, 3).map(Number)
                      .map((channel) => channel / 255)
                      .map((channel) => channel <= 0.04045
                        ? channel / 12.92
                        : Math.pow((channel + 0.055) / 1.055, 2.4));
                    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
                  };
                  const styles = getComputedStyle(element);
                  const foreground = luminance(styles.color);
                  const background = luminance(styles.backgroundColor);
                  return (Math.max(foreground, background) + 0.05)
                    / (Math.min(foreground, background) + 0.05);
                }"""
            )
            check(
                "operator keypad labels meet WCAG AA text contrast",
                operator_contrast >= 4.5,
            )

            page.locator(".key").first.focus()
            page.keyboard.press("Tab")
            check(
                "basic calculator: Tab advances from first to second keypad button",
                page.evaluate("document.activeElement.dataset.k") == "⌫",
            )
            for _ in range(page.locator(".key").count()):
                page.keyboard.press("Tab")
            check(
                "basic calculator: Tab can leave the keypad",
                page.evaluate("!document.activeElement.closest('.keys')"),
            )
            page.locator("#sitenav a").first.focus()
            page.keyboard.press("Enter")
            page.wait_for_url("**/index.html")
            check("keyboard Enter activates the focused home link", page.url.endswith("/index.html"))

            page.goto(base_url + "scientific.html", wait_until="domcontentloaded")
            page.locator('[data-k="2"]').click()
            page.locator('[data-k="^"]').click()
            page.locator('[data-k="3"]').click()
            page.locator('[data-k="="]').click()
            check("scientific calculator: 2 ^ 3 = 8", page.locator("#s-res").inner_text() == "8")

            page.goto(base_url + "mortgage.html", wait_until="domcontentloaded")
            page.locator('[data-k="="]').click()
            check(
                "mortgage calculator: default payment equals $1580.17",
                page.locator("#m-res").inner_text() == "$1580.17 / mo",
            )

            page.goto(base_url + "index.html", wait_until="domcontentloaded")
            page.locator('#tabs .tab[data-calc="basic"]').click()
            page.locator('#calc-basic [data-k="2"]').click()
            page.locator('#calc-basic [data-k="+"]').click()
            page.locator('#calc-basic [data-k="3"]').click()
            page.locator('#calc-basic [data-k="="]').click()
            check("home page basic calculator: 2 + 3 = 5", page.locator("#b-res").inner_text() == "5")
            page.locator('#tabs .tab[data-calc="mortgage"]').click()
            page.locator('#calc-mortgage [data-k="="]').click()
            check(
                "home page mortgage calculator: default payment equals $1580.17",
                page.locator("#m-res").inner_text() == "$1580.17 / mo",
            )

            page.goto(base_url + "es/basic.html", wait_until="domcontentloaded")
            page.locator('[data-k="2"]').click()
            page.locator('[data-k="+"]').click()
            page.locator('[data-k="3"]').click()
            page.locator('[data-k="="]').click()
            check("Spanish basic calculator: 2 + 3 = 5", page.locator("#b-res").inner_text() == "5")
            page.goto(base_url + "es/scientific.html", wait_until="domcontentloaded")
            page.locator('[data-k="2"]').click()
            page.locator('[data-k="^"]').click()
            page.locator('[data-k="3"]').click()
            page.locator('[data-k="="]').click()
            check(
                "Spanish scientific calculator: 2 ^ 3 = 8",
                page.locator("#s-res").inner_text() == "8",
            )
            page.goto(base_url + "es/mortgage.html", wait_until="domcontentloaded")
            page.locator('[data-k="="]').click()
            check(
                "Spanish mortgage calculator: default payment equals $1580.17 / mes",
                page.locator("#m-res").inner_text() == "$1580.17 / mes",
            )

            page.goto(base_url + "graphing.html", wait_until="domcontentloaded")
            page.locator("#func-input").fill("x^2")
            page.locator("#graphBtn").click()
            check(
                "graphing calculator: graph description updates for x^2",
                "Graph of y = x^2" in page.locator("#graph-description").inner_text(),
            )
            page.locator("#clearBtn").click()
            check(
                "graphing calculator: clear restores the instructional description",
                "Enter a function" in page.locator("#graph-description").inner_text(),
            )
            page.goto(base_url + "es/graphing.html", wait_until="domcontentloaded")
            page.locator("#func-input").fill("x^2")
            page.locator("#graphBtn").click()
            check(
                "Spanish graphing calculator has a localized accessible description",
                "Gráfica de y = x^2" in page.locator("#graph-description").inner_text(),
            )

            mobile_paths = (
                "index.html",
                "basic.html",
                "scientific.html",
                "mortgage.html",
                "graphing.html",
                "es/index.html",
                "es/basic.html",
                "es/scientific.html",
                "es/mortgage.html",
                "es/graphing.html",
            )
            for path in mobile_paths:
                for width in (390, 360, 320):
                    page.set_viewport_size({"width": width, "height": 844})
                    page.goto(base_url + path, wait_until="domcontentloaded")
                    dimensions = page.evaluate(
                        """() => ({
                          viewport: document.documentElement.clientWidth,
                          document: document.documentElement.scrollWidth,
                          keypadRight: Math.max(...[...document.querySelectorAll('.keys .key')]
                            .map((key) => key.getBoundingClientRect().right))
                        })"""
                    )
                    check(
                        f"{path}: {width}px layout has no horizontal overflow or clipped keypad",
                        dimensions["document"] <= dimensions["viewport"]
                        and dimensions["keypadRight"] <= dimensions["viewport"] + 1,
                    )
                    if width == 390 and path in ("index.html", "basic.html", "scientific.html", "mortgage.html", "graphing.html"):
                        check(
                            f"{path}: floating promo/share widgets do not cover the page",
                            page.evaluate(
                                """() => ['#blogQuickLink', '#shareWidget', '#sdc-tip-widget']
                                  .every((selector) => {
                                    const element = document.querySelector(selector);
                                    return element && getComputedStyle(element).position !== 'fixed';
                                  })"""
                            ),
                        )
                    if width == 390:
                        screenshots = {
                            "index.html": "index-390x844.png",
                            "basic.html": "basic-390x844.png",
                            "scientific.html": "scientific-390x844.png",
                            "mortgage.html": "mortgage-390x844.png",
                            "graphing.html": "graphing-390x844.png",
                            "es/graphing.html": "graphing-es-390x844.png",
                        }
                        if path in screenshots:
                            page.screenshot(
                                path=str(SCREENSHOTS / screenshots[path]),
                                full_page=True,
                            )

            language_targets = {
                "es/index.html": "../index.html",
                "es/basic.html": "../basic.html",
                "es/scientific.html": "../scientific.html",
                "es/mortgage.html": "../mortgage.html",
                "es/graphing.html": "../graphing.html",
            }
            for path, target in language_targets.items():
                page.goto(base_url + path, wait_until="domcontentloaded")
                check(
                    f"{path}: English navigation link resolves",
                    page.locator(f"#sitefooter a[href='{target}']").count() == 1,
                )

            page.goto(base_url + "es/basic.html", wait_until="domcontentloaded")
            page.locator(f"#sitefooter a[href='../basic.html']").click()
            page.wait_for_url("**/basic.html")
            check("Spanish-to-English calculator navigation works", page.url.endswith("/basic.html"))

            page.goto(base_url + "christmas.html", wait_until="domcontentloaded")
            page.locator("#sdc-tip-widget").wait_for(state="detached")
            check(
                "FLYSTREAMer landing page share and blog controls stay in document flow",
                page.locator("#shareWidget").evaluate("element => getComputedStyle(element).position") == "relative"
                and page.locator("#blogQuickLink").evaluate("element => getComputedStyle(element).position") == "relative",
            )
            check(
                "FLYSTREAMer external CTA remains hidden until a URL is configured",
                page.locator("[data-flystreamer-link]").first.is_hidden(),
            )
            page.screenshot(path=str(SCREENSHOTS / "flystreamer-pending-390x844.png"), full_page=True)
            context.add_init_script(
                "window.FLYSTREAMER_CONFIG = { destinationUrl: 'https://example.invalid/demo' };"
            )
            page.reload(wait_until="domcontentloaded")
            check(
                "configured public HTTPS destination enables FLYSTREAMer links",
                page.locator("[data-flystreamer-link]").first.get_attribute("href")
                == "https://example.invalid/demo",
            )
            page.screenshot(path=str(SCREENSHOTS / "flystreamer-configured-placeholder-390x844.png"), full_page=True)

            context.close()

            config_context = browser.new_context(viewport={"width": 390, "height": 844})
            config_context.add_init_script(
                "window.FLYSTREAMER_CONFIG = { destinationUrl: 'http://127.0.0.1:5055/' };"
            )
            config_context.route("**/*", gate_request)
            config_page = config_context.new_page()
            config_page.goto(base_url + "christmas.html", wait_until="domcontentloaded")
            check(
                "loopback FLYSTREAMer URL is rejected",
                config_page.locator("[data-flystreamer-link]").first.is_hidden(),
            )
            config_context.close()
            browser.close()

        check("no JavaScript page errors", not page_errors)
        check("all non-local requests were blocked", all(not request.startswith(base_url) for request in blocked_requests))
        check("external analytics/ad requests were intercepted", bool(blocked_requests))
        check("background media stayed local and was not downloaded", bool(blocked_local_media))

        print(f"PASS: {len(checks)} checks")
        for name in checks:
            print(f"  - {name}")
        print(f"Blocked external requests: {len(blocked_requests)}")
        print(f"Blocked local media requests: {len(blocked_local_media)}")
        print(f"Screenshots: {SCREENSHOTS}")
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
