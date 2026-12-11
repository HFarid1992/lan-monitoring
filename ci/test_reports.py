"""v1.7.5: تقرير الفترة — كل الأجهزة أو جهاز واحد، وفترة جاهزة أو من تاريخ لتاريخ.

Run in the build job: python ci/test_reports.py

What it proves:
  * المؤشرات بتتحسب من سطور الساعات نفسها: التوفر، وقت الوقوع، متوسط التأخير.
  * «مخصص» بيقبل يوم واحد بالظبط (من = لـ)، والفترة اللي أكتر من يوم بتتقسّم صح.
  * فلتر الجهاز بيرجّع جهاز واحد بس، ومجموع كل الأجهزة بيساوي مجموع صفوفها.
  * أقصى تأخير في الفترة بيتحفظ في سطر الساعة وبيتقري صح.
  * الانقطاعات بتتحسب للجهاز وللساعة اللي حصلت فيها.
  * الخطوط وأحداثها في نفس الفترة، ومدة كل وقعة من الحدث اللي قفلها.
  * تاريخ غلط أو فاضي بيرجع فترة اليوم بدل ما يوقع.
"""
import importlib.util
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
    spec = importlib.util.spec_from_file_location("lanmon_app_reports", APP)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def day_start(ts):
    return int(time.mktime(time.strptime(time.strftime("%Y-%m-%d", time.localtime(ts)), "%Y-%m-%d")))


work = tempfile.mkdtemp(prefix="lanmon-reports-")
data = os.path.join(work, "data")
os.makedirs(data, exist_ok=True)
app = load_app(data)
store = app.Store(app.BASE_DIR, data)
app.STORE = store

now = time.time()
target = day_start(now - 3 * 86400)          # يوم كامل عدّى، بعيد عن الساعة الحالية
target_date = time.strftime("%Y-%m-%d", time.localtime(target))
day_a = store.add({"name": "Router WE", "target": "192.0.2.1", "kind": "ping", "port": ""})[0]
day_b = store.add({"name": "Router Vodafone", "target": "192.0.2.2", "kind": "ping", "port": ""})[0]

# جهاز أ: ساعة ١٠ فيها ٤ نجاح (أقصى ٤٠)، ساعة ١١ فيها ٣ نجاح + فشل واحد (٦٠٠ ثانية وقوع)
for ms in (10.0, 20.0, 30.0, 40.0):
    store._history_add(day_a["id"], target + 10 * 3600 + 60, True, ms)
for ms in (50.0, 60.0, 70.0):
    store._history_add(day_a["id"], target + 11 * 3600 + 60, True, ms)
store._history_add(day_a["id"], target + 11 * 3600 + 120, False, None, 600.0)

# جهاز ب: ساعة ١٠ فيها نجاحين (أقصى ٢٠٠)، ساعة ١١ نجاح واحد — جهاز نضيف من غير وقوع
store._history_add(day_b["id"], target + 10 * 3600 + 60, True, 100.0)
store._history_add(day_b["id"], target + 10 * 3600 + 120, True, 200.0)
store._history_add(day_b["id"], target + 11 * 3600 + 60, True, 300.0)
store.flush_history()

# حادثة واحدة على الجهاز أ الساعة ١٠ ونص
store.incidents.append({"id": "inc-1", "host_id": day_a["id"], "started_at": target + 10 * 3600 + 1800,
                        "ended_at": target + 11 * 3600 + 1800})

# خط واحد واقع ١٠ دقايق جوه اليوم ده
store.wan["lines"] = [{
    "id": "line-1", "name": "VDSL We Was HQ", "ifname": "wan1", "net_effective": "up",
    "rx_mbps": 312.5, "tx_mbps": 96.0, "err_pct": 0.12, "in_errors": 14, "out_errors": 2,
}]
store.wan["events"] = [
    {"line_id": "line-1", "line": "VDSL We Was HQ", "at": target + 9 * 3600, "kind": "down", "source": "snmp"},
    {"line_id": "line-1", "line": "VDSL We Was HQ", "at": target + 9 * 3600 + 600, "kind": "up",
     "duration_s": 600.0, "source": "snmp"},
]

report = store.reports_payload(period="custom", from_date=target_date, to_date=target_date)
kpi = report["kpi"]
devices = {row["id"]: row for row in report["devices"]}

check(report["period"] == "custom" and report["range"]["single_day"] is True,
      "a custom range with the same day is one day")
check(report["range"]["from"] == target and report["range"]["to"] == target + 86399,
      "the day runs from midnight to 23:59:59 local")
check(report["range"]["from_date"] == target_date and report["range"]["to_date"] == target_date,
      "the range reports the dates it used")

check(kpi["checks"] == 11, "the checks of every device add up (%d)" % kpi["checks"])
check(abs(kpi["uptime"] - 90.91) < 0.01, "fleet uptime is the share of successful checks (%.2f)" % kpi["uptime"])
check(kpi["down_s"] == 600, "total downtime is the downtime of every device (%d s)" % kpi["down_s"])
check(abs(kpi["avg_ms"] - 88.0) < 0.05, "average latency is the weighted average (%.1f)" % kpi["avg_ms"])
check(kpi["incidents"] == 1, "incidents come from the incident log (%d)" % kpi["incidents"])
check(kpi["worst"] and kpi["worst"]["id"] == day_a["id"], "the worst device is the one with the incident")
check(kpi["best"] and kpi["best"]["id"] == day_b["id"], "the best device is the one that stayed up")

check(day_a["id"] in devices and day_b["id"] in devices, "both devices are in the table")
check(len(devices) >= 2, "every device in the app has a row (%d)" % len(devices))
check(abs(devices[day_a["id"]]["uptime"] - 87.5) < 0.01, "device A uptime is 7 of 8 checks")
check(devices[day_a["id"]]["incidents"] == 1, "device A has the one incident")
check(devices[day_a["id"]]["down_s"] == 600, "device A downtime is its own 10 minutes")
check(devices[day_a["id"]]["max_ms"] == 70.0, "device A max latency comes from the hour row (%s)"
      % devices[day_a["id"]]["max_ms"])
check(devices[day_b["id"]]["max_ms"] == 300.0, "device B max latency comes from the hour row (%s)"
      % devices[day_b["id"]]["max_ms"])
check(devices[day_b["id"]]["last_incident_at"] is None, "a device with no incident says so")
check(devices[day_b["id"]]["down_s"] == 0, "a device that never dropped has no downtime")

check(report["hours"][10] == 1, "the incident is counted in the hour it happened (%d)" % report["hours"][10])
check(sum(report["hours"]) == 1, "no other hour has an incident")

check(len(report["series"]) == 24, "one day is 24 hourly points (%d)" % len(report["series"]))
check(report["series"][10]["checks"] == 6 and abs(report["series"][10]["uptime"] - 100.0) < 0.01,
      "the 10 o'clock point holds both devices' checks")
check(report["series"][11]["incidents"] == 0, "an incident outside the bucket is not glued to it")

# ---- فلتر جهاز واحد
one = store.reports_payload(host=day_a["id"], period="custom", from_date=target_date, to_date=target_date)
check(len(one["devices"]) == 1 and one["devices"][0]["id"] == day_a["id"], "the device filter returns one device")
check(one["kpi"]["checks"] == 8, "the filtered report counts only that device's checks (%d)" % one["kpi"]["checks"])
check(abs(one["kpi"]["uptime"] - 87.5) < 0.01, "the filtered uptime is that device's own")

# ---- فترة أسبوع: ٧ نقط يومية
week_from = time.strftime("%Y-%m-%d", time.localtime(target - 6 * 86400))
week = store.reports_payload(period="custom", from_date=week_from, to_date=target_date)
check(len(week["series"]) == 7, "a week is seven daily points (%d)" % len(week["series"]))
check(week["range"]["single_day"] is False, "a week is not a single day")
check(week["kpi"]["checks"] == 11, "the week still holds the same checks (%d)" % week["kpi"]["checks"])

# ---- الخطوط وأحداثها
lines = report["lines"]["rows"]
check(len(lines) == 1 and lines[0]["name"] == "VDSL We Was HQ", "the line is in the report")
check(lines[0]["down_s"] == 600 and lines[0]["incidents"] == 1, "the line outage is measured from its events")
check(abs(lines[0]["availability"] - 99.3) < 0.05, "the line availability follows its downtime (%.2f)"
      % lines[0]["availability"])
check(lines[0]["rx_mbps"] == 312.5 and lines[0]["in_errors"] == 14, "the line carries its current speeds and errors")
events = report["lines"]["events"]
check(len(events) == 2, "both line events are in the window (%d)" % len(events))
down = [ev for ev in events if ev["kind"] == "down"]
check(down and down[0]["duration_s"] == 600 and down[0]["open"] is False,
      "the outage carries the duration of the event that closed it")

# ---- مدخلات غلط
bad = store.reports_payload(period="custom", from_date="nonsense", to_date="")
check(bad["period"] == "day" and len(bad["series"]) == 24, "a bad date falls back to the day period")
reversed_range = store.reports_payload(period="custom", from_date=target_date, to_date="2020-01-01")
check(reversed_range["range"]["single_day"] is True, "an end before the start is read as one day")

shutil.rmtree(work, ignore_errors=True)

if FAILS:
    print("\n%d check(s) failed" % len(FAILS))
    sys.exit(1)
print("\nv1.7.5 reports checks passed")
