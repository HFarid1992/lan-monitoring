"""v1.7.2: Restore factory default, proved on the built exe.

What it proves, in order:
  * a request with nothing ticked is refused and nothing is deleted,
  * a partial wipe (the logs only) deletes the logs and leaves the devices, the
    lines and the settings exactly as they were,
  * that partial wipe's offered backup exists, holds the data from before the
    wipe, and is accepted by the app's own restore validation,
  * "delete all data" without the typed word is refused, and nothing is deleted,
  * a wipe with the backup unticked really takes no backup,
  * "delete all data" with RESTORE wipes the devices, the lines, the logs and the
    settings, and the offered backup restores the settings that were wiped,
  * the dashboard password survives every wipe: the session still works and the
    dashboard is still protected.

usage: python ci/test_factory_reset.py <exe|app.py> <workdir> <version>
"""
import http.cookiejar
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

TARGET, WORK, VERSION = sys.argv[1], os.path.abspath(sys.argv[2]), sys.argv[3]
DATA = os.path.join(WORK, "data")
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


PORT = free_port()
BASE = "http://127.0.0.1:%d" % PORT
PASSWORD = "factory-pass-1"


class Client:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def j(self, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(BASE + path, data=data, method="POST" if body is not None else "GET",
                                     headers={"Content-Type": "application/json"})
        try:
            r = self.op.open(req, timeout=60)
            raw = r.read()
            return r.status, (json.loads(raw.decode("utf-8")) if raw else {})
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                return exc.code, json.loads(raw.decode("utf-8"))
            except Exception:
                return exc.code, {}


HOSTS = [
    {"id": "h1", "name": "Router", "target": "192.168.10.1", "kind": "ping", "port": None},
    {"id": "h2", "name": "Switch", "target": "192.168.10.2", "kind": "ping", "port": None},
    {"id": "h3", "name": "Server", "target": "192.168.10.3", "kind": "ping", "port": None},
]
WAN = {"lines": [{"id": "w1", "name": "Line 1", "host": "198.51.100.7", "community": "public", "port": 161,
                  "interval": 40}],
       "events": []}
INCIDENTS = [
    {"id": "i1", "host_id": "h1", "host_name": "Router", "started_at": 1765000000, "ended_at": 1765000060,
     "duration": 60, "kind": "down"},
    {"id": "i2", "host_id": "h2", "host_name": "Switch", "started_at": 1765001000, "ended_at": 1765001120,
     "duration": 120, "kind": "down"},
]
SETTINGS = {"interval": 45, "lang": "en", "theme": "light", "tg_enabled": True,
            "tg_token": "123456:SECRET-FACTORY-TOKEN", "tg_chat": "98765"}


def seed():
    os.makedirs(DATA, exist_ok=True)
    json.dump(HOSTS, open(os.path.join(DATA, "hosts.json"), "w", encoding="utf-8"))
    json.dump(WAN, open(os.path.join(DATA, "wan.json"), "w", encoding="utf-8"))
    json.dump({"version": 1, "incidents": INCIDENTS}, open(os.path.join(DATA, "incidents.json"), "w", encoding="utf-8"))
    json.dump(SETTINGS, open(os.path.join(DATA, "settings.json"), "w", encoding="utf-8"))


def backups():
    folder = os.path.join(DATA, "backups")
    if not os.path.isdir(folder):
        return []
    # v1.8.7: النسخة بقت ملفين — JSON للبيانات وzip للسجلات — فبنعدّ نسخ البيانات بس
    return sorted(os.path.join(folder, name) for name in os.listdir(folder)
                  if name.endswith(".json") or name.endswith(".json.gz"))


def start():
    env = dict(os.environ)
    env.pop("LANMONITORING_DATA_DIR", None)
    if TARGET.lower().endswith(".py"):
        cmd = [sys.executable, TARGET, "--no-browser", "--no-tls", "--port", str(PORT), "--data-dir", DATA]
    else:
        cmd = [TARGET, "--no-browser", "--no-tls", "--port", str(PORT), "--data-dir", DATA]
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(120):
        time.sleep(0.5)
        try:
            urllib.request.urlopen(BASE + "/api/auth-state", timeout=2)
            return proc
        except Exception:
            pass
    raise SystemExit("the app did not start")


def stop(proc):
    try:
        if TARGET.lower().endswith(".py"):
            proc.terminate()
        else:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    except Exception:
        pass
    for _ in range(20):
        try:
            urllib.request.urlopen(BASE + "/api/auth-state", timeout=1)
            time.sleep(0.3)
        except Exception:
            break


def main():
    if os.path.isdir(WORK):
        shutil.rmtree(WORK, ignore_errors=True)
    seed()
    proc = start()
    try:
        c = Client()
        st, _ = c.j("/api/setup", {"password": PASSWORD, "password2": PASSWORD})
        check(st == 200, "the dashboard password is set")
        st, state = c.j("/api/state")
        check(st == 200 and len(state.get("hosts") or []) == 3, "the seeded devices are there before anything is wiped")

        # ---- 1. nothing ticked
        st, res = c.j("/api/reset/factory", {"scopes": [], "backup": True})
        check(st == 400 and not res.get("ok"), "a wipe with nothing ticked is refused (%s %s)" % (st, res.get("error")))
        check(len(backups()) == 0, "nothing was backed up or deleted when the request was refused")

        # ---- 2. the logs only: a partial wipe
        before = len(backups())
        st, res = c.j("/api/reset/factory", {"scopes": {"incidents": True}, "backup": True})
        check(st == 200 and res.get("ok"), "wiping the incident log only succeeds (%s)" % (res.get("error") or res.get("wiped")))
        check(res.get("wiped") == ["incidents"], "only the incident log is named as wiped (%s)" % res.get("wiped"))
        check(res.get("took_backup") and os.path.exists(res.get("backup") or ""), "the offered backup was written")
        st, state = c.j("/api/state")
        check(len(state.get("hosts") or []) == 3, "the devices survived an incident-log-only wipe")
        st, wan = c.j("/api/wan")
        st, incidents = c.j("/api/incidents")
        check(len((wan or {}).get("lines") or []) == 1, "the internet lines survived an incident-log-only wipe")
        check((state.get("settings") or {}).get("interval") == 45, "the settings survived an incident-log-only wipe")
        # الأجهزة اللي في الملف مش موصولة، فالمونيتور بيكتب حوادث جديدة على طول —
        # المهم إن الحوادث القديمة اللي كانت متسجلة قبل المسح اختفت.
        left = {item.get("id") for item in ((incidents or {}).get("incidents") or [])}
        check(not ({"i1", "i2"} & left), "the incidents from before the wipe are gone (%d entries now, none of them old)" % len(left))
        files = backups()
        check(len(files) == before + 1, "exactly one backup was written (%d)" % len(files))

        # ---- 3. the backup from before the wipe restores
        blob = open(files[-1], "rb").read().decode("utf-8")
        payload = json.loads(blob)
        old_hosts = (payload.get("data") or {}).get("hosts") or []
        old_incidents = (payload.get("data") or {}).get("incidents") or []
        check(len(old_hosts) == 3, "the backup holds the three devices from before the wipe (%d)" % len(old_hosts))
        ids = {item.get("id") for item in old_incidents}
        check({"i1", "i2"} <= ids, "the backup holds the two incidents from before the wipe (%d in all)" % len(old_incidents))
        st, val = c.j("/api/backup/validate", {"file": blob, "password": ""})
        check(st == 200 and val.get("token"), "the app's own restore accepts that backup (%s %s)" % (st, val.get("error")))

        # ---- 4. delete all data needs the typed word
        # v1.9.7: الليستة بتيجي من /api/state (factory_items) — لو كبرت في إصدار
        # جاي، الاختبار بيفضل بيجرّب «كل الداتا» فعلاً بدل ما يجرّب نصها.
        st, state = c.j("/api/state")
        ALL_ITEMS = state.get("factory_items") or [
            "devices", "lines", "lan", "incidents", "line_events", "readings", "activity",
            "applog", "monitoring", "netcheck", "alerts", "telegram", "syslog", "snmp",
            "appearance", "branding", "autobackup", "users", "tls"]
        check(len(ALL_ITEMS) >= 10, "the app reports the factory reset items (%d)" % len(ALL_ITEMS))
        st, res = c.j("/api/reset/factory", {"scopes": {k: True for k in ALL_ITEMS},
                                             "confirm": "yes", "backup": True})
        check(st == 400 and res.get("needs_typed_confirm"),
              "delete all data without the typed word is refused (%s %s)" % (st, res.get("error")))
        st, state = c.j("/api/state")
        check(len(state.get("hosts") or []) == 3, "nothing was deleted when the typed word was missing")
        check((state.get("settings") or {}).get("interval") == 45, "the settings were untouched by the refused request")

        # ---- 5. a partial wipe with the backup unticked takes no backup
        before = len(backups())
        st, res = c.j("/api/reset/factory", {"scopes": {"devices": True, "lines": True}, "backup": False})
        check(st == 200 and res.get("ok"), "a devices+lines wipe succeeds without a typed word")
        check(res.get("took_backup") is False, "the wipe reports that no backup was taken")
        check(len(backups()) == before, "no backup file was written when the backup was unticked")
        st, state = c.j("/api/state")
        check(not (state.get("hosts") or []), "the devices are gone")
        st, wan = c.j("/api/wan")
        check(not ((wan or {}).get("lines") or []), "the lines are gone")
        check((state.get("settings") or {}).get("interval") == 45, "the settings are still there after a partial wipe")

        # ---- 6. delete all data with RESTORE
        before = len(backups())
        st, res = c.j("/api/reset/factory", {"scopes": {k: True for k in ALL_ITEMS},
                                             "confirm": "RESTORE", "backup": True})
        check(st == 200 and res.get("ok") and res.get("all"), "delete all data with the typed word succeeds (%s)" % (res.get("error") or res.get("wiped")))
        check(sorted(res.get("wiped") or []) == sorted(ALL_ITEMS),
              "every scope is named as wiped (%s)" % res.get("wiped"))
        st, state = c.j("/api/state")
        check((state.get("settings") or {}).get("interval") == 30, "the settings are back to their defaults")
        check((state.get("settings") or {}).get("tg_enabled") is False, "the Telegram settings are back to their defaults")
        check((state.get("settings") or {}).get("lang") == "en", "the language default is English after the wipe")
        check((state.get("settings") or {}).get("theme") == "light", "the theme default is light after the wipe")
        check(not (state.get("hosts") or []), "the devices are gone after the full wipe")
        files = backups()
        check(len(files) == before + 1, "the full wipe wrote its own backup")
        payload = json.loads(open(files[-1], "rb").read().decode("utf-8"))
        saved_settings = (payload.get("data") or {}).get("settings") or {}
        check(saved_settings.get("interval") == 45, "the full-wipe backup restores the settings that were wiped")
        check(saved_settings.get("tg_token") == SETTINGS["tg_token"], "the full-wipe backup carries the Telegram token")

        # ---- 7. the dashboard password survives every wipe
        st, auth = c.j("/api/auth-state")
        check(st == 200 and auth.get("authenticated") is True, "the signed-in session still works after the wipes")
        check(auth.get("needs_setup") is False, "the dashboard still has its password (no first-run setup screen)")
        fresh = Client()
        st, _ = fresh.j("/api/login", {"password": PASSWORD})
        check(st == 200, "the same password still logs in")
        st, _ = fresh.j("/api/login", {"password": "wrong-password"})
        check(st == 401, "a wrong password is still refused")
    finally:
        stop(proc)

    if FAILS:
        print("\n%d check(s) failed" % len(FAILS))
        for name in FAILS:
            print("  - " + name)
        return 1
    print("\nfactory reset checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
