"""The device-check loop must survive an exception, wherever it comes from.

Run in the build job: python ci/test_monitor_resilience.py

What it proves, one case at a time, by injecting a real failure into the
running loop and then watching the loop keep going:

  1. A probe (run_check) that raises: the cycle finishes, the device is
     recorded as down with the error text, and the loop keeps cycling.
  2. Recording the result (store.record) that raises: the cycle finishes,
     the failure is counted in the cycle status, and the loop keeps going.
  3. Sending a notification (NOTIFIER.notify) that raises: the alert is
     dropped and logged, and the loop keeps going.
  4. Writing the cycle status (store.note_monitor_cycle) that raises: the
     loop keeps cycling.
  5. A BaseException (SystemExit), which is the one thing a `try/except
     Exception` cannot catch: the thread really does die there, and the
     supervisor brings it back on its own.

And two things v1.6.9 added:

  6. A name lookup that never answers cannot hold a probe or a cycle: the
     TCP and HTTP probes return a DNS error in about two seconds instead
     of waiting on the resolver, and the loop keeps cycling.
  7. The dashboard has what it needs: the snapshot carries the last cycle
     time and the loop's restart count, and marks the loop stalled when
     the last cycle is too old.

Nothing here asserts that an error is hidden: every case checks that the
loop is still running and that the failure is visible where the UI reads it.
"""
import importlib.util
import os
import shutil
import sys
import tempfile
import socket
import threading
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
    spec = importlib.util.spec_from_file_location("lanmon_app_monitor_resilience", APP)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


work = tempfile.mkdtemp(prefix="lanmon-resilience-")
app = load_app(os.path.join(work, "boot"))
BOOT_DIR = os.path.join(work, "boot")
os.makedirs(BOOT_DIR, exist_ok=True)

ORIG_RUN_CHECK = app.run_check
ORIG_CYCLE = app.Monitor._cycle
ORIG_NOTIFIER = app.NOTIFIER
CASE_NO = [0]


def fresh():
    """A new store in its own data folder, one device, a one-second interval."""
    CASE_NO[0] += 1
    data = os.path.join(work, "case%d" % CASE_NO[0])
    os.makedirs(data, exist_ok=True)
    store = app.Store(app.BASE_DIR, data)
    app.STORE = store
    store.settings["interval"] = 1
    host = store.add({"name": "Router WE", "target": "192.0.2.1", "kind": "ping", "port": ""})[0]
    # the seed file adds demo devices; this test watches one device only
    store.hosts = [h for h in store.hosts if h["id"] == host["id"]]
    return store, host["id"]


def cycles(store):
    return int((store.monitor_state or {}).get("cycles") or 0)


def wait_cycles(store, want, timeout=20.0):
    """Wait until the loop has finished `want` more cycles. Returns how many it got."""
    start = cycles(store)
    deadline = time.time() + timeout
    while time.time() < deadline:
        if cycles(store) - start >= want:
            break
        time.sleep(0.1)
    return cycles(store) - start


def run_loop(store, want=3):
    """Start the real monitor thread, let it cycle, and return it (still running)."""
    mon = app.Monitor(store)
    mon.start()
    got = wait_cycles(store, want)
    alive = mon.is_alive()
    mon.stop()
    mon.join(5)
    return got, alive


# ---------------------------------------------------------------- 1. the probe
store, hid = fresh()


def exploding_probe(host):
    raise RuntimeError("probe exploded")


app.run_check = exploding_probe
got, alive = run_loop(store, 3)
app.run_check = ORIG_RUN_CHECK
check(got >= 3, "1a. probe raises: the loop finished %d cycles after the exception" % got)
check(alive, "1b. probe raises: the monitor thread was still alive")
check(cycles(store) >= 3, "1c. probe raises: the cycle counter kept moving (%d)" % cycles(store))
host_now = store.get_public(hid) or {}
host_down = (host_now.get("status") == "down") or ((host_now.get("last") or {}).get("ok") is False)
check(host_down, "1d. probe raises: the device is recorded down, not skipped (status=%s)"
      % host_now.get("status"))
open_inc = [i for i in store.incidents if i.get("host_id") == hid and i.get("ended_at") is None]
check(len(open_inc) == 1, "1e. probe raises: one incident opened for the device (%d)" % len(open_inc))
check(int(store.monitor_state.get("errors") or 0) == 0,
      "1f. probe raises: the cycle itself is not counted as broken (%s)"
      % store.monitor_state.get("errors"))

# ------------------------------------------------------------ 2. the recording
store, hid = fresh()
app.run_check = lambda host: {"ok": True, "ms": 1.0, "via": "ping", "error": None}
record_calls = [0]


def exploding_record(host_id, result):
    record_calls[0] += 1
    raise OSError("hosts.json is locked")


store.record = exploding_record
got, alive = run_loop(store, 3)
check(got >= 3, "2a. recording raises: the loop finished %d cycles after the exception" % got)
check(alive, "2b. recording raises: the monitor thread was still alive")
check(record_calls[0] >= 3, "2c. recording raises: every cycle tried again (%d attempts)" % record_calls[0])
check(int(store.monitor_state.get("errors") or 0) >= 3,
      "2d. recording raises: the failure is counted in the cycle status (%s)"
      % store.monitor_state.get("errors"))
check(bool(store.monitor_state.get("last_error")),
      "2e. recording raises: the cycle status carries the error text")

# --------------------------------------------------------- 3. the notification
store, hid = fresh()


class ExplodingNotifier:
    def __init__(self):
        self.calls = 0

    def notify(self, events):
        self.calls += 1
        raise RuntimeError("telegram exploded")


boom_notifier = ExplodingNotifier()
app.NOTIFIER = boom_notifier
app.run_check = ORIG_RUN_CHECK
got, alive = run_loop(store, 3)
app.NOTIFIER = ORIG_NOTIFIER
app.run_check = ORIG_RUN_CHECK
check(got >= 3, "3a. notifying raises: the loop finished %d cycles after the exception" % got)
check(alive, "3b. notifying raises: the monitor thread was still alive")
check(boom_notifier.calls >= 1, "3c. notifying raises: the notifier really was called (%d)" % boom_notifier.calls)
open_inc = [i for i in store.incidents if i.get("host_id") == hid and i.get("ended_at") is None]
check(len(open_inc) == 1, "3d. notifying raises: the incident is still recorded (%d)" % len(open_inc))

# ------------------------------------------------------- 4. the cycle status
store, hid = fresh()
app.run_check = lambda host: {"ok": True, "ms": 1.0, "via": "ping", "error": None}
status_calls = [0]


def exploding_status(ok, error=None, cycle_s=None):
    status_calls[0] += 1
    raise OSError("monitor state is locked")


store.note_monitor_cycle = exploding_status
mon = app.Monitor(store)
mon.start()
time.sleep(8.0)
alive = mon.is_alive()
mon.stop()
mon.join(5)
check(alive, "4a. cycle status raises: the monitor thread was still alive")
check(status_calls[0] >= 3,
      "4b. cycle status raises: the loop kept cycling (%d cycles attempted)" % status_calls[0])
app.run_check = ORIG_RUN_CHECK

# ------------------------------- 5. the one thing the try/except cannot catch
store, hid = fresh()
app.run_check = lambda host: {"ok": True, "ms": 1.0, "via": "ping", "error": None}


def dying_cycle(self):
    raise SystemExit("the loop was killed from outside")


app.Monitor._cycle = dying_cycle
dying = app.Monitor(store)
dying.start()
dying.join(5)
check(not dying.is_alive(), "5a. SystemExit really does kill the loop thread (that is why the supervisor exists)")

supervisor = app.Supervisor(store, {"monitor": lambda: app.Monitor(store)})
supervisor.start()
time.sleep(12.0)
restarts = int(supervisor.restarts.get("monitor") or 0)
supervisor.stop_event.set()
supervisor.join(5)
app.Monitor._cycle = ORIG_CYCLE
app.run_check = ORIG_RUN_CHECK
check(restarts >= 1, "5b. the supervisor restarted the dead monitor on its own (%d times)" % restarts)

# --------------------------------------- 6. a name lookup that never answers
store, hid = fresh()


def hanging_lookup(*args, **kwargs):
    time.sleep(60)
    raise AssertionError("the resolver should not be waited on")


real_getaddrinfo = socket.getaddrinfo
socket.getaddrinfo = hanging_lookup
try:
    t0 = time.time()
    tcp_result = app.check_tcp("device.that.never.resolves", 80)
    tcp_s = time.time() - t0
    t0 = time.time()
    http_result = app.check_http("http://device.that.never.resolves/", None)
    http_s = time.time() - t0
    app.run_check = lambda host: {"ok": True, "ms": 1.0, "via": "ping", "error": None}
    store.hosts[0]["target"] = "device.that.never.resolves"
    store.hosts[0]["kind"] = "tcp"
    got, alive = run_loop(store, 3)
finally:
    socket.getaddrinfo = real_getaddrinfo
    app.run_check = ORIG_RUN_CHECK
check(tcp_s < 4.0, "6a. a hanging name lookup returns from the TCP probe in %.2fs" % tcp_s)
check(tcp_result[0] is False and bool(tcp_result[2]),
      "6b. the TCP probe reports a DNS failure instead of hanging")
check(http_s < 4.0, "6c. a hanging name lookup returns from the HTTP probe in %.2fs" % http_s)
check(http_result[0] is False and bool(http_result[2]),
      "6d. the HTTP probe reports a DNS failure instead of hanging")
check(got >= 3 and alive, "6e. the loop kept cycling through a hanging lookup (%d cycles)" % got)
# a real name still resolves (checked without depending on what listens on a port)
local_ip, local_err = app.resolve_ipv4("localhost")
check(local_ip is not None and local_err is None,
      "6f. a real name still resolves: localhost -> %s" % (local_ip or "no address"))
check("DNS" not in (app.check_tcp("localhost", 80)[2] or ""),
      "6f2. checking localhost does not stop at the name lookup")
check(app.resolve_ipv4("127.0.0.1") == ("127.0.0.1", None), "6g. a literal IP is used as it is")

# ------------------------------------------- 7. what the dashboard reads
store, hid = fresh()
app.run_check = lambda host: {"ok": True, "ms": 1.0, "via": "ping", "error": None}
got, alive = run_loop(store, 2)
app.run_check = ORIG_RUN_CHECK
snap = store.snapshot()
mon = snap.get("monitor") or {}
check(mon.get("last_at") is not None, "7a. the snapshot carries the last cycle time")
check(mon.get("stalled") is False, "7b. a fresh loop is not marked stalled")
check(isinstance((snap.get("threads") or {}).get("monitor", {}).get("restarts"), int),
      "7c. the snapshot carries the loop restart count")
store.note_monitor_cycle(True, None, 0.1)
with store.lock:
    store.monitor_state["last_at"] = time.time() - 3600
snap_old = store.snapshot()
check((snap_old.get("monitor") or {}).get("stalled") is True,
      "7d. a loop an hour old is marked stalled for the dashboard")

print("")
if FAILS:
    print("%d check(s) failed:" % len(FAILS))
    for item in FAILS:
        print(" - " + item)
    shutil.rmtree(work, ignore_errors=True)
    sys.exit(1)
print("monitor resilience checks passed")
shutil.rmtree(work, ignore_errors=True)
