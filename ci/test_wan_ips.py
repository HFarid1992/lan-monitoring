"""v1.7.7: the interface list carries each port's IP addresses, physical ports only.

The Sophos box is the only place the real tables answer, so this test feeds the
parser canned SNMP answers and checks what the dialog would show:

  * addresses from ipAddrTable are grouped by ifIndex, so a port carrying an
    alias address shows every address on it (192.0.2.10/29 and the alias
    192.0.2.11/29 and 198.51.100.20/24 all on the same port),
  * the netmask becomes a prefix length,
  * when ipAddrTable comes back empty the addresses come from ipAddressTable
    instead, and the source says so,
  * when both are empty the interface keeps working and the source says none,
  * loopback, dummy and tunnel interfaces are not physical, and the picker
    leaves them out while keeping a line that is already linked to one.

usage: python ci/test_wan_ips.py
"""
import os
import sys
import tempfile

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["LANMONITORING_DATA_DIR"] = tempfile.mkdtemp(prefix="lm-wanips-")
sys.path.insert(0, ROOT)
import app  # noqa: E402

FAILS = []


def check(ok, label):
    print(("PASS " if ok else "FAIL ") + label)
    if not ok:
        FAILS.append(label)


def fake_snmp(addr_rows, ifindex_rows, mask_rows, address_table):
    """ردود SNMP جاهزة: ipAddrTable و/أو ipAddressTable."""
    def walk(host, community, base, port=161, timeout=None, max_rows=None):
        if base == app.IP_ADENT_ADDR:
            return [(app.IP_ADENT_ADDR + "." + suffix, "ip", addr)
                    for suffix, addr in addr_rows], None
        if base == app.IP_ADDRESS_IFINDEX:
            return [(app.IP_ADDRESS_IFINDEX + "." + suffix, "int", value)
                    for suffix, value in address_table], None
        return [], None

    def request(host, community, oids, pdu_tag=0xA0, port=161, timeout=None):
        out = []
        for oid in oids:
            suffix = oid.rsplit(".", 1)[-1]
            if oid.startswith(app.IP_ADENT_IFINDEX + "."):
                index = oid[len(app.IP_ADENT_IFINDEX) + 1:]
                out.append((oid, "int", ifindex_rows.get(index, 0)))
            elif oid.startswith(app.IP_ADENT_NETMASK + "."):
                index = oid[len(app.IP_ADENT_NETMASK) + 1:]
                out.append((oid, "ip", mask_rows.get(index, "255.255.255.0")))
            else:
                out.append((oid, "int", 0))
        return out, None

    app.snmp_walk = walk
    app.snmp_request = request


# ---- 1) a port with an alias address: every address on the same ifIndex ----
fake_snmp(
    addr_rows=[("192.0.2.10", "192.0.2.10"),
               ("192.0.2.11", "192.0.2.11"),
               ("198.51.100.20", "198.51.100.20")],
    ifindex_rows={"192.0.2.10": 3, "192.0.2.11": 3, "198.51.100.20": 3},
    mask_rows={"192.0.2.10": "255.255.255.248",
               "192.0.2.11": "255.255.255.248",
               "198.51.100.20": "255.255.255.0"},
    address_table=[])
addresses, source = app.snmp_interface_ips("10.0.0.1", "public")
check(source == "ipAddrTable", "the addresses come from ipAddrTable (%s)" % source)
port3 = addresses.get(3) or []
check(len(port3) == 3, "the port keeps all three addresses on it (%d)" % len(port3))
check(sorted(item["prefix"] or 0 for item in port3) == [24, 29, 29],
      "the netmask becomes a prefix length (%s)" % [item["prefix"] for item in port3])
check("192.0.2.11" in [item["ip"] for item in port3], "the alias address is in the list")

# ---- 2) ipAddrTable empty: fall back to ipAddressTable ----
fake_snmp(addr_rows=[], ifindex_rows={}, mask_rows={},
          address_table=[("1.192.168.1.10", 2), ("1.192.168.1.11", 2)])
addresses, source = app.snmp_interface_ips("10.0.0.1", "public")
check(source == "ipAddressTable", "the fallback table is used (%s)" % source)
check([item["ip"] for item in (addresses.get(2) or [])] == ["192.168.1.10", "192.168.1.11"],
      "the fallback drops the address type from the index")

# ---- 3) nothing answers: the interface keeps working ----
fake_snmp(addr_rows=[], ifindex_rows={}, mask_rows={}, address_table=[])
addresses, source = app.snmp_interface_ips("10.0.0.1", "public")
check(addresses == {} and source == "none", "an empty device answers none (%s)" % source)

# ---- 4) physical ports only ----
check(app.is_physical_iface({"descr": "Port3", "name": "Port3", "alias": "WAN-2"}),
      "Port3 counts as a physical port")
check(app.is_physical_iface({"descr": "Port1:1", "name": "Port1", "alias": ""}),
      "an alias port of Port1 counts as physical")
check(app.is_physical_iface({"descr": "Port4.4", "name": "Port4.4", "alias": ""}),
      "a VLAN under Port4 counts as physical")
check(app.is_physical_iface({"descr": "PortA1", "name": "PortA1", "alias": ""}),
      "a lettered port counts as physical")
# v1.7.7: القاعدة قائمة مسموحة. الواجهات الداخلية على السوفوس بأسماء مختلفة،
# وأي قائمة استبعاد هتفضل ناقصة، فكل اللي مش PortN بيتشال.
for internal in ("lo", "lo0", "dummy0", "ipsec0", "sit0", "ip6tnl0", "gre0", "gretap0", "erspan0",
                 "host0", "host1", "dfq", "crypto_0", "vfp_xfrmveth0", "spq", "tun0", "GuestAP"):
    check(not app.is_physical_iface({"descr": internal, "name": internal, "alias": ""}),
          "%s is not a physical port" % internal)
# ولو الجهاز مش مسمّي بورتاته PortN خالص، بنستبعد الداخلي المعروف بدل ما القايمة تفضى.
check(app.is_internal_iface({"descr": "lo", "name": "lo", "alias": ""}), "lo is internal")
check(not app.is_internal_iface({"descr": "eth0", "name": "eth0", "alias": ""}),
      "eth0 is not a known internal interface")

print()
if FAILS:
    print("FAILED: %d" % len(FAILS))
    sys.exit(1)
print("all interface address checks passed")


# ---- 5) the diagnostics list follows the same rule ----
def fake_interfaces(cfg):
    return [
        {"ifindex": 6, "descr": "Port1", "name": "Port1", "alias": "", "oper": "up",
         "speed_mbps": 1000, "in_octets": 1, "out_octets": 1, "in_errors": 0, "out_errors": 0,
         "ips": [], "ip_source": "ipAddrTable", "physical": True},
        {"ifindex": 16, "descr": "host0", "name": "host0", "alias": "", "oper": "down",
         "speed_mbps": None, "in_octets": None, "out_octets": None, "in_errors": None,
         "out_errors": None, "ips": [], "ip_source": "ipAddrTable", "physical": False},
        {"ifindex": 24, "descr": "tun0", "name": "tun0", "alias": "", "oper": "up",
         "speed_mbps": None, "in_octets": 1, "out_octets": 1, "in_errors": 0, "out_errors": 0,
         "ips": [], "ip_source": "ipAddrTable", "physical": False},
        {"ifindex": 31, "descr": "spq", "name": "spq", "alias": "", "oper": "down",
         "speed_mbps": None, "in_octets": None, "out_octets": None, "in_errors": None,
         "out_errors": None, "ips": [], "ip_source": "ipAddrTable", "physical": False},
    ], None


REAL_SNMP_INTERFACES = app.snmp_interfaces
app.snmp_interfaces = fake_interfaces
store = app.Store(app.BASE_DIR, app.DATA_DIR)
store.settings["snmp_host"] = "10.0.0.1"
store.settings["snmp_community"] = "public"
data, error = store.wan_interfaces()
check(error is None, "the diagnostics read works (%s)" % error)
shown = [row["descr"] for row in (data or {}).get("interfaces", [])]
check(shown == ["Port1"], "the diagnostics list keeps the port and drops the internals (%s)" % shown)


# ---- 6) the gateway comes from the routing table when the device answers ----
def fake_routes(cidr_rows, old_rows):
    def walk(host, community, base, port=161, timeout=None, max_rows=None):
        if base == app.IP_CIDR_ROUTE_DEST:
            return cidr_rows, None
        if base == app.IP_ROUTE_DEST:
            return old_rows, None
        return [], None

    def request(host, community, oids, pdu_tag=0xA0, port=161, timeout=None):
        out = []
        for oid in oids:
            if oid.startswith(app.IP_CIDR_ROUTE_NEXTHOP + "."):
                out.append((oid, "ip", "192.0.2.1"))
            elif oid.startswith(app.IP_CIDR_ROUTE_IFINDEX + "."):
                out.append((oid, "int", 3))
            elif oid.startswith(app.IP_ROUTE_NEXTHOP + "."):
                out.append((oid, "ip", "198.51.100.1"))
            elif oid.startswith(app.IP_ROUTE_IFINDEX + "."):
                out.append((oid, "int", 9))
            else:
                out.append((oid, "int", 0))
        return out, None

    app.snmp_walk = walk
    app.snmp_request = request


fake_routes([(app.IP_CIDR_ROUTE_DEST + ".0.0.0.0.0.0.0.0", "ip", "0.0.0.0")], [])
gateways, source = app.snmp_default_gateways("10.0.0.1", "public")
check(source == "ipCidrRouteTable", "the modern routing table answers (%s)" % source)
check(gateways.get(3) == "192.0.2.1", "the default route gives the real next hop (%s)" % gateways)

fake_routes([], [(app.IP_ROUTE_DEST + ".0.0.0.0", "ip", "0.0.0.0")])
gateways, source = app.snmp_default_gateways("10.0.0.1", "public")
check(source == "ipRouteTable", "the old routing table is the fallback (%s)" % source)
check(gateways.get(9) == "198.51.100.1", "the old table gives the next hop (%s)" % gateways)

fake_routes([], [])
gateways, source = app.snmp_default_gateways("10.0.0.1", "public")
check(gateways == {} and source == "none", "no route answers none (%s)" % source)

# ---- 7) v1.9.4: جيت وي البورت من جدول الـARP، والقاعدة اللي بتختاره ----
ARP_SUFFIXES = ["8.192.172.2.1", "8.192.172.2.3", "8.192.172.3.1", "8.197.44.48.73",
                "9.192.172.3.1", "9.192.172.3.3", "32.192.172.44.1", "6.192.168.60.3"]


def fake_arp_walk(host, community, base, port=161, timeout=None, max_rows=None):
    if base == app.IP_NET_TO_MEDIA_ADDR:
        return [("%s.%s" % (app.IP_NET_TO_MEDIA_ADDR, suffix), "ip", suffix.split(".", 1)[1])
                for suffix in ARP_SUFFIXES], None
    return [], None


app.snmp_walk = fake_arp_walk
neighbours, error = app.snmp_arp_neighbours("10.0.0.1", "public")
check(error is None, "the ARP walk returns no error (%s)" % error)
check(sorted(neighbours.get(8, [])) == ["192.172.2.1", "192.172.2.3", "192.172.3.1", "197.44.48.73"],
      "the neighbours are grouped by interface (%s)" % neighbours.get(8))
check(neighbours.get(32) == ["192.172.44.1"], "one neighbour on the 5G port (%s)" % neighbours.get(32))

# الفايروول نفسه وجهاز المراقبة بيتشالوا، واللي جوه شبكة البورت بيكسب
pick = app.pick_wan_gateway(neighbours.get(8, []), [],
                            [(app.ip_to_int("192.172.2.3"), 0xFFFFFF00)],
                            {"192.172.2.3", "192.168.60.3"})
check(pick["ip"] == "192.172.2.1" and pick["rule"] == "subnet",
      "the neighbour inside the port subnet wins (%s, %s)" % (pick["ip"], pick["rule"]))
pick = app.pick_wan_gateway(["192.172.9.20", "192.172.9.4"], [], [], [])
check(pick["ip"] == "192.172.9.4" and pick["rule"] == "lowest",
      "a tie takes the lowest address and says so (%s, %s)" % (pick["ip"], pick["rule"]))
pick = app.pick_wan_gateway(["192.172.3.1"], [], [], {"192.172.3.1"})
check(pick["ip"] == "" and pick["rule"] == "none",
      "no neighbour left means no value, not a guess (%r)" % pick["ip"])

# القراءة الكاملة: البورت بيطلع ومعاه الجيت وي بتاعه
PORTS = {8: "Port3", 9: "Port4", 32: "Port4.4", 6: "Port1"}
OWN = {8: ("192.172.2.3", "255.255.255.0"), 9: ("192.172.3.3", "255.255.255.0"),
       32: ("192.172.44.2", "255.255.255.0"), 6: ("192.168.60.10", "255.255.255.0")}
BASES = [app.IF_OPER, app.IF_ADMIN, app.IF_NAME, app.IF_ALIAS, app.IF_HIGH_SPEED, app.IF_SPEED,
         app.IF_HC_IN, app.IF_HC_OUT, app.IF_IN_ERRORS, app.IF_OUT_ERRORS,
         app.IP_ADENT_IFINDEX, app.IP_ADENT_NETMASK]


def fake_walk(host, community, base, port=161, timeout=None, max_rows=None):
    if base == app.IF_DESCR:
        return [("%s.%d" % (app.IF_DESCR, index), "s", name) for index, name in PORTS.items()], None
    if base == app.IP_ADENT_ADDR:
        return [("%s.%s" % (app.IP_ADENT_ADDR, ip), "ip", ip) for ip, _mask in OWN.values()], None
    return fake_arp_walk(host, community, base, port, timeout, max_rows)


def split_oid(oid):
    for base in BASES:
        if oid.startswith(base + "."):
            return base, oid[len(base) + 1:]
    return "", ""


def fake_request(host, community, oids, pdu_tag=0xA0, port=161, timeout=None):
    out = []
    for oid in oids:
        base, suffix = split_oid(oid)
        value = None
        if base == app.IF_OPER or base == app.IF_ADMIN:
            value = 1
        elif base == app.IF_NAME:
            value = "eth" + suffix
        elif base == app.IF_ALIAS:
            value = ""
        elif base == app.IF_HIGH_SPEED:
            value = 1000
        elif base == app.IF_SPEED:
            value = 1000000000
        elif base == app.IF_HC_IN or base == app.IF_HC_OUT:
            value = 1000
        elif base == app.IF_IN_ERRORS or base == app.IF_OUT_ERRORS:
            value = 0
        elif base == app.IP_ADENT_IFINDEX or base == app.IP_ADENT_NETMASK:
            for index, (ip, mask) in OWN.items():
                if ip == suffix:
                    value = index if base == app.IP_ADENT_IFINDEX else mask
        out.append((oid, "v", value))
    return out, None


real_local = app.local_ipv4_all
app.snmp_walk = fake_walk
app.snmp_request = fake_request
app.local_ipv4_all = lambda: {"192.168.60.3"}
items, error = REAL_SNMP_INTERFACES({"host": "192.168.60.10", "community": "public"})
app.local_ipv4_all = real_local
check(error is None, "the full interface read works (%s)" % error)
by_index = {item["ifindex"]: item for item in items or []}
check(by_index.get(8, {}).get("gateway") == "192.172.2.1",
      "Port3 gateway from ARP (%s, %s)" % (by_index.get(8, {}).get("gateway"),
                                           by_index.get(8, {}).get("gateway_rule")))
check(by_index.get(9, {}).get("gateway") == "192.172.3.1",
      "Port4 gateway from ARP (%s)" % by_index.get(9, {}).get("gateway"))
check(by_index.get(32, {}).get("gateway") == "192.172.44.1",
      "Port4.4 gateway from ARP (%s)" % by_index.get(32, {}).get("gateway"))
check(by_index.get(8, {}).get("gateway_source") == "ipNetToMediaTable",
      "the source is the ARP table (%s)" % by_index.get(8, {}).get("gateway_source"))
check(by_index.get(6, {}).get("gateway") == "",
      "a port whose only neighbour is the monitoring PC gets no gateway (%r)"
      % by_index.get(6, {}).get("gateway"))

# ---- v1.9.20: الآي بي العام بيتأكد من برة، مش من عنوان واجهة الخط ----
check(app.is_public_ipv4("192.172.2.250") is True,
      "the ISP's own address passes the plain public test (why the old rule showed it)")
line_with_isp_ip = {"id": "w-test", "name": "Port3", "ips": ["192.172.2.250/24"]}
check(app.Store._wan_public_ip(store, line_with_isp_ip) == "",
      "an interface address is never presented as the public IP (%r)"
      % app.Store._wan_public_ip(store, line_with_isp_ip))
real_confirm = app.confirm_public_ip
app.confirm_public_ip = lambda url=None, timeout=5.0: ("203.0.113.7", "")
check(store.refresh_public_ip(force=True) == "203.0.113.7",
      "a confirmed address is stored")
check(app.Store._wan_public_ip(store, line_with_isp_ip) == "203.0.113.7",
      "the confirmed address is the one that shows (%r)"
      % app.Store._wan_public_ip(store, line_with_isp_ip))
check(store.public_ip_state().get("error") == "", "no error is kept on a clean confirmation")
app.confirm_public_ip = lambda url=None, timeout=5.0: ("", "timed out")
store.refresh_public_ip(force=True)
check(app.Store._wan_public_ip(store, line_with_isp_ip) == "203.0.113.7",
      "a failed recheck keeps the last confirmed address")
with store.lock:
    state = dict(store.wan.get("public_ip") or {})
    state["at"] = app.now_ts() - (app.PUBLIC_IP_TTL + 60)
    store.wan["public_ip"] = state
    store.save_wan()
check(app.Store._wan_public_ip(store, line_with_isp_ip) == "",
      "an address older than the cap is not shown as the current one")
app.confirm_public_ip = real_confirm
bad_ip, bad_error = app.confirm_public_ip("http://127.0.0.1:1/", timeout=1.0)
check(bad_ip == "" and bool(bad_error),
      "when the service cannot be reached the answer is empty, with a reason (%r)" % bad_error)

print()
if FAILS:
    print("FAILED: %d" % len(FAILS))
    sys.exit(1)
print("all routing and ARP checks passed")
