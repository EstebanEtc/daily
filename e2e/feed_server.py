"""Fake news sites: three RSS feeds, article pages, and an image (end-to-end test harness)."""
import email.utils, http.server, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "tests"))
from feeds import rss

PORT = int(sys.argv[1])
BASE = f"http://127.0.0.1:{PORT}"
NOW = time.time()
def rfc(hours_ago): return email.utils.formatdate(NOW - hours_ago * 3600, usegmt=True)

DUP_TITLE = "Historic agreement signed between two neighboring countries this morning"
A = [{"title": f"Neutron star: Poincaré discovery number {i}", "link": f"{BASE}/article/a{i}?utm_source=rss",
      "description": f"<p>A detailed <b>description</b> of discovery number {i}, published by source A.</p>",
      "pub": rfc(i + 1), **({"image": f"{BASE}/img.svg"} if i % 3 == 0 else {})} for i in range(14)]
A.append({"title": DUP_TITLE, "link": f"{BASE}/article/dup-a", "description": "Version from source A.", "pub": rfc(0.5)})
B = [{"title": f"Supermassive black hole: observation {i}", "link": f"{BASE}/article/b{i}",
      "description": f"Observation number {i} of a black hole, by source B.", "pub": rfc(i + 2)} for i in range(8)]
B.append({"title": DUP_TITLE, "link": f"{BASE}/article/dup-b", "description": "Version from source B.", "pub": rfc(0.2)})
C = [{"title": f"Integration Poincaré star {i} observed", "link": f"{BASE}/article/c{i}", "description": f"Text {i}.", "pub": rfc(i + 1)} for i in range(12)]
FEEDS = {"/a.xml": rss(A, title="Feed A (stars)"), "/b.xml": rss(B, title="Feed B (black holes)"), "/c.xml": rss(C, title="Integration Feed")}
SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="600" height="300"><rect width="600" height="300" fill="#2f5bea"/><circle cx="300" cy="150" r="90" fill="#fff" opacity=".85"/></svg>'

class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        path = self.path.split("?")[0]
        if path in FEEDS: body, ctype = FEEDS[path], "application/rss+xml; charset=utf-8"
        elif path == "/img.svg": body, ctype = SVG, "image/svg+xml"
        elif path.startswith("/article/"): body, ctype = f"<html><title>{path}</title><h1>Article {path}</h1></html>".encode(), "text/html"
        else: self.send_response(404); self.end_headers(); return
        self.send_response(200); self.send_header("Content-Type", ctype); self.end_headers(); self.wfile.write(body)
http.server.ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
