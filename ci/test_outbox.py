"""v1.9.20: التنبيه اللي إرساله يفشل بيتحفظ وبيتعاد لما الإنترنت يرجع.

Run in the build job: python ci/test_outbox.py

What it proves, without touching the real Telegram API:
  * رسالة فشل إرسالها بتتحفظ في الطابور المؤجل بنصها زي ما هو،
  * ومبتتحفظش مرتين لو نفس النص فشل تاني،
  * ولما الإرسال ينجح بعد كده بتتبعت بالترتيب وتخرج من الطابور،
  * والطابور بيعيش بعد إعادة تحميل البرنامج (ملف الحالة، مش الذاكرة),
  * والرسالة اللي عدّت 40 محاولة أو 12 ساعة بتتشال بدل ما تفضل للأبد,
  * وكل محاولة إرسال بتتسجل في آخر 20 محاولة، والفاشلة بتسجّل سببها.
"""
import importlib.util
import os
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


def load_app(data_dir, name):
    os.environ["LANMONITORING_DATA_DIR"] = data_dir
    os.environ["LANMON_UPDATE_NO_STARTUP"] = "1"
    spec = importlib.util.spec_from_file_location(name, APP)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


work = tempfile.mkdtemp(prefix="lanmon-outbox-")
data = os.path.join(work, "data")
os.makedirs(os.path.join(data, "logs"), exist_ok=True)
app = load_app(data, "lanmon_app_outbox")
store = app.Store(app.BASE_DIR, data)
store.settings["tg_enabled"] = True
store.settings["tg_token"] = "123456789:AAHtesttokenxxxxxxxxxxxxxxxx"
store.settings["tg_chat"] = "-1001234567890"

sent = []
state = {"fail": True, "why": "timed out"}


def fake_send(token, chat, text, timeout=10):
    if state["fail"]:
        return False, state["why"]
    sent.append(text)
    return True, "sent"


app.send_telegram = fake_send

DOWN = {"type": "wan_down", "line": "Port3", "iface": "Port3", "ifindex": 3,
        "at": 1000.0, "cause": "internet", "cause_kind": "upstream", "cause_note": "",
        "public_ip": "", "duration_s": None, "source": "syslog", "text": "Gateway Port3 is Down"}
UP = {"type": "wan_up", "line": "Port3", "iface": "Port3", "ifindex": 3,
      "at": 8060.0, "cause": "internet", "duration_s": 7060.0,
      "public_ip": "", "source": "syslog", "text": "Gateway Port3 is Up"}

notifier = app.Notifier(store)  # مش بنشغّل الخيط: بننده الدوال مباشرة

# ---- 1) فشل الإرسال بيدخل الطابور ----
notifier._flush([DOWN])
box = store.outbox_pending()
check(len(box) == 1, "a failed alert is kept instead of lost (%d in the outbox)" % len(box))
check(len(sent) == 0, "nothing was actually sent while the internet is down")
check("Port3" in (box[0]["text"] if box else ""), "the queued text is the same alert text")
check(store.wan.get("alert_log") and store.wan["alert_log"][-1]["ok"] is False,
      "the failed attempt is written to the attempt log")
check("timed out" in (store.wan["alert_log"][-1]["detail"] if store.wan.get("alert_log") else ""),
      "the attempt log keeps the reason it failed")

# ---- 2) نفس النص مبيتحفظش مرتين ----
notifier._flush([DOWN])
check(len(store.outbox_pending()) == 1, "the same alert is not queued twice")

# ---- 3) الطابور بيعيش بعد إعادة التحميل ----
again = app.Store(app.BASE_DIR, data)
check(len(again.outbox_pending()) == 1, "the outbox is on disk, so a restart keeps it")

# ---- 4) لما الإنترنت يرجع، الرسالة بتتبعت وتخرج من الطابور ----
state["fail"] = False
notifier._retry_outbox()
check(len(sent) == 1 and "Port3" in sent[0], "the queued alert goes out once the internet is back")
check(store.outbox_pending() == [], "and it leaves the outbox after it is sent")
check(store.wan["alert_log"][-1]["ok"] is True, "the successful retry is in the attempt log")

# ---- 5) الإرسال الناجح مبيحفظش حاجة ----
notifier._flush([UP])
check(len(sent) == 2 and store.outbox_pending() == [], "a delivered alert is not queued")

# ---- 6) الرسالة القديمة أو اللي عدّت 40 محاولة بتتشال ----
state["fail"] = True
notifier._flush([DOWN])
box = store.outbox_pending()
check(len(box) == 1, "a fresh failure is queued again")
store.outbox_result(box[0]["text"], False, "still down")
check(len(store.outbox_pending()) == 1, "one failed retry keeps it")
# عدّاد المحاولات على الآخر
with store.lock:
    item = dict(store.wan["alert_outbox"][0])
    item["tries"] = store.OUTBOX_MAX_TRIES - 1
    store.wan["alert_outbox"] = [item]
    store.save_wan()
store.outbox_result(item["text"], False, "still down")
check(store.outbox_pending() == [], "an alert that used up its tries is dropped, not kept forever")

# رسالة أقدم من 12 ساعة
store.outbox_add("very old alert", "timed out")
with store.lock:
    item = dict(store.wan["alert_outbox"][0])
    item["at"] = time.time() - (store.OUTBOX_MAX_AGE + 60)
    store.wan["alert_outbox"] = [item]
    store.save_wan()
store.outbox_result(item["text"], False, "still down")
check(store.outbox_pending() == [], "an alert older than the cap is dropped too")

# ---- 7) محاولات الإرسال مسجلة، وبس آخر 20 ----
with store.lock:
    store.wan["alert_log"] = []
    store.save_wan()
for index in range(25):
    store.alert_log_add(True, "sent", "alert")
rows = store.wan.get("alert_log") or []
check(len(rows) == 20, "the attempt log keeps the last 20 only (%d)" % len(rows))
check(rows[-1]["ok"] is True and rows[-1].get("kind") == "alert", "each entry says what it was")

# ---- 8) الواجهة بتاخد الطابور والمحاولات ----
store.outbox_add("pending alert", "timed out")
public = store.wan_public()
shift = public.get("shift") or {}
check(shift.get("alert_outbox") == 1, "the UI payload carries the outbox count")
check(isinstance(shift.get("alert_log"), list) and len(shift["alert_log"]) == 20,
      "the UI payload carries the attempt log")

print("")
if FAILS:
    print("FAILED %d:" % len(FAILS))
    for label in FAILS:
        print("  - " + label)
    sys.exit(1)
print("all outbox checks passed")
