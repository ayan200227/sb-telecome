"""Static validation for the single-page portal."""
from html.parser import HTMLParser
import subprocess


class Scripts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_script = False
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.in_script = True

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_script = False

    def handle_data(self, data):
        if self.in_script:
            self.parts.append(data)


with open("index.html", encoding="utf-8") as source:
    html = source.read()

parser = Scripts()
parser.feed(html)
assert parser.parts, "No inline application script found"
script = "\n".join(parser.parts)
for required in ("/auth/token", "/businesses/register", "/businesses/me", "/hotspot/vouchers"):
    assert required in script, f"Missing frontend API integration: {required}"
subprocess.run(["node", "--check", "-"], input=script, text=True, check=True)
print("Frontend HTML/API integration and JavaScript syntax: OK")
