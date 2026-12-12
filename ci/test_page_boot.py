"""v1.7.6: the language and the direction are settled before the first paint.

The pages used to ship `<html lang="ar" dir="rtl">` and translate themselves to
English after load, so an English dashboard painted Arabic for a moment and then
flipped. The fix is that the server writes the saved language and direction into
the first `<html>` tag and the page keeps its body hidden (`data-boot`) until the
text is in the right language, then reveals it.

This check fails when that contract breaks:
  - a shipped page loses `data-boot` from its `<html>` tag or loses the CSS rule
    that hides the body while it is set;
  - the page stops removing `data-boot` (the fallback and the reveal);
  - render_page stops writing lang/dir/data-theme/data-card from the settings;
  - the sidebar version label goes back to being Arabic in an English page, the
    one string that used to arrive after /api/state and flash on its own.

usage: python ci/test_page_boot.py
"""
import io
import os
import re
import sys
import tempfile
import threading

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WEB = os.path.join(ROOT, "web")

AR = re.compile(r"[\u0600-\u06FF]")
HTML_TAG = re.compile(r"<html\b[^>]*>", re.I)

failures = []


def check(ok, what):
    if ok:
        print("  ok   %s" % what)
    else:
        print("  FAIL %s" % what)
        failures.append(what)


def read(name):
    with io.open(os.path.join(WEB, name), encoding="utf-8") as fh:
        return fh.read()


def shipped_page(name):
    print("shipped page: %s" % name)
    text = read(name)
    tag = HTML_TAG.search(text)
    check(tag is not None, "%s starts with an <html> tag" % name)
    tag = tag.group(0) if tag else ""
    check('data-boot="1"' in tag, "%s ships with data-boot on <html>" % name)
    check(re.search(r'html\[data-boot\]\s*body\s*\{[^}]*visibility\s*:\s*hidden', text) is not None,
          "%s hides the body while data-boot is set" % name)
    check(text.count('removeAttribute("data-boot")') >= 2,
          "%s removes data-boot in the reveal and in the fallback" % name)


class FakeStore(object):
    """The settings store the page reads: a dict behind a lock."""

    def __init__(self, settings):
        self.settings = dict(settings)
        self.lock = threading.RLock()


def render_pages():
    # app.py builds its data folder at import time; keep that in a temp dir.
    os.environ["LANMONITORING_DATA_DIR"] = tempfile.mkdtemp(prefix="lm-boot-")
    sys.path.insert(0, ROOT)
    import app

    print("render_page: English settings")
    app.STORE = FakeStore({"lang": "en", "theme": "light", "card_size": "lg"})
    index = app.render_page("index.html").decode("utf-8")
    tag = HTML_TAG.search(index).group(0)
    check('lang="en"' in tag, "index: lang is en")
    check('dir="ltr"' in tag, "index: dir is ltr")
    check('data-theme="light"' in tag, "index: theme comes from the settings")
    check('data-card="lg"' in tag, "index: card size comes from the settings")
    check('data-boot="1"' in tag, "index: still hidden until the text is ready")
    label = re.search(r'id="updLabel"[^>]*>([^<]*)<', index)
    check(label is not None and not AR.search(label.group(1)),
          "index: the sidebar version label ships English (was %r)" % (label.group(1) if label else None))
    check(label is not None and app.APP_VERSION in label.group(1),
          "index: the sidebar version label carries the version")

    print("render_page: Arabic settings")
    app.STORE = FakeStore({"lang": "ar", "theme": "dark", "card_size": "sm"})
    index_ar = app.render_page("index.html").decode("utf-8")
    tag = HTML_TAG.search(index_ar).group(0)
    check('lang="ar"' in tag, "index: lang is ar")
    check('dir="rtl"' in tag, "index: dir is rtl")
    check('data-theme="dark"' in tag, "index: theme follows the settings")
    label = re.search(r'id="updLabel"[^>]*>([^<]*)<', index_ar)
    check(label is not None and AR.search(label.group(1)),
          "index: the sidebar version label ships Arabic")

    print("render_page: login page")
    login = app.render_page("login.html", with_card=False).decode("utf-8")
    tag = HTML_TAG.search(login).group(0)
    check('lang="en"' in tag or 'lang="ar"' in tag, "login: lang is written from the settings")
    check("data-card" not in tag, "login: no card size on a page without cards")
    check('data-boot="1"' in tag, "login: still hidden until the text is ready")


def main():
    shipped_page("index.html")
    shipped_page("login.html")
    render_pages()
    print()
    if failures:
        print("FAIL %d check(s) failed" % len(failures))
        return 1
    print("OK the pages are settled before the first paint")
    return 0


if __name__ == "__main__":
    sys.exit(main())
