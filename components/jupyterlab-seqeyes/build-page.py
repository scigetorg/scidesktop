"""Makes one self-contained page of the four SeqEyes web files, whose contents
are not changed:

    build-page.py <seqeyes/resources folder> <viewer.html>

The opener (labextension/remoteEntry.js) puts the sequence in place of MARKER.
Every tag and name this relies on is checked, so a SeqEyes release that moves
one stops the build here instead of opening an empty viewer.
"""
import re
import sys
from pathlib import Path

MARKER = "<!-- scidesktop: sequence -->"
# A sequence that got code into the page could fetch nothing. It could still
# send the frame itself to another address, which no policy here can stop.
CSP = ("default-src 'none'; script-src 'unsafe-inline' blob:; worker-src blob:; style-src 'unsafe-inline'; "
       "img-src data: blob:; media-src blob:; connect-src blob:; base-uri 'none'; form-action 'none'")
# A sandboxed frame has no alert(), which is how the page reports a broken file.
HOST = """<script>
window._SEQEYES_HOST = "python";
window.alert = function (message) {
  var box = document.getElementById("host-alert") || document.createElement("div");
  box.id = "host-alert";
  box.style.cssText = "position:fixed;top:40%;left:15%;right:15%;padding:16px;background:#b00020;color:#fff;font:14px sans-serif;z-index:9999";
  box.textContent = message;
  box.onclick = function () { box.remove(); };
  document.body.append(box);
};
</script>
"""

resources = Path(sys.argv[1])
page, style, pulseq, webview = (
    (resources / name).read_text(encoding="utf-8")
    for name in ("index.html", "styles.css", "pulseq-bundle.js", "webview-bundle.js"))


def need(ok, what):
    if not ok:
        sys.exit(f"build-page.py: SeqEyes changed: {what}")


for name in ("window._SEQEYES_HOST==='python'", "window._SEQEYES_PRELOAD.text", "p.fileName",
             "window._SEQEYES_OPTIONS", "alert('Error loading sequence: '"):
    need(name in page, f"index.html no longer has {name}")
for name, text in (("pulseq-bundle.js", pulseq), ("webview-bundle.js", webview)):
    need("</script" not in text.lower() and "<!--" not in text, f"{name} cannot be put in a <script> as it is")
need("</style" not in style.lower(), "styles.css cannot be put in a <style> as it is")
need(len(re.findall(r"<script[^>]+src\s*=|<link\b", page, re.I)) == 3, "index.html loads other files than the three it did")
need(MARKER not in page + style + pulseq + webview, f"it has {MARKER} itself")

for tag, inline in (
    ('<meta charset="UTF-8">', f'<meta charset="UTF-8">\n<meta http-equiv="Content-Security-Policy" content="{CSP}">'),
    ('<link rel="stylesheet" href="styles.css">', f"<style>\n{style}\n</style>"),
    ('<script src="pulseq-bundle.js"></script>', f"{HOST}{MARKER}\n<script>\n{pulseq}\n</script>"),
    ('<script src="webview-bundle.js"></script>', f"<script>\n{webview}\n</script>"),
):
    need(page.count(tag) == 1, f"index.html has {page.count(tag)} of {tag}, not one")
    page = page.replace(tag, inline)
Path(sys.argv[2]).write_text(page, encoding="utf-8")
