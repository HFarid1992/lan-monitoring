"""v1.6.4 on the built exe: maintenance pause, weekly backup, digest schedule.

usage: python ci/e2e_v164.py <exe> <workdir> <expected-version> [port]

What it proves on the packaged app (not on the source):
  * a device can be paused from the API, it reports the paused state, and while it is
    paused no new incident row is opened,
  * the pause end time is on disk, so it is still paused after a restart,
  * resuming early works,
  * the weekly backup writes the manual export's file name into the chosen folder and
    the file is a real backup,
  * the digest and repeat settings save, and /api/state reports the next digest time,
  * the served page carries the new controls.
"""
import http.cookiejar
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

EXE, WORK, VERSION = sys.argv[1], os.path.abspath(sys.argv[2]), sys.argv[3]
DATA = os.path.join(WORK, "data")
BACKUPS = os.path.join(WORK, "backups")
PORT = int(sys.argv[4]) if len(sys.argv) > 4 else 8080
BASE = "http://127.0.0.1:%d" % PORT
FAILS = []


class Client:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def call(self, path, body=None, method=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(BASE + path, data=data, method=method or ("POST" if body is not None else "GET"),
                                     headers={"Content-Type": "application/json"})
        try:
            r = self.op.open(req, timeout=60)
            return r.status, r.read(), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read(), dict(e.headers)

    def j(self, path, body=None):
        st, raw, _ = self.call(path, body)
        try:
            return st, json.loads(raw.decode("utf-8"))
        except Exception:
            return st, {"raw": raw[:200].decode("utf-8", "replace")}


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


proc = None


def start():
    global proc
    env = dict(os.environ, LANMONITORING_DATA_DIR=DATA)
    proc = subprocess.Popen([EXE, "--server", "--no-browser", "--no-tls", "--port", str(PORT)], env=env)
    for _ in range(90):
        time.sleep(1)
        try:
            urllib.request.urlopen(BASE + "/api/auth-state", timeout=3)
            return
        except Exception:
            pass
    raise SystemExit("server did not start")


def stop():
    global proc
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        proc.terminate()
    for _ in range(40):
        time.sleep(0.5)
        try:
            urllib.request.urlopen(BASE + "/api/ping", timeout=1)
        except Exception:
            break
    time.sleep(1)


shutil.rmtree(WORK, ignore_errors=True)
os.makedirs(DATA)
os.makedirs(BACKUPS, exist_ok=True)
# منفذ مقفول على نفس الجهاز: الفحص بيفشل بسرعة، فالجهاز بيبقى واقع في أول دورة
json.dump([{"id": "h-1", "name": "Paused Device", "target": "127.0.0.1", "kind": "tcp", "port": 9}],
          open(os.path.join(DATA, "hosts.json"), "w"))
# v1.9.7: عتبة الانقطاع الافتراضية بقت فحصين، والاختبار ده عن الوقفة المؤقتة
# مش عن العتبة — فبنسجّلها 1 عشان الانقطاع يفتح في أول فحص فاشل.
json.dump({"interval": 5, "slow_ms": 300, "brand_name": "ExampleCo", "tg_enabled": False,
           "incident_fails": 1},
          open(os.path.join(DATA, "settings.json"), "w"))

start()
C = Client()
PW = "dashboard-pass-A1"
check(C.j("/api/setup", {"password": PW, "password2": PW})[0] == 200, "dashboard password set")

st, page, _ = C.call("/")
text = page.decode("utf-8", "replace")
for marker in ("sAlertRepeat", "sDigestTime", "sAutoBackupDir", "hostPauseBox", "data-pause"):
    check(marker in text, "the served page carries the new control %s" % marker)
check(VERSION in text, "the served page carries version %s" % VERSION)


def host():
    st, state = C.j("/api/state")
    hosts = state.get("hosts") or []
    return hosts[0] if hosts else {}


def incidents():
    st, data = C.j("/api/incidents?limit=200")
    return data.get("incidents") or []


# ---- الجهاز لازم يبقى واقع الأول
down = False
for _ in range(20):
    time.sleep(2)
    if host().get("status") == "down":
        down = True
        break
check(down, "the closed port makes the device go down")
open_after_down = len([i for i in incidents() if i.get("ended_at") is None])
check(open_after_down == 1, "one open incident while it is down (%d)" % open_after_down)

# ---- الإيقاف المؤقت
st, r = C.j("/api/hosts/h-1/pause", {"minutes": 60})
check(st == 200 and (r.get("host") or {}).get("paused") is True, "pause: the API reports the device paused")
paused_until = (r.get("host") or {}).get("pause_until")
check(bool(paused_until) and paused_until > time.time(), "pause: an end time is stored")
check(host().get("status") == "paused", "/api/state reports the paused status")
open_now = len([i for i in incidents() if i.get("ended_at") is None])
check(open_now == 0, "pause: the open incident was closed (%d open)" % open_now)
before = len(incidents())
time.sleep(13)   # دورتين على الأقل والفاصل 5 ثواني
check(len(incidents()) == before, "pause: no new incident rows while paused (%d -> %d)" % (before, len(incidents())))
check(host().get("status") == "paused", "pause: still paused after a few cycles")

# ---- الإيقاف بيفضل بعد إعادة التشغيل
stop()
start()
still = host()
check(still.get("paused") is True, "pause: still paused after a restart")
check(abs(float(still.get("pause_until") or 0) - float(paused_until or 0)) < 5,
      "pause: the same end time comes back from disk")

# ---- الرجوع بدري
st, r = C.j("/api/hosts/h-1/resume", {})
check(st == 200 and (r.get("host") or {}).get("paused") is False, "resume: the API reports it running again")
back = False
for _ in range(12):
    time.sleep(2)
    if host().get("status") in ("down", "up", "slow"):
        back = True
        break
check(back, "resume: the normal check runs again after resuming")

# ---- النسخة الأسبوعية
st, r = C.j("/api/autobackup/run", {"dir": BACKUPS})
name = r.get("name")
check(st == 200 and bool(name), "weekly backup: the run reports a file name (%s)" % (name or r))
expected_prefix = "LanMonitoring-ExampleCo-backup-"
check(bool(name) and name.startswith(expected_prefix) and name.endswith("-PLAIN.json"),
      "weekly backup: the manual export's name, with the company name (%s)" % name)
check(bool(name) and ("-v%s-" % VERSION) in name, "weekly backup: the name carries the version")
path = os.path.join(BACKUPS, name or "missing")
check(os.path.isfile(path), "weekly backup: the file is on disk")
if os.path.isfile(path):
    with open(path, encoding="utf-8") as fh:
        payload = json.load(fh)
    check(payload.get("format") == "lanmonitoring-backup-data", "weekly backup: it is a real backup file")
    check(payload["data"].get("hosts"), "weekly backup: it carries the devices")

# ---- إعدادات الملخص والتنبيه المتكرر
st, r = C.j("/api/settings", {"digest_enabled": True, "digest_time": "08:00",
                              "alert_repeat": True, "alert_repeat_min": 15,
                              "auto_backup": True, "auto_backup_dir": BACKUPS,
                              "auto_backup_dow": 6, "auto_backup_time": "09:00",
                              "auto_backup_keep": 8})
check(st == 200, "settings: the digest, repeat and weekly backup save")
st, state = C.j("/api/state")
sched = (state.get("schedules") or {})
check(bool((sched.get("digest") or {}).get("next_at")), "settings: /api/state reports the next digest time")
check((sched.get("autobackup") or {}).get("enabled") is True, "settings: the weekly backup is on in /api/state")
check(bool((sched.get("autobackup") or {}).get("next_at")), "settings: and it reports the next run")
st, settings = C.j("/api/settings", {"alert_repeat_min": 4})
check(st == 400, "settings: a repeat interval under 5 minutes is refused")
st, settings = C.j("/api/settings", {"auto_backup": True, "auto_backup_dir": ""})
check(st == 400, "settings: the weekly backup without a folder is refused")

stop()

if FAILS:
    print("\n%d check(s) failed:" % len(FAILS))
    for item in FAILS:
        print("  - " + item)
    raise SystemExit(1)
print("\nv1.6.4 end to end checks passed")
