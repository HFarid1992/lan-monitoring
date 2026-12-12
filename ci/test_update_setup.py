"""v1.7.1: the in-app update works like VLC's, proved on the packaged exe.

usage: python ci/test_update_setup.py EXE SETUP VERSION [INSTALLED_DIR]   (Windows, after the build)

The Update button no longer swaps files itself. It downloads the release's setup
exe, checks it against checksums.txt, opens it, and the running copy gets out of
the way; the setup is what stops the service, replaces the files in the same
folder, and brings the service back. This test proves that whole path on the
built exe:

  * a fake release serves LanMonitoring-9.9.9-setup.exe (the real setup from this
    build under a made-up version) and a checksums.txt line for it,
  * the installed copy runs --update-apply against that release (from session 0,
    which is where the service lives),
  * it reports the setup as downloaded and verified, it never passes /CURRENTUSER
    from a SYSTEM context, and it either hands the setup to a signed-in session or
    offers it as a download - it never claims a window opened when none did,
  * the setup then installs over the same folder (a README the test deleted is
    back), stops and re-registers the service, and the dashboard answers again.

The setup is started silently here through LANMON_UPDATE_SETUP_ARGS, because a
runner cannot click a wizard. Everything before and after the wizard is the same
code the user gets.

With INSTALLED_DIR the test updates a copy the real setup already installed in
that folder (its service is already registered and running), instead of making
its own copy in a temp folder. That is the case the CI job for the real install
folder uses.

Run this on a machine you can throw away: it registers and removes the real
LanMonitoring service, and the setup it runs puts the service on the profile's
own data folder (%APPDATA%/LanMonitoring).
"""
import hashlib
import http.cookiejar
import http.server
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

FAILS = []
FAKE_VERSION = "9.9.9"
SETUP_NAME = "LanMonitoring-%s-setup.exe" % FAKE_VERSION
SERVICE = "LanMonitoring"


def check(ok, label):
    print(("PASS  " if ok else "FAIL  ") + label)
    if not ok:
        FAILS.append(label)


def md5(path):
    digest = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def free_port():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def port_open(port, seconds):
    end = time.time() + seconds
    while time.time() < end:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1.0):
                return True
        except OSError:
            time.sleep(0.5)
    return False


def service_state():
    try:
        out = subprocess.run(["sc.exe", "query", SERVICE], capture_output=True, text=True, timeout=30)
        text = (out.stdout or "") + (out.stderr or "")
        if "1060" in text:
            return "absent"
        for state in ("RUNNING", "STOPPED", "START_PENDING", "STOP_PENDING"):
            if state in text:
                return state
        return "unknown"
    except Exception:
        return "unknown"


def service_pid():
    try:
        out = subprocess.run(["sc.exe", "queryex", SERVICE], capture_output=True, text=True, timeout=30)
        for line in (out.stdout or "").splitlines():
            if "PID" in line:
                return int(line.split(":")[-1].strip())
    except Exception:
        pass
    return 0


class FakeRelease(http.server.BaseHTTPRequestHandler):
    setup_path = ""
    sums_path = ""
    latest = FAKE_VERSION

    def log_message(self, *args):
        pass

    def do_GET(self):
        base = "http://%s" % self.headers.get("Host", "127.0.0.1")
        # v1.8.1: الفحص بقى بيقرا التحويل بتاع releases/latest مش الـAPI، فالمخدم
        # بيرد 302 على مسار التحويل وJSON على مسار الـAPI اللي تحت /api/.
        if self.path.endswith("/releases/latest") and not self.path.startswith("/api/"):
            target = base + self.path[:-len("/releases/latest")] + "/releases/tag/v" + self.latest
            self.send_response(302)
            self.send_header("Location", target)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path.startswith("/api/repos/"):
            body = json.dumps({
                "tag_name": "v" + self.latest,
                "html_url": base + "/releases/tag/v" + self.latest,
                "assets": [
                    {"name": SETUP_NAME, "size": os.path.getsize(self.setup_path),
                     "browser_download_url": base + "/" + SETUP_NAME},
                    {"name": "checksums.txt", "size": os.path.getsize(self.sums_path),
                     "browser_download_url": base + "/checksums.txt"},
                ],
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        path = (self.setup_path if self.path.endswith("-setup.exe")
                else (self.sums_path if self.path.endswith("checksums.txt") else ""))
        if not path or not os.path.exists(path):
            self.send_error(404)
            return
        with open(path, "rb") as fh:
            data = fh.read()
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


TLS_PORT = 8443


def dashboard_version(port, password):
    """Sign in to the dashboard that came back and read the version it serves.

    The served "/" is the setup page until a password exists, so the footer can
    only be read after signing in. This is the same gate smoke.ps1 goes through.
    Returns (version from /api/state, the version labels found in the footer).
    """
    # v1.7.6: الخدمة بتشتغل HTTPS بشهادة موقعة ذاتيًا، والبورت الافتراضي 8443.
    base = "https://127.0.0.1:%d" % TLS_PORT
    ctx = ssl._create_unverified_context()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
                                         urllib.request.HTTPSHandler(context=ctx))
    for path, body in (("/api/setup", {"password": password, "password2": password}),
                       ("/api/login", {"password": password})):
        try:
            opener.open(urllib.request.Request(base + path, data=json.dumps(body).encode("utf-8"),
                                              headers={"Content-Type": "application/json"}),
                        timeout=20).read()
            break
        except urllib.error.HTTPError:
            continue
    state = json.loads(opener.open(base + "/api/state", timeout=20).read().decode("utf-8", "replace"))
    page = opener.open(base + "/", timeout=20).read().decode("utf-8", "replace")
    labels = set(re.findall(r"(?:الإصدار|Version)\s+(\d+\.\d+\.\d+)", page))
    return str(state.get("version") or ""), labels


def run(exe, args, env=None, timeout=180):
    proc = subprocess.Popen([exe] + args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, env=env)
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
    return proc.returncode


def main():
    if len(sys.argv) < 4:
        print(__doc__)
        return 2
    exe = os.path.abspath(sys.argv[1])
    setup = os.path.abspath(sys.argv[2])
    version = sys.argv[3]
    # A fourth argument means the real setup already installed this copy there,
    # in the folder the user gets, with its service registered: update that copy.
    given_install = os.path.abspath(sys.argv[4]) if len(sys.argv) > 4 else ""
    app_dir = os.path.dirname(exe)
    if not os.path.exists(setup):
        print("missing setup: %s" % setup)
        return 2

    # The setup registers the service against {userappdata}\LanMonitoring, so the
    # copy that comes back runs on the profile's own folder, not the temp one.
    # Remember whether that folder was already there: the test removes only what
    # it created, never a real install's data.
    profile_data = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "LanMonitoring")
    profile_existed = os.path.exists(profile_data)

    work = tempfile.mkdtemp(prefix="update-setup-")
    data = os.path.join(work, "data")
    os.makedirs(data, exist_ok=True)
    # A space in the install path on purpose: that is what his machine looks like.
    install = given_install or os.path.join(work, "Lan Mon Setup", "Programs", "Lan Monitoring")
    # The setup always registers the service on the default port, so the test
    # uses the default too: the point is that the dashboard comes back on the
    # same port after the setup replaced the files.
    port = 8080
    report_path = os.path.join(work, "report.json")
    try:
        installed_exe = os.path.join(install, "LanMonitoring.exe")
        if given_install:
            print("== 1. the setup installed this copy in %s, so its service is already there" % install)
            if not os.path.exists(installed_exe):
                print("missing exe in the installed folder: %s" % installed_exe)
                return 2
        else:
            print("== 1. install the copy and register its service")
            shutil.copytree(app_dir, install)
            rc = run(installed_exe, ["--install-service", "--port", str(port), "--data-dir", data])
            check(rc == 0, "the service is registered for the test (exit %s)" % rc)
        state = "unknown"
        for _ in range(120):
            state = service_state()
            if state == "RUNNING":
                break
            time.sleep(1)
        check(state == "RUNNING", "the service runs before the update (%s)" % state)
        check(port_open(port, 90), "the dashboard answers on %d before the update" % port)
        first_pid = service_pid()

        print("== 2. a fake release with the setup file")
        served = os.path.join(work, SETUP_NAME)
        shutil.copy2(setup, served)
        sums_path = os.path.join(work, "checksums.txt")
        with open(sums_path, "w", encoding="ascii", newline="\n") as fh:
            fh.write("%s  %d  md5=%s\n" % (SETUP_NAME, os.path.getsize(served), md5(served)))
        FakeRelease.setup_path = served
        FakeRelease.sums_path = sums_path
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeRelease)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % server.server_address[1]

        # Prove the setup really installed over this folder: the setup puts these
        # back, and nothing else does.
        os.remove(os.path.join(install, "README.en.txt"))
        os.remove(os.path.join(install, "README.ar.txt"))

        print("== 3. the update downloads the setup, verifies it and opens it")
        env = dict(os.environ)
        env["LANMON_UPDATE_API_BASE"] = base + "/api"
        env["LANMON_UPDATE_WEB_BASE"] = base
        env["LANMONITORING_DATA_DIR"] = data
        env["LANMON_UPDATE_SETUP_ARGS"] = "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART"
        rc = run(installed_exe, ["--update-apply", "--report", report_path], env=env)
        report = {}
        for _ in range(120):
            if os.path.exists(report_path):
                try:
                    with open(report_path, encoding="utf-8") as fh:
                        report = json.load(fh)
                    break
                except ValueError:
                    pass
            time.sleep(0.5)
        print("report:", json.dumps(report, ensure_ascii=False))
        check(bool(report), "the app wrote its update report")
        check(report.get("ok") is True, "the update reports success (%s)" % report.get("error"))
        check(report.get("verified") is True, "the setup was verified against checksums.txt")
        check(report.get("latest") == FAKE_VERSION, "the app found the newer release (%s)" % report.get("latest"))
        check(report.get("swapped") is not True, "the app did not swap files itself")
        check(bool(report.get("setup")) and os.path.exists(report.get("setup") or ""),
              "the setup it downloaded is on disk (%s)" % report.get("setup"))
        check("/VERYSILENT" in str(report.get("args") or ""), "the setup was started with the arguments it reports")
        check("/DIR=" in str(report.get("args") or ""), "the setup was told to use the same install folder")
        # v1.7.1: the report says where the setup went, and the rule depends on where
        # the request came from: a request served from session 0 (the service) must
        # never choose the user itself, and must either hand the setup to a signed-in
        # session or offer it as a download. A request from the user's own desktop
        # installs for that user and opens the wizard right there.
        from_session = report.get("from_session")
        print("   the request was served from session %s" % from_session)
        check(report.get("handoff") is True or report.get("offer") is True,
              "the report says where the setup went: handed off or offered as a download")
        check(not (report.get("handoff") is True and not report.get("session")),
              "a handoff always names the session it went to")
        if from_session == 0:
            check("/CURRENTUSER" not in str(report.get("args") or ""),
                  "a request from session 0 never passes /CURRENTUSER (%s)" % report.get("args"))
        else:
            check("/CURRENTUSER" in str(report.get("args") or ""),
                  "a request from the user's own desktop installs for that user (%s)" % report.get("args"))
            check(report.get("handoff") is True, "from a desktop the setup opens right there")

        print("== 4. the setup installed over the same folder and brought the service back")
        # The setup is the thing that stops the service and replaces the files, so it
        # has to run. If the app handed it to a signed-in session it is already
        # running there; if it offered the verified file instead, the test starts it
        # with the very arguments the report names - the same start, minus the handoff.
        if report.get("handoff") is not True:
            print("   (nothing was started for the user: starting the verified setup here)")
            setup_args = str(report.get("args") or "")
            cmd = [report.get("setup") or setup]
            if setup_args:
                cmd += [a.strip('"') for a in re.findall(r'"[^"]*"|\S+', setup_args)]
            if not any(a.startswith("/VERYSILENT") for a in cmd):
                cmd += ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]
            print("   setup command:", " ".join(cmd))
            started_setup = subprocess.Popen(cmd, stdin=subprocess.DEVNULL,
                                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            print("   setup pid", started_setup.pid)
        back = False
        for _ in range(360):
            if (os.path.exists(os.path.join(install, "README.en.txt"))
                    and os.path.exists(os.path.join(install, "README.ar.txt"))):
                back = True
                break
            time.sleep(1)
        check(back, "the setup installed into the same folder (the READMEs are back)")
        up = port_open(port, 240)
        check(up, "the dashboard answers again after the setup (%d)" % port)
        state = "unknown"
        for _ in range(240):
            state = service_state()
            if state == "RUNNING":
                break
            time.sleep(1)
        check(state == "RUNNING", "the service is registered and running again (%s)" % state)
        second_pid = service_pid()
        check(second_pid > 0, "the service has a process again (pid %s)" % second_pid)
        check(second_pid != first_pid, "the setup stopped the old process and started a new one (%s -> %s)"
              % (first_pid, second_pid))
        print("the service the setup started runs on %s" % profile_data)
        if up:
            try:
                served, labels = dashboard_version(port, "CiTest-Passw0rd-123")
                check(served == version, "the dashboard that came back serves the built version (%s)" % served)
                check(labels == {version}, "its footer says the built version (%s)" % ",".join(sorted(labels)))
            except Exception as exc:
                check(False, "the dashboard that came back answers with the built version (%s)" % exc)

        print("== 5. clean up")
        if given_install:
            print("(the copy the setup made is left alone here: the job uninstalls it)")
        else:
            run(installed_exe, ["--remove-service", "--data-dir", data])
            for _ in range(60):
                if service_state() == "absent":
                    break
                time.sleep(1)
            check(service_state() == "absent", "the service is removed again (%s)" % service_state())
        server.shutdown()
    finally:
        try:
            subprocess.run(["sc.exe", "stop", SERVICE], capture_output=True, timeout=60)
            subprocess.run(["sc.exe", "delete", SERVICE], capture_output=True, timeout=60)
        except Exception:
            pass
        shutil.rmtree(work, ignore_errors=True)
        if not profile_existed:
            shutil.rmtree(profile_data, ignore_errors=True)

    if FAILS:
        print("\n%d check(s) failed:" % len(FAILS))
        for item in FAILS:
            print("  - " + item)
        return 1
    print("\nall setup-update checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
