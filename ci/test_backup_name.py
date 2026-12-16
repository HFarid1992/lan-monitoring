"""اسم ملف النسخة الاحتياطية: اسم الشركة من الإعدادات، وبلا حروف تمنع ويندوز.

Run in the build job: python ci/test_backup_name.py
"""
import importlib.util
import os
import re
import sys
import tempfile

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "app.py")
FAILS = []


def check(ok, label):
    print(("PASS  " if ok else "FAIL  ") + label)
    if not ok:
        FAILS.append(label)


def load_app(data_dir):
    os.environ["LANMONITORING_DATA_DIR"] = data_dir
    os.environ["LANMON_UPDATE_NO_STARTUP"] = "1"
    spec = importlib.util.spec_from_file_location("lanmon_app_backup_name", APP)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    work = tempfile.mkdtemp(prefix="backup-name-")
    data = os.path.join(work, "data")
    os.makedirs(data, exist_ok=True)
    app = load_app(data)
    app.STORE = app.Store(app.BASE_DIR, data)
    try:
        # ١) اسم الشركة من الإعدادات، والشكل المطلوب بالحرف
        app.STORE.settings["brand_name"] = "ExampleCo"
        plain = app.backup_export_name(False)
        enc = app.backup_export_name(True)
        check(re.match(r"^LanMonitoring-ExampleCo-backup-\d{4}-\d{2}-\d{2}-v%s-PLAIN\.json$" % re.escape(app.APP_VERSION), plain) is not None,
              "the plain export is LanMonitoring-ExampleCo-backup-<date>-v<version>-PLAIN.json (%s)" % plain)
        check(plain.endswith("-PLAIN.json"), "the plain export ends with -PLAIN.json")
        check(enc.endswith("-ENC.json"), "the encrypted export ends with -ENC.json (%s)" % enc)
        check(enc.startswith("LanMonitoring-ExampleCo-backup-"), "the encrypted export carries the company name too")

        # ٢) الإعداد فاضي: الشركة بتتشال بالكامل، مفيش شرطتين ورا بعض
        app.STORE.settings["brand_name"] = ""
        blank = app.backup_export_name(False)
        check("--" not in blank, "an empty company name leaves no double dash (%s)" % blank)
        check(re.match(r"^LanMonitoring-backup-\d{4}-\d{2}-\d{2}-v", blank) is not None,
              "an empty company name gives LanMonitoring-backup-<date>-v<version>")

        # ٣) الحروف اللي ويندوز ما بيقبلهاش بتتشال، والمسافات بتتلخّص
        app.STORE.settings["brand_name"] = '  ACME / Net : * ? " < > | \\ Corp.  '
        name = app.backup_export_name(False)
        body = name[len("LanMonitoring-"):name.index("-backup-")]
        check(not any(ch in body for ch in '\\/:*?"<>|'), "no character Windows refuses is left in the name (%r)" % body)
        check("  " not in body, "whitespace is collapsed (%r)" % body)
        check(not body.endswith(".") and not body.endswith(" "), "no dot or space at the end of the company part (%r)" % body)
        check(body.startswith("ACME") and "Corp" in body, "the letters that are allowed survive (%r)" % body)

        # ٤) الاسم الطويل بيتقصّر ومش بيطلع بحرف ممنوع
        app.STORE.settings["brand_name"] = "A" * 200
        long_name = app.backup_export_name(False)
        body = long_name[len("LanMonitoring-"):long_name.index("-backup-")]
        check(len(body) <= 60, "a very long company name is cut to 60 characters (%d)" % len(body))

        # ٥) العربي بيفضل زي ما هو
        app.STORE.settings["brand_name"] = "شركة إيفاس"
        ar_name = app.backup_export_name(False)
        check("شركة إيفاس" in ar_name, "an Arabic company name stays readable (%s)" % ar_name)
    finally:
        import shutil
        shutil.rmtree(work, ignore_errors=True)
    if FAILS:
        print("\n%d check(s) failed:" % len(FAILS))
        for item in FAILS:
            print("  - " + item)
        return 1
    print("\nall backup name checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
