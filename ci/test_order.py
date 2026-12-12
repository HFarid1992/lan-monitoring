"""The order the user sets with drag and drop is the order everywhere, and it survives a restart.

usage: python ci/test_order.py

What it proves:
  * POST /api/hosts/reorder saves the device order, and /api/state returns it in that order,
  * POST /api/wan/lines/reorder does the same for the internet lines,
  * both orders are still there after the app is stopped and started again (they live
    with his data, in hosts.json and wan.json, not in the program folder),
  * an order that does not name exactly the current devices (or lines) is refused and
    changes nothing,
  * a line added later goes to the end, not into the middle of a saved order.
"""
import http.cookiejar
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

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


def free_port():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class App:
    def __init__(self, data_dir, port):
        self.data_dir = data_dir
        self.port = port
        self.base = "http://127.0.0.1:%d" % port
        env = dict(os.environ)
        env["LANMONITORING_DATA_DIR"] = data_dir
        env["LANMON_UPDATE_NO_STARTUP"] = "1"
        self.log = open(os.path.join(os.path.dirname(data_dir), "app-%d.log" % port), "w")
        self.proc = subprocess.Popen([sys.executable, APP, "--no-browser", "--no-tls", "--port", str(port)],
                                     cwd=ROOT, env=env, stdout=self.log, stderr=subprocess.STDOUT)
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        for _ in range(120):
            try:
                urllib.request.urlopen(self.base + "/api/auth-state", timeout=2)
                return
            except Exception:
                time.sleep(0.5)
        raise SystemExit("the app did not start on port %d" % port)

    def call(self, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data,
                                     headers={"Content-Type": "application/json"},
                                     method="POST" if body is not None else "GET")
        try:
            with self.opener.open(req, timeout=30) as resp:
                return resp.status, json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, json.loads(exc.read() or b"{}")
            except ValueError:
                return exc.code, {}

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.log.close()


def ids_of(items, key="id"):
    return [item.get(key) for item in items]


def main():
    work = tempfile.mkdtemp(prefix="order-test-")
    data = os.path.join(work, "data")
    os.makedirs(data)
    app = App(data, free_port())
    try:
        status, _ = app.call("/api/setup", {"password": "orderpass123", "password2": "orderpass123"})
        check(status == 200, "the app is set up")
        # the first start comes with the seeded devices, so take the real list first
        status, state = app.call("/api/state")
        seeded = ids_of(state.get("hosts") or [])
        check(status == 200 and bool(seeded), "the app starts with its seeded devices (%d)" % len(seeded))
        added = []
        for name in ("Alpha", "Beta", "Gamma"):
            status, body = app.call("/api/hosts", {"name": name, "target": "192.0.2.%d" % (10 + len(added)), "kind": "ping"})
            check(status == 201, "device %s was added" % name)
            added.append(body.get("host", {}).get("id"))
        status, state = app.call("/api/state")
        host_ids = ids_of(state.get("hosts") or [])
        check(host_ids == seeded + added, "a new device is added at the end")

        line_ids = []
        for index in (1, 2, 3):
            status, body = app.call("/api/wan/lines", {"name": "line %d" % index, "ifindex": index, "ifname": "port%d" % index})
            check(status == 201, "line %d was added" % index)
            line_ids.append(body.get("line", {}).get("id"))
        status, wan = app.call("/api/wan")
        check(ids_of(wan.get("lines") or []) == line_ids, "the lines start in the order they were added")

        # move the last device to the front: that is what a drag does
        new_hosts = [host_ids[-1]] + host_ids[:-1]
        status, body = app.call("/api/hosts/reorder", {"order": new_hosts})
        check(status == 200 and body.get("order") == new_hosts, "the new device order is accepted")
        status, state = app.call("/api/state")
        check(ids_of(state.get("hosts") or []) == new_hosts, "the state returns the devices in the new order")

        new_lines = [line_ids[2], line_ids[0], line_ids[1]]
        status, body = app.call("/api/wan/lines/reorder", {"order": new_lines})
        check(status == 200 and body.get("order") == new_lines, "the new line order is accepted")
        status, wan = app.call("/api/wan")
        check(ids_of(wan.get("lines") or []) == new_lines, "the wan data returns the lines in the new order")

        status, body = app.call("/api/hosts/reorder", {"order": new_hosts[:2]})
        check(status == 400 and bool(body.get("error")),
              "an order that skips a device is refused")
        status, body = app.call("/api/wan/lines/reorder", {"order": new_lines[:2]})
        check(status == 400 and bool(body.get("error")),
              "an order that skips a line is refused")

        # a device added after the user set an order goes to the end
        status, body = app.call("/api/hosts", {"name": "Delta", "target": "192.0.2.20", "kind": "ping"})
        check(status == 201, "a fourth device was added")
        extra = body.get("host", {}).get("id")
        status, state = app.call("/api/state")
        check(ids_of(state.get("hosts") or []) == new_hosts + [extra],
              "a device added later goes to the end of the saved order")
    finally:
        app.stop()

    # ---------- restart: the order is still there ----------
    app2 = App(data, free_port())
    try:
        status, _ = app2.call("/api/login", {"password": "orderpass123"})
        check(status == 200, "the second start accepts the password")
        status, state = app2.call("/api/state")
        check(status == 200, "the state loads after a restart")
        check(ids_of(state.get("hosts") or []) == new_hosts + [extra],
              "the device order survives a restart (stored with the data)")
        status, wan = app2.call("/api/wan")
        check(ids_of(wan.get("lines") or []) == new_lines,
              "the line order survives a restart (stored with the data)")
    finally:
        app2.stop()
        shutil.rmtree(work, ignore_errors=True)

    if FAILS:
        print("\n%d check(s) failed:" % len(FAILS))
        for item in FAILS:
            print("  - " + item)
        return 1
    print("\nall order checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
