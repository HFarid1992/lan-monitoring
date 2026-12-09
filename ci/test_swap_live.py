"""Reproduce the real launch of the update helper, exactly as the app does it.

usage: python ci/test_swap_live.py

Why this exists: on a real Windows machine the app launched the helper, waited
1.5s, found the process gone with exit code 0, and the helper had not even
written its first log line. The copy logic never ran. The existing tests either
call the helper straight from PowerShell (so the argument line differs from the
app's) or skip the swap with LANMON_UPDATE_NO_SWAP (so the launch is never
exercised at all). This test launches the helper the way app.py does, from
Python, with the same flags, and reports what actually happens - including the
helper's stderr, which the app sends to DEVNULL and therefore never sees.

Each case prints: exit code (or "still running"), whether the helper wrote its
first log line, and the captured stderr.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
FAILS = []


def check(ok, label):
    print(("PASS  " if ok else "FAIL  ") + label)
    if not ok:
        FAILS.append(label)


def swap_script_text():
    """The SWAP_PS1 literal out of app.py, so the test runs the shipped script."""
    with open(os.path.join(ROOT, "app.py"), encoding="utf-8") as fh:
        source = fh.read()
    match = re.search(r'SWAP_PS1 = r"""(.*?)"""', source, re.S)
    if not match:
        raise SystemExit("cannot find SWAP_PS1 in app.py")
    return match.group(1)


def make_tree(path, tag):
    os.makedirs(os.path.join(path, "_internal"), exist_ok=True)
    with open(os.path.join(path, "LanMonitoring.exe"), "wb") as fh:
        fh.write(b"MZ" + tag.encode())
    with open(os.path.join(path, "_internal", "tag.txt"), "w", encoding="utf-8") as fh:
        fh.write(tag)
    return path


def ps_env():
    env = dict(os.environ)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    for key in ("_PYI_APPLICATION_HOME_DIR", "_PYI_ARCHIVE_FILE", "_PYI_PARENT_PROCESS_LEVEL", "_MEIPASS2"):
        env.pop(key, None)
    return env


def launch(work, label, app_args="--server --no-browser", use_env_args=False,
           detached=True, capture=False, space_in_paths=False):
    """Start the helper the way app.py does, then watch it for a few seconds."""
    base = os.path.join(work, "with space" if space_in_paths else "plain", label)
    os.makedirs(base, exist_ok=True)
    script = os.path.join(base, "swap.ps1")
    with open(script, "w", encoding="utf-8", newline="\r\n") as fh:
        fh.write(swap_script_text())

    source = make_tree(os.path.join(base, "new", "LanMonitoring"), "NEW")
    install = make_tree(os.path.join(base, "install"), "OLD")
    backup = os.path.join(base, "backup")
    log = os.path.join(base, "logs", "update.log")
    errfile = os.path.join(base, "helper-stderr.txt")

    # A short-lived dummy process stands in for the running app: the helper waits
    # for that pid to disappear before it touches anything.
    dummy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(3)"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
           "-File", script,
           "-AppPid", str(dummy.pid),
           "-Source", source,
           "-Install", install,
           "-Backup", backup,
           "-Exe", os.path.join(install, "LanMonitoring.exe")]
    if not use_env_args:
        cmd += ["-AppArgs", app_args]
    cmd += ["-LogFile", log, "-StartWait", "2"]

    env = ps_env()
    if use_env_args:
        env["LANMON_SWAP_APPARGS"] = app_args

    stderr_target = open(errfile, "wb") if capture else subprocess.DEVNULL
    try:
        proc = subprocess.Popen(
            cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=stderr_target,
            close_fds=True,
            creationflags=(DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP) if detached else 0,
            env=env)
    finally:
        if capture:
            stderr_target.close()

    # Watch it long enough for the dummy app to go away and the copy to start.
    deadline = time.time() + 12
    first_line = ""
    while time.time() < deadline:
        if not first_line and os.path.exists(log):
            try:
                with open(log, encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
                if "helper started" in text:
                    first_line = "helper started"
            except OSError:
                pass
        if proc.poll() is not None:
            break
        time.sleep(0.25)
    time.sleep(0.5)
    code = proc.poll()
    if code is None:
        proc.kill()
        code = "still running"
    dummy.kill()

    detail = ""
    if capture and os.path.exists(errfile):
        try:
            with open(errfile, encoding="utf-8", errors="replace") as fh:
                detail = fh.read().strip().replace("\n", " | ")[:400]
        except OSError:
            pass
    log_lines = 0
    if os.path.exists(log):
        try:
            with open(log, encoding="utf-8", errors="replace") as fh:
                log_lines = len([ln for ln in fh.read().splitlines() if ln.strip()])
        except OSError:
            pass
    print("  case %-28s exit=%-12s log_lines=%-3s first_line=%-14s %s"
          % (label, code, log_lines, first_line or "-", detail))
    return {"exit": code, "log_lines": log_lines, "first_line": first_line, "stderr": detail,
            "install": install, "source": source}


def main():
    if os.name != "nt":
        print("SKIP  this test only runs on Windows")
        return 0
    work = tempfile.mkdtemp(prefix="lanmon-swap-live-")
    try:
        print("launching the update helper exactly as the app does it")
        shipped = launch(work, "shipped-call", capture=True)
        check(shipped["first_line"] == "helper started",
              "the helper starts and writes its first log line when launched the way the app does")
        check(shipped["exit"] != 0 or shipped["log_lines"] > 0,
              "a helper that exits without a single log line is a launch failure (exit=%s)"
              % (shipped["exit"],))

        env_args = launch(work, "args-in-environment", use_env_args=True, capture=True)
        check(env_args["first_line"] == "helper started",
              "the helper starts when the restart arguments arrive in the environment")

        spaced = launch(work, "path-with-space", space_in_paths=True, capture=True)
        check(spaced["first_line"] == "helper started",
              "the helper starts when the install path contains a space")

        no_detach = launch(work, "no-detached-flags", detached=False, capture=True)
        check(no_detach["first_line"] == "helper started",
              "the helper starts without the detached process flags")
    finally:
        shutil.rmtree(work, ignore_errors=True)

    if FAILS:
        print("\n%d check(s) failed:" % len(FAILS))
        for item in FAILS:
            print("  - " + item)
        return 1
    print("\nall live helper launches behaved")
    return 0


if __name__ == "__main__":
    sys.exit(main())
