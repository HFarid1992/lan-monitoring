"""v1.7.1: the release files that carry the scheduled task, the service and the installer.

Run in the build job: python ci/test_release_files.py

What it proves (كلها فحوصات على الملفات اللي بتتبني، مش على الكود وقت التشغيل):
  * task.ps1 موجود، وفيه التسجيل والإزالة والحالة، وبيشغّل الـexe بـ--server
    --no-browser، وبياخد فولدر البيانات من بره (SYSTEM عنده فولدر تاني).
  * build.yml بيحط task.ps1 جوه الـexe، ومابيخليش التاسك يتسجل لوحده.
  * ملف المثبّت بيركّب للمستخدم الواحد في %LOCALAPPDATA%\\Programs\\LanMonitoring،
    من غير UAC، وبيسيب فولدر البيانات (%APPDATA%) في حاله عند إلغاء التثبيت،
    وفيه اختصار Start Menu، والاختصار على الديسكتوب اختياري ومش متعَلَّم.
"""
import os
import re
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAILS = []


def check(ok, what):
    print(("PASS  " if ok else "FAIL  ") + what)
    if not ok:
        FAILS.append(what)


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8-sig") as fh:
        return fh.read()


task = read("task.ps1")
check("ValidateSet('install', 'remove', 'status')" in task, "task.ps1 offers install, remove and status")
check("New-ScheduledTaskTrigger -AtStartup" in task, "the task triggers at boot")
check("New-ScheduledTaskPrincipal -UserId 'SYSTEM'" in task, "the task principal is SYSTEM")
check("IgnoreNew" in task, "a second start of the task is ignored")
check("--server --no-browser" in task.replace('"', "'").replace("''", "'") or "--server --no-browser" in task,
      "the task starts the app headless")
check("LANMONITORING_DATA_DIR" in task, "the task passes the data folder explicitly")
check("[TimeSpan]::Zero" in task, "the task has no execution time limit")
check("RestartCount" in task, "the task restarts the app if it falls over")

workflow = read(".github", "workflows", "build.yml")
check("task.ps1" in workflow, "build.yml bundles task.ps1 into the exe")
check("ci/test_task.ps1" in workflow, "build.yml proves the boot task on the runner")
check("ci/test_installer.ps1" in workflow, "build.yml proves the installer on the runner")
check("ISCC" in workflow and "lanmonitoring.iss" in workflow, "build.yml builds the installer with Inno Setup")
check("ci/test_update_setup.py" in workflow, "build.yml proves the VLC-style update on the runner")
check("ci/test_applier.py" not in workflow, "build.yml no longer proves the swap helper: it is gone")
check("ci/test_session_handoff.ps1" in workflow,
      "build.yml proves the setup handoff from a SYSTEM task to the user's session")

bundle = read("ci", "check-bundle.ps1")
check("task.ps1" in bundle, "check-bundle.ps1 requires task.ps1 in both artifacts")

iss = read("installer", "lanmonitoring.iss")
check("DefaultDirName={localappdata}\\Programs\\LanMonitoring" in iss,
      "the installer targets %LOCALAPPDATA%\\Programs\\LanMonitoring")
check("PrivilegesRequired=lowest" in iss, "the installer needs no administrator rights")
# v1.7.2: مفيش اختيار «البدء مع ويندوز» في المثبّت — الخدمة بتقوم مع الويندوز
# لوحدها، والاختصار كان بيعمل نسخة تانية بتقفل نفسها على طول.
check(re.search(r'Name:\s*"startup"', iss) is None, "the installer no longer offers start-with-Windows")
check(re.search(r'Name:\s*"desktopicon".*Flags:\s*unchecked', iss) is not None,
      "the desktop shortcut is optional and off by default")
check("{group}\\{#AppName}" in iss, "the installer makes a Start Menu shortcut")
check("{autodesktop}" in iss, "the installer can make the desktop shortcut when asked")
# The data folder must never be deleted: no entry under {userappdata}/{appdata} in the delete sections.
def section(name):
    if name not in iss:
        return ""
    body = iss.split(name, 1)[1]
    return re.split(r"\n\[", body, 1)[0]

touches = " ".join(section(n) for n in
                   ("[Files]", "[InstallDelete]", "[UninstallDelete]", "[UninstallRun]", "[Dirs]"))
check("{userappdata}" not in touches and "{appdata}" not in touches,
      "no install or uninstall step points at the user's data folder")
check("{userappdata}" not in section("[UninstallDelete]"),
      "the uninstaller deletes nothing from the data folder")
# v1.8.1: الخيار اتشال — الخدمة هي اللي بتقوم مع ويندوز، ومفيش أي مفتاح ولا أمر ليه
check("--enable-startup" not in iss and "--disable-startup" not in iss,
      "the setup carries no start-with-Windows switch any more")
check("startup-enable" not in iss and "startup-disable" not in iss,
      "the setup references none of the removed startup scripts")
# v1.7.0: the setup always registers the service, with no choice offered, and
# removes it again on uninstall. The app does the work; the setup only elevates.
check("Name: \"service\"" not in iss, "the setup offers no service checkbox: the service is not a task")
check("--install-service" in iss and "RegisterService()" in iss,
      "the setup registers the service by itself")
check("CurStep = ssPostInstall" in iss and "RegisterService();" in iss,
      "the service is registered at the end of the install, silent installs included")
check("ShellExec('runas'" in iss, "the setup asks for administrator only for the service step")
check("--data-dir" in iss and "{userappdata}\\LanMonitoring" in iss,
      "the service is pointed at the installing user's data folder, not the administrator's")
check("--remove-service" in iss and "CurUninstallStep = usUninstall" in iss,
      "the uninstaller removes the service before its exe goes")
check("PrepareToInstall" in iss, "a running service from an older install is stopped before the file copy")

app = read("app.py")
check("def acquire_single_instance" in app, "app.py has the single-instance guard")
check('"--install-task"' in app and '"--remove-task"' in app and '"--task-status"' in app,
      "the exe has commands to install, remove and inspect the task")
check("if not acquire_single_instance():" in app, "the server refuses to become a second instance")
check('APP_VERSION = "1.9.31"' in app, "app.py carries version 1.9.31")
# v1.7.1: the file swap helper is gone. Nothing copies the app over itself, and no
# copy of the app is started with --apply-update.
check("def apply_update_plan" not in app and "def start_update_applier" not in app,
      "the swap helper is gone from app.py")
check("--apply-update" not in app, "nothing starts a copy of the app with --apply-update")
check("def _update_verify_zip" in app and "_update_apply_zip" not in app,
      "a source run still verifies the ZIP, and never swaps files")
# v1.7.1: the service hands the setup to the signed-in user instead of pretending it
# opened a window in session 0, and it never passes /CURRENTUSER from SYSTEM.
check("WTSGetActiveConsoleSessionId" in app and "WTSQueryUserToken" in app,
      "the service asks for the session the signed-in user is on")
check("CreateProcessAsUserW" in app and "DuplicateTokenEx" in app,
      "the setup is started with the user's own token")
check("winsta0" in app, "the setup is started on the user's desktop")
check("def _running_as_system" in app and "def _setup_args" in app,
      "the args builder knows when it is running as SYSTEM")
check('"/api/update/setup"' in app and "def get_setup_offer" in app,
      "when there is no session the verified setup is offered as a download")
check("def launch_setup_cli" in app and '"--launch-setup"' in app,
      "the exe can run the same handoff from the command line, for the runner")
check('"data_dir": DATA_DIR' in app, "the state carries the live data folder for the settings page")
check('"/api/wan/history"' in app and "def wan_history" in app,
      "the lines report series is served")
check('setup_url' in app and "_launch_setup" in app,
      "the in-app update downloads the setup file and runs it, and swaps nothing itself")
check('"--install-service"' in app and '"--remove-service"' in app and '"--service-status"' in app,
      "the exe has commands to install, remove and inspect the Windows service")
check('SERVICE_NAME = "LanMonitoring"' in app, "the Windows service is named LanMonitoring")
check("SERVICE_AUTO_START" in app and "LocalSystem" in app,
      "the service starts at boot and runs as LocalSystem")
check("SC_ACTION_RESTART" in app, "the service manager restarts the process if it dies")
check("StartServiceCtrlDispatcherW" in app and "RegisterServiceCtrlHandlerExW" in app,
      "the exe talks to the service manager as a real service")
check('"--data-dir"' in app, "the service can be pointed at the user's data folder")
check("ci/test_service.ps1" in workflow, "build.yml proves the Windows service on the runner")

# v1.7.4: the repo readme must describe both ways in, at the current version,
# and must not send anyone back to the old Startup-folder switch.
md = read("README.md")
check("1.9.31" in md, "README.md carries the current version")
check("--install-service" in md and "Normal install: the setup and the Windows service" in md,
      "README.md describes the setup and the Windows service as the normal way in")
check("Portable copy: run it from a folder" in md,
      "README.md gives the portable copy its own section")
check("Startup folder" not in md and "Start with Windows" not in md,
      "README.md says nothing about the old start-with-Windows switch")
guide_en = read("README.en.txt")
guide_ar = read("README.ar.txt")
check("c2b) The portable copy" in guide_en and "ج٢ب) النسخة المحمولة" in guide_ar,
      "both guides have a portable-copy section of their own")
check("Start with Windows\": the switch" not in guide_en,
      "the English guide no longer teaches the old switch")
import re as _re
stale = _re.findall(r"LanMonitoring-\d+\.\d+\.\d+-setup\.exe", guide_en + guide_ar + md)
check(not stale, "the docs never pin an old setup file name (%s)" % stale[:3])

# v1.9.7: الدليلين بيشحنوا مع البرنامج، فلازم يحملوا نفس الإصدار اللي في
# app.py، ويوصفوا اللي بيتسجل فعلاً (الخدمة ومهمة المراقب) من غير ما يورّطوا
# القارئ في حاجة اتشالت (مفتاح «تشغيل مع ويندوز» أو أجهزة الأمثلة القديمة).
check("Version 1.9.31" in guide_en and "الإصدار 1.9.31" in guide_ar,
      "both guides carry the current version")
check("--install-service" in guide_en and "--install-service" in guide_ar
      and "--remove-service" in guide_en and "--service-status" in guide_en,
      "both guides give the service commands")
check("watchdog" in guide_en and "مهمة المراقب" in guide_ar,
      "both guides describe the watchdog task the setup installs")
check("3 example devices" not in guide_en and "3 أجهزة أمثلة" not in guide_ar,
      "the guides do not promise example devices that are no longer there")
check("start-with-Windows switch" not in guide_en,
      "the English guide never sends anyone to the removed switch")
check("--install-service" in md and "--service-status" in md and "--remove-service" in md,
      "README.md lists the service commands")

# v1.9.8: مفتاح مكرر في قاموس الترجمة معناه إن النص الأقدم بيكسب في صمت —
# ده اللي خلّى «سجل القراءات» يفضل «القراءات» في صفحة إعادة الضبط.
import collections as _collections
def _dup_keys(path, start_pat, end_pat, key_pat):
    lines = read(path).split("\n")
    a = next(i for i, line in enumerate(lines) if line.startswith(start_pat))
    b = next(i for i, line in enumerate(lines) if line.startswith(end_pat))
    seen = _collections.Counter()
    for line in lines[a:b]:
        m = _re.match(key_pat, line)
        if m:
            seen[m.group(1)] += 1
    return [key for key, count in seen.items() if count > 1]

check(not _dup_keys("web/i18n.js", "var LM_AR_EN", "var LM_T", r'\s*"([^"]+)":\s*"'),
      "no duplicated Arabic string in the translation map")
check(not _dup_keys("web/i18n.js", "var LM_T", "function T(", r'\s*"([^"]+)":\s*\['),
      "no duplicated key in the keyed translation map")
check('"fac.i.readings": ["سجل القراءات"' in read("web/i18n.js"),
      "the readings item carries its full name")
check('"fac.i.readings": ["القراءات"' not in read("web/i18n.js"),
      "the old short readings label is gone")

if FAILS:
    print("\n%d check(s) failed:" % len(FAILS))
    for f in FAILS:
        print("  - " + f)
    sys.exit(1)
print("\nrelease file checks passed")
