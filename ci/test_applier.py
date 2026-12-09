"""Tests for the update applier: the code that replaces the app files after an update.

usage:
  python ci/test_applier.py                    # the logic tests (any OS)
  python ci/test_applier.py --live-exe PATH     # the real exe, Windows, after the build

Why this exists: 1.5.6 and 1.6.0 handed the swap to a PowerShell script, and on the
real machine that script exited at once with code 0 and never wrote its first log
line, so the update stopped before it started. The applier is a copy of the app
itself (no PowerShell, no batch file), so what needs proving is: the files really
get replaced, a version that does not come up really gets rolled back to exactly
what was there, and every step leaves a line in update.log that he can read.

The logic tests use a stub app (a tiny script that opens the port) so they run on
any OS. --live-exe drives the packaged exe itself through --apply-update in an
install folder whose path has a space in it, which is the shape of a real machine,
and it starts the applier as a copy outside that folder - the same way the app
does it. A running exe cannot overwrite itself, so a copy is what makes the swap
possible at all.
"""
import hashlib
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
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


def free_port():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def port_open(port, seconds=1.0):
    """Wait up to `seconds` for something to answer on the port."""
    end = time.time() + seconds
    while True:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1.0):
                return True
        except OSError:
            if time.time() >= end:
                return False
            time.sleep(0.25)


def md5(path):
    digest = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fingerprint(root, ignore=()):
    """Every file under root with its size and hash, so a compare catches any change."""
    out = {}
    for base, dirs, files in os.walk(root):
        for name in files:
            full = os.path.join(base, name)
            rel = os.path.relpath(full, root).replace("\\", "/")
            if rel in ignore:
                continue
            out[rel] = (os.path.getsize(full), md5(full))
    return out


def load_app(data_dir):
    """Import app.py as a module, pointed at a throwaway data folder."""
    os.environ["LANMONITORING_DATA_DIR"] = data_dir
    os.environ["LANMON_UPDATE_NO_STARTUP"] = "1"
    spec = importlib.util.spec_from_file_location("lanmon_app_under_test", APP)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


LISTENER = '''import os, socket, sys, time
port = int(sys.argv[1])
sock = socket.socket()
sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
sock.bind(("127.0.0.1", port))
sock.listen(5)
sock.settimeout(1.0)
if len(sys.argv) > 2:
    with open(sys.argv[2], "w") as fh:
        fh.write(str(os.getpid()))
end = time.time() + 240
while time.time() < end:
    try:
        conn, _ = sock.accept()
        conn.close()
    except OSError:
        pass
'''

DEAD = '''import sys
sys.exit(1)
'''


def make_app_tree(path, stub_source, tag):
    os.makedirs(os.path.join(path, "_internal"), exist_ok=True)
    with open(os.path.join(path, "app-stub.py"), "w", encoding="utf-8") as fh:
        fh.write(stub_source)
    with open(os.path.join(path, "LanMonitoring.exe"), "wb") as fh:
        fh.write(b"MZ" + tag.encode())
    with open(os.path.join(path, "_internal", "tag.txt"), "w", encoding="utf-8") as fh:
        fh.write(tag)
    return path


def read_log(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def stop_pid_file(path):
    try:
        with open(path, encoding="utf-8") as fh:
            pid = int(fh.read().strip())
    except (OSError, ValueError):
        return
    try:
        os.kill(pid, 9 if os.name != "nt" else 9)
    except OSError:
        pass


def logic_tests(app):
    work = tempfile.mkdtemp(prefix="applier-test-")
    data = os.path.join(work, "data")
    os.makedirs(data, exist_ok=True)
    app = load_app(data)
    pid_files = []
    try:
        # ---------- 1) a good update replaces the files and starts the new version ----------
        port = free_port()
        case = os.path.join(work, "case1")
        install = make_app_tree(os.path.join(case, "install"), DEAD, "OLD")
        source = make_app_tree(os.path.join(case, "new", "LanMonitoring"), LISTENER, "NEW")
        with open(os.path.join(source, "NEW-FILES.txt"), "w", encoding="utf-8") as fh:
            fh.write("the new version\n")
        log = os.path.join(data, "logs", "update.log")
        pid_file = os.path.join(install, "started.pid")
        pid_files.append(pid_file)
        plan = {
            "source": source, "install": install, "backup": os.path.join(case, "backup"),
            "exe": sys.executable, "app_args": "app-stub.py %d started.pid" % port,
            "log": log, "pid": 0, "port": port, "start_wait": 20, "wait": 5, "version": "9.9.9",
        }
        ok = app.apply_update_plan(plan)
        text = read_log(log)
        check(ok is True, "a good update reports success")
        check(os.path.exists(os.path.join(install, "NEW-FILES.txt")), "the new files are in the install folder")
        check(os.path.exists(os.path.join(install, "_internal", "tag.txt"))
              and open(os.path.join(install, "_internal", "tag.txt"), encoding="utf-8").read() == "NEW",
              "the old files were overwritten by the new ones")
        check(port_open(port, 10), "the new version was started and answers on the port")
        check(not os.path.isdir(os.path.join(case, "backup")), "the backup is removed once the new version answers")
        for line in ("started for pid", "backup copied", "new files copied", "new version answers"):
            check(line in text, "update.log records %r" % line)

        # ---------- 2) a new version that never answers is rolled back exactly ----------
        port2 = free_port()
        case2 = os.path.join(work, "case2")
        install2 = make_app_tree(os.path.join(case2, "install"), LISTENER, "OLD")
        source2 = make_app_tree(os.path.join(case2, "new", "LanMonitoring"), DEAD, "NEW")
        with open(os.path.join(source2, "NEW-FILES.txt"), "w", encoding="utf-8") as fh:
            fh.write("only in the failed update\n")
        before2 = fingerprint(install2)
        log2 = os.path.join(data, "logs", "update2.log")
        pid_file2 = os.path.join(install2, "started.pid")
        pid_files.append(pid_file2)
        plan2 = {
            "source": source2, "install": install2, "backup": os.path.join(case2, "backup"),
            "exe": sys.executable, "app_args": "app-stub.py %d started.pid" % port2,
            "log": log2, "pid": 0, "port": port2, "start_wait": 4, "wait": 5, "version": "9.9.9",
        }
        ok2 = app.apply_update_plan(plan2)
        text2 = read_log(log2)
        check(ok2 is False, "a new version that never answers reports failure")
        check(fingerprint(install2, ignore=("started.pid",)) == before2,
              "the install folder is back to exactly what it was (old files, nothing added)")
        check(not os.path.exists(os.path.join(install2, "NEW-FILES.txt")),
              "the file the failed version added is gone")
        check(port_open(port2, 15), "the old version was started again")
        for line in ("did not answer", "rolling back", "old files are back in place", "started again"):
            check(line in text2, "update.log records %r on the rollback path" % line)

        # ---------- 3) when the backup cannot be made, nothing is touched ----------
        port3 = free_port()
        case3 = os.path.join(work, "case3")
        install3 = make_app_tree(os.path.join(case3, "install"), LISTENER, "OLD")
        source3 = make_app_tree(os.path.join(case3, "new", "LanMonitoring"), LISTENER, "NEW")
        before3 = fingerprint(install3)
        backup3 = os.path.join(case3, "backup")
        os.makedirs(case3, exist_ok=True)
        with open(backup3, "w", encoding="utf-8") as fh:
            fh.write("a file where the backup folder should go\n")
        log3 = os.path.join(data, "logs", "update3.log")
        plan3 = {
            "source": source3, "install": install3, "backup": backup3,
            "exe": sys.executable, "app_args": "app-stub.py %d started3.pid" % port3,
            "log": log3, "pid": 0, "port": port3, "start_wait": 5, "wait": 5, "version": "9.9.9",
        }
        ok3 = app.apply_update_plan(plan3)
        text3 = read_log(log3)
        check(ok3 is False, "a failed backup reports failure")
        check(fingerprint(install3, ignore=("started3.pid",)) == before3,
              "a failed backup changes nothing in the install folder")
        pid_files.append(os.path.join(install3, "started3.pid"))
        check(port_open(port3, 15), "a failed backup still brings the old version back up")
        check("backup failed" in text3 and "nothing was changed" in text3,
              "update.log says the backup failed and nothing was changed")

        # ---------- 4) the pid check ----------
        check(app._pid_alive(os.getpid()) is True, "a running pid is reported alive")
        check(app._pid_alive(0) is False, "pid 0 is reported not alive")
        check(app._pid_alive("not a pid") is False, "a non-number is reported not alive")

        # ---------- 5) leftover applier copies are cleaned up, a fresh one is kept ----------
        for root, prefix in ((tempfile.gettempdir(), "lanmon-applier-"), (app.DATA_DIR, "applier-")):
            old_dir = os.path.join(root, prefix + "oldtest")
            new_dir = os.path.join(root, prefix + "newtest")
            for path in (old_dir, new_dir):
                os.makedirs(path, exist_ok=True)
                with open(os.path.join(path, "LanMonitoring.exe"), "wb") as fh:
                    fh.write(b"MZ")
            old_time = time.time() - 3 * 3600
            os.utime(old_dir, (old_time, old_time))
            app.cleanup_applier_dirs()
            check(not os.path.isdir(old_dir), "an old applier copy in %s is deleted at startup" % os.path.basename(root))
            check(os.path.isdir(new_dir), "a fresh applier copy in %s is left alone" % os.path.basename(root))
            shutil.rmtree(new_dir, ignore_errors=True)
    finally:
        for path in pid_files:
            stop_pid_file(path)
        shutil.rmtree(work, ignore_errors=True)


def kill_app(name="LanMonitoring.exe"):
    if os.name != "nt":
        return
    subprocess.run(["taskkill", "/F", "/IM", name], stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)


def copy_app_dir(src, dst):
    """نسخة كاملة من فولدر البرنامج (الـexe و_internal) في مكان تاني."""
    os.makedirs(dst, exist_ok=True)
    for name in os.listdir(src):
        s = os.path.join(src, name)
        d = os.path.join(dst, name)
        if os.path.isdir(s):
            shutil.copytree(s, d)
        else:
            shutil.copy2(s, d)
    return dst


def live_tests(exe):
    """Drive the packaged exe through --apply-update in a folder with a space in the path.

    The applier is started the way the app starts it: a copy of the program in its own
    folder, outside the install folder. A program cannot replace the files it is running
    from - Windows keeps the running exe and its DLLs locked - and that is the whole
    reason start_update_applier copies itself out before handing over the swap.
    """
    if os.name != "nt":
        print("SKIP  the live applier test runs on Windows only")
        return
    if not os.path.exists(exe):
        raise SystemExit("no exe at %s" % exe)
    work = tempfile.mkdtemp(prefix="applier-live-")
    data = os.path.join(work, "data")
    os.makedirs(data, exist_ok=True)
    env = dict(os.environ)
    env["LANMONITORING_DATA_DIR"] = data
    env["LANMON_UPDATE_NO_STARTUP"] = "1"
    app_dir = os.path.dirname(os.path.abspath(exe))
    kill_app()

    def run_applier(install, source, log, port, backup, plan_name, start_wait=90):
        """نسخة البرنامج بره فولدر التثبيت، بالظبط زي اللي البرنامج بيعملها بنفسه."""
        applier_dir = os.path.join(work, "applier-" + plan_name.replace(" ", "-").replace(".json", ""))
        applier_exe = os.path.join(copy_app_dir(app_dir, applier_dir), os.path.basename(exe))
        plan_path = os.path.join(work, plan_name)
        plan = {
            "source": source, "install": install, "backup": backup,
            "exe": os.path.join(install, "LanMonitoring.exe"),
            "app_args": "--server --no-browser --port %d" % port,
            "log": log, "pid": 0, "port": port, "start_wait": start_wait, "wait": 5, "version": "9.9.9",
        }
        with open(plan_path, "w", encoding="utf-8") as fh:
            json.dump(plan, fh)
        print("== install folder: %s" % install)
        print("== applier copy:   %s" % applier_exe)
        return subprocess.run([applier_exe, "--apply-update", plan_path],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              env=env, timeout=300)

    try:
        # ---------- 1) the real exe replaces the files and comes back up ----------
        port = free_port()
        install = os.path.join(work, "Lan Mon Test", "Program Files", "Lan Monitoring")
        copy_app_dir(app_dir, install)
        source = os.path.join(work, "new files", "LanMonitoring")
        copy_app_dir(app_dir, source)
        with open(os.path.join(source, "NEW-FILES.txt"), "w", encoding="utf-8") as fh:
            fh.write("the new version\n")
        # ملف موجود عند النسخة القديمة وبيتغيّر في الجديدة: يثبت إن الاستبدال مش إضافة بس
        marker = "README OF THE NEW VERSION"
        with open(os.path.join(source, "README.en.txt"), "w", encoding="utf-8") as fh:
            fh.write(marker + "\n")
        log = os.path.join(data, "logs", "update.log")
        backup = os.path.join(work, "backup")
        before = len(FAILS)
        proc = run_applier(install, source, log, port, backup, "update plan.json")
        text = read_log(log)
        check(proc.returncode == 0, "the exe --apply-update exits 0 on a good update (got %s)" % proc.returncode)
        check(os.path.exists(os.path.join(install, "NEW-FILES.txt")),
              "the new files reached an install folder whose path has spaces")
        check(marker in read_log(os.path.join(install, "README.en.txt")),
              "a file the old version already had was overwritten with the new one")
        check(port_open(port, 30), "the new version is running from that folder and answers on port %d" % port)
        check(not os.path.isdir(backup), "the backup is removed once the new version answers")
        for line in ("backup copied", "new files copied", "new version answers"):
            check(line in text, "update.log records %r" % line)
        if len(FAILS) > before:
            print("--- update.log ---\n" + text)
        kill_app()

        # ---------- 2) a new exe that cannot start is rolled back ----------
        port2 = free_port()
        install2 = os.path.join(work, "Lan Mon Test 2", "Program Files", "Lan Monitoring")
        copy_app_dir(app_dir, install2)
        good_md5 = md5(os.path.join(install2, "LanMonitoring.exe"))
        source2 = os.path.join(work, "broken files", "LanMonitoring")
        copy_app_dir(app_dir, source2)
        with open(os.path.join(source2, "NEW-FILES.txt"), "w", encoding="utf-8") as fh:
            fh.write("only in the failed update\n")
        with open(os.path.join(source2, "LanMonitoring.exe"), "wb") as fh:
            fh.write(b"not an exe at all")
        log2 = os.path.join(data, "logs", "update2.log")
        before2 = len(FAILS)
        proc2 = run_applier(install2, source2, log2, port2, os.path.join(work, "backup2"),
                            "update plan 2.json", start_wait=20)
        text2 = read_log(log2)
        check(proc2.returncode != 0, "the exe --apply-update exits non-zero when the new version cannot start")
        check(md5(os.path.join(install2, "LanMonitoring.exe")) == good_md5,
              "the old exe is back in place after the rollback")
        check(not os.path.exists(os.path.join(install2, "NEW-FILES.txt")),
              "the file the broken version added is gone")
        check(port_open(port2, 30), "the old version was started again from the same folder")
        # النسخة المكسورة بتفشل بطريقتين: ويندوز يرفض يشغّلها (WinError 216)، أو تشتغل
        # ومتردش على البورت. الاتنين نفس مسار الرجوع، واللي يهم إن السجل يقول السبب
        # الحقيقي اللي حصل. مسار "مردّتش" نفسه متغطي في اختبارات المنطق بـstub.
        check("could not start the new version" in text2 or "did not answer" in text2,
              "update.log records why it rolled back (the new version did not start)")
        check("old files are back in place" in text2, "update.log records 'old files are back in place'")
        if len(FAILS) > before2:
            print("--- update.log ---\n" + text2)
    finally:
        kill_app()
        shutil.rmtree(work, ignore_errors=True)


def main():
    args = sys.argv[1:]
    live = ""
    if "--live-exe" in args:
        index = args.index("--live-exe")
        if index + 1 < len(args):
            live = args[index + 1]
        if not live:
            raise SystemExit("--live-exe needs the path of the built LanMonitoring.exe")
    if live:
        live_tests(live)
    else:
        logic_tests(None)
    if FAILS:
        print("\n%d check(s) failed:" % len(FAILS))
        for item in FAILS:
            print("  - " + item)
        return 1
    print("\nall applier checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
