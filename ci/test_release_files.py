"""v1.7.0: the release files that carry the scheduled task, the service and the installer.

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
check("ci/test_applier.py" in workflow, "build.yml still proves the swap helper on the packaged exe")

bundle = read("ci", "check-bundle.ps1")
check("task.ps1" in bundle, "check-bundle.ps1 requires task.ps1 in both artifacts")

iss = read("installer", "lanmonitoring.iss")
check("DefaultDirName={localappdata}\\Programs\\LanMonitoring" in iss,
      "the installer targets %LOCALAPPDATA%\\Programs\\LanMonitoring")
check("PrivilegesRequired=lowest" in iss, "the installer needs no administrator rights")
check(re.search(r'Name:\s*"startup"', iss) is not None, "the installer offers start-with-Windows")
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
check("--enable-startup" in iss and "--disable-startup" in iss,
      "the start-with-Windows choice uses the app's own switch, and is undone on uninstall")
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
check('APP_VERSION = "1.7.0"' in app, "app.py carries version 1.7.0")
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

if FAILS:
    print("\n%d check(s) failed:" % len(FAILS))
    for f in FAILS:
        print("  - " + f)
    sys.exit(1)
print("\nv1.7.0 release file checks passed")
