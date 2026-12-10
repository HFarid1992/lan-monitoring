"""v1.6.6: أيام الأسبوع — الإعداد بيتنفذ على اليوم اللي المستخدم اختاره، مش على اليوم اللي قبله.

Run in the build job: python ci/test_weekdays.py

What it proves:
  * الرقم اللي بيتحفظ (auto_backup_dow) هو weekday() بتاع بايثون: الاثنين 0 … الأحد 6.
  * لكل قيمة من السبع: auto_backup_next_at بيرجّع نفس اليوم، وauto_backup_due بيبقى
    مستحق في اليوم ده بس، وبعد الساعة المختارة.
  * الجدول اللي في الصفحة (WEEKDAYS في web/index.html) فيه نفس السبعة بنفس الأرقام،
    فالواجهة والجدولة ما يقدروش يختلفوا من غير ما الاختبار ده يفشل.
"""
import datetime
import importlib.util
import os
import re
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "app.py")
PAGE = os.path.join(ROOT, "web", "index.html")
FAILS = []

AR = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
EN = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def check(ok, label):
    print(("PASS  " if ok else "FAIL  ") + label)
    if not ok:
        FAILS.append(label)


spec = importlib.util.spec_from_file_location("lanmon_app_weekdays", APP)
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)

# 2026-12-07 هو يوم اثنين
monday = datetime.datetime(2026, 12, 7, 12, 0, 0)
check(monday.weekday() == 0, "the test anchor is a Monday (2026-12-07)")

for dow in range(7):
    day = monday + datetime.timedelta(days=dow)
    check(day.weekday() == dow, "%s is weekday %d" % (EN[dow], dow))
    settings = {"auto_backup": True, "auto_backup_dow": dow, "auto_backup_time": "09:00"}
    # من بداية الأسبوع نفسه: أقرب مرة لازم تكون نفس اليوم
    start = monday - datetime.timedelta(days=3)
    nxt = app.auto_backup_next_at(settings, start)
    check(nxt.weekday() == dow, "picking %s (%d) schedules a %s (%s)" % (AR[dow], dow, EN[dow], nxt.strftime("%Y-%m-%d %H:%M")))
    check(nxt.hour == 9 and nxt.minute == 0, "picking %s keeps the 09:00 time" % AR[dow])
    # يوم تاني: مينفعش يبقى مستحق
    other = monday + datetime.timedelta(days=(dow + 1) % 7)
    check(app.auto_backup_due(settings, {}, other.replace(hour=10)) is False,
          "picking %s does not fire on %s" % (AR[dow], EN[(dow + 1) % 7]))
    # نفس اليوم قبل الساعة: مش مستحق، وبعدها: مستحق
    check(app.auto_backup_due(settings, {}, day.replace(hour=8, minute=59)) is False,
          "picking %s does not fire at 08:59" % AR[dow])
    check(app.auto_backup_due(settings, {}, day.replace(hour=9, minute=0)) is True,
          "picking %s fires at 09:00" % AR[dow])
    check(app.auto_backup_due(settings, {"last_run": day.date().isoformat()}, day.replace(hour=10)) is False,
          "picking %s does not fire twice in the same day" % AR[dow])

# الجدول اللي في الصفحة لازم يطابق
page = open(PAGE, encoding="utf-8").read()
block = re.search(r"var WEEKDAYS = \[(.*?)\];", page, re.S)
check(block is not None, "the page carries the weekday table")
if block:
    rows = re.findall(r'\[\s*(\d+)\s*,\s*"([^"]+)"\s*,\s*"([^"]+)"\s*\]', block.group(1))
    check(len(rows) == 7, "the page table has seven rows (%d)" % len(rows))
    for i, (num, ar, en) in enumerate(rows):
        check(int(num) == i, "page row %d carries value %s" % (i, num))
        check(ar == AR[i], "page row %d carries the full Arabic name %s" % (i, AR[i]))
        check(en == EN[i], "page row %d carries the English name %s" % (i, EN[i]))
    check(re.search(r'<select id="sAutoBackupDow">\s*<option', page) is None,
          "the day select carries no hardcoded options any more")
    check("التلات" not in page and ">الأربع<" not in page,
          "the old abbreviated day names are gone from the page")

if FAILS:
    print("\n%d check(s) failed:" % len(FAILS))
    for item in FAILS:
        print("  - " + item)
    raise SystemExit(1)
print("\nv1.6.6 weekday checks passed")
