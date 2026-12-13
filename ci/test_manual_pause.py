"""v1.6.6: الإيقاف اليدوي — بلا وقت نهاية، بيفضل بعد إعادة التشغيل، ومفيش سطور انقطاع.

Run in the build job: python ci/test_manual_pause.py

What it proves:
  * الإيقاف اليدوي بيتحفظ كعلم (pause_manual) من غير وقت نهاية، مش كعدد دقايق كبير.
  * بيفضل موقوف بعد إعادة التشغيل، وما بيتمسحش لما الأداة بتنضف الإيقافات اللي خلصت.
  * وهو موقوف مفيش حادثة جديدة بتتفتح.
  * «تشغيل الآن» بيرجّعه، والفحص العادي بيكمل، والحادثة اللي اتقفلت وقت الإيقاف
    سببها paused.
"""
import importlib.util
import os
import shutil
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


def load_app(data_dir):
    os.environ["LANMONITORING_DATA_DIR"] = data_dir
    os.environ["LANMON_UPDATE_NO_STARTUP"] = "1"
    spec = importlib.util.spec_from_file_location("lanmon_app_manual_pause", APP)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


work = tempfile.mkdtemp(prefix="lanmon-manualpause-")
data = os.path.join(work, "data")
os.makedirs(data, exist_ok=True)
app = load_app(data)
store = app.Store(app.BASE_DIR, data)
app.STORE = store

host = store.add({"name": "Router WE", "target": "192.0.2.1", "kind": "ping", "port": ""})[0]
hid = host["id"]

# ---- الجهاز واقع الأول، عشان نشوف الحادثة بتتقفل وقت الإيقاف
# v1.9.7: الاختبار ده عن الإيقاف مش عن عتبة الحادثة، فبنخلي الفتح من أول فشل هنا
store.settings["incident_fails"] = 1
store.record(hid, {"ok": False, "ms": None, "error": "timeout"})
open_before = [i for i in store.incidents if i.get("ended_at") is None]
check(len(open_before) == 1, "the down device has one open incident (%d)" % len(open_before))

# ---- إيقاف يدوي
public, error = store.pause_host(hid, None, manual=True)
check(error is None and public is not None, "the manual pause is accepted")
check(public.get("paused") is True, "the manual pause reports the device paused")
check(public.get("pause_manual") is True, "the manual pause is marked as manual")
check(public.get("pause_until") in (None, 0, 0.0), "the manual pause has no end time (%s)" % public.get("pause_until"))
check(store.is_paused(store._find(hid)) is True, "is_paused is true with no end time")
check([i for i in store.incidents if i.get("ended_at") is None] == [],
      "the open incident is closed by the pause")
check(store.incidents and store.incidents[-1].get("closed_reason") == "paused",
      "the closed incident says paused")

# ---- مفيش حادثة جديدة وهو موقوف
before = len(store.incidents)
for _ in range(4):
    store.record(hid, {"ok": False, "ms": None, "error": "timeout"})
check(len(store.incidents) == before, "no new incident rows while manually paused (%d -> %d)" % (before, len(store.incidents)))

# ---- تنظيف الإيقافات المنتهية ما بيمسحش اليدوي
check(store.clear_expired_pause(store._find(hid)) is False, "the expired-pause cleanup leaves the manual pause alone")
check(store.is_paused(store._find(hid)) is True, "still paused after the cleanup")

# ---- إعادة التشغيل
store2 = app.Store(app.BASE_DIR, data)
reloaded = store2._find(hid)
check(reloaded.get("pause_manual") is True, "the manual pause comes back from disk")
check(store2.is_paused(reloaded) is True, "still paused after a restart")
public2 = store2._public(reloaded)
check(public2.get("paused") is True and public2.get("pause_until") in (None, 0, 0.0),
      "the API state after a restart says paused with no end time")

# ---- تشغيل الآن
resumed, error = store2.resume_host(hid)
check(error is None and resumed.get("paused") is False, "resume clears the pause")
check(resumed.get("pause_manual") is False, "resume clears the manual flag")
check(store2._find(hid).get("pause_until") is None, "resume leaves no end time behind")
check(store2.is_paused(store2._find(hid)) is False, "is_paused is false after resume")
store2.record(hid, {"ok": True, "ms": 11.0})
check(store2._find(hid).get("last", {}).get("ok") is True, "the normal check runs again after resume")

# ---- الإيقاف بالدقايق لسه شغال زي ما هو
public3, error = store2.pause_host(hid, 30)
check(error is None and public3.get("paused") is True, "the timed pause still works")
check(public3.get("pause_manual") is False, "the timed pause is not marked manual")
check(float(public3.get("pause_until") or 0) > time.time(), "the timed pause keeps its end time")
check(store2.clear_expired_pause(store2._find(hid)) is False, "a running timed pause is not cleared early")
future = time.time() + 31 * 60
check(store2.is_paused(store2._find(hid), now=future) is False, "the timed pause expires on its own")

shutil.rmtree(work, ignore_errors=True)

if FAILS:
    print("\n%d check(s) failed:" % len(FAILS))
    for item in FAILS:
        print("  - " + item)
    raise SystemExit(1)
print("\nv1.6.6 manual pause checks passed")
