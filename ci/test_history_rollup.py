"""v1.7.11: سجل 90 يوم — آخر 24 ساعة بتفاصيلها، والأقدم سطر لكل ساعة.

Run in the build job: python ci/test_history_rollup.py

What it proves (كل الحساب على الديسك، مش في الذاكرة بس):
  * آخر 24 ساعة بتفضل في history.json بتفاصيلها، وأي ساعة أقدم بتتنقل لسطر
    واحد في history-rollup.json — الساعة بتتحسب في ملف واحد بس.
  * ملف التلخيص بيتقرا تاني بعد إعادة التشغيل بنفس الأرقام.
  * تقارير الأسبوع والشهر والفترة المخصصة بتقرا من التلخيص، مش من التفاصيل.
  * ملف قديم من 1.7.10 فيه 32 يوم بيتنقل صح: اللي جوه 24 ساعة يفضل تفاصيل،
    والباقي يتلخص، ومفيش ساعة بتضيع.
  * مفيش تقليم تلقائي: سطر عمره سنين بيفضل موجود، والسقف الكبير ده حماية من
    تاريخ بايظ مش تقليم للمستخدم.
  * ملف التلخيص مبيتكتبش مع كل دورة، بس لما ساعة تقفل.
"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import time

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
    spec = importlib.util.spec_from_file_location("lanmon_app_rollup", APP)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def hours_of(store, host_id):
    hot = store.history.get(str(host_id)) or {}
    roll = store.rollup.get(str(host_id)) or {}
    return hot, roll


work = tempfile.mkdtemp(prefix="lanmon-rollup-")
data = os.path.join(work, "data")
os.makedirs(data, exist_ok=True)
app = load_app(data)
store = app.Store(app.BASE_DIR, data)
app.STORE = store

host = store.add({"name": "Router WE", "target": "192.0.2.1", "kind": "ping", "port": ""})[0]
hid = host["id"]
# v1.8.2: الساعة بتتثبت على نص اليوم. كانت بتاخد الوقت الحقيقي، فقرب نص الليل
# حدود اليوم في التقرير والسلسلة كانوا بيتزحزحوا والفحص يفشل من غير عيب في الكود.
now = int(app.now_ts() // 86400) * 86400 + 12 * 3600
hour_now = int(now // 3600) * 3600

check(app.HISTORY_RAW_HOURS == 24, "the detail window is 24 hours (%s)" % app.HISTORY_RAW_HOURS)
check(app.HISTORY_KEEP_HOURS >= 24 * 365 * 10,
      "the rollup has no practical age limit (%s hours)" % app.HISTORY_KEEP_HOURS)
check(app.INCIDENT_CAP >= 100000, "the incident log has no practical row limit (%s)" % app.INCIDENT_CAP)

# ---- 30 يوم من الفحوصات: ساعتين كل يوم، ساعة ناجحة وساعة فيها فشل
written = {}
for day in range(0, 30):
    for slot, down in ((3, False), (4, True)):
        ts = hour_now - day * 86400 - slot * 3600
        store._history_add(hid, ts, not down, None if down else 20.0, 600.0 if down else 0.0)
        written[int(ts // 3600) * 3600] = down
store.flush_history()

hot, roll = hours_of(store, hid)
check(all(key in written for key in hot), "every detail hour is an hour that was written")
check(all(key in written for key in roll), "every rollup hour is an hour that was written")
check(not (set(hot) & set(roll)), "no hour sits in both files")
check(len(hot) + len(roll) == len(written),
      "every written hour is still there (%d of %d)" % (len(hot) + len(roll), len(written)))
check(len(hot) <= app.HISTORY_RAW_HOURS + 2,
      "the detail file holds about a day (%d hours)" % len(hot))
check(min(roll) < hour_now - 86400, "the rollup holds the hours older than a day")
check(all(row[1] == 1 or row[0] == 1 for row in roll.values()), "a rollup row is one hourly summary")

hot_file = os.path.join(data, "history.json")
roll_file = os.path.join(data, "history-rollup.json")
check(os.path.isfile(hot_file) and os.path.isfile(roll_file), "both history files are on disk")
with open(hot_file, encoding="utf-8") as fh:
    raw_hot = json.load(fh)
with open(roll_file, encoding="utf-8") as fh:
    raw_roll = json.load(fh)
check(len(raw_hot.get("hosts", {}).get(hid, {})) == len(hot), "history.json holds exactly the detail hours")
check(len(raw_roll.get("hosts", {}).get(hid, {})) == len(roll), "history-rollup.json holds exactly the summaries")

# ---- التقارير: الأسبوع والشهر بيقروا من التلخيص
week = store.history_series(hid, "week", now)
month = store.history_series(hid, "month", now)
check(len(week) == 28, "the week series has 28 points (%d)" % len(week))
check(len(month) == 30, "the month series has 30 points (%d)" % len(month))
week_checks = sum(point["checks"] for point in week)
month_checks = sum(point["checks"] for point in month)
check(week_checks > 0, "the week series has real checks behind it (%d)" % week_checks)
check(month_checks > week_checks,
      "the month series reaches further back than the week (%d vs %d)" % (month_checks, week_checks))
check(any(point["uptime"] is not None for point in week),
      "the week series has uptime points from the rollup")
check(any(point["down_s"] > 0 for point in week), "the week series carries downtime from the rollup")

payload = store.reports_payload(hid, "week", now=now)
series = payload.get("series") or []
check((payload.get("range") or {}).get("bucket_s") == 86400,
      "a week report is bucketed by day (%s)" % (payload.get("range") or {}).get("bucket_s"))
check(len(series) == 7, "the reports payload returns seven daily buckets (%d)" % len(series))
check(sum(point.get("checks") or 0 for point in series) == week_checks,
      "the reports payload reads the same rolled up checks as the series")
device_row = next((row for row in payload.get("devices") or [] if row.get("id") == hid), None)
check(device_row is not None, "the reports payload has a row for the device")
check((device_row or {}).get("max_ms") is not None,
      "the max latency in a week report still comes out of the rollup rows")

# ---- التقارير لفترة مخصصة أطول من يوم
start_day = time.strftime("%Y-%m-%d", time.localtime(now - 20 * 86400))
end_day = time.strftime("%Y-%m-%d", time.localtime(now))
custom = store.reports_payload(hid, "custom", start_day, end_day)
custom_checks = sum(point.get("checks") or 0 for point in (custom.get("series") or []))
check(custom_checks > 0, "a custom period longer than a day has data behind it (%d checks)" % custom_checks)
check(custom.get("period") == "custom", "the custom period is reported as custom (%s)" % custom.get("period"))

# ---- ملف التلخيص مبيتكتبش مع كل دورة
before = os.stat(roll_file).st_mtime_ns
store._history_add(hid, app.now_ts(), True, 15.0)
store.flush_history()
check(os.stat(roll_file).st_mtime_ns == before,
      "the rollup file is not rewritten when only the current hour changed")
store._history_add(hid, app.now_ts() - 30 * 3600, True, 16.0)
store.flush_history()
check(os.stat(roll_file).st_mtime_ns != before,
      "the rollup file is rewritten when an hour moves into it")
check(int((app.now_ts() - 30 * 3600) // 3600) * 3600 in (store.rollup.get(hid) or {}),
      "the moved hour is in the rollup")

# ---- إعادة التشغيل: نفس الأرقام من الديسك
before_series = store.history_series(hid, "week", now)
store2 = app.Store(app.BASE_DIR, data)
after_series = store2.history_series(hid, "week", now)
check(after_series == before_series, "after a restart the week series is identical")
check(store2.rollup.get(hid), "after a restart the rollup is loaded")

# ---- ملف قديم من 1.7.10: 32 يوم كلهم تفاصيل في history.json
old_data = os.path.join(work, "old")
os.makedirs(old_data, exist_ok=True)
legacy = {}
for day in range(0, 32):
    for slot in (2, 5):
        ts = hour_now - day * 86400 - slot * 3600
        legacy[str(int(ts // 3600) * 3600)] = [2, 0, 30.0, 2, 0.0, 40.0]
with open(os.path.join(old_data, "history.json"), "w", encoding="utf-8") as fh:
    json.dump({"version": 1, "hosts": {"h-old": legacy}}, fh)
old_app = load_app(old_data)
old_store = old_app.Store(old_app.BASE_DIR, old_data)
old_hot, old_roll = hours_of(old_store, "h-old")
check(len(old_hot) + len(old_roll) == len(legacy),
      "an upgrade from 1.7.10 keeps every stored hour (%d of %d)"
      % (len(old_hot) + len(old_roll), len(legacy)))
check(len(old_hot) <= old_app.HISTORY_RAW_HOURS + 2,
      "the upgraded detail file keeps only the last day (%d hours)" % len(old_hot))
check(len(old_roll) == len(legacy) - len(old_hot), "the rest went into the rollup")
check(os.path.isfile(os.path.join(old_data, "history-rollup.json")),
      "the upgrade writes the rollup file straight away")
with open(os.path.join(old_data, "history.json"), encoding="utf-8") as fh:
    rewritten = json.load(fh)
check(len(rewritten.get("hosts", {}).get("h-old", {})) == len(old_hot),
      "the upgraded detail file is rewritten without the old hours")
old_week = old_store.history_series("h-old", "week", now)
check(sum(point["checks"] for point in old_week) > 0, "the upgraded install has a week report")

# ---- مفيش تقليم تلقائي: سطر عمره 5 سنين بيفضل، والسطر البايظ جدًا بيتشال
old_row = hour_now - 5 * 365 * 24 * 3600
old_store.rollup.setdefault("h-old", {})[old_row] = [1, 0, 10.0, 1, 0.0, 10.0]
old_store._fold_hot()
check(old_row in (old_store.rollup.get("h-old") or {}),
      "an old summary is kept, nothing is pruned on its own")
broken = hour_now - (old_app.HISTORY_KEEP_HOURS + 24) * 3600
old_store.rollup.setdefault("h-old", {})[broken] = [1, 0, 10.0, 1, 0.0, 10.0]
old_store._fold_hot()
check(broken not in (old_store.rollup.get("h-old") or {}),
      "only a timestamp past the safety ceiling is dropped")

shutil.rmtree(work, ignore_errors=True)

if FAILS:
    print("\n%d check(s) failed:" % len(FAILS))
    for item in FAILS:
        print("  - " + item)
    raise SystemExit(1)
print("\nv1.7.11-1.8.0 history checks passed (no pruning)")
