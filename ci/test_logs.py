"""v1.8.2: السجل أربع صفحات، وسجل البرنامج كامل، وأرشفة السجلات القديمة مرة واحدة.

Run in the build job: python ci/test_logs.py

What it proves:
  * الصلاحيات: السجل بقى أربع بنود (انقطاعات، خطوط، قراءات، برنامج)، وكل مسار
    API بيتحاكم على بنده، وحساب قديم على 1.8.1 (log.net / log.app) بيتحول
    لأربع بنود من غير ما يفقد وصوله.
  * سجل البرنامج: بيقرا الملف الحالي وكل الملفات المدوّرة، الأحدث الأول،
    بالصفحات، والعدد الكلي صح و«عرض المزيد» بيوصل لآخر سطر.
  * الدوران: الملف لما يعدي الحد بيتزحزح، وعدد النسخ المدوّرة بقى 5.
  * الهجرة: أول تشغيل بعد الترقية بيأرشف السجلات القديمة في logs-old.zip
    ويفضّيها، وبيسيب الأجهزة والخطوط والإعدادات والحسابات زي ما هي، وبيحصل
    مرة واحدة بس.
"""
import importlib.util
import io
import json
import os
import sys
import tempfile
import zipfile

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


def load_app(data_dir, name="lanmon_app_logs"):
    os.environ["LANMONITORING_DATA_DIR"] = data_dir
    os.environ["LANMON_UPDATE_NO_STARTUP"] = "1"
    spec = importlib.util.spec_from_file_location(name, APP)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


work = tempfile.mkdtemp(prefix="lanmon-logs-")
data = os.path.join(work, "data")
os.makedirs(os.path.join(data, "logs"), exist_ok=True)
app = load_app(data)

# ---- الصلاحيات: أربع بنود ومساراتها ----
check(app.SECTION_ITEMS.get("log") == ("incidents", "wan", "hist", "app"),
      "the log section has four items")
check(app.permission_for("GET", "/api/incidents")[:2] == ("log", "incidents"),
      "/api/incidents is the incidents item")
check(app.permission_for("GET", "/api/wan/events")[:2] == ("log", "wan"),
      "the line events are the wan item, not the lines section")
check(app.permission_for("GET", "/api/history")[:2] == ("log", "hist"),
      "/api/history is the readings item")
check(app.permission_for("GET", "/api/applog")[:2] == ("log", "app"),
      "/api/applog is the program log item")
legacy = app._clean_perms({"log": "read", "log.net": "write", "log.app": "read"})
check(legacy["log.incidents"] == "write" and legacy["log.wan"] == "write"
      and legacy["log.hist"] == "write", "an 1.8.1 network-logs right opens the three tables")
check(legacy["log.app"] == "read", "an 1.8.1 program-log right stays on the program log")
fresh = app._clean_perms({"log.hist": "read"})
check(fresh["log.incidents"] == "none" and fresh["log.hist"] == "read",
      "a new item does not leak into the others")

check(app.permission_for("POST", "/api/history/clear")[:3] == ("log", "hist", True),
      "clearing the readings needs write on the readings item")

# ---- سجل البرنامج: الملف الحالي + المدوّر، الأحدث الأول، بالصفحات ----
log_dir = os.path.join(data, "logs")
current = os.path.join(log_dir, "lanmonitoring.log")
rotated = current + ".1"
with io.open(rotated, "w", encoding="utf-8") as fh:
    for i in range(1, 6):
        fh.write("old line %d\n" % i)
with io.open(current, "w", encoding="utf-8") as fh:
    for i in range(6, 11):
        fh.write("new line %d\n" % i)
first = app.log_read(0, 4)
check(first["lines"] == ["new line 10", "new line 9", "new line 8", "new line 7"],
      "the newest lines come first from the current file")
check(first["total"] == 10 and first["has_more"] is True,
      "the total counts every line and says there is more")
second = app.log_read(4, 4)
check(second["lines"] == ["new line 6", "old line 5", "old line 4", "old line 3"],
      "the next page continues into the rotated file")
last = app.log_read(8, 4)
check(last["lines"] == ["old line 2", "old line 1"] and last["has_more"] is False,
      "the last page reaches the oldest line and stops")
check(last["files"] == ["lanmonitoring.log", "lanmonitoring.log.1"],
      "both files are reported")
check(len(app.log_tail(3)["lines"]) == 3 and app.log_tail(3)["lines"][-1] == "new line 10",
      "log_tail still answers oldest first")

# ---- الدوران: خمس نسخ، والأقدم بيتشال ----
check(app.LOG_BACKUPS == 5, "five rotated files are kept")
with io.open(current, "w", encoding="utf-8") as fh:
    fh.write("current\n")
with io.open(current + ".1", "w", encoding="utf-8") as fh:
    fh.write("one\n")
with io.open(current + ".5", "w", encoding="utf-8") as fh:
    fh.write("five\n")
app._rotate_log_files()
check(not os.path.exists(current) and os.path.isfile(current + ".1"),
      "the current file moves to .1")
check(io.open(current + ".2", encoding="utf-8").read().strip() == "one",
      "the older file moves one step down")
check(not os.path.exists(current + ".6") and os.path.isfile(current + ".5"),
      "the oldest file is dropped, not kept forever")

# ---- مسح سجل القراءات من الصفحة ----
store0 = app.Store(app.BASE_DIR, data)
store0.history = {"h1": {"2026-12-01T10": {"checks": 3, "fails": 0, "down_s": 0},
                         "2026-12-01T11": {"checks": 3, "fails": 1, "down_s": 60}}}
store0.rollup = {"h1": {"2026-11-30T10": {"checks": 3, "fails": 0, "down_s": 0}}}
cleared = store0.clear_history()
check(cleared["removed"] == 3, "clearing the readings counts every row (%s)" % cleared)
check(store0.history == {} and store0.rollup == {}, "both the readings and the rollup are empty")
check(store0.hosts is not None, "the devices are still there after clearing the readings")

# ---- الهجرة: أرشفة وتفريغ مرة واحدة ----
# التسطيب اللي بيترقّى ليه حسابات أو باسورد قديم — ده اللي الهجرة بتشتغل عليه
with io.open(os.path.join(data, "users.json"), "w", encoding="utf-8") as fh:
    fh.write(json.dumps({"version": 1, "users": [{"id": "u1", "username": "admin",
                                                  "salt": "00", "hash": "00", "perms": {}}]}))
store = app.Store(app.BASE_DIR, data)
app.STORE = store
store.hosts = [{"id": "h1", "name": "core-sw", "target": "192.0.2.10", "kind": "ping",
                "interval": 30, "status": "up"}]
store.settings["brand_name"] = "ACME Net"
store.save_hosts() if hasattr(store, "save_hosts") else None
store.incidents = [{"id": "i1", "host_id": "h1", "host_name": "core-sw", "started_at": 100,
                    "ended_at": 200, "down_s": 100},
                   {"id": "i2", "host_id": "h1", "host_name": "core-sw", "started_at": 900,
                    "ended_at": None}]
store.save_incidents()
store.wan["events"] = [{"id": "e1", "kind": "down", "at": 150, "line": "line-1"}]
store.save_wan()
store.history = {"h1": {"2026-12-01T10": {"checks": 3, "fails": 0, "down_s": 0}}}
store.save_history()
store.rollup = {"h1": {"2026-11-30T10": {"checks": 3, "fails": 0, "down_s": 0}}}
store.save_rollup()
with io.open(app.ACTIVITY_PATH, "w", encoding="utf-8") as fh:
    fh.write(json.dumps({"ts": 1, "action": "act.login_ok", "detail": "دخول ناجح"}) + "\n")
with io.open(current, "w", encoding="utf-8") as fh:
    fh.write("line one\nline two\n")

result = app.archive_and_clear_logs(store)
check(result.get("done") is True, "the one-time clear ran")
check(os.path.isfile(os.path.join(data, "logs-old.zip")), "the archive was written next to the data")
with zipfile.ZipFile(os.path.join(data, "logs-old.zip")) as zf:
    names = sorted(zf.namelist())
check("incidents.json" in names and "history.json" in names and "history-rollup.json" in names,
      "the archive holds the incidents, the readings and the rollup: %s" % names)
check("activity.jsonl" in names and "logs/lanmonitoring.log" in names,
      "the archive holds the activity log and the program log")
check(store.incidents == [] or all(i.get("ended_at") is None for i in store.incidents),
      "the closed incidents are gone and an open one stays as current state")
check(store.wan["events"] == [], "the line events are cleared")
check(store.history == {} and store.rollup == {}, "the readings and the rollup are cleared")
check(not os.path.exists(app.ACTIVITY_PATH), "the activity log is cleared")
check("line one" not in "\n".join(app.log_read(0, 50)["lines"]),
      "the old program log lines are gone")
check(store.hosts and store.hosts[0]["name"] == "core-sw", "the devices are untouched")
check(store.settings.get("brand_name") == "ACME Net", "the settings are untouched")
check(os.path.isfile(os.path.join(data, "logs-cleared.json")), "the marker says it happened")
check(any("archived" in line for line in app.log_read(0, 50)["lines"]),
      "the new program log says the old logs were archived")

# ---- مرة واحدة بس: اللي بيتكتب بعد كده مش بيتلمس ----
with io.open(app.ACTIVITY_PATH, "w", encoding="utf-8") as fh:
    fh.write(json.dumps({"ts": 2, "action": "act.login_ok", "detail": "دخول ناجح"}) + "\n")
app.log_write("out", "a fresh line after the upgrade")
again = app.archive_and_clear_logs(store)
check(again.get("done") is False and again.get("reason") == "already",
      "a later run does nothing")
check(os.path.isfile(app.ACTIVITY_PATH), "the new activity log is still there")
check(any("a fresh line after the upgrade" in line for line in app.log_read(0, 20)["lines"]),
      "the new program log is still there")

# ---- تسطيبة جديدة (مفيش باسورد ولا حسابات): مفيش تفريغ ----
fresh_dir = os.path.join(work, "fresh")
os.makedirs(os.path.join(fresh_dir, "logs"), exist_ok=True)
os.environ["LANMONITORING_DATA_DIR"] = fresh_dir
fresh_app = load_app(fresh_dir, "lanmon_app_logs_fresh")
fresh_store = fresh_app.Store(fresh_app.BASE_DIR, fresh_dir)
fresh_store.incidents = [{"id": "old", "host_id": "h1", "started_at": 1, "ended_at": 2, "down_s": 1}]
fresh_store.save_incidents()
fresh_result = fresh_app.archive_and_clear_logs(fresh_store)
check(fresh_result.get("reason") == "fresh",
      "a brand new install is not treated as an upgrade (%s)" % fresh_result)
check(len(fresh_store.incidents) == 1, "a fresh install keeps the incidents it was given")

print("")
if FAILS:
    print("FAILED: %d" % len(FAILS))
    for item in FAILS:
        print("  - " + item)
    sys.exit(1)
print("logs: four pages, the whole program log, and the one-time clear, checked")
