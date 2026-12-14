"""v1.9.9: the service watchdog task (every five minutes, as SYSTEM).

What it proves, on the code itself (no Windows needed):
  * a service that is running, starting or stopping is left alone: no start
    attempt and no activity line at all,
  * 1056 (an instance is already running) is a success, not a failure: nothing
    is written,
  * a stopped service is really started, and exactly one line says so,
  * a start that fails for any other reason writes one failed line with the
    real code, and
  * a deliberate stop (services.msc, an uninstall) is not restarted.

The bug this file guards against: v1.9.8 asked service_status for a "running"
key it never returned, so the watchdog tried `sc start` every five minutes on a
healthy service and logged the resulting 1056 as a failure.

usage: python ci/test_watchdog.py
"""
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import app  # noqa: E402

FAILS = []


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


class Fake(object):
    """What the watchdog sees around itself: the SCM, sc.exe and the log."""

    def __init__(self, status, start_rc=0, on_purpose=False):
        self.status = status
        self.start_rc = start_rc
        self.on_purpose = on_purpose
        self.starts = 0
        self.lines = []

    def service_status(self):
        return self.status

    def stopped_on_purpose(self):
        return self.on_purpose

    def run(self, *a, **kw):
        self.starts += 1

        class P(object):
            returncode = self.start_rc
            stdout = b""
            stderr = b""
        return P()

    def activity_append(self, action, ip, result="ok", detail="", user=None, target="", detail_en=""):
        self.lines.append((action, result, detail))


def run(fake):
    real = (app.service_status, app.stopped_on_purpose, app.subprocess.run,
            app.activity_append, app.os.name, app.app_log)
    app.service_status = fake.service_status
    app.stopped_on_purpose = fake.stopped_on_purpose
    app.subprocess.run = fake.run
    app.activity_append = fake.activity_append
    app.os.name = "nt"
    app.app_log = lambda *a, **k: None
    try:
        return app.service_watchdog()
    finally:
        (app.service_status, app.stopped_on_purpose, app.subprocess.run,
         app.activity_append, app.os.name, app.app_log) = real


# ---- 1. a running service: nothing at all
for state, name in ((app.SERVICE_RUNNING, "running"),
                    (app.SERVICE_START_PENDING, "starting"),
                    (app.SERVICE_STOP_PENDING, "stopping")):
    f = Fake({"supported": True, "installed": True, "state_code": state})
    rc = run(f)
    check(rc == 0 and f.starts == 0 and not f.lines,
          "a %s service is left alone (starts=%d, lines=%d)" % (name, f.starts, len(f.lines)))

# ---- 2. not installed: nothing at all
f = Fake({"supported": True, "installed": False})
rc = run(f)
check(rc == 0 and f.starts == 0 and not f.lines, "an uninstalled service is left alone")

# ---- 3. a stopped service is started, and one line says so
f = Fake({"supported": True, "installed": True, "state_code": app.SERVICE_STOPPED}, start_rc=0)
rc = run(f)
check(rc == 0 and f.starts == 1, "a stopped service is started (attempts=%d)" % f.starts)
check(len(f.lines) == 1 and f.lines[0][1] == "ok" and f.lines[0][0] == "act.service_watchdog",
      "starting a stopped service writes one ok line (%s)" % (f.lines,))

# ---- 4. 1056: someone else started it between the read and the attempt
f = Fake({"supported": True, "installed": True, "state_code": app.SERVICE_STOPPED},
         start_rc=app.ERROR_SERVICE_ALREADY_RUNNING)
rc = run(f)
check(rc == 0, "1056 is a success, not a failure (rc=%d)" % rc)
check(not f.lines, "1056 writes no activity line (%s)" % (f.lines,))

# ---- 5. a real failure keeps its code and one failed line
f = Fake({"supported": True, "installed": True, "state_code": app.SERVICE_STOPPED}, start_rc=5)
rc = run(f)
check(rc == 1, "a real start failure returns a non-zero code (%d)" % rc)
check(len(f.lines) == 1 and f.lines[0][1] == "failed" and "5" in f.lines[0][2],
      "a real start failure writes one failed line with the code (%s)" % (f.lines,))

# ---- 6. a deliberate stop is not undone
f = Fake({"supported": True, "installed": True, "state_code": app.SERVICE_STOPPED}, on_purpose=True)
rc = run(f)
check(rc == 0 and f.starts == 0 and not f.lines, "a deliberate stop is not restarted")

# ---- 7. the state the watchdog reads really comes from the SCM field
src = io.open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py"),
              encoding="utf-8").read()
check('int(info.get("state_code") or 0) != SERVICE_STOPPED' in src,
      "the watchdog compares the real SCM state, not a key that does not exist")
check('info.get("running")' not in src,
      "nothing asks service_status for a running key it never returns")

if FAILS:
    print("\n%d check(s) failed:" % len(FAILS))
    for item in FAILS:
        print("  - " + item)
    sys.exit(1)
print("\nwatchdog checks passed")
