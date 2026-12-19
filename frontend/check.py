"""Static validation for the single-page portal."""
from html.parser import HTMLParser
from pathlib import Path
import subprocess


class Assets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.scripts = []
        self.styles = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script" and attrs.get("src"):
            self.scripts.append(attrs["src"])
        if tag == "link" and attrs.get("rel") == "stylesheet":
            self.styles.append(attrs.get("href", ""))


html = Path("index.html").read_text(encoding="utf-8")
parser = Assets()
parser.feed(html)
assert "/app.js" in parser.scripts, "External application script is not linked"
assert "/styles.css" in parser.styles, "External stylesheet is not linked"
script = Path("app.js").read_text(encoding="utf-8")
for required in ("/auth/token", "/businesses/register", "/businesses/me", "/hotspot/vouchers"):
    assert required in script, f"Missing frontend API integration: {required}"
subprocess.run(["node", "--check", "-"], input=script, text=True, check=True)
print("Frontend assets, API integration, and JavaScript syntax: OK")
