"""v1.9.22: تنبيه تحول الترافيك بيتقارن بهوية الخط، مش باسمه.

Run in the build job: python ci/test_shift_identity.py

What it proves:
  * نفس الواجهة متسجلة على أكتر من خط (خط قديم ونسخته الجديدة) → صف واحد بس
    بيدخل المقارنة، فمفيش «تحول» بينهم.
  * الخط اللي في الحالة اتشال أو اتضاف من جديد بـid تاني → الحالة بتتبنى من
    جديد من غير تنبيه.
  * الخط القديم لو عدّاداته مش حديثة (وقف قراءة) → مفيش تنبيه تحويل، لأن ده
    وقوع مش تحويل.
  * نفس الجيت وي على الخطين → مفيش تنبيه، حتى لو الـid مختلف.
  * التحويل الحقيقي (خطين مختلفين، الاتنين بيقروا، والنصيب اتحرك) لسه بيطلع
    تنبيه زي ما هو.
  * تغيير اسم الخط لوحده (نفس الواجهة) مبيولّدش أي تحويل.
"""
import importlib.util
import os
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


work = tempfile.mkdtemp(prefix="lanmon-shift-")
data = os.path.join(work, "data")
os.makedirs(os.path.join(data, "logs"), exist_ok=True)
os.environ["LANMONITORING_DATA_DIR"] = data
os.environ["LANMON_UPDATE_NO_STARTUP"] = "1"
spec = importlib.util.spec_from_file_location("lanmon_shift", APP)
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)
store = app.Store(app.BASE_DIR, data)

SETTLE = 45.0
GAP = 300.0


def row(line_id, name, used, fresh=True, ifindex=None, gw="", port=None):
    return {"id": line_id, "name": name, "ifindex": ifindex, "port": port or name,
            "gw": gw, "used": used, "fresh": fresh}


def run(rows, state, pending=None, alert_at=0.0, now=10000.0):
    return store.evaluate_shift(rows, state, pending or {}, alert_at, now, SETTLE, GAP)


# ---- 1) نفس الواجهة على خطين: مفيش تحويل ----
rows = [row("w-old", "Port 3", 0.0, fresh=False, ifindex=3, port="Port3"),
        row("w-new", "VDSL We VAS HQ", 98.2, fresh=True, ifindex=3, port="Port8"),
        row("w-b", "Port 4", 1.8, fresh=True, ifindex=4, gw="VDSL Vodafone VAS HQ")]
event, diag, state, pending = run(rows, {"line_id": "w-old", "line": "Port 3", "since": 9000.0})
check(event is None, "two entries for the same interface never produce a shift")
check(len(diag["rows"]) == 2, "the duplicate interface is collapsed to one row (%d)" % len(diag["rows"]))

# ---- 2) حالة بتشاور على خط اتشال ----
rows2 = [row("w-new", "VDSL We VAS HQ", 98.2, ifindex=8, gw="VDSL We VAS HQ"),
         row("w-b", "Port 4", 1.8, ifindex=4, gw="VDSL Vodafone VAS HQ")]
event, diag, state, pending = run(rows2, {"line_id": "w-gone", "line": "Port 3", "since": 9000.0})
check(event is None, "a state that points at a deleted line does not fire a shift")
check(state.get("line_id") == "w-new", "the state is adopted silently (%s)" % state.get("line_id"))

# ---- 3) الخط القديم وقف قراءة العدادات ----
rows3 = [row("w-a", "Port 3", 0.0, fresh=False, ifindex=3, port="Port3"),
         row("w-b", "VDSL We VAS HQ", 98.2, fresh=True, ifindex=8, gw="VDSL We VAS HQ"),
         row("w-c", "Port 4", 1.8, fresh=True, ifindex=4, gw="VDSL Vodafone VAS HQ")]
event, diag, state, pending = run(rows3, {"line_id": "w-a", "line": "Port 3", "since": 9000.0})
check(event is None, "an old line with stale counters is an outage, not a shift")
check(any(c["actual"] is False and c["required"] == app.t("آه") for c in diag["checks"]),
      "and the reason is written in the checks")

# ---- 4) نفس الجيت وي على خطين مختلفين ----
rows4 = [row("w-a", "Port 3", 0.5, ifindex=3, gw="VDSL We VAS HQ"),
         row("w-b", "VDSL We VAS HQ", 98.0, ifindex=8, gw="VDSL We VAS HQ"),
         row("w-c", "Port 4", 1.5, ifindex=4, gw="VDSL Vodafone VAS HQ")]
event, diag, state, pending = run(rows4, {"line_id": "w-a", "line": "Port 3", "since": 9000.0,
                                          "ifindex": 3, "gw": "VDSL We VAS HQ"})
check(event is None, "two entries carrying the same gateway name are the same line")

# ---- 5) تحويل حقيقي لسه بيطلع ----
rows5 = [row("w-a", "Port 3", 0.4, ifindex=3, gw="VDSL We VAS HQ"),
         row("w-b", "Port 4", 96.0, ifindex=4, gw="VDSL Vodafone VAS HQ")]
event, diag, state, pending = run(rows5, {"line_id": "w-a", "line": "Port 3", "since": 9000.0,
                                          "ifindex": 3, "gw": "VDSL We VAS HQ"})
check(event is None and pending, "a real move starts as pending, not as an alert")
event, diag, state, pending = run(rows5, state, pending, alert_at=0.0, now=10000.0 + SETTLE + 1)
check(bool(event), "a real move between two live lines still fires after the settle window")
if event:
    check(event.get("line_id") == "w-b" and event.get("from_line") == "Port 3",
          "and it names the new line and the old one (%s <- %s)"
          % (event.get("line_id"), event.get("from_line")))

# ---- 6) تغيير الاسم لوحده مبيولّدش تحويل ----
rows6 = [row("w-a", "VDSL We VAS HQ", 96.0, ifindex=3, gw="VDSL We VAS HQ"),
         row("w-b", "Port 4", 4.0, ifindex=4, gw="VDSL Vodafone VAS HQ")]
event, diag, state, pending = run(rows6, {"line_id": "w-a", "line": "Port 3", "since": 9000.0,
                                          "ifindex": 3, "gw": ""})
check(event is None and not pending, "renaming the same line does not look like a shift")

print("")
if FAILS:
    print("FAILED %d:" % len(FAILS))
    for label in FAILS:
        print("  - " + label)
    sys.exit(1)
print("all shift identity checks passed")
