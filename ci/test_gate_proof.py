"""v1.7.6: the string gate actually fails when a stray string appears.

A gate nobody has seen fail is a gate nobody can trust. This check copies the
shipped pages to a temp folder, plants one deliberate string in each direction,
and requires ci/test_strings.py to reject the copy. The clean copy must pass, so
a broken checker (one that fails everything) is caught too.

usage: python ci/test_gate_proof.py
"""
import io
import os
import shutil
import subprocess
import sys
import tempfile

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CHECKER = os.path.join(HERE, "test_strings.py")

FAILS = []


def check(ok, label):
    print(("PASS  " if ok else "FAIL  ") + label)
    if not ok:
        FAILS.append(label)


def run_checker(page):
    done = subprocess.run([sys.executable, CHECKER, page],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return done.returncode, done.stdout.decode("utf-8", "replace")


def plant(page, line):
    text = io.open(page, encoding="utf-8").read()
    marker = "</body>"
    assert marker in text
    text = text.replace(marker, "<script>\n%s\n</script>\n%s" % (line, marker), 1)
    io.open(page, "w", encoding="utf-8", newline="").write(text)


def main():
    work = tempfile.mkdtemp(prefix="lm-gate-")
    try:
        web = os.path.join(work, "web")
        shutil.copytree(os.path.join(ROOT, "web"), web)
        page = os.path.join(web, "index.html")

        code, out = run_checker(page)
        check(code == 0, "the shipped pages pass the string check")

        # 1) نص إنجليزي متعمد في مكان بيوصل للشاشة
        plant(page, 'document.getElementById("repSumMeta").textContent = "deliberate english line";')
        code, out = run_checker(page)
        check(code != 0, "an English literal in a text sink fails the check")
        check("deliberate english line" in out, "the failure names the planted string")

        # 2) نرجع الصفحة الأصلية، وبعدها نص عربي مش في القاموس
        shutil.copyfile(os.path.join(ROOT, "web", "index.html"), page)
        plant(page, 'document.getElementById("repSumMeta").textContent = "سطر متعمد مش في القاموس";')
        code, out = run_checker(page)
        check(code != 0, "an Arabic literal with no English form fails the check")

        # 3) الصفحة الأصلية بترجع تعدي تاني
        shutil.copyfile(os.path.join(ROOT, "web", "index.html"), page)
        code, out = run_checker(page)
        check(code == 0, "the original page passes again")
    finally:
        shutil.rmtree(work, ignore_errors=True)

    print()
    if FAILS:
        print("FAIL %d check(s) failed" % len(FAILS))
        return 1
    print("OK the gate fails on a planted string and passes on the shipped pages")
    return 0


if __name__ == "__main__":
    sys.exit(main())
