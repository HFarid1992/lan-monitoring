"""v1.7.12: اختيار جلسة ويندوز اللي عليها مستخدم فعلًا.

Run in the build job: python ci/test_session_pick.py

What it proves (بدون ويندوز: بنمرّر الجلسات ودالة التوكن بنفسنا):
  * جلسة الكونسول لو عليها مستخدم بتتاخد الأول.
  * جهاز واقف على شاشة الدخول: الكونسول نشط بس مفيهوش مستخدم، واللي داخل
    داخل بالريموت في جلسة تانية — بيتاخد اللي فيها مستخدم، مش الكونسول.
  * تبديل مستخدمين: الكونسول مقطوع وعليه مستخدم قديم، وفيه جلسة نشطة
    عليها المستخدم الحالي — بيتاخد النشطة.
  * مفيش جلسة كونسول خالص (RDP على جهاز مالوش كونسول): بيدور في الجلسات.
  * مفيش مستخدم في أي جلسة: بيرجع أول جلسة نشطة عشان المحاولة تبان بخطأها،
    والملاحظات بتقول إن مفيش حد فيها مستخدم.
  * مفيش جلسات أصلًا: بيرجع None.
  * كل مرشح ليه سطر في الملاحظات، فيها رقم الجلسة وحالتها ونتيجة التوكن.
"""
import importlib.util
import os
import shutil
import sys
import tempfile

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


work = tempfile.mkdtemp(prefix="lanmon-session-")
data = os.path.join(work, "data")
os.makedirs(data, exist_ok=True)
os.environ["LANMONITORING_DATA_DIR"] = data
os.environ["LANMON_UPDATE_NO_STARTUP"] = "1"
spec = importlib.util.spec_from_file_location("lanmon_app_session", APP)
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)

pick = app._pick_session

# ---- 1) الكونسول عليه مستخدم: هو اللي يتاخد
chosen, notes = pick(1, [(0, 4), (1, 0), (2, 0)], lambda sid: sid == 1)
check(chosen == 1, "the console session wins when it has a user (%s)" % chosen)
check(any("session 1" in line and "user token ok" in line for line in notes),
      "the notes say which session was picked and why")

# ---- 2) شاشة الدخول: الكونسول نشط من غير مستخدم، والريموت في جلسة تانية
chosen, notes = pick(1, [(0, 4), (1, 0), (2, 0)], lambda sid: sid == 2)
check(chosen == 2, "the logon-screen console does not win over a session with a user (%s)" % chosen)
check(any("session 1" in line and "no user token" in line for line in notes),
      "the notes record that the console session had no user")

# ---- 3) تبديل مستخدمين: الكونسول مقطوع وعليه مستخدم قديم، وفيه جلسة نشطة
chosen, notes = pick(1, [(1, 4), (2, 0)], lambda sid: sid in (1, 2))
check(chosen == 2, "a disconnected console does not take the wizard from an active session (%s)" % chosen)

# ---- 4) مفيش جلسة كونسول خالص (RDP على جهاز مالوش كونسول)
chosen, notes = pick(None, [(1, 0), (2, 0)], lambda sid: sid == 2)
check(chosen == 2, "with no console session it walks the sessions and finds the user (%s)" % chosen)

# ---- 5) الجلسات بترتيب عكسي: لازم يفضل يختار اللي فيها مستخدم
chosen, notes = pick(None, [(3, 0), (2, 0)], lambda sid: sid == 3)
check(chosen == 3, "the order of the session list does not hide a session with a user (%s)" % chosen)

# ---- 6) مفيش مستخدم في أي جلسة
chosen, notes = pick(1, [(1, 0), (2, 0)], lambda sid: False)
check(chosen == 1, "with nobody signed in it falls back to the console so the real error shows (%s)" % chosen)
check(any("no user token" in line for line in notes), "the notes say no session had a user token")
check(any("trying" in line for line in notes), "the notes say it is trying a session anyway")

# ---- 7) مفيش جلسات أصلًا
chosen, notes = pick(None, [], lambda sid: True)
check(chosen is None, "no sessions means no session (%s)" % chosen)
check(notes == [], "no sessions means no notes (%s)" % notes)

# ---- 8) جلسة صفر (الخدمات) عمرها ما تتاخد
chosen, notes = pick(None, [(0, 0), (2, 0)], lambda sid: True)
check(chosen == 2, "session 0 is never picked (%s)" % chosen)

# ---- 9) الحالة بتظهر في الملاحظات، عشان اللوج يبقى مفهوم
chosen, notes = pick(None, [(2, 4)], lambda sid: False)
check(any("disconnected" in line for line in notes),
      "the session state is named in the notes (%s)" % notes)

# ---- 10) الدالة الحقيقية على غير ويندوز بترجع None من غير ما تقع
if os.name != "nt":
    check(app.active_console_session() is None, "off Windows there is no session to hand to")
    detail, notes = app.active_console_session_detail()
    check(detail is None and notes == [], "the detail call is empty off Windows too")

shutil.rmtree(work, ignore_errors=True)

if FAILS:
    print("\n%d check(s) failed:" % len(FAILS))
    for item in FAILS:
        print("  - " + item)
    raise SystemExit(1)
print("\nv1.7.12 session pick checks passed")
