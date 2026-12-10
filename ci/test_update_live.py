"""The whole update on the packaged exe: check, download, checksums, applier, restart.

usage: python ci/test_update_live.py PATH_TO_LanMonitoring.exe      (Windows, after the build)

This is the path that failed twice on the real machine: the app handed the swap to
a helper, the helper exited at once with code 0, nothing was written to update.log
and nothing changed. Here the packaged exe does the whole thing against a local
fake release:

  * it reads the release from the API,
  * downloads the ZIP and checks it against checksums.txt,
  * copies itself into the applier folder and runs that copy with --apply-update,
  * the copy waits for the app to exit, backs up the install folder, replaces the
    files in a folder whose path has a space in it, starts the new version, and
    waits for it to answer on the port.

The release it installs is this same build under a made-up version number (9.9.9),
plus a marker file, so the test can prove the new files really landed.
"""
import hashlib
import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import zipfile

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

FAILS = []
VERSION = "9.9.9"
ZIP_NAME = "LanMonitoring-%s-windows.zip" % VERSION
MARKER = "NEW-FILES.txt"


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
    while True:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1.0):
                return True
        except OSError:
            if time.time() >= end:
                return False
            time.sleep(0.5)


def read_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def build_release_zip(app_dir, out_path):
    """A release ZIP shaped like the real one: LanMonitoring/<exe> + _internal/..."""
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for base, dirs, files in os.walk(app_dir):
            rel = os.path.relpath(base, app_dir)
            for name in files:
                full = os.path.join(base, name)
                arc = name if rel == "." else os.path.join(rel, name)
                zf.write(full, "LanMonitoring/" + arc.replace("\\", "/"))
        zf.writestr("LanMonitoring/" + MARKER, VERSION + "\n")


class FakeRelease(http.server.BaseHTTPRequestHandler):
    zip_path = ""
    sums_path = ""

    def log_message(self, *args):
        pass

    def do_GET(self):
        base = "http://127.0.0.1:%d" % self.server.server_address[1]
        if self.path.startswith("/repos/"):
            payload = {
                "tag_name": "v" + VERSION,
                "name": "v" + VERSION,
                "html_url": base + "/releases/tag/v" + VERSION,
                "assets": [
                    {"name": ZIP_NAME, "size": os.path.getsize(self.zip_path),
                     "browser_download_url": base + "/" + ZIP_NAME},
                    {"name": "checksums.txt", "size": os.path.getsize(self.sums_path),
                     "browser_download_url": base + "/checksums.txt"},
                ],
            }
            body = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        path = self.zip_path if self.path.endswith(".zip") else (self.sums_path if self.path.endswith("checksums.txt") else "")
        if not path:
            self.send_response(404)
            self.end_headers()
            return
        with open(path, "rb") as fh:
            body = fh.read()
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def kill_app(name="LanMonitoring.exe"):
    subprocess.run(["taskkill", "/F", "/IM", name], stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)


def main():
    if os.name != "nt":
        print("SKIP  the live update test runs on Windows only")
        return 0
    if len(sys.argv) < 2:
        raise SystemExit("usage: python ci/test_update_live.py PATH_TO_LanMonitoring.exe")
    exe = os.path.abspath(sys.argv[1])
    if not os.path.exists(exe):
        raise SystemExit("no exe at %s" % exe)
    app_dir = os.path.dirname(exe)
    if not port_open(8080, 0.2):
        pass
    else:
        print("FAIL  port 8080 is already in use on this runner, the new version cannot be checked")
        return 1

    work = tempfile.mkdtemp(prefix="liveupdate-")
    data = os.path.join(work, "data")
    os.makedirs(data, exist_ok=True)
    install = os.path.join(work, "Lan Mon Live", "Program Files", "Lan Monitoring")
    zip_path = os.path.join(work, ZIP_NAME)
    sums_path = os.path.join(work, "checksums.txt")
    kill_app()
    try:
        shutil.copytree(app_dir, install)
        build_release_zip(app_dir, zip_path)
        exe_in_zip = os.path.join(app_dir, "LanMonitoring.exe")
        with open(sums_path, "w", encoding="ascii", newline="\n") as fh:
            fh.write("%s  %d  md5=%s\n" % (ZIP_NAME, os.path.getsize(zip_path), md5(zip_path)))
            fh.write("LanMonitoring.exe  %d  md5=%s\n"
                     % (os.path.getsize(exe_in_zip), md5(exe_in_zip)))

        FakeRelease.zip_path = zip_path
        FakeRelease.sums_path = sums_path
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeRelease)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % server.server_address[1]

        env = dict(os.environ)
        env["LANMON_UPDATE_API_BASE"] = base
        env["LANMON_UPDATE_WEB_BASE"] = base
        env["LANMONITORING_DATA_DIR"] = data
        env["LANMON_UPDATE_NO_STARTUP"] = "1"
        report_path = os.path.join(work, "report.json")
        print("== install folder: %s" % install)
        proc = subprocess.Popen([os.path.join(install, "LanMonitoring.exe"), "--update-apply",
                                 "--report", report_path],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, env=env)
        try:
            proc.wait(timeout=180)
        except subprocess.TimeoutExpired:
            proc.kill()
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
        check(report.get("swapped") is True, "the app handed the swap to the applier copy")
        check(report.get("latest") == VERSION, "the app found the newer release (%s)" % report.get("latest"))

        # البرنامج بيسلّم التبديل وبيقفل، والنسخة اللي بتعمل التبديل بتكمّل بعده. فمش
        # صح نقيس الملفات في اللحظة اللي البرنامج قفل فيها: لازم نستنى السجل يقول إن
        # التبديل خلص (أو رجع)، وإلا الاختبار بيفشل على تبديل لسه بيمشي.
        log_path = os.path.join(data, "logs", "update.log")
        done = False
        for _ in range(240):
            log = read_text(log_path)
            if ("new version answers" in log or "rolling back" in log
                    or "backup failed" in log or "missing folder" in log):
                done = True
                break
            time.sleep(0.5)
        check(done, "the applier finished the swap by itself (update.log says how it ended)")

        marker = os.path.join(install, MARKER)
        check(os.path.exists(marker), "the new files landed in the install folder")
        check(read_text(marker).strip() == VERSION, "the marker file in the install folder is the new one")
        check(port_open(8080, 90), "the new version was started by the applier and answers on port 8080")
        log = read_text(log_path)
        for line in ("backup copied", "new files copied", "new version answers"):
            check(line in log, "update.log records %r" % line)
        applier_dirs = [n for n in os.listdir(data) if n.startswith("applier-")]
        check(bool(applier_dirs), "the applier ran from a folder inside the app data folder")
        if FAILS:
            print("--- update.log ---")
            print(read_text(log_path))
            print("--- lanmonitoring.log ---")
            print(read_text(os.path.join(data, "logs", "lanmonitoring.log")))
            print("--- install folder ---")
            for base, dirs, files in os.walk(install):
                for name in files:
                    print("   ", os.path.join(base, name))
            print("--- app data folder ---")
            print("   ", sorted(os.listdir(data)))
        server.shutdown()
    finally:
        kill_app()
        shutil.rmtree(work, ignore_errors=True)

    if FAILS:
        print("\n%d check(s) failed:" % len(FAILS))
        for item in FAILS:
            print("  - " + item)
        return 1
    print("\nall live update checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
