"""v1.7.2: a fresh install starts in English and light, an existing choice is kept.

usage: python ci/test_defaults.py <exe|app.py> <workdir>
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

TARGET, WORK = sys.argv[1], os.path.abspath(sys.argv[2])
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


def run(data_dir, body):
    port = free_port()
    base = "http://127.0.0.1:%d" % port
    if TARGET.lower().endswith(".py"):
        cmd = [sys.executable, TARGET, "--no-browser", "--no-tls", "--port", str(port), "--data-dir", data_dir]
    else:
        cmd = [TARGET, "--no-browser", "--no-tls", "--port", str(port), "--data-dir", data_dir]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(120):
            time.sleep(0.5)
            try:
                urllib.request.urlopen(base + "/api/auth-state", timeout=2)
                break
            except Exception:
                pass
        return body(base)
    finally:
        try:
            if TARGET.lower().endswith(".py"):
                proc.terminate()
            else:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
        except Exception:
            pass
        time.sleep(1.0)


def settings_of(base):
    import http.cookiejar
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    body = json.dumps({"password": "defaults-pass-1", "password2": "defaults-pass-1"}).encode()
    try:
        op.open(urllib.request.Request(base + "/api/setup", data=body, method="POST",
                                       headers={"Content-Type": "application/json"}), timeout=30)
    except Exception:
        pass
    state = json.loads(op.open(base + "/api/state", timeout=30).read().decode("utf-8"))
    return state.get("settings") or {}


def main():
    shutil.rmtree(WORK, ignore_errors=True)
    fresh = os.path.join(WORK, "fresh")
    os.makedirs(fresh)
    got = run(fresh, settings_of)
    check(got.get("lang") == "en", "a fresh data folder starts in English (%s)" % got.get("lang"))
    check(got.get("theme") == "light", "a fresh data folder starts in the light theme (%s)" % got.get("theme"))

    existing = os.path.join(WORK, "existing")
    os.makedirs(existing)
    json.dump({"lang": "ar", "theme": "dark"}, open(os.path.join(existing, "settings.json"), "w", encoding="utf-8"))
    got = run(existing, settings_of)
    check(got.get("lang") == "ar", "an existing language choice is kept (%s)" % got.get("lang"))
    check(got.get("theme") == "dark", "an existing theme choice is kept (%s)" % got.get("theme"))

    # ملف من قبل ما مفتاحي اللغة والثيم يتولدوا: لازم يفضل عربي وغامق.
    legacy = os.path.join(WORK, "legacy")
    os.makedirs(legacy)
    json.dump({"interval": 60, "brand_name": "ExampleCo"}, open(os.path.join(legacy, "settings.json"), "w", encoding="utf-8"))
    got = run(legacy, settings_of)
    check(got.get("lang") == "ar", "a profile without the language key stays Arabic (%s)" % got.get("lang"))
    check(got.get("theme") == "dark", "a profile without the theme key stays dark (%s)" % got.get("theme"))
    check(got.get("interval") == 60, "and its other saved settings are untouched (%s)" % got.get("interval"))

    if FAILS:
        print("\n%d check(s) failed" % len(FAILS))
        return 1
    print("\ndefault language and theme checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
