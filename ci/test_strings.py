"""v1.7.2: every user-visible string in the web UI has an English form.

The DOM walk in ci/ui_audit.py only sees what is rendered. Native confirm(),
alert() and prompt() dialogs never enter the DOM, and a string handed to
textContent or toast() before the translation pass is easy to miss. This check
reads the shipped page and fails when any of those places is given a bare Arabic
literal instead of L("عربي", "English").

usage: python ci/test_strings.py [path to index.html]
"""
import io
import os
import re
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

AR = r"[\u0600-\u06FF]"

# كل مكان بيوصل فيه نص للمستخدم مباشرة. اللي جوه L("عربي", "English") مش بيتحسب،
# لأن اللي بعد القوس بيبقى L مش علامة اقتباس.
# v1.7.6: نفس الأماكن، بس للإنجليزي. بعد ما القاموس بقى ملف واحد، أي نص إنجليزي
# حرفي في مكان بيوصل للشاشة معناه نص مالوش شكل عربي — وده اللي المستخدم شافه في
# بلوك الخلاصة.
LATIN = r"[A-Za-z]{3,}"
SINKS_LATIN = [
    ("native dialog (confirm/alert/prompt)",
     re.compile(r"\b(?:confirm|alert|prompt)\s*\(\s*[\"']([^\"']*" + LATIN + r"[^\"']*)[\"']")),
    ("toast", re.compile(r"\btoast\(\s*[\"']([^\"']*" + LATIN + r"[^\"']*)[\"']")),
    ("textContent/innerHTML",
     re.compile(r"\.(?:textContent|innerText|innerHTML)\s*=\s*[\"']([^\"']*" + LATIN + r"[^\"']*)[\"']")),
    ("title/placeholder", re.compile(r"\.(?:title|placeholder)\s*=\s*[\"']([^\"']*" + LATIN + r"[^\"']*)[\"']")),
    ("document.title", re.compile(r"document\.title\s*=\s*[\"']([^\"']*" + LATIN + r"[^\"']*)[\"']")),
]

SINKS = [
    ("native dialog (confirm/alert/prompt)",
     re.compile(r"\b(?:confirm|alert|prompt)\s*\(\s*[\"']([^\"']*" + AR + r"[^\"']*)")),
    ("toast", re.compile(r"\btoast\(\s*[\"']([^\"']*" + AR + r"[^\"']*)")),
    ("textContent/innerHTML",
     re.compile(r"\.(?:textContent|innerText|innerHTML)\s*=\s*[\"']([^\"']*" + AR + r"[^\"']*)")),
    ("title/placeholder", re.compile(r"\.(?:title|placeholder)\s*=\s*[\"']([^\"']*" + AR + r"[^\"']*)")),
    ("document.title", re.compile(r"document\.title\s*=\s*[\"']([^\"']*" + AR + r"[^\"']*)")),
]


# ---------------------------------------------------------------------------
# v1.7.4: every Arabic literal in the page script must have an English form.
#
# The sink checks above only look at a few call shapes. This pass tokenizes the
# script (strings, template literals, regex literals, comments) and then asks,
# for every Arabic string literal:
#   - is it inside L("عربي", "English")?      -> has an English form
#   - is it the key of an I18N entry?          -> it is the translation table
#   - is its line marked // i18n-data?         -> a bilingual data table
#   - otherwise                                -> Arabic would show in English
# The last group is what produced "21 واجهة — دوس على الصف اللي عايزه" next to
# the SNMP button in an English dashboard: the number was glued on in front of a
# table key, so no lookup could match it.
# ---------------------------------------------------------------------------

AR_RE = re.compile(AR)


def _tokens(text):
    """(start, end, kind) for every string, template, regex literal and comment."""
    n = len(text)
    i = 0
    prev = ""
    while i < n:
        ch = text[i]
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            j = text.find("\n", i)
            j = n if j < 0 else j
            yield (i, j, "comment")
            i = j
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            yield (i, j, "comment")
            i = j
            continue
        if ch in "'\"":
            q = ch
            j = i + 1
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == q or text[j] == "\n":
                    break
                j += 1
            yield (i, j + 1, "str")
            prev = q
            i = j + 1
            continue
        if ch == "`":
            j = i + 1
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == "`":
                    break
                j += 1
            yield (i, j + 1, "tmpl")
            prev = "`"
            i = j + 1
            continue
        if ch == "/" and (prev in "(,=:[!&|?{};+-*%~^<>" or prev == ""):
            j = i + 1
            in_class = False
            while j < n:
                c = text[j]
                if c == "\\":
                    j += 2
                    continue
                if c == "[":
                    in_class = True
                elif c == "]":
                    in_class = False
                elif c == "/" and not in_class:
                    break
                elif c == "\n":
                    break
                j += 1
            yield (i, j + 1, "regex")
            prev = "/"
            i = j + 1
            continue
        if not ch.isspace():
            prev = ch
        i += 1


def dictionary_keys(path):
    """مفاتيح القاموس المشترك (web/i18n.js) — بقى هو المصدر بعد v1.7.6."""
    try:
        body = io.open(path, encoding="utf-8").read()
    except OSError:
        return set()
    return {m.group(2) for m in
            re.finditer(r"""(["'])([^"'\n]*""" + AR + r"""[^"'\n]*)\1\s*:""", body)}


def bare_arabic(html, extra_keys=None):
    """Arabic string literals in a page script with no English form."""
    n = len(html)
    toks = list(_tokens(html))
    at = {}
    for t in toks:
        at[t[0]] = t
    lines = html.split("\n")

    def line_of(off):
        return html.count("\n", 0, off) + 1

    def paren_end(start):
        depth = 0
        i = start
        while i < n:
            t = at.get(i)
            if t and t[2] in ("str", "tmpl", "regex", "comment"):
                i = t[1]
                continue
            if html[i] == "(":
                depth += 1
            elif html[i] == ")":
                depth -= 1
                if depth == 0:
                    return i
            i += 1
        return n

    blank = list(html)
    for a, b, kind in toks:
        if kind == "comment":
            for k in range(a, b):
                if blank[k] != "\n":
                    blank[k] = " "
    text = "".join(blank)

    l_spans = []
    for m in re.finditer(r"(?<![\w.$])L\s*\(", text):
        l_spans.append((m.end(), paren_end(m.end() - 1)))

    map_keys = set(extra_keys or ())
    for m in re.finditer(r"""(["'])([^"'\n]*""" + AR + r"""[^"'\n]*)\1\s*:""", text):
        map_keys.add(m.group(2))

    script_spans = [(m.start(1), m.end(1)) for m in
                    re.finditer(r"<script(?![^>]*src=)[^>]*>(.*?)</script>", html, re.S)]

    def inside(off, spans):
        return any(a <= off < b for a, b in spans)

    # صفحة بتترجم بالاستبدال جوه النص (login) بتعرف تترجم مفتاح ملزوق بـ+
    substring_pass = "out.split(keys[i]).join(" in html

    def enclosing_function(off):
        """start of the function the literal sits in, approximated"""
        best = 0
        for m in re.finditer(r"\n  function \w+\s*\(", text[:off]):
            best = m.start()
        return best

    def explicit_branch(off):
        """the literal is in a hand written if(LANG === "en") / else branch"""
        return re.search(r"""LANG\s*===?\s*["']en["']""", text[enclosing_function(off):off]) is not None

    out = []
    for a, b, kind in toks:
        if kind not in ("str", "tmpl"):
            continue
        if not inside(a, script_spans):
            continue
        body = html[a + 1:b - 1]
        if not AR_RE.search(body):
            continue
        if inside(a, l_spans):
            continue
        if re.match(r"\s*:", html[b:b + 4]):
            continue
        if body in map_keys or body.strip() in map_keys:
            # مفتاح في الجدول بيفلح بس لو النص كله هو المفتاح. لو حاجة اتلزقت
            # قدامه أو وراه بـ+، النص اللي بيوصل للـDOM مش هيلاقي مدخل في الجدول
            # — إلا لو الصفحة بتترجم بالاستبدال جوه النص، أو الفرع ده مكتوب
            # بالإيد بلغتين if(LANG === "en").
            before = html[:a].rstrip()[-1:]
            after = html[b:].lstrip()[:1]
            if before != "+" and after != "+":
                continue
            if substring_pass or explicit_branch(a):
                continue
        elif explicit_branch(a):
            continue
        line = line_of(a)
        if "i18n-data" in lines[line - 1]:
            continue
        out.append({"line": line, "text": body.strip()[:90],
                    "line_text": lines[line - 1].strip()[:120]})
    return out


FAILS = []


def check(ok, label):
    print(("PASS  " if ok else "FAIL  ") + label)
    if not ok:
        FAILS.append(label)


def markup_keys(path):
    """مفاتيح LM_AR_EN بس — اللي translateDom بيقرا منه."""
    try:
        src = io.open(path, encoding="utf-8").read()
    except OSError:
        return set()
    start = src.find("var LM_AR_EN = {")
    if start < 0:
        return set()
    end = src.find("\n};", start)
    block = src[start:end if end > 0 else len(src)]
    return set(re.findall(r'^\s*"((?:[^"\\]|\\.)*)"\s*:', block, re.M))


def markup_arabic(html, keys):
    """نصوص عربية ظاهرة في الماركب (مش جوه سكربت) ومالهاش مدخل في القاموس.

    v1.8.1: عناوين الجدول زي <th>اليوزر</th> كانت بتعدي من غير فحص، لأن الفحص
    القديم كان بيمشي على السكربت بس. النتيجة إن الواجهة الإنجليزية طلعت فيها
    عناوين عربي.
    """
    keys = set(keys or ())
    body = re.sub(r"<script(?![^>]*src=)[^>]*>.*?</script>", " ", html, flags=re.S | re.I)
    body = re.sub(r"<style.*?</style>", " ", body, flags=re.S | re.I)
    body = re.sub(r"<!--.*?-->", " ", body, flags=re.S)
    found = []
    for m in re.finditer(r">([^<>]+)<", body):
        text = " ".join(m.group(1).split())
        if not text or not AR_RE.search(text):
            continue
        if text in keys:
            continue
        found.append(text[:60])
    for m in re.finditer(r'\b(?:title|placeholder|aria-label|alt)\s*=\s*"([^"]*)"', body):
        text = " ".join(m.group(1).split())
        if text and AR_RE.search(text) and text not in keys:
            found.append(text[:60])
    return sorted(set(found))


# v1.9.5: ولا كلمة إنجليزي في ماركب الواجهة العربي.
#
# رأس قسم «Backup» في القايمة الجانبية عدّى كل الفحوص: test_strings بيدوّر على
# نص عربي مالوش ترجمة، وui_audit كان بيعدّي الكلمة لأنها كانت في قايمة الكلمات
# المحايدة. النتيجة إن المستخدم شاف رأس قسم إنجليزي وسط واجهة عربي. الفحص ده
# بيمشي على نص الماركب الساكن في الاتجاه التاني: أي كلمة لاتينية مش بيانات
# (اسم ملف، مسار، إصدار، رقم، أو كلمة محايدة زي SNMP) بتبقى غلط.
LATIN_OK = {
    "Lan Monitoring", "EN", "logs/", "lanmonitoring.log", "public",
    "Lan", "Monitoring", "EVAS", "logo",
}
# كلمة إنجليزي جوه جملة عربي (Gateway، Windows، Chat ID) مش تسمية سايبة —
# الجملة نفسها مترجمة بالكامل. اللي بيهمنا: نص لاتيني لوحده من غير أي عربي.
LATIN_SKIP_TAGS = {"CODE", "PRE", "KBD", "SAMP", "SCRIPT", "STYLE"}
LATIN_WORD = re.compile(r"[A-Za-z]{2,}")


def markup_latin(html, neutral):
    """نصوص لاتينية ظاهرة في الماركب ومش بيانات — يعني تسمية مش مترجمة."""
    neutral = set(neutral or ())
    body = re.sub(r"<script(?![^>]*src=)[^>]*>.*?</script>", " ", html, flags=re.S | re.I)
    body = re.sub(r"<style.*?</style>", " ", body, flags=re.S | re.I)
    body = re.sub(r"<!--.*?-->", " ", body, flags=re.S)
    found = []
    for m in re.finditer(r"<([a-zA-Z][\w-]*)([^>]*)>([^<>]+)</\1>", body):
        tag, attrs, text = m.group(1), m.group(2), " ".join(m.group(3).split())
        if not text or "data-nt" in attrs:
            continue
        if tag.upper() in LATIN_SKIP_TAGS or AR_RE.search(text):
            continue
        if text in LATIN_OK or not LATIN_WORD.search(text):
            continue
        if re.search(r"[\d/\\]|:\/\/|\.\w", text):
            continue
        words = [w for w in LATIN_WORD.findall(text) if w not in neutral]
        if words:
            found.append(text[:60])
    for m in re.finditer(r'<([a-zA-Z][\w-]*)([^>]*)>', body):
        attrs = m.group(2)
        if "data-nt" in attrs:
            continue
        for am in re.finditer(r'(?:title|placeholder|aria-label|alt)\s*=\s*"([^"]*)"', attrs):
            text = " ".join(am.group(1).split())
            if not text or AR_RE.search(text) or text in LATIN_OK or not LATIN_WORD.search(text):
                continue
            if re.search(r"[\d/\\]|:\/\/|\.\w", text):
                continue
            words = [w for w in LATIN_WORD.findall(text) if w not in neutral]
            if words:
                found.append(text[:60])
    return sorted(set(found))


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "web/index.html"
    html = io.open(path, encoding="utf-8").read()
    scripts = re.findall(r"<script(?![^>]*src=)[^>]*>(.*?)</script>", html, re.S)
    check(len(scripts) >= 1, "the page has its script blocks (%d)" % len(scripts))

    total = 0
    for label, pattern in SINKS:
        hits = sorted({m.group(1).strip()[:80] for m in pattern.finditer(html)})
        total += len(hits)
        check(not hits, "every %s string goes through T() (%d bare%s)"
              % (label, len(hits), (": " + " | ".join(hits[:4])) if hits else ""))

    # ---- v1.7.6: ولا نص إنجليزي حرفي كمان (في الصفحتين)
    for page_name in ("index.html", "login.html"):
        page_path = os.path.join(os.path.dirname(path), page_name)
        try:
            body = io.open(page_path, encoding="utf-8").read()
        except OSError:
            continue
        for label, pattern in SINKS_LATIN:
            # نص عربي (اتحسب فوق) أو قطعة HTML (<div ...>) مش نص إنجليزي ظاهر
            hits = sorted({m.group(1).strip()[:80] for m in pattern.finditer(body)
                           if not re.search(AR, m.group(1)) and not m.group(1).lstrip().startswith("<")})
            total += len(hits)
            check(not hits, "%s: every %s string goes through T() (%d bare%s)"
                  % (page_name, label, len(hits), (": " + " | ".join(hits[:4])) if hits else ""))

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

    # ---- v1.7.4: كل نص عربي في الكود لازم يكون له مقابل إنجليزي ----
    pages = [path]
    if os.path.basename(path) == "index.html":
        pages.append(os.path.join(os.path.dirname(path), "login.html"))
    for page in pages:
        try:
            body = io.open(page, encoding="utf-8").read()
        except OSError:
            continue
        shared = dictionary_keys(os.path.join(os.path.dirname(page), "i18n.js"))
        bare = bare_arabic(body, shared)
        total += len(bare)
        check(not bare, "every Arabic literal in %s has an English form (%d bare%s)"
              % (page, len(bare),
                 (": " + " | ".join("%d %s" % (b["line"], b["text"]) for b in bare[:5])) if bare else ""))

    # ---- v1.8.1: نص عربي ظاهر في الماركب نفسه (مش جوه سكربت) لازم يبقى في القاموس
    for page in pages:
        try:
            body = io.open(page, encoding="utf-8").read()
        except OSError:
            continue
        # نصوص الماركب بتترجم من LM_AR_EN بس (translateDom)، فالمفتاح لازم يكون
        # فيه — مش في LM_T.
        shared = markup_keys(os.path.join(os.path.dirname(page), "i18n.js"))
        bare = markup_arabic(body, shared)
        total += len(bare)
        check(not bare, "every Arabic text in the markup of %s has an English form (%d bare%s)"
              % (page, len(bare), (": " + " | ".join(bare[:6])) if bare else ""))

    # ---- v1.9.5: ولا تسمية إنجليزي سايبة في الماركب العربي
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from ui_audit import NEUTRAL_WORDS
    except Exception:
        NEUTRAL_WORDS = []
    for page in pages:
        try:
            body = io.open(page, encoding="utf-8").read()
        except OSError:
            continue
        latin = markup_latin(body, NEUTRAL_WORDS)
        total += len(latin)
        check(not latin, "no Latin label is left in the markup of %s (%d%s)"
              % (page, len(latin), (": " + " | ".join(latin[:6])) if latin else ""))

    if FAILS:
        print("\n%d check(s) failed" % len(FAILS))
        return 1
    print("\nstring coverage checks passed (%d bare strings)" % total)
    return 0


if __name__ == "__main__":
    sys.exit(main())
