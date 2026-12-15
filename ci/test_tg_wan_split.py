"""v1.9.21: مفتاحين منفصلين لتنبيه تحول الترافيك وتنبيه وقوع الخط.

Run in the build job: python ci/test_tg_wan_split.py

What it proves:
  * الترقية من 1.9.20: tg_wan مفتوح → المفتاحين مفتوحين، وtg_wan مقفول → الاتنين مقفولين.
  * القيمة الصريحة للمفتاحين بتغلب أي حاجة تانية (تحويل مقفول ووقوع مفتوح مثلًا).
  * الفلترة: حدث wan_failover بيمشي على مفتاح التحويل، وأي حدث wan تاني (وقوع/رجوع/راوتر/أخطاء) بيمشي على مفتاح الوقوع.
  * المفتاحين في الإعدادات الافتراضية مفتوحين.
"""
import importlib.util
import json
import os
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


def load_app(data_dir, name):
    os.environ["LANMONITORING_DATA_DIR"] = data_dir
    os.environ["LANMON_UPDATE_NO_STARTUP"] = "1"
    spec = importlib.util.spec_from_file_location(name, APP)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def settings_with(values, name):
    work = tempfile.mkdtemp(prefix="lanmon-tg-%s-" % name)
    data = os.path.join(work, "data")
    os.makedirs(os.path.join(data, "logs"), exist_ok=True)
    with open(os.path.join(data, "settings.json"), "w", encoding="utf-8") as handle:
        json.dump(values, handle, ensure_ascii=False)
    return data


# ---- 1) الترقية من 1.9.20 ومفتاح tg_wan مفتوح ----
app = load_app(settings_with({"tg_enabled": True, "tg_wan": True}, "on"), "lanmon_tg_on")
store = app.Store(app.BASE_DIR, os.environ["LANMONITORING_DATA_DIR"])
check(store.settings.get("tg_wan_shift") is True, "an upgraded install with tg_wan on gets the shift switch on")
check(store.settings.get("tg_wan_down") is True, "and the outage switch on")

# ---- 2) الترقية ومفتاح tg_wan مقفول ----
app2 = load_app(settings_with({"tg_enabled": True, "tg_wan": False}, "off"), "lanmon_tg_off")
store2 = app2.Store(app2.BASE_DIR, os.environ["LANMONITORING_DATA_DIR"])
check(store2.settings.get("tg_wan_shift") is False, "a muted install stays muted on the shift switch")
check(store2.settings.get("tg_wan_down") is False, "and on the outage switch")

# ---- 3) القيمة الصريحة بتغلب ----
app3 = load_app(settings_with({"tg_enabled": True, "tg_wan": True,
                               "tg_wan_shift": False, "tg_wan_down": True}, "explicit"),
                "lanmon_tg_explicit")
store3 = app3.Store(app3.BASE_DIR, os.environ["LANMONITORING_DATA_DIR"])
check(store3.settings.get("tg_wan_shift") is False, "an explicit switch value is not overwritten")
check(store3.settings.get("tg_wan_down") is True, "the other switch keeps its own value")

# ---- 4) الافتراضي في التثبيت الجديد ----
fresh = app3.DEFAULT_SETTINGS
check(fresh.get("tg_wan_shift") is True and fresh.get("tg_wan_down") is True,
      "both switches default to on")

# ---- 5) الفلترة وقت الإرسال ----
sent = []


def fake_send(token, chat, text, timeout=10):
    sent.append(text)
    return True, "sent"


app3.send_telegram = fake_send
store3.settings["tg_enabled"] = True
store3.settings["tg_token"] = "123456789:AAHtesttokenxxxxxxxxxxxxxxxx"
store3.settings["tg_chat"] = "-1001234567890"

DOWN = {"type": "wan_down", "line": "Port3", "iface": "Port3", "ifindex": 3, "at": 1000.0,
        "cause": "internet", "cause_kind": "upstream", "cause_note": "", "public_ip": "",
        "duration_s": None, "source": "syslog", "text": "Gateway Port3 is Down"}
SHIFT = {"type": "wan_failover", "line": "Port4", "line_port": "Port4", "line_gw": "",
         "from_line": "Port3", "from_port": "Port3", "from_gw": "", "at": 1000.0,
         "cause": "traffic", "source": "snmp", "to_share": 90.0, "text": "traffic moved"}
ROUTER = {"type": "wan_router_down", "line": "Port3", "iface": "Port3", "at": 1000.0,
          "cause": "router", "target": "192.0.2.1", "public_ip": "", "duration_s": None,
          "source": "ping"}

notifier = app3.Notifier(store3)

# التحويل مقفول والوقوع مفتوح
store3.settings["tg_wan_shift"] = False
store3.settings["tg_wan_down"] = True
sent.clear()
notifier._flush([SHIFT])
check(sent == [], "with the shift switch off, a traffic shift sends nothing")
sent.clear()
notifier._flush([DOWN])
check(len(sent) == 1, "the outage alert still goes out with its own switch on")

# التحويل مفتوح والوقوع مقفول
store3.settings["tg_wan_shift"] = True
store3.settings["tg_wan_down"] = False
sent.clear()
notifier._flush([DOWN, ROUTER])
check(sent == [], "with the outage switch off, no outage or router alert is sent")
sent.clear()
notifier._flush([SHIFT])
check(len(sent) == 1, "the traffic shift alert still goes out with its own switch on")

# الاتنين مقفولين
store3.settings["tg_wan_shift"] = False
store3.settings["tg_wan_down"] = False
sent.clear()
notifier._flush([DOWN, SHIFT, ROUTER])
check(sent == [], "both off means no line alerts at all")

print("")
if FAILS:
    print("FAILED %d:" % len(FAILS))
    for label in FAILS:
        print("  - " + label)
    sys.exit(1)
print("all telegram switch checks passed")
