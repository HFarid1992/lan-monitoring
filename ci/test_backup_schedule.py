"""v1.6.6: النسخة اليومية/الأسبوعية والمفاتيح السرية في النسخة التلقائية.

Run in the build job: python ci/test_backup_schedule.py

What it proves:
  * النسخة بتبقى كل يوم أو كل أسبوع، ولكل واحدة وقتها: اليومية بتستحق بعد وقتها
    مرة واحدة في اليوم، والأسبوعية في يومها زي الأول.
  * ملف النسخة من غير إعدادات Sophos ما بيمسحش إعدادات Sophos على الجهاز اللي
    بيستورد، واللي فيه إعدادات Sophos بيدخّلها.
  * النسخة التلقائية بتحترم المفتاحين كل واحد لوحده: توكن تليجرام، وإعدادات Sophos،
    والاتنين مقفولين افتراضيًا.
"""
import datetime
import importlib.util
import json
import os
import shutil
import sys
import tempfile

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "app.py")
# v1.7.3: النسخة المشفرة بتحتاج backup_crypto، وهو جنب app.py
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
FAILS = []


def check(ok, label):
    print(("PASS  " if ok else "FAIL  ") + label)
    if not ok:
        FAILS.append(label)


work = tempfile.mkdtemp(prefix="lanmon-bksched-")
data = os.path.join(work, "data")
os.makedirs(data, exist_ok=True)
os.environ["LANMONITORING_DATA_DIR"] = data
os.environ["LANMON_UPDATE_NO_STARTUP"] = "1"
spec = importlib.util.spec_from_file_location("lanmon_app_bksched", APP)
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)
store = app.Store(app.BASE_DIR, data)
app.STORE = store

# ---------------- الجدولة ----------------
monday = datetime.datetime(2026, 12, 7, 12, 0, 0)   # اثنين
daily = {"auto_backup": True, "auto_backup_freq": "day", "auto_backup_daily_time": "09:00",
         "auto_backup_dow": 2, "auto_backup_time": "20:00"}
check(app.auto_backup_freq(daily) == "day", "the daily frequency is read as day")
check(app.auto_backup_due(daily, {}, monday.replace(hour=8, minute=59)) is False, "daily: not due at 08:59")
check(app.auto_backup_due(daily, {}, monday.replace(hour=9, minute=0)) is True, "daily: due at 09:00")
check(app.auto_backup_due(daily, {"last_run": "2026-12-07"}, monday.replace(hour=10)) is False,
      "daily: not twice in the same day")
tuesday = monday + datetime.timedelta(days=1)
check(app.auto_backup_due(daily, {"last_run": "2026-12-07"}, tuesday.replace(hour=9)) is True,
      "daily: due again the next day")
check(app.auto_backup_next_at(daily, monday).date() == tuesday.date(), "daily: the next run is tomorrow")
check(app.auto_backup_next_at(daily, monday.replace(hour=8)).date() == monday.date(),
      "daily: before the time, the next run is today")

weekly = {"auto_backup": True, "auto_backup_freq": "week", "auto_backup_dow": 2, "auto_backup_time": "20:00",
          "auto_backup_daily_time": "09:00"}
check(app.auto_backup_freq(weekly) == "week", "the weekly frequency is read as week")
check(app.auto_backup_due(weekly, {}, monday.replace(hour=20)) is False, "weekly: not due on Monday")
wednesday = monday + datetime.timedelta(days=2)
check(app.auto_backup_due(weekly, {}, wednesday.replace(hour=20)) is True, "weekly: due on Wednesday 20:00")
check(app.auto_backup_next_at(weekly, monday).date() == wednesday.date(), "weekly: next run is Wednesday")
check(app.auto_backup_freq({}) == "week", "no frequency saved means weekly, like before")

# ---------------- المفاتيح ----------------
with store.lock:
    store.settings["snmp_host"] = "192.0.2.10"
    store.settings["snmp_community"] = "public"
    store.settings["snmp_enabled"] = True
    store.settings["syslog_enabled"] = True
    store.settings["tg_token"] = "123:ABC"
    store.settings["tg_chat"] = "555"
    store.save_settings()

blob, name, summary = app.backup_export(False, False, False, "", "")
payload = json.loads(blob.decode("utf-8"))
settings = payload["data"]["settings"]
check("tg_token" not in settings and "tg_chat" not in settings, "both switches off: no telegram in the file")
check("snmp_community" not in settings and "snmp_host" not in settings, "both switches off: no Sophos in the file")
check("syslog_enabled" not in settings, "both switches off: no syslog in the file")
check(summary["telegram"] is False and summary["snmp"] is False, "the file says neither is included")

blob, _name, _summary = app.backup_export(False, True, False, "", "")
settings = json.loads(blob.decode("utf-8"))["data"]["settings"]
check("snmp_community" in settings and settings["snmp_host"] == "192.0.2.10", "Sophos only: the connection settings are in the file")
check("syslog_enabled" in settings, "Sophos only: the syslog settings travel with it")
check("tg_token" not in settings, "Sophos only: the telegram token stays out")

blob, _name, _summary = app.backup_export(True, False, False, "", "")
settings = json.loads(blob.decode("utf-8"))["data"]["settings"]
check("tg_token" in settings, "telegram only: the token is in the file")
check("snmp_community" not in settings, "telegram only: Sophos stays out")

# ---------------- الاستيراد ما بيمسحش ----------------
def export_file(inc_tg, inc_snmp):
    blob, _n, _s = app.backup_export(inc_tg, inc_snmp, False, "", "")
    path = os.path.join(work, "bk-%d-%d.json" % (inc_tg, inc_snmp))
    open(path, "wb").write(blob)
    return path

before = dict(store.settings)
token, _summary = app.backup_validate(open(export_file(False, False), "rb").read(), "")
app.backup_import(token)
after = app.Store(app.BASE_DIR, data).settings
check(after.get("snmp_host") == before.get("snmp_host") == "192.0.2.10",
      "importing a file without Sophos leaves the Sophos host alone (%s)" % after.get("snmp_host"))
check(after.get("snmp_community") == "public", "importing a file without Sophos leaves the community alone")
check(after.get("syslog_enabled") is True, "importing a file without Sophos leaves syslog alone")
check(after.get("tg_token") == "123:ABC", "importing a file without the token leaves the token alone")

# ملف فيه إعدادات Sophos تانية: لازم تتغيّر
with store.lock:
    store.settings["snmp_host"] = "192.0.2.99"
    store.save_settings()
token, _summary = app.backup_validate(open(export_file(False, True), "rb").read(), "")
app.backup_import(token)
after = app.Store(app.BASE_DIR, data).settings
check(after.get("snmp_host") == "192.0.2.10", "importing a file with Sophos applies the Sophos host (%s)" % after.get("snmp_host"))

# ---------------- النسخة التلقائية ----------------
store2 = app.Store(app.BASE_DIR, data)
app.STORE = store2
with store2.lock:
    store2.settings["auto_backup_dir"] = os.path.join(work, "out")
    store2.settings["auto_backup_secrets"] = False
    store2.settings["auto_backup_snmp"] = False
    store2.settings["brand_name"] = "Lan Monitoring"
    store2.save_settings()
ok, name, detail = app.run_auto_backup(store2)
check(ok is True, "the automatic backup runs (%s)" % (detail,))
written = json.load(open(os.path.join(work, "out", name), encoding="utf-8"))
settings = written["data"]["settings"]
check("tg_token" not in settings and "snmp_community" not in settings,
      "automatic backup, both switches off: no secrets in the file")

with store2.lock:
    store2.settings["auto_backup_snmp"] = True
    store2.save_settings()
ok, name, detail = app.run_auto_backup(store2)
written = json.load(open(os.path.join(work, "out", name), encoding="utf-8"))
settings = written["data"]["settings"]
check("snmp_community" in settings, "automatic backup, Sophos switch on: the Sophos settings are in the file")
check("tg_token" not in settings, "automatic backup, Sophos switch on: the token still stays out")

with store2.lock:
    store2.settings["auto_backup_snmp"] = False
    store2.settings["auto_backup_secrets"] = True
    store2.save_settings()
ok, name, detail = app.run_auto_backup(store2)
written = json.load(open(os.path.join(work, "out", name), encoding="utf-8"))
settings = written["data"]["settings"]
check("tg_token" in settings, "automatic backup, token switch on: the token is in the file")
check("snmp_community" not in settings, "automatic backup, token switch on: Sophos stays out")

# ---------------- v1.7.3: باسورد للنسخة التلقائية ----------------
check(app.DEFAULT_SETTINGS["auto_backup_password"] == "", "the automatic backup has no password by default")

with store2.lock:
    store2.settings["auto_backup_secrets"] = False
    store2.settings["auto_backup_password"] = "auto-backup-pass-1"
    store2.save_settings()
ok, name, detail = app.run_auto_backup(store2)
check(ok is True, "the automatic backup runs with a password set (%s)" % (detail,))
check("ENC" in (name or ""), "the file says it is encrypted in its name (%s)" % name)
raw = open(os.path.join(work, "out", name), "rb").read()
check(b"lanmonitoring-backup-encrypted" in raw[:200], "the file is the encrypted format, not JSON")
check(b"auto-backup-pass-1" not in raw, "the password itself is not written into the file")

token, summary = app.backup_validate(raw, "auto-backup-pass-1")
check(bool(token), "the file opens with its password")
try:
    app.backup_validate(raw, "wrong-password-1")
    check(False, "a wrong password must be refused")
except ValueError as exc:
    check("باسورد" in str(exc) or "password" in str(exc).lower(), "a wrong password is refused (%s)" % exc)

with store2.lock:
    store2.settings["auto_backup_password"] = "short"
    store2.save_settings()
before = sorted(os.listdir(os.path.join(work, "out")))
ok, name2, detail2 = app.run_auto_backup(store2)
after = sorted(os.listdir(os.path.join(work, "out")))
check(ok is False, "a password that is too short fails the run (%s)" % detail2)
check(before == after, "and it writes nothing, not even a plain file")

with store2.lock:
    store2.settings["auto_backup_password"] = ""
    store2.save_settings()

check(app.DEFAULT_SETTINGS["auto_backup_secrets"] is False, "the token switch is off by default")
check(app.DEFAULT_SETTINGS["auto_backup_snmp"] is False, "the Sophos switch is off by default")

shutil.rmtree(work, ignore_errors=True)

if FAILS:
    print("\n%d check(s) failed:" % len(FAILS))
    for item in FAILS:
        print("  - " + item)
    raise SystemExit(1)
print("\nv1.6.6 + v1.7.3 backup schedule and switch checks passed")
