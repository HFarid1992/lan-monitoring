"""v1.7.2: every user-visible string in the web UI has an English form.

The DOM walk in ci/ui_audit.py only sees what is rendered. Native confirm(),
alert() and prompt() dialogs never enter the DOM, and a string handed to
textContent or toast() before the translation pass is easy to miss. This check
reads the shipped page and fails when any of those places is given a bare Arabic
literal instead of L("عربي", "English").

usage: python ci/test_strings.py [path to index.html]
"""
import io
import re
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

AR = r"[\u0600-\u06FF]"

# كل مكان بيوصل فيه نص للمستخدم مباشرة. اللي جوه L("عربي", "English") مش بيتحسب،
# لأن اللي بعد القوس بيبقى L مش علامة اقتباس.
SINKS = [
    ("native dialog (confirm/alert/prompt)",
     re.compile(r"\b(?:confirm|alert|prompt)\s*\(\s*[\"']([^\"']*" + AR + r"[^\"']*)")),
    ("toast", re.compile(r"\btoast\(\s*[\"']([^\"']*" + AR + r"[^\"']*)")),
    ("textContent/innerHTML",
     re.compile(r"\.(?:textContent|innerText|innerHTML)\s*=\s*[\"']([^\"']*" + AR + r"[^\"']*)")),
    ("title/placeholder", re.compile(r"\.(?:title|placeholder)\s*=\s*[\"']([^\"']*" + AR + r"[^\"']*)")),
    ("document.title", re.compile(r"document\.title\s*=\s*[\"']([^\"']*" + AR + r"[^\"']*)")),
]

FAILS = []


def check(ok, label):
    print(("PASS  " if ok else "FAIL  ") + label)
    if not ok:
        FAILS.append(label)


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "web/index.html"
    html = io.open(path, encoding="utf-8").read()
    scripts = re.findall(r"<script(?![^>]*src=)[^>]*>(.*?)</script>", html, re.S)
    check(len(scripts) >= 1, "the page has its script blocks (%d)" % len(scripts))

    total = 0
    for label, pattern in SINKS:
        hits = sorted({m.group(1).strip()[:80] for m in pattern.finditer(html)})
        total += len(hits)
        check(not hits, "every %s string goes through L() (%d bare%s)"
              % (label, len(hits), (": " + " | ".join(hits[:4])) if hits else ""))

    # ---- كل لينك خارجي بيفتح في تاب جديد، عشان اللي المستخدم بيكتبه ميضيعش
    anchors = re.findall(r"<a\b[^>]*>", html, re.I)
    bad_links = []
    for tag in anchors:
        href = re.search(r'href\s*=\s*["\']([^"\']+)', tag, re.I)
        if not href or not re.match(r"https?:", href.group(1), re.I):
            continue
        if "target=" not in tag.lower() or "_blank" not in tag.lower():
            bad_links.append(href.group(1))
        elif "noopener" not in tag.lower():
            bad_links.append(href.group(1))
    check(not bad_links, "every external link opens in a new tab with noopener (%d bad: %s)"
          % (len(bad_links), bad_links[:4]))

    if FAILS:
        print("\n%d check(s) failed" % len(FAILS))
        return 1
    print("\nv1.7.2 string coverage checks passed (%d bare strings)" % total)
    return 0


if __name__ == "__main__":
    sys.exit(main())
