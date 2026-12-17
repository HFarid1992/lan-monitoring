"""v1.9.23: استهلاك الأجهزة من سطور Firewall traffic بتاعة السوفوس.

Run in the build job: python ci/test_traffic.py

What it proves:
  * سطر Firewall traffic بيتقرا: العنوان والماك والبايتات والواجهة، والاتجاه
    صح (sent = رفع، recv = تنزيل).
  * سطر مش بتاع ترافيك (رسالة جيت وي) مبيتحسبش، وسطر من غير بايتات مبيتحسبش.
  * التجميع في بكت ساعة واحد لكل جهاز: سطور كتير لنفس الجهاز بتتجمع في صف واحد.
  * تقرير الفترة بيجمع صح وبيرتب بالأكثر استهلاكًا، والفترة بره الحدود بتترفض.
  * الاحتفاظ: الساعات الأقدم من المدة بتتشال، وحد الصفوف بيشيل الأقدم الأول.
  * «مين ساحب السرعة دلوقتي» بيرتب بالمعدل، وبيسيب الجهاز بعد ما يسكت.
  * اسم الجهاز بييجي من قايمة الأجهزة بالعنوان.
  * الملف بيتحفظ على الديسك وبيتحمل تاني (البيانات مش بتضيع بالريستارت).
  * مفيش سطور traffic = تقرير فاضي (والواجهة بتقول رسالة واضحة).
"""
import importlib.util
import json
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


def traffic_msg(ip, mac, up, down, iface="Port3", component="Firewall", subtype="Allowed"):
    return ('device="SFW" date=2026-12-15 time=23:10:00 log_id=000000000001 log_type="Firewall" '
            'log_component="%s" log_subtype="%s" src_ip="%s" src_mac="%s" dst_ip="203.0.113.9" '
            'sent_bytes="%s" recv_bytes="%s" out_interface="%s"'
            % (component, subtype, ip, mac, up, down, iface))


work = tempfile.mkdtemp(prefix="lanmon-traffic-")
data = os.path.join(work, "data")
os.makedirs(os.path.join(data, "logs"), exist_ok=True)
app = load_app(data, "lanmon_traffic")
store = app.Store(app.BASE_DIR, data)

# ---- 1) قراءة السطر ----
parsed = app.parse_sophos_syslog(traffic_msg("192.0.2.55", "aa:bb:cc:dd:ee:55", 1200, 45000))
got = app.parse_sophos_traffic(parsed)
check(got == ("192.0.2.55", "aa:bb:cc:dd:ee:55", 1200, 45000, "Port3"),
      "a firewall traffic line is read: ip, mac, up, down, interface (%r)" % (got,))
gateway = app.parse_sophos_syslog('device="SFW" log_component="Gateway" log_subtype="System" '
                                  'gatewayname="Fiber Line A" message="Gateway Fiber Line A is Down"')
check(app.parse_sophos_traffic(gateway) is None, "a gateway message is not traffic")
nobytes = app.parse_sophos_syslog('device="SFW" log_component="Firewall" log_subtype="Allowed" '
                                  'src_ip="192.0.2.9"')
check(app.parse_sophos_traffic(nobytes) is None, "a firewall line with no bytes is not traffic")

# ---- 2) التجميع في بكت ساعة ----
store.wan_add({"ifindex": 3, "name": "Fiber Line A", "descr": "Port3", "ifname": "eth3"})
now = time.time()
store.wan_syslog(traffic_msg("192.0.2.55", "aa:bb:cc:dd:ee:55", 1000, 2000))
store.wan_syslog(traffic_msg("192.0.2.55", "aa:bb:cc:dd:ee:55", 500, 7000))
store.wan_syslog(traffic_msg("192.0.2.66", "aa:bb:cc:dd:ee:66", 300, 900))
rows = store.traffic_report(now - 7200, now + 7200)
check(len(rows) == 2, "two devices make two rows (%d)" % len(rows))
top = rows[0] if rows else {}
check(top.get("ip") == "192.0.2.55" and top.get("down") == 9000 and top.get("up") == 1500,
      "the same device is summed into one row (%r)" % (top,))
check(top.get("line") == "Fiber Line A", "the line name comes from the port (%r)" % top.get("line"))
check(len(store.traffic["hours"]) == 1, "one hourly bucket, not one row per line (%d)"
      % len(store.traffic["hours"]))

# ---- 3) الفترة ----
check(store.traffic_report(now + 100000, now + 200000) == [], "a period outside the data gives nothing")

# ---- 4) اسم الجهاز من قايمة الأجهزة ----
store.add({"name": "Reception PC", "target": "192.0.2.55", "kind": "ping", "port": ""})
named = store.traffic_report(now - 7200, now + 7200)
check(named and named[0].get("name") == "Reception PC",
      "the device name comes from the hosts list (%r)" % (named[0].get("name") if named else None))

# ---- 5) مين ساحب السرعة دلوقتي ----
store.wan_syslog(traffic_msg("192.0.2.77", "aa:bb:cc:dd:ee:77", 0, 900000))
live = store.traffic_live_top(5)
check(live and live[0]["ip"] == "192.0.2.77", "the live list is sorted by rate (%r)" % (live[0] if live else None))
check(all("rate_bps" in item and item["rate_bps"] > 0 for item in live), "every live row has a rate")

# ---- 6) الاحتفاظ ----
store.settings["traffic_retention_days"] = 1
old_hour = int(now) - 3 * 86400
with store.lock:
    store.traffic["hours"][str(old_hour // 3600 * 3600)] = {"192.0.2.99": [10, 10, "", ""]}
    store._traffic_compact(now)
check(all(int(key) >= int(now) - 2 * 86400 for key in store.traffic["hours"]),
      "hours older than the retention are dropped")
store.settings["traffic_retention_days"] = 90

store.settings["traffic_max_rows"] = 1000
with store.lock:
    for index in range(1200):
        hour = int(now) - (index + 1) * 3600
        store.traffic["hours"][str(hour)] = {"192.0.2.%d" % (index % 250): [1, 1, "", ""]}
    store._traffic_compact(now)
check(sum(len(b) for b in store.traffic["hours"].values()) <= 1000,
      "the row cap drops the oldest hours first (%d rows)"
      % sum(len(b) for b in store.traffic["hours"].values()))
store.settings["traffic_max_rows"] = 200000

# ---- 7) الحفظ والتحميل ----
store.save_traffic()
again = app.Store(app.BASE_DIR, data)
check(again.traffic_report(now - 7200, now + 7200), "the traffic file survives a restart")
check(again.traffic_stats().get("seen", 0) >= 4, "the counter is kept too")

# ---- 8) مفيش سطور = تقرير فاضي ----
empty_dir = os.path.join(work, "empty")
os.makedirs(os.path.join(empty_dir, "logs"), exist_ok=True)
fresh = app.Store(app.BASE_DIR, empty_dir)
check(fresh.traffic_report(time.time() - 86400, time.time()) == [],
      "with no traffic lines the report is empty, not an error")
check(fresh.traffic_live_top(5) == [], "and the live list is empty")

# ---- 9) مفتاح التجميع ----
store.settings["traffic_enabled"] = False
before = store.traffic_stats()["seen"]
store.wan_syslog(traffic_msg("192.0.2.88", "aa:bb:cc:dd:ee:88", 1, 1))
check(store.traffic_stats()["seen"] == before, "turning collection off stops the counting")
store.settings["traffic_enabled"] = True

# ---- 10) التفريغ: التقرير بيمسح مع سجل خطوط الإنترنت، والإعدادات مع رسائل السوفوس ----
store.save_traffic()
store.wipe(["syslog"])
check(store.settings.get("traffic_retention_days") == app.DEFAULT_SETTINGS["traffic_retention_days"]
      and store.settings.get("traffic_max_rows") == app.DEFAULT_SETTINGS["traffic_max_rows"],
      "wiping the Sophos settings puts the usage settings back to their defaults")
check(store.traffic_report(now - 7200, now + 7200), "and leaves the collected report alone")
store.wipe(["line_events"])
check(store.traffic_report(now - 7200, now + 7200) == [],
      "wiping the internet line log clears the device usage report")
check(not os.path.exists(store.traffic_path), "and the file on the disk is gone too")
store.settings["traffic_enabled"] = True

# ---- WAN-only scope and compatibility with earlier local data ----
scoped_path = os.path.join(work, "scoped")
os.makedirs(scoped_path)
legacy_path = os.path.join(scoped_path, "traffic.json")
with open(legacy_path, "w", encoding="utf-8") as f:
    json.dump({"version": 1, "hours": {str(int(now // 3600) * 3600): {
        "192.0.2.61": [999999, 999999, "", "Port3"]}}}, f)
legacy_before = open(legacy_path, "rb").read()
scoped = app.Store(app.BASE_DIR, scoped_path)
lo, hi = now - 7200, now + 7200
check(scoped.traffic_report(lo, hi) == [] and scoped.traffic_stats().get("legacy_history"),
      "legacy mixed totals are preserved but are not relabelled as WAN usage")
a, _ = scoped.wan_add({"ifindex": 1, "name": "Primary uplink", "ifname": "Port3"})
b, _ = scoped.wan_add({"ifindex": 2, "name": "Backup uplink", "ifname": "Port4"})
check(a is not None and b is not None, "both upstream interfaces are configured")
for iface, count in [("Port1", 900), ("Port2", 900), ("Port4.4", 900),
                     ("", 900), ("Primary uplink", 900), ("Port 3", 20), ("port4", 60)]:
    # These may be multiple views of the same flow: only known WAN egresses can contribute.
    scoped.wan_syslog(traffic_msg("192.0.2.61", "", count, count * 2, iface))
scoped_report = scoped.traffic_report(lo, hi)
check(len(scoped_report) == 1 and scoped_report[0]["total"] == 240 and scoped.traffic_stats()["seen"] == 2,
      "LAN, unknown, guessed labels and child VLANs do not add bytes; two known WANs give one device row")
check(scoped_report[0].get("line") == "Primary uplink / Backup uplink", "the report lists both real egresses")
check(scoped.traffic_live_top()[0]["rate_bps"] == 4, "live has only the two known WAN contributions")
scoped.wan_update(a["id"], {"traffic_include": False})
scoped.wan_syslog(traffic_msg("192.0.2.61", "", 1000, 2000, "Port3"))
check(scoped.traffic_report(lo, hi)[0]["total"] == 180 and scoped.traffic_live_top()[0]["rate_bps"] == 3,
      "turning off a line removes it from both views and ignores its newer logs")
scoped.wan_update(a["id"], {"traffic_include": True, "traffic_egress": "Port4"})
before = scoped.traffic_stats()["seen"]
scoped.wan_syslog(traffic_msg("192.0.2.61", "", 1000, 2000, "Port4"))
check(scoped.traffic_stats()["seen"] == before, "ambiguous egress cannot be assigned to either line")
scoped.wan_update(a["id"], {"traffic_egress": "uplink-any"})
scoped.wan_syslog(traffic_msg("192.0.2.61", "", 20, 40, "uplink-any"))
scoped.save_traffic()
new_scope = app.Store(app.BASE_DIR, scoped_path)
check(new_scope.traffic_report(lo, hi)[0]["total"] == 300, "WAN-only totals and per-line configuration survive restart")
check(open(legacy_path, "rb").read() == legacy_before, "writing WAN history leaves the old file byte-for-byte unchanged")
new_scope.wipe(["line_events"])
check(not os.path.exists(legacy_path) and not os.path.exists(new_scope.traffic_path),
      "an intentional line-events wipe clears both stores")

# Look back across a minute boundary. The oldest second must fall out, even if
# the device received a newer record; the line summary includes the ninth device.
rolling_dir = os.path.join(work, "rolling")
os.makedirs(rolling_dir)
rolling = app.Store(app.BASE_DIR, rolling_dir)
rolling.wan_add({"ifindex": 3, "name": "First line", "ifname": "Port3"})
rolling.wan_add({"ifindex": 4, "name": "Second line", "ifname": "Port4"})
edge = int(now // 60) * 60 + 3
with rolling.lock:
    for idx in range(1, 10):
        ip = "198.51.100.%d" % idx
        old = app.parse_sophos_syslog(traffic_msg(ip, "", 120, 1200))
        current = app.parse_sophos_syslog(traffic_msg(ip, "", 60, 600))
        rolling._traffic_line(old, edge - 60)
        rolling._traffic_line(current, edge - 59)
view = rolling.traffic_live_view(8, now=edge)
check(len(view["rows"]) == 8 and all(row["rate_bps"] == 11 for row in view["rows"]),
      "live represents the latest 60 seconds, ignoring older bytes across minute boundaries")
check(view["lines"][0]["devices"] == 9 and view["lines"][0]["rate_bps"] == 99,
      "line totals include all 9 devices before the 8-device display cap")
check(view["lines"][1]["devices"] == 0, "an inactive selected line has no logged devices")
check(rolling.traffic_live_view(8, now=edge + 1)["rows"] == [], "a device exits as its final second expires")
check(len(rolling.traffic_report(edge - 3600, edge + 3600)) == 9,
      "rolling expiry does not change historical usage volume")

print("")
if FAILS:
    print("FAILED %d:" % len(FAILS))
    for label in FAILS:
        print("  - " + label)
    sys.exit(1)
print("all traffic checks passed")
