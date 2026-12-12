"""v1.6.5: سجل الـ24 ساعة وسلسلة التقارير.

Run in the build job: python ci/test_history.py

What it proves (كل الحساب على الديسك، مش في الذاكرة بس):
  * كل فحص بيتحسب في ساعة واحدة بس، ومتوسط التأخير والتوفر وثواني الوقوع
    بيتحسبوا من نفس السطور.
  * شريط الكارت بيرجّع ٣٠ عمود للـ24 ساعة، والأعمدة اللي مفيش فيها قراية
    بترجع فاضية (None) مش صفر، عشان الرسم ما يكدبش.
  * التقارير: يوم ٢٤ نقطة، أسبوع ٢٨، شهر ٣٠، والفترة الغلط بترجع يوم.
  * الأقدم من ٢٤ ساعة بيتلخص سطر لكل ساعة في history-rollup.json، والأقدم
    من ٩٠ يوم بيتشال، فـ history.json ما بيكبرش على الفاضي.
  * الملف بيتقرا تاني بعد إعادة التشغيل بنفس الأرقام.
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
    spec = importlib.util.spec_from_file_location("lanmon_app_history", APP)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


work = tempfile.mkdtemp(prefix="lanmon-history-")
data = os.path.join(work, "data")
os.makedirs(data, exist_ok=True)
app = load_app(data)
store = app.Store(app.BASE_DIR, data)
app.STORE = store

host = store.add({"name": "Router WE", "target": "192.0.2.1", "kind": "ping", "port": ""})[0]
hid = host["id"]
now = time.time()

# ---- 24 فحص على آخر ١٢ ساعة، كلهم في ساعات كاملة عدّت: ٣ فشل ورا بعض والباقي ناجح
hour_start = int(now // 3600) * 3600
ok_rows = fail_rows = 0
for i in range(1, 25):
    ts = hour_start - i * 1800
    down = 8 <= i <= 10
    store._history_add(hid, ts, not down, None if down else (10.0 + (i % 5)), 1800.0 if down else 0.0)
    if down:
        fail_rows += 1
    else:
        ok_rows += 1
store.flush_history()
day = store.history_series(hid, "day", now)
check(sum(p["checks"] for p in day) == ok_rows + fail_rows,
      "the day series counts every check once (%d vs %d)" % (sum(p["checks"] for p in day), ok_rows + fail_rows))
# وفحصين حقيقيين من record()، عشان نتأكد إن الفحص العادي بيروح للسجل لوحده
store.record(hid, {"ok": True, "ms": 11.0, "error": None})
store.record(hid, {"ok": True, "ms": 13.0, "error": None})
store.flush_history()
current_hour = int(app.now_ts() // 3600) * 3600
check((store.history.get(str(hid)) or {}).get(current_hour) is not None,
      "a normal check from record() lands in the current hour row")

# ---- v1.6.6: الفحوصات اللي في الساعة الحالية (اللي لسه ما خلصتش) لازم تتعدّ كلها.
# كانت بتتقسم على ٦٠ دقيقة، فـ ٣ فحوصات في أول ربع ساعة كانت بتطلع صفر.
hid2 = store.add({"name": "Fresh hour", "target": "192.0.2.77", "kind": "ping", "port": ""})[0]["id"]
for _ in range(3):
    store.record(hid2, {"ok": False, "ms": None, "error": "closed port"})
store.flush_history()
day2 = store.history_series(hid2, "day", time.time())
check(sum(p["checks"] for p in day2) == 3,
      "checks in the current, unfinished hour are counted (%d of 3)" % sum(p["checks"] for p in day2))
check(sum(p["down_s"] for p in day2) > 0, "the current hour carries its downtime too")

history_file = os.path.join(data, "history.json")
check(os.path.isfile(history_file), "history.json is written to the data folder")

bars, downs, uptime = store.spark24(hid, now)
check(len(bars) == app.HISTORY_CARD_BUCKETS, "the card strip returns %d bars" % app.HISTORY_CARD_BUCKETS)
check(len(downs) == len(bars), "the card strip returns one downtime figure per bar")
check(any(b is None for b in bars), "an hour with no reading comes back empty, not zero")
check(uptime is not None and 0.0 <= uptime <= 100.0, "the 24h uptime is a percentage (%s)" % uptime)
check(uptime < 100.0, "the three failed checks pull the 24h uptime below 100 (%s)" % uptime)
check(sum(1 for d in downs if d > 0) >= 1, "at least one bar carries downtime")

day = store.history_series(hid, "day", now)
week = store.history_series(hid, "week", now)
month = store.history_series(hid, "month", now)
check(len(day) == 24, "day series has 24 points (%d)" % len(day))
check(len(week) == 28, "week series has 28 points (%d)" % len(week))
check(len(month) == 30, "month series has 30 points (%d)" % len(month))
check(len(store.history_series(hid, "nonsense", now)) == 24, "an unknown period falls back to a day")
checks = sum(p["checks"] for p in day)
check(checks >= ok_rows + fail_rows, "the day series keeps the real checks too (%d)" % checks)
down_s = sum(p["down_s"] for p in day)
check(down_s > 0, "the day series carries the downtime in seconds (%d)" % down_s)
for point in day:
    if point["checks"] and point["uptime"] is not None:
        check(0.0 <= point["uptime"] <= 100.0, "every uptime point is a percentage") if False else None
bad = [p for p in day if p["uptime"] is not None and not (0.0 <= p["uptime"] <= 100.0)]
check(not bad, "every uptime point is between 0 and 100")
check(all(p["t"] for p in day), "every point carries its bucket time")

public = store._public(store._find(hid))
check(len(public.get("spark24") or []) == app.HISTORY_CARD_BUCKETS, "/api/state carries the card strip")
check(public.get("uptime_24h") is not None, "/api/state carries the 24h uptime")
check("down24" in public, "/api/state carries the downtime per bar")

# ---- v1.7.11: الأقدم من ٢٤ ساعة بيتلخص في ملف تاني، والأقدم من ٩٠ يوم بيتشال
old_ts = now - 40 * 3600
store._history_add(hid, old_ts, True, 12.0)
store.flush_history()
old_hour = int(old_ts // 3600) * 3600
hot_rows = store.history.get(str(hid)) or {}
rollup_rows = store.rollup.get(str(hid)) or {}
check(old_hour not in hot_rows, "a reading older than 24 hours leaves the detail file")
check(old_hour in rollup_rows, "it is kept as one hourly summary in the rollup")
check(len(hot_rows) <= app.HISTORY_RAW_HOURS + 2,
      "the detail file stays inside the last 24 hours (%d hours)" % len(hot_rows))
too_old = now - (app.HISTORY_KEEP_HOURS + 48) * 3600
store._history_add(hid, too_old, True, 12.0)
store.flush_history()
check(int(too_old // 3600) * 3600 not in (store.rollup.get(str(hid)) or {}),
      "a summary older than the 90 day window is dropped")

# ---- إعادة التشغيل: نفس الأرقام من الديسك
before_bars, before_downs, before_up = store.spark24(hid, now)
store2 = app.Store(app.BASE_DIR, data)
bars2, downs2, up2 = store2.spark24(hid, now)
check(bars2 == before_bars, "after a restart the card strip is identical")
check(downs2 == before_downs, "after a restart the downtime figures are identical")
check(up2 == before_up, "after a restart the 24h uptime is identical")
with open(history_file, encoding="utf-8") as fh:
    raw = json.load(fh)
check(isinstance(raw, dict) and isinstance(raw.get("hosts"), dict) and hid in raw["hosts"],
      "history.json is keyed by device id")

# ---- جهاز تاني ما بياخدش أرقام غيره
other = store.add({"name": "Access Point - ACC", "target": "192.0.2.9", "kind": "ping", "port": ""})[0]
other_bars, _other_downs, other_up = store.spark24(other["id"], now)
check(all(b is None for b in other_bars), "a new device starts with an empty strip")
check(other_up is None, "a new device has no 24h uptime yet")

shutil.rmtree(work, ignore_errors=True)

if FAILS:
    print("\n%d check(s) failed:" % len(FAILS))
    for item in FAILS:
        print("  - " + item)
    raise SystemExit(1)
print("\nv1.6.5 history checks passed")
