"""Check rendered guide links, fragments and examples without depending on syntax highlighting."""

from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit


class Guide(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.links = []
        self.ids = set()
        self.text = []
        self.feed(path.read_text(encoding="utf-8"))
        self.close()

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if name == "id":
                self.ids.add(value)
            elif name in ("href", "src"):
                self.links.append(value)

    def handle_data(self, data):
        self.text.append(data)


root = Path("_site")
base = "/ha-smoketest/"
pages = {path.name: Guide(path) for path in root.glob("*.html")}
for name, page in pages.items():
    if "guide" not in page.ids or base + "assets/docs.css" not in page.links:
        raise SystemExit(f"Missing guide layout in {name}")
    for link in page.links:
        target = urlsplit(urljoin(base + name, link))
        if target.scheme or target.netloc:
            continue
        path = target.path.removeprefix(base) or "index.html"
        if not target.path.startswith(base) or not (root / path).is_file():
            raise SystemExit(f"Broken link in {name} to {link}")
        if target.fragment and path in pages and target.fragment not in pages[path].ids:
            raise SystemExit(f"Missing anchor in {name} to {link}")

if base + "github-actions.html" not in pages["index.html"].links:
    raise SystemExit("Missing Actions guide link")
if "ha-smoketest init --github-actions" not in "".join(pages["github-actions.html"].text):
    raise SystemExit("Missing workflow generator example")
print(f"Checked {len(pages)} guides and their local links.")
