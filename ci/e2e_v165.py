"""v1.6.5 on the built exe: the 24-hour strip and the reports page.

usage: python ci/e2e_v165.py <exe> <workdir> <expected-version> [port]

What it proves on the packaged app (not on the source):
  * /api/state carries the card strip (30 bars), the downtime per bar and the 24h uptime,
  * /api/history answers day / week / month with the right number of points and a summary,
  * a wrong period falls back to a day and an unknown device is a 404,
  * history.json lands on disk and the same numbers come back after a restart,
  * the served page carries the reports tab and the period buttons.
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
            return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def j(self, path, body=None):
        st, raw = self.call(path, body)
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
# منفذ مقفول: الفحص بيفشل، فالجهاز بيبقى واقع وفي السجل وقت وقوع
json.dump([{"id": "h-1", "name": "Router WE", "target": "127.0.0.1", "kind": "tcp", "port": 9}],
          open(os.path.join(DATA, "hosts.json"), "w"))
json.dump({"interval": 5, "slow_ms": 300, "brand_name": "ExampleCo", "tg_enabled": False},
          open(os.path.join(DATA, "settings.json"), "w"))

start()
C = Client()
PW = "dashboard-pass-A1"
check(C.j("/api/setup", {"password": PW, "password2": PW})[0] == 200, "dashboard password set")

st, page = C.call("/")
text = page.decode("utf-8", "replace")
for marker in ('data-tab="reports"', 'id="repPeriod"', 'id="repLatChart"', 'id="repUpChart"',
               'id="repKpi"', 'id="repHost"', 'id="repExport"'):
    check(marker in text, "the served page carries %s" % marker)
check(VERSION in text, "the served page carries version %s" % VERSION)

# ---- دورتين على الأقل عشان الجهاز يبقى واقع ويتسجل
down = False
for _ in range(20):
    time.sleep(2)
    st, state = C.j("/api/state")
    hosts = state.get("hosts") or []
    if hosts and hosts[0].get("status") == "down":
        down = True
        break
check(down, "the closed port makes the device go down")
st, state = C.j("/api/state")
host = (state.get("hosts") or [{}])[0]
bars = host.get("spark24") or []
check(len(bars) == 30, "the card strip carries 30 bars (%d)" % len(bars))
check(len(host.get("down24") or []) == 30, "the card strip carries the downtime per bar")
check(host.get("uptime_24h") is not None, "the card carries the 24h uptime (%s)" % host.get("uptime_24h"))
check(host.get("uptime_24h") < 100.0, "the failed checks pull the 24h uptime down")

st, day = C.j("/api/history?host=h-1&period=day")
check(st == 200 and len(day.get("points") or []) == 24, "history: a day is 24 points (%s)" % st)
summary = day.get("summary") or {}
check(summary.get("checks", 0) > 0, "history: the summary counts the checks (%s)" % summary.get("checks"))
check(summary.get("down_s", 0) > 0, "history: the summary carries the downtime (%s)" % summary.get("down_s"))
check(any((p.get("down_s") or 0) > 0 for p in day.get("points") or []), "history: a point carries downtime")
st, week = C.j("/api/history?host=h-1&period=week")
check(st == 200 and len(week.get("points") or []) == 28, "history: a week is 28 points")
st, month = C.j("/api/history?host=h-1&period=month")
check(st == 200 and len(month.get("points") or []) == 30, "history: a month is 30 points")
st, odd = C.j("/api/history?host=h-1&period=nonsense")
check(st == 200 and odd.get("period") == "day" and len(odd.get("points") or []) == 24,
      "history: a wrong period falls back to a day")
st, missing = C.j("/api/history?host=nope&period=day")
check(st == 404, "history: an unknown device is a 404 (%s)" % st)

history_file = os.path.join(DATA, "history.json")
check(os.path.isfile(history_file), "history.json is written next to the other data files")
before = host.get("spark24")

stop()
start()
st, state = C.j("/api/state")
after = ((state.get("hosts") or [{}])[0]).get("spark24")
check(after == before, "after a restart the strip is identical")
st, day2 = C.j("/api/history?host=h-1&period=day")
check(len(day2.get("points") or []) == 24, "after a restart the reports still answer")
stop()

if FAILS:
    print("\n%d check(s) failed:" % len(FAILS))
    for item in FAILS:
        print("  - " + item)
    raise SystemExit(1)
print("\nv1.6.5 end to end checks passed")
