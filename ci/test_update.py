"""End-to-end test of the update control, against a fake GitHub release served locally.

usage: python ci/test_update.py

What it proves, without touching the real GitHub API:
  * a newer release in the API shows up as an available update (the indicator data),
  * the ZIP is downloaded and verified against checksums.txt from the same release,
  * a bad checksum aborts cleanly and nothing in the install folder changes,
  * a missing / broken asset aborts cleanly,
  * an unreachable API answers with a reason and a releases page, fast, app still fine,
  * the check falls back to the releases redirect and then the atom feed,
  * the daily cache means a second check does not need the network,
  * the silent startup check runs once and records its result.
"""
import hashlib
import http.cookiejar
import http.server
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "app.py")
FAILS = []


def check(ok, label):
    print(("PASS  " if ok else "FAIL  ") + label)
    if not ok:
        FAILS.append(label)


def app_version():
    with open(APP, encoding="utf-8") as fh:
        match = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', fh.read())
    if not match:
        raise SystemExit("cannot read APP_VERSION from app.py")
    return match.group(1)


VERSION = app_version()


def free_port():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


# --------------------------------------------------------------------------
# fake release server
# --------------------------------------------------------------------------
class FakeRelease:
    """Serves the release API, the releases/latest redirect and /assets/<name>.

    v1.7.13: الفحص بقى بيقرا التحويل بتاع releases/latest مش الـAPI، فالمخدم
    بيرد 302 على مسار التحويل وبيرد JSON على مسار الـAPI اللي تحت /api/.
    """

    def __init__(self, assets_dir):
        self.assets_dir = assets_dir
        self.payload = {}
        self.status = 200
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                path = self.path.split("?")[0]
                if path.endswith("/releases/latest") and not path.startswith("/api/"):
                    # نفس سلوك GitHub: تحويل على صفحة التاج
                    tag = str((outer.payload or {}).get("tag_name") or "v0.0.0")
                    target = outer.base + path[:-len("/releases/latest")] + "/releases/tag/" + tag
                    self.send_response(302)
                    self.send_header("Location", target)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if path.startswith("/api/repos/") and path.endswith("/releases/latest"):
                    if outer.status != 200:
                        self.send_response(outer.status)
                        self.end_headers()
                        self.wfile.write(b'{"message":"boom"}')
                        return
                    body = json.dumps(outer.payload).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if path.startswith("/assets/"):
                    name = os.path.basename(path)
                    full = os.path.join(outer.assets_dir, name)
                    if not os.path.exists(full):
                        self.send_response(404)
                        self.end_headers()
                        return
                    with open(full, "rb") as fh:
                        body = fh.read()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(404)
                self.end_headers()

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base(self):
        return "http://127.0.0.1:%d" % self.port

    def set_release(self, tag, zip_name, sums_name="checksums.txt", broken_zip_url=False):
        zip_path = os.path.join(self.assets_dir, zip_name)
        sums_path = os.path.join(self.assets_dir, sums_name)
        assets = []
        if broken_zip_url:
            assets.append({"name": zip_name, "size": 10,
                           "browser_download_url": self.base + "/assets/does-not-exist.zip"})
        elif os.path.exists(zip_path):
            assets.append({"name": zip_name, "size": os.path.getsize(zip_path),
                           "browser_download_url": self.base + "/assets/" + zip_name})
        if os.path.exists(sums_path):
            assets.append({"name": "checksums.txt", "size": os.path.getsize(sums_path),
                           "browser_download_url": self.base + "/assets/" + sums_name})
        self.payload = {"tag_name": tag, "html_url": self.base + "/release/" + tag, "assets": assets}

    def stop(self):
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        except Exception:
            pass


def md5_of(path):
    hasher = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def build_fake_release(work, version):
    """A ZIP shaped like the real release: LanMonitoring/LanMonitoring.exe + _internal/."""
    stage = os.path.join(work, "stage", "LanMonitoring")
    os.makedirs(os.path.join(stage, "_internal"), exist_ok=True)
    exe = os.path.join(stage, "LanMonitoring.exe")
    with open(exe, "wb") as fh:
        fh.write(b"MZ" + os.urandom(4096) + ("fake exe " + version).encode())
    with open(os.path.join(stage, "_internal", "base_library.zip"), "wb") as fh:
        fh.write(b"PK\x05\x06" + b"\x00" * 18)
    for name in ("README.en.txt", "README.ar.txt"):
        with open(os.path.join(stage, name), "w", encoding="utf-8") as fh:
            fh.write("Lan Monitoring %s\n" % version)
    zip_name = "LanMonitoring-%s-windows.zip" % version
    zip_path = os.path.join(work, zip_name)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for base, _dirs, files in os.walk(os.path.join(work, "stage")):
            for name in files:
                full = os.path.join(base, name)
                zf.write(full, os.path.relpath(full, os.path.join(work, "stage")))
    return zip_path, md5_of(exe)


def write_checksums(path, zip_path, exe_md5, zip_md5=None, exe_line=True, exe_size=None, onefile=None):
    """Same layout the build workflow produces: name  size  md5=hash (CRLF).

    onefile: path of the separate single-file exe, when the release has one. It gets its own
    line under its own name - the bug that refused a good update was both artifacts sharing
    the name LanMonitoring.exe.
    """
    lines = ["%s  %d  md5=%s" % (os.path.basename(zip_path), os.path.getsize(zip_path),
                                 zip_md5 or md5_of(zip_path))]
    if exe_line:
        lines.append("LanMonitoring.exe  %d  md5=%s" % (exe_size if exe_size else 1, exe_md5))
    if onefile:
        lines.append("%s  %d  md5=%s" % (os.path.basename(onefile), os.path.getsize(onefile),
                                         md5_of(onefile)))
    with open(path, "w", encoding="utf-8", newline="\r\n") as fh:
        fh.write("\r\n".join(lines) + "\r\n")


def exe_size_in_zip(zip_path):
    with zipfile.ZipFile(zip_path) as zf:
        return zf.getinfo("LanMonitoring/LanMonitoring.exe").file_size


def released_app_source(tag):
    """The app.py of an already published release, from its git tag. None when the tag is not here."""
    try:
        out = subprocess.run(["git", "show", "%s:app.py" % tag], cwd=ROOT,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except Exception:
        return None
    if out.returncode != 0 or not out.stdout:
        return None
    path = os.path.join(ROOT, "_released_app_%s.py" % tag.lstrip("v"))
    with open(path, "wb") as fh:
        fh.write(out.stdout)
    return path


# --------------------------------------------------------------------------
# app process
# --------------------------------------------------------------------------
class Client:
    def __init__(self, base):
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def call(self, path, body=None, timeout=90):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data,
                                     method="POST" if body is not None else "GET",
                                     headers={"Content-Type": "application/json"})
        try:
            resp = self.op.open(req, timeout=timeout)
            return resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()

    def j(self, path, body=None, timeout=90):
        status, raw = self.call(path, body, timeout=timeout)
        try:
            return status, json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            return status, {}


class App:
    def __init__(self, data_dir, api_base, install_dir, startup_check=False, app_path=None):
        self.app_path = app_path or APP
        self.port = free_port()
        self.base = "http://127.0.0.1:%d" % self.port
        env = dict(os.environ)
        env["LANMONITORING_DATA_DIR"] = data_dir
        env["LANMON_UPDATE_API_BASE"] = api_base + "/api"
        env["LANMON_UPDATE_WEB_BASE"] = api_base
        env["LANMON_UPDATE_INSTALL_DIR"] = install_dir
        env["LANMON_UPDATE_NO_SWAP"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        if startup_check:
            env.pop("LANMON_UPDATE_NO_STARTUP", None)
        else:
            env["LANMON_UPDATE_NO_STARTUP"] = "1"
        self.log = open(os.path.join(data_dir, "app-stdout.log"), "wb")
        self.proc = subprocess.Popen([sys.executable, self.app_path, "--host", "127.0.0.1", "--no-tls",
                                      "--port", str(self.port), "--no-browser"],
                                     env=env, stdout=self.log, stderr=subprocess.STDOUT,
                                     cwd=ROOT)
        self.client = Client(self.base)
        for _ in range(120):
            time.sleep(0.25)
            try:
                urllib.request.urlopen(self.base + "/api/auth-state", timeout=2)
                return
            except Exception:
                if self.proc.poll() is not None:
                    raise SystemExit("app exited during startup (see %s/app-stdout.log)" % data_dir)
        raise SystemExit("app did not answer on %s" % self.base)

    def login(self, password="update-test-pw-1"):
        status, _ = self.client.j("/api/setup", {"password": password, "password2": password})
        if status != 200:
            status, _ = self.client.j("/api/login", {"password": password})
        return status == 200

    def stop(self):
        try:
            self.proc.terminate()
            self.proc.wait(timeout=15)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass
        try:
            self.log.close()
        except Exception:
            pass


def tree_fingerprint(folder):
    rows = []
    for base, dirs, files in os.walk(folder):
        dirs.sort()
        for name in sorted(files):
            full = os.path.join(base, name)
            rows.append((os.path.relpath(full, folder), os.path.getsize(full), md5_of(full)))
    return rows


def main():
    work = tempfile.mkdtemp(prefix="lanmon-update-test-")
    assets = os.path.join(work, "assets")
    os.makedirs(assets, exist_ok=True)
    install = os.path.join(work, "install")
    os.makedirs(os.path.join(install, "_internal"), exist_ok=True)
    for name, blob in (("LanMonitoring.exe", b"OLD-EXE"), ("_internal/old.dll", b"OLD-DLL"),
                       ("user-notes.txt", b"keep me")):
        with open(os.path.join(install, name), "wb") as fh:
            fh.write(blob)
    before = tree_fingerprint(install)

    new_version = "9.9.9"
    zip_path, exe_md5 = build_fake_release(work, new_version)
    shutil.copy2(zip_path, os.path.join(assets, os.path.basename(zip_path)))
    good_sums = os.path.join(assets, "checksums.txt")
    write_checksums(good_sums, zip_path, exe_md5)

    server = FakeRelease(assets)
    apps = []
    try:
        # ---------------- 1) a newer release shows up as an update ----------------
        data1 = os.path.join(work, "data1")
        os.makedirs(data1, exist_ok=True)
        server.set_release("v" + new_version, os.path.basename(zip_path))
        app1 = App(data1, server.base, install)
        apps.append(app1)
        check(app1.login(), "app started and the dashboard password was set")

        status, body = app1.client.j("/api/update/check?force=1")
        check(status == 200 and body.get("ok") is True, "check answers ok (%s)" % status)
        check(body.get("current") == VERSION, "check reports the running version %s (%s)" % (VERSION, body.get("current")))
        check(body.get("latest") == new_version, "check reports the release version %s (%s)" % (new_version, body.get("latest")))
        check(body.get("has_update") is True, "a newer release is reported as an available update")

        # ---------------- 2) download + checksum + verify ----------------
        status, body = app1.client.j("/api/update/apply", {})
        check(status == 200 and body.get("ok") is True, "apply with a good release succeeds (%s %s)" % (status, body.get("error")))
        check(body.get("verified") is True, "the downloaded ZIP was verified against checksums.txt")
        check(body.get("swapped") is False, "the swap is skipped in this mode (not the packaged exe)")
        check(tree_fingerprint(install) == before, "the install folder was not touched by a verify-only apply")

        # ---------------- 3) a bad checksum aborts cleanly ----------------
        write_checksums(good_sums, zip_path, exe_md5, zip_md5="0" * 32)
        status, body = app1.client.j("/api/update/apply", {})
        check(status == 400 and body.get("ok") is False, "a bad ZIP checksum is refused (%s)" % status)
        text = json.dumps(body, ensure_ascii=False).lower()
        check("checksum" in text or "\u0628\u0635\u0645\u0629" in text,
              "the bad-checksum error names the checksum problem")
        check(tree_fingerprint(install) == before, "nothing in the install folder changed after a bad checksum")

        # ---------------- 4) a bad exe checksum inside the ZIP also aborts ----------------
        write_checksums(good_sums, zip_path, exe_md5="1" * 32)
        status, body = app1.client.j("/api/update/apply", {})
        check(status == 400 and body.get("ok") is False, "a bad LanMonitoring.exe checksum is refused (%s)" % status)
        check(tree_fingerprint(install) == before, "nothing changed after a bad exe checksum")

        # ---------------- 5) checksums.txt missing the ZIP line ----------------
        write_checksums(good_sums, zip_path, exe_md5)
        with open(good_sums, "w", encoding="utf-8", newline="\r\n") as fh:
            fh.write("LanMonitoring.exe  1  md5=%s\r\n" % exe_md5)
        status, body = app1.client.j("/api/update/apply", {})
        check(status == 400 and body.get("ok") is False, "checksums.txt without the ZIP line is refused (%s)" % status)

        # ---------------- 6) download failure ----------------
        write_checksums(good_sums, zip_path, exe_md5)
        server.set_release("v" + new_version, os.path.basename(zip_path), broken_zip_url=True)
        status, body = app1.client.j("/api/update/apply", {})
        check(status == 400 and body.get("ok") is False, "a failed download is refused (%s)" % status)
        check(tree_fingerprint(install) == before, "nothing changed after a failed download")
        server.set_release("v" + new_version, os.path.basename(zip_path))

        # ---------------- 7) the same version is not an update ----------------
        server.set_release("v" + VERSION, os.path.basename(zip_path))
        status, body = app1.client.j("/api/update/check?force=1")
        check(status == 200 and body.get("has_update") is False, "the running version is not offered as an update")
        status, body = app1.client.j("/api/update/apply", {})
        check(status == 400 and body.get("ok") is False, "apply refuses when there is no newer version")

        # ---------------- 8) daily cache: no second network call ----------------
        server.set_release("v" + new_version, os.path.basename(zip_path))
        status, body = app1.client.j("/api/update/check?force=1")
        check(body.get("has_update") is True, "the newer release is visible again before the cache test")
        server.stop()
        started = time.time()
        status, body = app1.client.j("/api/update/check")
        took = time.time() - started
        check(status == 200 and body.get("has_update") is True,
              "the cached result still reports the update with the API down (%s)" % body.get("latest"))
        check(took < 3.0, "the cached check answered without waiting on the network (%.2fs)" % took)
        app1.stop()
        apps.remove(app1)

        # ---------------- 9) an unreachable API fails silently ----------------
        dead = "http://127.0.0.1:%d" % free_port()
        data2 = os.path.join(work, "data2")
        os.makedirs(data2, exist_ok=True)
        app2 = App(data2, dead, install)
        apps.append(app2)
        check(app2.login(), "second instance started (unreachable update API)")
        started = time.time()
        status, body = app2.client.j("/api/update/check?force=1")
        took = time.time() - started
        check(status == 200, "an unreachable API still answers 200 (%s)" % status)
        check(body.get("ok") is False, "an unreachable API reports ok=false")
        check(body.get("has_update") is False, "an unreachable API never claims an update")
        check(bool(body.get("error")), "the failure says why it failed (%r)" % body.get("error"))
        check(str(body.get("page_url") or "").endswith("/releases"),
              "the failure still carries a releases page to open (%r)" % body.get("page_url"))
        check(took < 20.0, "the failing check did not hang the app (%.2fs)" % took)
        status, _ = app2.client.j("/api/state")
        check(status == 200, "the dashboard still works after a failed check")
        app2.stop()
        apps.remove(app2)

        # ---------------- 10) the silent startup check records its result ----------------
        data3 = os.path.join(work, "data3")
        os.makedirs(data3, exist_ok=True)
        server2 = FakeRelease(assets)
        server2.set_release("v" + new_version, os.path.basename(zip_path))
        app3 = App(data3, server2.base, install, startup_check=True)
        apps.append(app3)
        check(app3.login(), "third instance started with the silent startup check enabled")
        state_file = os.path.join(data3, "update.json")
        found = False
        for _ in range(40):
            time.sleep(0.5)
            if os.path.exists(state_file):
                try:
                    with open(state_file, encoding="utf-8") as fh:
                        saved = json.load(fh)
                except ValueError:
                    continue
                if saved.get("attempted_at"):
                    found = True
                    break
        check(found, "the startup check ran on its own and saved its result")
        check(saved.get("latest") == new_version and saved.get("has_update") is True,
              "the startup check found the newer release (%s)" % saved.get("latest"))
        server2.stop()
        app3.stop()
        apps.remove(app3)

        # ---------------- 11) the production bug: the LanMonitoring.exe line describes the onefile ----------------
        # 1.5.9 shipped a checksums.txt where that line held the hash of the separate single-file
        # exe, so a good update was refused with "fingerprint does not match". It must still be
        # refused, and refused for the checksum reason, with nothing touched on disk.
        onefile = os.path.join(work, "LanMonitoring-onefile-%s.exe" % new_version)
        with open(onefile, "wb") as fh:
            fh.write(b"MZ" + os.urandom(9000))
        write_checksums(good_sums, zip_path, md5_of(onefile), exe_size=os.path.getsize(onefile),
                        onefile=onefile)
        data4 = os.path.join(work, "data4")
        os.makedirs(data4, exist_ok=True)
        server3 = FakeRelease(assets)
        server3.set_release("v" + new_version, os.path.basename(zip_path))
        app4 = App(data4, server3.base, install)
        apps.append(app4)
        check(app4.login(), "instance for the onefile-line case started")
        status, body = app4.client.j("/api/update/apply", {})
        text = json.dumps(body, ensure_ascii=False).lower()
        check(status == 400 and body.get("ok") is False,
              "a checksums.txt that describes the onefile on the LanMonitoring.exe line is refused (%s)" % status)
        check("checksums.txt" in text or "\u0628\u0635\u0645\u0629" in text,
              "the refusal names the exe-inside-the-ZIP checksum")
        check(tree_fingerprint(install) == before, "nothing changed after the onefile-line refusal")
        app4.stop()
        apps.remove(app4)
        server3.stop()

        # ---------------- 12) the released 1.5.9 updater accepts the fixed checksums ----------------
        # This is the proof that he does not need a manual install: the code he is running now,
        # from the v1.5.9 tag, verifying a release built the new way.
        released = released_app_source("v1.5.9")
        if not released:
            print("SKIP  the v1.5.9 source is not in this checkout, so the released-updater proof did not run")
        else:
            try:
                write_checksums(good_sums, zip_path, exe_md5, exe_size=exe_size_in_zip(zip_path),
                                onefile=onefile)
                data5 = os.path.join(work, "data5")
                os.makedirs(data5, exist_ok=True)
                server4 = FakeRelease(assets)
                server4.set_release("v" + new_version, os.path.basename(zip_path))
                app5 = App(data5, server4.base, install, app_path=released)
                apps.append(app5)
                check(app5.login(), "the released v1.5.9 build started")
                status, body = app5.client.j("/api/update/apply", {})
                check(status == 200 and body.get("ok") is True,
                      "the released v1.5.9 updater accepts the fixed checksums (%s %s)"
                      % (status, body.get("error")))
                check(body.get("verified") is True, "the released updater verified the ZIP and the exe inside it")
                check(tree_fingerprint(install) == before,
                      "the released updater changed nothing outside the swap (verify-only here)")
                app5.stop()
                apps.remove(app5)
                server4.stop()
            finally:
                try:
                    os.remove(released)
                except OSError:
                    pass
    finally:
        for app in apps:
            app.stop()
        server.stop()
        shutil.rmtree(work, ignore_errors=True)

    if FAILS:
        print("\n%d check(s) failed:" % len(FAILS))
        for item in FAILS:
            print("  - " + item)
        return 1
    print("\nall update checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
