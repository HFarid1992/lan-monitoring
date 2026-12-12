"""v1.7.7: the interface list carries each port's IP addresses, physical ports only.

The Sophos box is the only place the real tables answer, so this test feeds the
parser canned SNMP answers and checks what the dialog would show:

  * addresses from ipAddrTable are grouped by ifIndex, so a port carrying an
    alias address shows every address on it (197.44.48.78/29 and the alias
    197.44.48.77/29 and 192.172.2.250/24 all on the same port),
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
    addr_rows=[("197.44.48.78", "197.44.48.78"),
               ("197.44.48.77", "197.44.48.77"),
               ("192.172.2.250", "192.172.2.250")],
    ifindex_rows={"197.44.48.78": 3, "197.44.48.77": 3, "192.172.2.250": 3},
    mask_rows={"197.44.48.78": "255.255.255.248",
               "197.44.48.77": "255.255.255.248",
               "192.172.2.250": "255.255.255.0"},
    address_table=[])
addresses, source = app.snmp_interface_ips("10.0.0.1", "public")
check(source == "ipAddrTable", "the addresses come from ipAddrTable (%s)" % source)
port3 = addresses.get(3) or []
check(len(port3) == 3, "the port keeps all three addresses on it (%d)" % len(port3))
check(sorted(item["prefix"] or 0 for item in port3) == [24, 29, 29],
      "the netmask becomes a prefix length (%s)" % [item["prefix"] for item in port3])
check("197.44.48.77" in [item["ip"] for item in port3], "the alias address is in the list")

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
for internal in ("lo", "lo0", "dummy0", "ipsec0", "sit0", "ip6tnl0", "gre0", "gretap0", "erspan0"):
    check(not app.is_physical_iface({"descr": internal, "name": internal, "alias": ""}),
          "%s is not a physical port" % internal)

print()
if FAILS:
    print("FAILED: %d" % len(FAILS))
    sys.exit(1)
print("all interface address checks passed")
