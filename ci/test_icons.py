#!/usr/bin/env python3
"""v1.9.1: القايمة الجانبية مايظهرش فيها مربع فاضي.

بعض الأجهزة مش عندها جليف الإيموجي، فالحرف بيترسم مربع. الاختبار بيمسك
السايدبار وقايمة الإعدادات ويضمن إن كل أيقونة فيهم SVG، مش حرف.
"""
import io
import re
import sys

EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2190-\u21FF\u2300-\u27BF\uFE0F\u2B00-\u2BFF]")

def region(text, start_marker, end_marker):
    i = text.index(start_marker)
    j = text.index(end_marker, i)
    return text[i:j]

def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "web/index.html"
    html = io.open(path, encoding="utf-8").read()
    bad = []
    nav = region(html, '<nav class="snav" id="tabs">', "</nav>")
    setlist = region(html, 'id="setList"', '<div class="tg-box"')
    # سهم فتح/قفل القسم مثلث بسيط موجود في كل الخطوط، فمش بيتحسب إيموجي.
    ok_glyphs = "\u25be\u25b8\u25b4\u25c2"
    for name, chunk in (("the sidebar", nav), ("the settings list", setlist)):
        for m in EMOJI.finditer(chunk):
            if m.group(0) in ok_glyphs:
                continue
            line = chunk[:m.start()].count("\n") + 1
            bad.append("%s: %r near line %d" % (name, m.group(0), line))
    if bad:
        print("FAIL an emoji glyph is used as an icon, so some machines draw an empty box:")
        for item in bad:
            print("  " + item)
        return 1
    print("icon checks passed (no emoji glyphs in the sidebar or the settings list)")
    return 0

if __name__ == "__main__":
    sys.exit(main())
