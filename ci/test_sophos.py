"""v1.8.3: حالة الخط من ناحية السوفوس، وأسماء الجيت وي اللي بتتلقط من رسايله.

Run in the build job: python ci/test_sophos.py

What it proves:
  * الحالات الخمس بالترتيب اللي المستخدم طلبه: فاصل محلي، فاصل محلي والراوتر مش
    بيرد، فاصل إنترنت، شغال، ومفيش رسايل من السوفوس — و«مش قادر أتأكد» لما مفيش
    قراءة محلية.
  * رقم البورت بيتاخد من اسم الجيت وي (DHCP_Port2_GW → 2) لما الاسم شايله.
  * رسالة Gateway من السوفوس بتتلقط باسمها وحالتها، وبتتربط بالخط.
  * اسم الخط المطابق لاسم جيت وي متلقط بيتربط تلقائي، والاسم بيدخل كلمات المطابقة.
  * الوقوع والرجوع بيتقفلوا على بعض لكل خط، والمدة بتتحسب صح، والوقوع المفتوح
    بيبان إنه لسه مفتوح.
  * الهجرة التانية في 1.8.3: أرشفة الخطوط والسجلات القديمة وتفريغها مرة واحدة.
"""
import importlib.util
import io
import json
import os
import sys
import tempfile
import zipfile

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


def load_app(data_dir, name="lanmon_app_sophos"):
    os.environ["LANMONITORING_DATA_DIR"] = data_dir
    os.environ["LANMON_UPDATE_NO_STARTUP"] = "1"
    spec = importlib.util.spec_from_file_location(name, APP)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


work = tempfile.mkdtemp(prefix="lanmon-sophos-")
data = os.path.join(work, "data")
os.makedirs(os.path.join(data, "logs"), exist_ok=True)
app = load_app(data)

# ---- رقم البورت من الاسم ----
check(app.sophos_port_from_name("DHCP_Port2_GW") == 2, "Port2 in the name gives port 2")
check(app.sophos_port_from_name("WAN_Port3") == 3, "Port3 in the name gives port 3")
check(app.sophos_port_from_name("GW_Fiber_5") is None, "a bare number is not a port")
check(app.sophos_port_from_name("WAN_GW") is None, "a name with no port gives nothing")
check(app.sophos_port_from_name("Port99") is None, "an impossible port is refused")

# ---- حالات الخانات: مقروء / مستنتج / مفيش (v1.8.4) ----
fields = app.sophos_port_fields("192.0.2.10", 24, "192.0.2.1", 1000, "Fiber HQ", "up", "",
                                "ipAddrTable", "ipCidrRouteTable")
check(fields["ip"]["state"] == "read" and fields["ip"]["value"] == "192.0.2.10/24",
      "an address read from the device is confirmed, not doubted")
check(fields["speed_mbps"]["state"] == "read" and fields["alias"]["state"] == "read",
      "speed and alias are read, so they are not marked unsure")
check(fields["gateway"]["state"] == "inferred",
      "the gateway from the routing table is marked as inferred")
check(fields["sophos_name"]["state"] == "missing",
      "a gateway name that has not arrived yet is missing, not unsure")
empty = app.sophos_port_fields("", None, "", None, "", "", "", "none", "none")
check(empty["ip"]["state"] == "missing" and empty["gateway"]["state"] == "missing",
      "no data at all is said plainly as missing")

# ---- الاسم المؤقت اسم البورت الحقيقي (v1.8.6) ----
name4, src4 = app.sophos_default_line_name("", "", 9, "Port4", "eth9")
check(name4 == "Port4", "the temporary name is the port name, not Port plus ifIndex (%s)" % name4)
name44, _ = app.sophos_default_line_name("", "", 32, "Port4.4", "eth32")
check(name44 == "Port4.4", "a sub port keeps its own name (%s)" % name44)
name_none, _ = app.sophos_default_line_name("", "", 7, "", "")
check(name_none == "Port7", "with no port name it falls back to Port plus ifIndex (%s)" % name_none)

# ---- الاسم المؤقت (v1.8.4) ----
check(app.sophos_default_line_name("Fiber HQ", "DHCP_Port2_GW", 3) == ("Port3", "auto"),
      "the temporary name is the port label, even when the alias is a real name")
check(app.sophos_default_line_name("", "", 5) == ("Port5", "auto"),
      "a port with nothing else is still named after the port")

# ---- الحالات الخمس ----
up_line = {"status": "up", "ping_ok": True}
down_line = {"status": "down", "ping_ok": None}
# v1.9.27: ifOperStatus مش مصدر للحالة — السوفوس هو اللي بيقول شغال ولا واقع
check(app.sophos_line_state(down_line, {"state": "up"}) == app.SOPHOS_UP,
      "the port state does not decide the line state, Sophos does")
check(app.sophos_line_state(up_line, {"state": "down"}, ) == app.SOPHOS_INTERNET_FAULT,
      "Sophos saying dead is an internet fault")
check(app.sophos_line_state({"status": "up", "ping_ok": False}, {"state": "up"}) == app.SOPHOS_LOCAL_NO_ROUTER,
      "the router on the devices page not answering is a local fault")
check(app.sophos_line_state(up_line, {"state": "up"}) == app.SOPHOS_UP,
      "router answering and Sophos saying alive is up")
check(app.sophos_line_state(up_line, None) == app.SOPHOS_NO_MESSAGES,
      "no Sophos message is said plainly, not guessed")
check(app.sophos_line_state({"status": "unknown", "ping_ok": None}, {"state": "up"}) == app.SOPHOS_UP,
      "no local reading at all still reads the Sophos message")

# ---- v1.9.12: رسالة جيت وي قديمة مابقتش حكم على الحالة دلوقتي ----
_now = 1000000.0
check(app.sophos_line_state(up_line, {"state": "down", "at": _now - 60}, _now) == app.SOPHOS_INTERNET_FAULT,
      "a gateway message a minute old still reads as an internet fault")
check(app.sophos_line_state(up_line, {"state": "down", "at": _now - 16 * 60}, _now) == app.SOPHOS_CANNOT_TELL,
      "a gateway 'down' older than 15 minutes is cannot tell, not an outage")
check(app.sophos_line_state(up_line, {"state": "up", "at": _now - 3600}, _now) == app.SOPHOS_CANNOT_TELL,
      "an old 'up' is cannot tell too")
check(app.sophos_state_is_stale({"state": "down", "at": _now - app.SOPHOS_STATE_STALE_S - 1}, _now) is True,
      "the stale window is 15 minutes")
check(app.sophos_state_is_stale({"state": "down"}, _now) is False,
      "a gateway record with no timestamp is never called stale")

# ---- رسالة سوفوس حقيقية: الالتقاط والربط ----
store = app.Store(app.BASE_DIR, data)
app.STORE = store
store.settings["syslog_enabled"] = True
line = store.wan_add({"ifindex": 3, "name": "Fiber HQ",
                      "ping_target": "192.0.2.1"})[0]
check(line is not None, "a line is added")

DOWN_MSG = ('device="SFW" date=2026-12-13 time=01:00:00 log_id=000000000001 log_type="Event" '
            'log_component="Gateway" log_subtype="System" priority=Notice '
            'gatewayname="DHCP_Port2_GW" message="Gateway DHCP_Port2_GW is Down"')
UP_MSG = ('device="SFW" date=2026-12-13 time=01:10:00 log_id=000000000001 log_type="Event" '
          'log_component="Gateway" log_subtype="System" priority=Notice '
          'gatewayname="DHCP_Port2_GW" message="Gateway DHCP_Port2_GW is Up"')

store.wan_syslog(DOWN_MSG)
captured = (store.wan.get("sophos") or {}).get("DHCP_Port2_GW") or {}
check(captured.get("name") == "DHCP_Port2_GW", "the gateway name is captured from the message")
check(captured.get("port") == 2, "the port comes from the name (%s)" % captured.get("port"))
check(captured.get("state") == "down", "the message says the gateway is down")
check(bool(captured.get("at")), "the capture carries its time")

# خط باسم الجيت وي المتلقط بيتربط تلقائي
store.wan_add({"ifindex": 4, "name": "DHCP_Port2_GW"})
linked = [item for item in store.wan["lines"] if int(item.get("ifindex") or 0) == 4][0]
check(linked.get("sophos_name") == "DHCP_Port2_GW", "a line named after the gateway links itself")
check(not str(linked.get("keywords") or "").strip(),
      "no keywords are written on the line any more (%r)" % linked.get("keywords"))

# ---- v1.9.14: المطابقة التلقائية — مفيش خانة كلمات خلاص ----
def gw_msg(name, text=None):
    body = text or ("Gateway %s is Down" % name)
    return ('device="SFW" date=2026-12-13 time=02:00:00 log_id=000000000001 log_type="Event" '
            'log_component="Gateway" log_subtype="System" priority=Notice '
            'gatewayname="%s" message="%s"' % (name, body))


def line_at(ifindex):
    return [item for item in store.wan["lines"] if int(item.get("ifindex") or 0) == ifindex][0]


store.wan_add({"ifindex": 20, "name": "Router 5G", "descr": "Port20", "ifname": "eth20"})
name_line = line_at(20)
_ev = store.wan_syslog(gw_msg("Router 5G"))
check(bool(_ev) and str(_ev[0].get("line_id")) == str(name_line["id"]),
      "the gateway name matches the line name with no keywords (%s)" % [_ev and _ev[0].get("line")])

store.wan_add({"ifindex": 21, "name": "My Second Line", "descr": "Fiber Line A", "ifname": "eth21"})
desc_line = line_at(21)
_ev = store.wan_syslog(gw_msg("fiber line a"))
check(bool(_ev) and str(_ev[0].get("line_id")) == str(desc_line["id"]),
      "the interface description matches whatever the case (%s)" % [_ev and _ev[0].get("line")])

store.wan_add({"ifindex": 22, "name": "Third", "descr": "Port22", "ifname": "eth22"})
ip_line = line_at(22)
ip_line["ips"] = ["198.51.100.44"]
_ev = store.wan_syslog(gw_msg("SOMETHING_UNKNOWN",
                              'Gateway "SOMETHING_UNKNOWN" (198.51.100.44) unavailable'))
check(bool(_ev) and str(_ev[0].get("line_id")) == str(ip_line["id"]),
      "an address in the message links the line (%s)" % [_ev and _ev[0].get("line")])
check((store.wan.get("sophos") or {}).get("SOMETHING_UNKNOWN", {}).get("state") == "down",
      "an 'unavailable' gateway message counts as down")

store.wan_add({"ifindex": 23, "name": "Fourth", "descr": "Port23", "ifname": "eth23"})
port_line = line_at(23)
_ev = store.wan_syslog(gw_msg("DHCP_Port23_GW"))
check(bool(_ev) and str(_ev[0].get("line_id")) == str(port_line["id"]),
      "the port in the gateway name claims the only line on it (%s)" % [_ev and _ev[0].get("line")])

_before = len(store.wan.get("sophos_unmatched") or [])
_ev = store.wan_syslog(gw_msg("TOTALLY_UNKNOWN_GW"))
_kept = list(store.wan.get("sophos_unmatched") or [])
check(_ev == [], "a message that matches nothing raises no event on a line")
check(len(_kept) == _before + 1, "the unmatched message is kept for the page (%s)" % len(_kept))
check(_kept[-1].get("name") == "TOTALLY_UNKNOWN_GW",
      "the kept message carries its gateway name (%s)" % _kept[-1].get("name"))
check("TOTALLY_UNKNOWN_GW" in (_kept[-1].get("raw") or ""),
      "the raw syslog line is kept so the rules can be widened")
check(any(item.get("name") == "TOTALLY_UNKNOWN_GW"
          for item in store.wan_public().get("sophos_unmatched") or []),
      "the page is given the unmatched message")

store.wan_add({"ifindex": 24, "name": "Twin A", "descr": "Port24", "ifname": "eth24"})
store.wan_add({"ifindex": 25, "name": "Twin B", "descr": "Port25", "ifname": "eth25"})
line_at(24)["descr"] = "SHARED_NAME"
line_at(25)["descr"] = "SHARED_NAME"
_ev = store.wan_syslog(gw_msg("SHARED_NAME"))
check(_ev == [], "a name carried by two lines is not guessed (%s)" % [_ev and _ev[0].get("line")])
check((store.wan.get("sophos_unmatched") or [{}])[-1].get("reason") == "ambiguous",
      "the ambiguity is recorded as the reason (%s)"
      % (store.wan.get("sophos_unmatched") or [{}])[-1].get("reason"))

store.wan_add({"ifindex": 26, "name": "Backup Line", "descr": "Port26", "ifname": "eth26"})
name_line["net_alert"] = False
name_line["net_down_at"] = None
_ev = store.wan_syslog(gw_msg("Router 5G",
                              'Gateway "Router 5G" is Down, failover to Backup Line completed'))
check(bool(_ev) and str(_ev[0].get("line_id")) == str(name_line["id"]),
      "the gateway before 'failover to' is the one that went down (%s)"
      % [_ev and _ev[0].get("line")])

# ---- v1.9.15: الزوج متماثل — وقوع مع رجوع، مش رجوع لوحده ----
# الحالة اللي المستخدم شافها: الحالة المتخزنة «واقعة» من غير ما حد يتبلّغ،
# فروق وقوع جديد كان بيتكتم، والرجوع بعده كان بيقول مدة قصيرة غلط.
store.wan_add({"ifindex": 30, "name": "Pair Line", "descr": "Port30", "ifname": "eth30"})
pair_line = line_at(30)
pair_line["net_status"] = "down"
pair_line["net_since"] = app.now_ts() - 600
pair_line.pop("net_alert", None)
_ev = store.wan_syslog(gw_msg("Pair Line"))
check([ev.get("type") for ev in _ev] == ["wan_down"],
      "a down after an unannounced stale down is still announced (%s)"
      % [ev.get("type") for ev in _ev])
check(pair_line.get("net_alert") is True and bool(pair_line.get("net_down_at")),
      "the announced outage keeps its own start (%s)" % pair_line.get("net_down_at"))
_ev = store.wan_syslog(gw_msg("Pair Line"))
check(_ev == [], "a repeated down message does not alert again (%s)" % [ev.get("type") for ev in _ev])
pair_line["net_down_at"] = app.now_ts() - 39
_ev = store.wan_syslog(gw_msg("Pair Line", "Gateway Pair Line is Up"))
_ups = [ev for ev in _ev if ev.get("type") == "wan_up"]
check(len(_ups) == 1 and 38 <= float(_ups[0].get("duration_s") or -1) <= 41,
      "the recovery reports the announced outage length (%s)"
      % (_ups[0].get("duration_s") if _ups else None))
check(pair_line.get("net_alert") is False, "the pair is closed (%s)" % pair_line.get("net_alert"))
_ev = store.wan_syslog(gw_msg("Pair Line", "Gateway Pair Line is Up"))
check(_ev == [], "a recovery with no announced outage stays silent (%s)"
      % [ev.get("type") for ev in _ev])

# نفس القاعدة على لينك الواجهة: الوقوع من رسالة السوفوس، والرجوع من SNMP
store.wan_add({"ifindex": 31, "name": "Link Line", "descr": "Port31", "ifname": "eth31"})
link_line = line_at(31)
link_line["status"] = "up"
link_line["since"] = app.now_ts() - 100
link_line["last_poll"] = app.now_ts()
store.settings["snmp_enabled"] = True
_ev = store.wan_syslog('device="SFW" date=2026-12-13 time=02:30:00 log_id=000000000001 '
                         'log_type="Event" log_component="Interface" log_subtype="System" '
                         'priority=Notice message="Port31 link down"')
check([ev.get("type") for ev in _ev] == ["wan_down"],
      "a link down from syslog is announced even while SNMP is the owner (%s)"
      % [ev.get("type") for ev in _ev])
_sample_down = {"descr": "Port31", "name": "eth31", "oper": "down", "in_octets": 1,
                "out_octets": 1, "in_errors": 0, "out_errors": 0, "counters": "64",
                "speed_mbps": 1000}
_sample_up = dict(_sample_down, oper="up")
_ev = store._wan_apply_sample(link_line, _sample_down, app.now_ts(), 0)
check(_ev == [], "the SNMP down does not announce a second outage (%s)"
      % [ev.get("type") for ev in _ev])
_ev = store._wan_apply_sample(link_line, _sample_up, app.now_ts(), 0)
check(_ev == [],
      "the SNMP sample raises nothing: the line state is the Sophos message (%s)"
      % [ev.get("type") for ev in _ev])
check(link_line.get("status") == "down",
      "the SNMP port state does not overwrite the line state (%s)" % link_line.get("status"))
store.settings["snmp_enabled"] = False

# ---- v1.9.27: مفيش بينج من الأداة على الراوتر — الحالة من صفحة الأجهزة ----
# اللي المستخدم ضافه في صفحة الأجهزة بنفس عنوان جيت وي الخط هو اللي بيقول
# الراوتر شغال ولا لأ، والأداة مابتعملش أي بينج لوحدها.
def add_device(name, target, ok=None, at=None):
    device, _err = store.add({"name": name, "target": target, "kind": "ping"})
    item = [row for row in store.hosts if row.get("id") == device["id"]][0]
    if ok is not None:
        item["last"] = {"t": at if at is not None else app.now_ts(), "ok": bool(ok),
                        "ms": 3.0, "status": "up" if ok else "down",
                        "via": "ping", "error": None}
    return item


check(not hasattr(store, "wan_ping_all"), "the WAN side no longer pings anything")
store.wan_add({"name": "Report Line", "sophos_name": "Report_Port32_GW"})
report_line = [item for item in store.wan["lines"] if item.get("name") == "Report Line"][0]
_pings = []
_real_ping3 = app.check_ping
app.check_ping = lambda target, timeout=None: (_pings.append(target), (True, 4.0, ""))[1]
_view = [item for item in store.wan_public()["lines"]
         if item.get("id") == report_line["id"]][0]
check(_pings == [], "reading the lines page pings nothing (%r)" % _pings)
check((_view.get("router") or {}).get("source") == "no_device",
      "with no router device picked the card says so (%s)"
      % (_view.get("router") or {}).get("source"))
check(_view.get("router_ok") is None,
      "no device means no router state, not a guess (%s)" % _view.get("router_ok"))
_report_router = add_device("Report Router", "192.0.2.77", ok=False)
store.wan_update(report_line["id"], {"router_host": _report_router["id"]})
_view = [item for item in store.wan_public()["lines"]
         if item.get("id") == report_line["id"]][0]
check((_view.get("router") or {}).get("source") == "device"
      and (_view.get("router") or {}).get("device") == "Report Router",
      "the device added on the devices page is the router reading (%s)"
      % ((_view.get("router") or {}).get("device"),))
check(_view.get("router_ok") is False, "and its failed check shows as not answering")
check(app.sophos_line_state({"status": "up", "ping_ok": _view.get("router_ok")},
                            {"state": "up"}) == app.SOPHOS_LOCAL_NO_ROUTER,
      "the line state reads the router from the device, not from a ping")
check(_pings == [], "still no ping from the lines side (%r)" % _pings)
app.check_ping = _real_ping3

# ---- v1.9.16: تصنيف سبب الوقوع (محلي / من مزود الإنترنت / مش قادر أحدد) ----
# v1.9.27: الإشارة المحلية بقت حالة الجهاز اللي المستخدم ضافه في صفحة الأجهزة
# بنفس عنوان جيت وي الخط — مفيش بينج من ناحية الخطوط.
def cause_line(ifindex, name, gateway, **fields):
    store.wan_add({"ifindex": ifindex, "name": name, "descr": "Port%d" % ifindex,
                   "ifname": "eth%d" % ifindex})
    item = line_at(ifindex)
    item.update(fields)
    item["net_alert"] = False
    item["net_down_at"] = None
    return item


def router_device(target, ok, at=None, name=None, line=None):
    device, _err = store.add({"name": name or ("Router %s" % target), "target": target,
                              "kind": "ping"})
    item = [row for row in store.hosts if row.get("id") == device["id"]][0]
    if ok is not None:
        item["last"] = {"t": at if at is not None else app.now_ts(), "ok": bool(ok),
                        "ms": 3.0, "status": "up" if ok else "down",
                        "via": "ping", "error": None}
    if line is not None:
        store.wan_update(line["id"], {"router_host": device["id"]})
    return item


_now = app.now_ts()
# 1) الراوتر بيرد واللينك شغال → من مزود الإنترنت
_c1 = cause_line(40, "Cause Upstream", "192.0.2.11", status="up", last_poll=_now,
                 ips=["203.0.113.9"])
router_device("192.0.2.11", True, _now, "Upstream Router", _c1)
_ev = [ev for ev in store.wan_syslog(gw_msg("Cause Upstream")) if ev.get("type") == "wan_down"]
check(bool(_ev) and _ev[0].get("cause_kind") == "upstream",
      "the router answering means the provider side (%s)" % (_ev and _ev[0].get("cause_kind")))
# v1.9.20: عنوان واجهة الخط مش «آي بي عام». اللي بيظهر هو المؤكد من برة بس.
_first = dict(_ev[0]) if _ev else {}
check(_first.get("public_ip") == "",
      "an interface address does not ride along as the public IP (%s)" % _first.get("public_ip"))
app.confirm_public_ip = lambda url=None, timeout=5.0: ("198.51.100.7", "")
store.refresh_public_ip(force=True)
_confirmed = store._wan_public_ip(_c1)
check(_confirmed == "198.51.100.7",
      "a confirmed public address is what the line reports (%s)" % _confirmed)
_text = app.build_wan_text([dict(_first, public_ip=_confirmed)])
check("السبب" not in _text and "Reason" not in _text,
      "the outage message carries no reason line any more (%r)" % _text)
check("198.51.100.7" in _text, "the confirmed public address is in the message (%r)" % _text)
check("203.0.113.9" not in _text, "the interface address is not in the message (%r)" % _text)

# 2) الراوتر مش بيرد واللينك شغال → محلي
_c2 = cause_line(41, "Cause Local", "192.0.2.12", status="up", last_poll=_now)
router_device("192.0.2.12", False, _now, "Quiet Router", _c2)
_ev = [ev for ev in store.wan_syslog(gw_msg("Cause Local")) if ev.get("type") == "wan_down"]
check(bool(_ev) and _ev[0].get("cause_kind") == "local_router",
      "a quiet router with the link up is local (%s)" % (_ev and _ev[0].get("cause_kind")))

# 3) لينك الواجهة واقع → محلي (لينك)
_c3 = cause_line(42, "Cause Link", "192.0.2.12", status="down", last_poll=_now,
                 source="syslog", last_change=_now)
router_device("192.0.2.22", False, _now, "Link Router", _c3)
_ev = [ev for ev in store.wan_syslog(gw_msg("Cause Link")) if ev.get("type") == "wan_down"]
check(bool(_ev) and _ev[0].get("cause_kind") == "local_link",
      "a down link is local, and says which part (%s)" % (_ev and _ev[0].get("cause_kind")))

# 4) مفيش جهاز بالعنوان ده في صفحة الأجهزة → مش قادر أحدد
_c4 = cause_line(43, "Cause NoPing", "192.0.2.14", status="up", last_poll=_now)
_ev = [ev for ev in store.wan_syslog(gw_msg("Cause NoPing")) if ev.get("type") == "wan_down"]
check(bool(_ev) and _ev[0].get("cause_kind") == "unknown"
      and _ev[0].get("cause_note") == "no_router",
      "no device at the gateway address is cannot tell, with the reason (%s/%s)"
      % (_ev and _ev[0].get("cause_kind"), _ev and _ev[0].get("cause_note")))
_ev4 = _ev

# 5) آخر فحص للجهاز قديم → مش قادر أحدد
_c5 = cause_line(44, "Cause OldPing", "192.0.2.15", status="up", last_poll=_now)
router_device("192.0.2.15", False, _now - 300, "Old Router", _c5)
_ev = [ev for ev in store.wan_syslog(gw_msg("Cause OldPing")) if ev.get("type") == "wan_down"]
check(bool(_ev) and _ev[0].get("cause_kind") == "unknown"
      and _ev[0].get("cause_note") == "stale_router",
      "an old device reading is not used for a cause (%s/%s)"
      % (_ev and _ev[0].get("cause_kind"), _ev and _ev[0].get("cause_note")))

# 6) إشارات متناقضة (لينك واقع والراوتر بيرد) → مش قادر أحدد
_c6 = cause_line(45, "Cause Clash", "192.0.2.11", status="down", last_poll=_now,
                 source="syslog", last_change=_now)
router_device("192.0.2.21", True, _now, "Clash Router", _c6)
_ev = [ev for ev in store.wan_syslog(gw_msg("Cause Clash")) if ev.get("type") == "wan_down"]
check(bool(_ev) and _ev[0].get("cause_kind") == "unknown"
      and _ev[0].get("cause_note") == "signals",
      "disagreeing signals are not turned into a cause (%s/%s)"
      % (_ev and _ev[0].get("cause_kind"), _ev and _ev[0].get("cause_note")))
_text = app.build_wan_text(_ev)
check("السبب" not in _text and "Reason" not in _text,
      "an undecided cause is not dressed up in the message (%r)" % _text)

# 7) الرجوع مش بيتغير ومفيهوش تصنيف
_c7 = cause_line(46, "Cause Back", "192.0.2.12", status="up", last_poll=_now)
store.wan_syslog(gw_msg("Cause Back"))
_c7["net_down_at"] = app.now_ts() - 30
_up_ev = [ev for ev in store.wan_syslog(gw_msg("Cause Back", "Gateway Cause Back is Up"))
          if ev.get("type") == "wan_up"]
_up_text = app.build_wan_text(_up_ev)
check(bool(_up_ev) and "السبب" not in _up_text and "Reason" not in _up_text,
      "the recovery message carries no cause line (%r)" % _up_text)

# ---- v1.9.19: تنبيه التحويل بيقول البورت واسم الجيت وي ----
_shift = {"type": "wan_failover", "line": "WAN2", "line_port": "Port4.4",
          "line_gw": "Fiber Line A", "from_line": "WAN1", "from_port": "Port3",
          "from_gw": "Router 5G", "to_share": 70.0, "at": 1000.0}
_shift_text = app.build_wan_text([_shift])
check("Now carrying the traffic:\nFiber Line A - Port 4.4" in _shift_text,
      "the shift label sits on its own line and the value below it (%r)" % _shift_text)
check("Was before:\nRouter 5G - Port 3" in _shift_text,
      "and the same for the line it came from (%r)" % _shift_text)
check("(SNMP) - " in _shift_text and "\u2014" not in _shift_text,
      "the source line uses a plain hyphen, not a long dash (%r)" % _shift_text)
_no_gw = app.build_wan_text([dict(_shift, line_gw="", from_gw="")])
_after = _no_gw.split("Now carrying the traffic:\n")[1].split("\n")[0]
check(_after.strip() == "Port 4.4", "an unknown gateway name leaves the port alone (%r)" % _after)

# الصفوف بتحمل البورت واسم الجيت وي من الربط اللي على الخط
_store_line = line_at(30)
_store_line["port_label"] = "Port30"
_store_line["sophos_name"] = "Pair Line"
_rows = [row for row in store._shift_rows() if row.get("id") == _store_line["id"]]
check(bool(_rows) and _rows[0].get("port") == "Port30" and _rows[0].get("gw") == "Pair Line",
      "the shift rows carry the port and the gateway name (%s/%s)"
      % (_rows and _rows[0].get("port"), _rows and _rows[0].get("gw")))

# رسالة الرجوع بتحول الحالة
store.wan_syslog(UP_MSG)
check((store.wan.get("sophos") or {}).get("DHCP_Port2_GW", {}).get("state") == "up",
      "the up message flips the captured state")

# ---- الاسم بيتغيّر لوحده لاسم الجيت وي مرة واحدة ----
store.wan_add({"ifindex": 9, "name": "Port9", "name_source": "auto"})
auto_line = [item for item in store.wan["lines"] if int(item.get("ifindex") or 0) == 9][0]
check(auto_line.get("name_source") == "auto", "a line added with the port name is marked automatic")
check(store.wan_public()["lines"][-1].get("name_pending") is True,
      "the page is told the name is still temporary")
RENAME_MSG = ('device="SFW" date=2026-12-13 time=01:20:00 log_id=000000000001 log_type="Event" '
              'log_component="Gateway" log_subtype="System" priority=Notice '
              'gatewayname="VDSL_Port9_GW" message="Gateway VDSL_Port9_GW is Up"')
store.wan_syslog(RENAME_MSG)
# v1.9.3: الاسم شخصي وبيفضل زي ما هو — السوفوس بيربط بس
check(auto_line.get("name") == "Port9",
      "the first gateway message does not overwrite the name (%r)" % auto_line.get("name"))
check(auto_line.get("sophos_name") == "VDSL_Port9_GW",
      "the gateway name is linked to the line instead (%s)" % auto_line.get("sophos_name"))

# خط اتسمى بإيد المستخدم مش بيتغيّر
store.wan_add({"ifindex": 10, "name": "My Own Name", "name_source": "user"})
manual_line = [item for item in store.wan["lines"] if int(item.get("ifindex") or 0) == 10][0]
MANUAL_MSG = ('device="SFW" date=2026-12-13 time=01:22:00 log_id=000000000001 log_type="Event" '
              'log_component="Gateway" log_subtype="System" priority=Notice '
              'gatewayname="OTHER_Port10_GW" message="Gateway OTHER_Port10_GW is Up"')
store.wan_syslog(MANUAL_MSG)
check(manual_line.get("name") == "My Own Name",
      "a name the user typed is never changed (%s)" % manual_line.get("name"))
check(manual_line.get("sophos_name_new") == "OTHER_Port10_GW",
      "the new gateway name is offered, not applied, on a line the user named (%s)"
      % manual_line.get("sophos_name_new"))
offered = [item for item in store.wan_public()["lines"] if item.get("id") == manual_line["id"]][0]
check(offered.get("name_new") == "OTHER_Port10_GW",
      "the page can show the offered name")
accepted, accept_error = store.wan_accept_name(manual_line["id"])
check(not accept_error and accepted.get("name") == "OTHER_Port10_GW",
      "the button applies the new name when the user asks (%s / %s)"
      % (accepted and accepted.get("name"), accept_error))
check(accepted.get("name_source") == "user" and not accepted.get("name_new"),
      "after accepting, the name is the user's choice and nothing is pending")

# اسم جيت وي مختلف على نفس البورت بيحدّث الاسم التلقائي تاني
store.wan_add({"ifindex": 11, "name": "Port11", "name_source": "auto"})
auto2 = [item for item in store.wan["lines"] if int(item.get("ifindex") or 0) == 11][0]
for gw in ("FIRST_Port11_GW", "SECOND_Port11_GW"):
    store.wan_syslog('device="SFW" date=2026-12-13 time=01:30:00 log_id=000000000001 log_type="Event" '
                     'log_component="Gateway" log_subtype="System" priority=Notice '
                     'gatewayname="%s" message="Gateway %s is Up"' % (gw, gw))
check(auto2.get("name") == "Port11" and auto2.get("sophos_name") == "SECOND_Port11_GW",
      "a different gateway name updates the link, not the line name (%r/%s)"
      % (auto2.get("name"), auto2.get("sophos_name")))

# ---- بينج الجيت واي مش دليل على الإنترنت (v1.8.5) ----
probe = [item for item in store.wan["lines"] if item.get("id") == linked["id"]][0]
probe["net_status"] = "unknown"
probe["net_since"] = None
view = [item for item in store.wan_public()["lines"] if item.get("id") == linked["id"]][0]
check(view.get("net_effective") == "unknown",
      "no Sophos message does not report internet (%s)" % view.get("net_effective"))
check(view.get("net_reason") == "no_syslog",
      "the page is told why the internet state is unknown (%s)" % view.get("net_reason"))
probe["net_status"] = "down"
probe["net_since"] = 2500.0
view = [item for item in store.wan_public()["lines"] if item.get("id") == linked["id"]][0]
check(view.get("net_effective") == "down" and view.get("net_source") == "syslog",
      "the Sophos gateway message alone decides the internet state (%s/%s)"
      % (view.get("net_effective"), view.get("net_source")))

# ---- v1.9.27: تنبيه التحويل من رسايل السوفوس، مش من عدادات SNMP ----
_shift_store_dir = os.path.join(work, "shift")
os.makedirs(_shift_store_dir, exist_ok=True)
shift_store = app.Store(app.BASE_DIR, _shift_store_dir)
app.STORE = shift_store
shift_store.settings["syslog_enabled"] = True
shift_store.wan_add({"ifindex": 50, "name": "Shift A", "descr": "Port50", "ifname": "eth50"})
shift_store.wan_add({"ifindex": 51, "name": "Shift B", "descr": "Port51", "ifname": "eth51"})
shift_store.wan_syslog(gw_msg("Shift A", "Gateway Shift A is Up"))
_first_shift = [ev for ev in (shift_store.wan.get("events") or [])
                if ev.get("type") == "wan_failover"]
check(_first_shift == [], "the first active line is not a switch (%s)" % _first_shift[:1])
_shift_events = shift_store.wan_syslog(gw_msg("Shift B", "Gateway Shift B is Up"))
_switched = [ev for ev in _shift_events if ev.get("type") == "wan_failover"]
check(bool(_switched) and _switched[0].get("source") == "syslog",
      "a new active line from the Sophos messages raises the switch (%s)"
      % [ev.get("type") for ev in _shift_events])
check(bool(_switched) and _switched[0].get("from_line") == "Shift A",
      "the switch names the line that carried it before (%s)"
      % (_switched[0].get("from_line") if _switched else None))
_shift_text = app.build_wan_text(_switched)
check("Sophos messages" in _shift_text and "interface counters" not in _shift_text,
      "the switch message says its source is the Sophos messages (%r)" % _shift_text)
check(shift_store._wan_detect_shift(app.now_ts()) == [],
      "the counter view raises no switch alert of its own")

# ---- v1.9.29: رسالتين في نفس لحظة الساعة لسه بيتعمل بيهم تحويل ----
_tie_dir = os.path.join(work, "shift_tie")
os.makedirs(_tie_dir, exist_ok=True)
tie_store = app.Store(app.BASE_DIR, _tie_dir)
app.STORE = tie_store
tie_store.settings["syslog_enabled"] = True
tie_store.wan_add({"ifindex": 60, "name": "Tie A", "descr": "Port60", "ifname": "eth60"})
tie_store.wan_add({"ifindex": 61, "name": "Tie B", "descr": "Port61", "ifname": "eth61"})
_real_now = app.now_ts
app.now_ts = lambda: 1797928652.0
try:
    tie_store.wan_syslog(gw_msg("Tie A", "Gateway Tie A is Up"))
    _tie_events = tie_store.wan_syslog(gw_msg("Tie B", "Gateway Tie B is Up"))
finally:
    app.now_ts = _real_now
_tie_switch = [ev for ev in _tie_events if ev.get("type") == "wan_failover"]
check(bool(_tie_switch) and _tie_switch[0].get("from_line") == "Tie A",
      "two gateway messages in the same clock tick still raise the switch (%s)"
      % [ev.get("type") for ev in _tie_events])
check([line.get("name") for line in tie_store.wan["lines"] if line.get("net_seq")] == ["Tie A", "Tie B"],
      "each gateway message carries its own sequence number (%s)"
      % [line.get("net_seq") for line in tie_store.wan["lines"]])
check(tie_store._active_wan_line()[0] == "Tie B",
      "the newest gateway message names the active line (%s)" % (tie_store._active_wan_line(),))
app.STORE = store

# ---- v1.9.27: اسم البورت من السوفوس، مش من ifIndex بتاع SNMP ----
# Port4 على الفايروول ممكن يكون ifIndex 9 — الرقم ده مش رقم البورت.
_idx_line = {"ifindex": 9, "descr": "Port4", "ifname": "port4",
             "port_label": "Port9", "sophos_name": "VDSL We VAS HQ"}
check(app.wan_port_label(_idx_line) == "Port4",
      "the port name comes from the firewall, not the interface index (%s)"
      % app.wan_port_label(_idx_line))
check(app.wan_display_name({"ifindex": 9, "descr": "Port4"}) == "Port4",
      "the displayed line name is the firewall port too")
check(app.wan_port_label({"ifindex": 9, "sophos_name": "DHCP_Port3_GW"}) == "Port3",
      "with nothing else the port is read from the gateway name")
check(app.wan_port_label({"ifindex": 9}) == "",
      "no firewall name and no gateway name gives no port, not a made-up number")

# ---- v1.9.27: الراوتر من صفحة الأجهزة، ومفيش تنبيه راوتر من ناحية الخطوط ----
_router_events = []
for _line in store.wan["lines"]:
    _router_events.extend([ev for ev in (store.wan_public().get("events") or [])
                           if str(ev.get("line_id")) == str(_line.get("id"))
                           and str(ev.get("type") or "").startswith("wan_router")])
check(_router_events == [],
      "the lines side raises no router alert of its own (%s)" % _router_events[:2])

# الحالة اللي وصلت قبل تشغيل البرنامج بتتعرض «آخر حالة معروفة» مش حالة حالية
probe["net_status"] = "down"
probe["net_since"] = 1000.0
view = [item for item in store.wan_public()["lines"] if item.get("id") == linked["id"]][0]
check(view.get("net_stale") is True,
      "a state that arrived before this run is marked as last known, not current")

# ---- v1.9.27: جيت وي البورت هو اللي بيتخزن، ومفيش هدف بينج على الخط ----
store.wan_add({"ifindex": 12, "name": "Port12", "name_source": "auto"})
auto_ping = [item for item in store.wan["lines"] if int(item.get("ifindex") or 0) == 12][0]
store._wan_apply_sample(auto_ping, {"descr": "Port12", "name": "eth12", "gateway": "192.0.2.9",
                                    "oper": "up", "in_octets": 1, "out_octets": 1,
                                    "in_errors": 0, "out_errors": 0, "counters": "64",
                                    "speed_mbps": 1000}, 5000.0, 0)
check(auto_ping.get("gw_ip") == "192.0.2.9",
      "the gateway read from the firewall is stored on the line (%s)" % auto_ping.get("gw_ip"))
check("ping_target" not in auto_ping and "ping_ok" not in auto_ping,
      "the line carries no ping target and no ping reading (%s)"
      % sorted([key for key in auto_ping if key.startswith("ping_")]))

store.wan_add({"ifindex": 13, "name": "Port13", "name_source": "auto",
               "router_host": "h-router"})
mine = [item for item in store.wan["lines"] if int(item.get("ifindex") or 0) == 13][0]
check(mine.get("router_host") == "h-router",
      "the router device picked for the line is kept (%r)" % mine.get("router_host"))
check("gw_ip" not in mine,
      "no SNMP address is stored on the line any more (%r)" % sorted(mine.keys())[:6])

# ---- الحالة على الخط في الرد اللي الواجهة بتقراه ----
payload = store.wan_public()
names = [item.get("name") for item in payload.get("sophos_gateways") or []]
check("DHCP_Port2_GW" in names, "the captured gateway is listed for the page (%s)" % names)
linked_row = [item for item in payload["lines"] if item.get("id") == linked["id"]][0]
check(linked_row["sophos"]["state"] in app.SOPHOS_STATES,
      "the line carries one of the five states (%s)" % linked_row["sophos"]["state"])
check(linked_row["sophos"]["name"] == "DHCP_Port2_GW", "the line shows which gateway it is about")
check("last_down_at" in linked_row and "last_up_at" in linked_row,
      "the line carries the last down and last back")

# ---- الوقوع والرجوع بيتقفلوا على بعض ----
events = [{"id": "we-1", "line_id": linked["id"], "line": "DHCP_Port2_GW", "kind": "down", "at": 1000.0},
          {"id": "we-2", "line_id": linked["id"], "line": "DHCP_Port2_GW", "kind": "up", "at": 1090.0},
          {"id": "we-3", "line_id": linked["id"], "line": "DHCP_Port2_GW", "kind": "down", "at": 2000.0}]
store.wan["events"] = events
pair = store._wan_pairing(linked["id"])
check(pair["last_down_at"] == 2000.0, "the last down is the newest one")
check(pair["last_up_at"] == 1090.0, "the last back is the one that closed the first outage")
check(pair["last_outage_s"] == 90.0, "the last outage length is 90 seconds (%s)" % pair["last_outage_s"])
check(pair["open"] is True and pair["open_since"] == 2000.0,
      "an outage that never came back stays open with its start time")
page = store.wan_events_page(0, 10)
back = {row["id"]: row.get("back_at") for row in page["events"]}
check(back.get("we-1") == 1090.0, "the first outage shows its back time")
check(back.get("we-3") is None, "the open outage has no back time yet")

# ---- الهجرة التانية: أرشفة الخطوط والسجلات وتفريغها مرة واحدة ----
store.incidents = [{"id": "i1", "host_id": "h1", "started_at": 10, "ended_at": 20, "down_s": 10},
                   {"id": "i2", "host_id": "h1", "started_at": 30, "ended_at": None}]
store.save_incidents()
store.history = {"h1": {"2026-12-01T10": {"checks": 3, "fails": 0, "down_s": 0}}}
store.save_history()
with io.open(app.ACTIVITY_PATH, "w", encoding="utf-8") as fh:
    fh.write(json.dumps({"ts": 1, "action": "act.login_ok", "detail": "دخول ناجح"}) + "\n")
with io.open(os.path.join(data, "users.json"), "w", encoding="utf-8") as fh:
    fh.write(json.dumps({"version": 1, "users": [{"id": "u1", "username": "admin",
                                                  "salt": "00", "hash": "00", "perms": {}}]}))
before_hosts = len(store.hosts)
result = app.archive_and_clear_lines_logs(store)
check(result.get("done") is True, "the one-time lines clear ran")
check(os.path.isfile(os.path.join(data, "logs-lines-old.zip")), "the archive is next to the data")
with zipfile.ZipFile(os.path.join(data, "logs-lines-old.zip")) as zf:
    names = zf.namelist()
check("wan.json" in names, "the archive holds the old lines (%s)" % names)
check("incidents.json" in names and "history.json" in names, "the archive holds the old logs")
check(store.wan["lines"] == [] and store.wan["events"] == [], "the lines are cleared")
check(store.incidents == [{"id": "i2", "host_id": "h1", "started_at": 30, "ended_at": None}],
      "the closed incidents are gone and the open one stays")
check(store.history == {}, "the readings are cleared")
check(len(store.hosts) == before_hosts, "the devices are untouched")
check(store.settings.get("syslog_enabled") is True, "the settings are untouched")
again = app.archive_and_clear_lines_logs(store)
check(again.get("done") is False and again.get("reason") == "already", "a second run does nothing")

# تسطيبة جديدة مش بتتفضّى
fresh_dir = os.path.join(work, "fresh")
os.makedirs(fresh_dir, exist_ok=True)
os.environ["LANMONITORING_DATA_DIR"] = fresh_dir
fresh_app = load_app(fresh_dir, "lanmon_app_sophos_fresh")
fresh_store = fresh_app.Store(fresh_app.BASE_DIR, fresh_dir)
fresh_store.wan_add({"ifindex": 5, "name": "Keep Me"})
fresh_result = fresh_app.archive_and_clear_lines_logs(fresh_store)
check(fresh_result.get("reason") == "fresh", "a brand new install is not cleared (%s)" % fresh_result)
check(len(fresh_store.wan["lines"]) == 1, "a brand new install keeps its lines")

# ---- استرجاع إعدادات المصنع: القاموس اللي الواجهة بتبعته (v1.8.6) ----
store.hosts = [{"id": "h1", "name": "Host", "target": "192.0.2.10", "kind": "ping"}]
store.settings = dict(app.DEFAULT_SETTINGS)
store.settings["snmp_host"] = "192.0.2.1"
store.wan["lines"] = [{"id": "w1", "ifindex": 9, "name": "Port4"}]
reset = app.factory_reset({"devices": False, "lines": True, "logs": True, "settings": False}, "", False)
check(reset.get("ok") is True and reset.get("all") is False,
      "a dict of scopes means the ticked items only, not all four (%s)" % reset.get("wiped"))
check(store.hosts, "the devices survive a lines and logs wipe")
check(store.settings.get("snmp_host") == "192.0.2.1", "the SNMP settings survive too")
check(not store.wan.get("lines"), "the lines are actually gone")

# ---- كل بند في شجرة المسح بيمسح حاجته هو بس (v1.8.7) ----
base_wan = {"lines": [{"id": "w1", "ifindex": 9, "name": "Port4"}],
            "events": [{"id": "e1", "kind": "down", "at": 1.0}],
            "sophos": {"Port4_GW": {"name": "Port4_GW", "port": 4}},
            "syslog_stats": {"total": 3}, "syslog_raw": [{"at": 1.0}], "poll": {"at": 5}}
store.wan = json.loads(json.dumps(base_wan))
store.hosts = [{"id": "h1", "name": "Host"}]
store.incidents = [{"id": "i1"}]
store.history = {"h1": [{"at": 1}]}
store.rollup = {"h1": [{"at": 1}]}
# v1.9.7: القايمة الكاملة — كل حاجة البرنامج بيحفظها بند لوحده
check(app.FACTORY_ITEMS == ("devices", "lines", "lan",
                            "incidents", "line_events", "readings", "activity", "applog",
                            "monitoring", "netcheck",
                            "alerts", "telegram", "syslog",
                            "snmp",
                            "appearance", "branding",
                            "autobackup",
                            "users", "tls"),
      "the wipe tree carries every stored thing as its own item (%s)" % (app.FACTORY_ITEMS,))
# كل مفتاح إعداد لازم يكون له بند، وإلا التفريغ بيسيبه وراه
_mapped = set()
for _keys in app.SETTINGS_GROUP_KEYS.values():
    _mapped.update(_keys)
check(not [k for k in app.DEFAULT_SETTINGS if k not in _mapped],
      "every setting belongs to a wipe item (%s)" % ([k for k in app.DEFAULT_SETTINGS if k not in _mapped],))
store.settings = dict(app.DEFAULT_SETTINGS)
store.settings.update({"tg_token": "t", "lang": "en"})
store.users = [{"username": "admin", "hash": "h", "sensitive": True, "edit": True}]
check(not [k for k in app.DEFAULT_SETTINGS if k.startswith("snmp_")],
      "there are no SNMP settings left to wipe (%s)"
      % [k for k in app.DEFAULT_SETTINGS if k.startswith("snmp_")])
store.wipe(["telegram"])
check(store.settings.get("tg_token") == "", "wiping the Telegram item clears the token")
store.settings["tg_token"] = "t"
store.wipe(["telegram"])
check(store.settings.get("tg_token") == "", "wiping the Telegram item clears the token")
check(store.settings.get("lang") == "en", "and the language is left alone")
store.settings["lang"] = "en"
store.wipe(["lan"])
check(store.settings.get("lang") == "en", "the language is not a wipe item any more")
check(store.settings.get("syslog_port") == app.DEFAULT_SETTINGS["syslog_port"], "and the syslog port stays")
store.settings["interval"] = 5
store.settings["slow_ms"] = 900
store.wipe(["monitoring"])
check(store.settings.get("interval") == app.DEFAULT_SETTINGS["interval"]
      and store.settings.get("slow_ms") == app.DEFAULT_SETTINGS["slow_ms"],
      "wiping the monitoring item resets the interval and the slow limit")
check(store.settings.get("tg_token") == "", "and the other settings items keep their own values")
store.settings["allow_lan"] = True
store.settings["net_ping_target"] = "192.0.2.9"
store.wipe(["lan"])
check(store.settings.get("allow_lan") == app.DEFAULT_SETTINGS["allow_lan"], "wiping the network access item resets allow_lan")
check(store.settings.get("net_ping_target") == "192.0.2.9", "and the internet check keeps its own target")
store.settings["net_check_targets"] = "http://example.test/x"
store.settings["net_ping_target"] = "192.0.2.9"
store.wipe(["netcheck"])
check(store.settings.get("net_check_targets") == app.DEFAULT_SETTINGS["net_check_targets"]
      and store.settings.get("net_ping_target") == app.DEFAULT_SETTINGS["net_ping_target"],
      "wiping the internet check item resets its own settings")
check(len(store.users) == 1, "a settings wipe leaves the accounts alone")
# الحسابات بند لوحده: بيفضل اللي بيعمل التفريغ ويرجع أدمن كامل، والباقي بيتشال
store.users = [{"id": "u1", "username": "admin", "hash": "h", "perms": {}, "sensitive": True, "edit": True},
               {"id": "u2", "username": "viewer", "hash": "h2", "perms": {}, "sensitive": False, "edit": False}]
store.wipe(["users"], "admin")
check([u["username"] for u in store.users] == ["admin"], "wiping the accounts keeps only the acting account")
check(str(store.users[0]["perms"].get("settings")) == app.PERM_WRITE,
      "and gives it full permissions back")
check(store.users[0]["hash"] == "h", "and never touches the password")
store.wipe(["lines"])
check(store.wan["lines"] == [] and store.wan["sophos"] == {},
      "wiping the lines also drops the captured gateway names")
check(store.wan["events"] and store.hosts and store.incidents,
      "wiping the lines leaves the events, the devices and the incidents")
store.wan = json.loads(json.dumps(base_wan))
store.wipe(["line_events"])
check(store.wan["events"] == [] and store.wan["syslog_stats"] == {},
      "wiping the line log drops the events and the Sophos stats")
check(store.wan["lines"] and store.wan["sophos"], "and leaves the lines and the gateway names")
store.incidents = [{"id": "i1"}]; store.history = {"h1": [{"at": 1}]}; store.rollup = {"h1": [{"at": 1}]}
store.wipe(["readings"])
check(store.history == {} and store.rollup == {}, "wiping the readings drops both history files")
check(store.incidents, "and leaves the incidents")
store.hosts = [{"id": "h1"}]
store.wipe(["devices"])
check(store.hosts == [], "wiping the devices empties the device list")
check(app.factory_items_wanted(["snmp", "lan"]) == ["snmp", "lan"],
      "the settings items are optional and real")
check(app.factory_items_wanted(["activity", "applog"]) == ["activity", "applog"],
      "the activity and program logs are their own wipe items now")

# ---- v1.9.21: أسماء الجيت وي اللي بتغذي قايمة اقتراحات اسم الخط ----
check(app.sophos_name_clean("Fiber Line A") == "Fiber Line A",
      "a real gateway name is kept as it is")
check(app.sophos_name_clean("Backup Line B") == "Backup Line B",
      "a second real name is kept too")
check(app.sophos_name_clean("  Fiber   Line  A ") == "Fiber Line A",
      "spaces are tidied, the name stays")
check(app.sophos_name_clean("timestamp=1797364122 con_name=") == "",
      "raw syslog leftovers with = are refused")
check(app.sophos_name_clean("timestamp=1797364122") == "",
      "a bare timestamp is refused")
check(app.sophos_name_clean('"Fiber Line A"') == "Fiber Line A",
      "a quoted name is unquoted (%r)" % app.sophos_name_clean('"Fiber Line A"'))
check(app.sophos_name_clean("a" * 41) == "", "a name longer than 40 characters is refused")
check(app.sophos_name_clean("12345") == "", "a value with no letters is refused")
check(app.sophos_name_clean("log_id=000000000001") == "", "a log field is refused")
check(app.sophos_name_clean("") == "" and app.sophos_name_clean(None) == "",
      "empty and missing values give nothing")

_junk_dir = os.path.join(work, "junk")
os.makedirs(os.path.join(_junk_dir, "logs"), exist_ok=True)
_junk_store = app.Store(app.BASE_DIR, _junk_dir)
with _junk_store.lock:
    _junk_store.wan["sophos"] = {
        "Fiber Line A": {"port": 3, "state": "up", "at": 2000.0, "text": ""},
        "timestamp=1797364122 con_name=": {"port": None, "state": "down", "at": 2000.0, "text": ""},
    }
    _junk_store.save_wan()
_names = [row["name"] for row in (_junk_store.wan_public().get("sophos_gateways") or [])]
check(_names == ["Fiber Line A"],
      "the suggestions list carries the clean names only (%r)" % _names)

# ---- v1.9.26: وقت آخر تغيير في حالة السوفوس وآخر رسالة على الكارت ----
# الكارت بقى بيوري وقت آخر تغيير في حالة السوفوس (since)، وتحته آخر رسالة
# وقتها ونصّها (at/text). الحقلين كانوا في الـpayload ومش معروضين خالص.
_clock = {"now": 5000000.0}
_real_now = app.now_ts
app.now_ts = lambda: _clock["now"]
try:
    _card_dir = os.path.join(work, "card")
    os.makedirs(_card_dir, exist_ok=True)
    card_store = app.Store(app.BASE_DIR, _card_dir)
    app.STORE = card_store
    card_store.settings["syslog_enabled"] = True
    card_store.wan_add({"ifindex": 30, "name": "Time Line",
                        "ping_target": "192.0.2.30"})
    card_store.wan_syslog(gw_msg("Time Line", "Gateway Time Line is Down"))
    _first = dict((card_store.wan.get("sophos") or {}).get("Time Line") or {})
    check(_first.get("state") == "down", "the down message is captured for the card line")
    check(_first.get("since") == 5000000.0,
          "the state change time is kept (%r)" % _first.get("since"))
    _clock["now"] = 5000060.0
    card_store.wan_syslog(gw_msg("Time Line", "Gateway Time Line is Down again"))
    _second = dict((card_store.wan.get("sophos") or {}).get("Time Line") or {})
    check(_second.get("since") == 5000000.0,
          "a repeat message does not move the state change time (%r)" % _second.get("since"))
    check(_second.get("at") == 5000060.0, "the last message time moves with every message")
    check("Down again" in str(_second.get("text") or ""),
          "the last message text is kept (%r)" % _second.get("text"))
    _clock["now"] = 5000120.0
    card_store.wan_syslog(gw_msg("Time Line", "Gateway Time Line is Up"))
    _third = dict((card_store.wan.get("sophos") or {}).get("Time Line") or {})
    check(_third.get("since") == 5000120.0, "the up message moves the state change time")
    _card_payload = [row for row in (card_store.wan_public().get("lines") or [])
                     if int(row.get("ifindex") or 0) == 30][0]
    check((_card_payload.get("sophos") or {}).get("since") == 5000120.0,
          "the page is given the state change time")
    check("is Up" in str((_card_payload.get("sophos") or {}).get("text") or ""),
          "the page is given the last message text")
finally:
    app.now_ts = _real_now

_page = io.open(os.path.join(ROOT, "web", "index.html"), encoding="utf-8").read()
check('T("sph.since"' in _page, "the card shows the Sophos state change time")
check("sph.text" in _page, "the card shows the last Sophos message text")
_i18n = io.open(os.path.join(ROOT, "web", "i18n.js"), encoding="utf-8").read()
check('"sph.since": ["من {time}", "since {time}"]' in _i18n,
      "the state change label carries both languages")
check('"sph.lastMsg": ["آخر رسالة من السوفوس", "Last message from Sophos"]' in _i18n,
      "the last message label carries both languages")
check(_i18n.count('"sph.since"') == 1 and _i18n.count('"sph.lastMsg"') == 1,
      "neither label is defined twice")

print("")
if FAILS:
    print("FAILED: %d" % len(FAILS))
    for item in FAILS:
        print("  - " + item)
    sys.exit(1)
print("sophos state, captured gateways, pairing and the lines clear, checked")
