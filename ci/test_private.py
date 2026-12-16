"""Release privacy gate. Never put customer values in this file or CI logs.

Block operator examples and common identifiers in tracked text and shipped
application files. This is a backstop for manual review, not a detector for
unknown personal names or private information embedded in images or binaries.
"""
import argparse
import ipaddress
from pathlib import Path
import re
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parent.parent
OPERATORS = re.compile(r"\betisalat\b|\bvodafone\b|فودافون|اتصالات مصر", re.I)
# Use character classes so the guard does not match its own patterns.
LOG_ID = re.compile(r'''\blog[_-]id["']?\s*[:=]\s*["']?(\d+)''', re.I)
MAC = re.compile(r"\b[0-9a-f]{2}(?P<sep>[:-])(?:[0-9a-f]{2}(?P=sep)){4}[0-9a-f]{2}\b", re.I)
IPV4 = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?!\w|\.\d)")
SYNTHETIC_MAC = re.compile(r"(?:aabbcc(?:ddee|0000)[0-9a-f]{2}|0{12})", re.I)
NON_CUSTOMER_NETWORKS = tuple(map(ipaddress.ip_network, (
    "192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "127.0.0.0/8",
    "0.0.0.0/32", "224.0.0.0/4", "255.0.0.0/8", "169.254.0.0/16",
    "100.64.0.0/10", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
)))
DNS = frozenset(("8.8.8.8", "8.8.4.4", "1.1.1.1", "1.0.0.1"))
BINARY_ASSETS = frozenset(("lanmonitoring.ico",))


def findings(raw, source):
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16")
    else:
        text = raw.decode("utf-8-sig")
    if "\x00" in text:
        raise ValueError("unexpected binary file")
    flags = set()
    if source != "ci/test_private.py" and OPERATORS.search(text):
        flags.add("operator example")
    if any(value != "000000000001" for value in LOG_ID.findall(text)):
        flags.add("non-placeholder log ID")
    if any(not SYNTHETIC_MAC.fullmatch(re.sub(r"[:-]", "", m.group())) for m in MAC.finditer(text)):
        flags.add("non-placeholder MAC")
    for match in IPV4.finditer(text):
        value = match.group()
        try:
            ip = ipaddress.ip_address(value)
        except ValueError:
            continue
        if source == "tls_cert.py" and value.startswith("2.5."):
            continue  # X.509 OIDs in certificate implementation
        if value not in DNS and not any(ip in net for net in NON_CUSTOMER_NETWORKS):
            flags.add("non-placeholder IPv4")
    return flags


def check(name, raw, source):
    try:
        flags = findings(raw, source)
    except (UnicodeError, ValueError):
        flags = {"unreviewed binary/encoding"}
    if flags:
        print(f"Privacy check failed in {name!r}: {', '.join(sorted(flags))}")
        return False
    return True


def tracked():
    raw = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
    return [name.decode("utf-8") for name in raw.split(b"\x00") if name]


def audit_zip(path):
    with zipfile.ZipFile(path) as archive:
        prefix = "LanMonitoring/"
        root_docs = {"README.ar.txt", "README.en.txt"}
        bundled = {"seed.json", "task.ps1", "tray.ps1"}
        seen = set()
        ok = True
        for name in archive.namelist():
            if not name.startswith(prefix) or name.endswith("/"):
                continue
            rel = name[len(prefix):]
            source = rel.removeprefix("_internal/")
            if rel in root_docs or (rel.startswith("_internal/") and
                                    (source in bundled or source.startswith("web/"))):
                seen.add(source)
                ok = check(name, archive.read(name), source) and ok
        expected = root_docs | bundled | {p for p in tracked() if p.startswith("web/")}
        if expected - seen:
            print("Privacy check failed: expected application files missing from ZIP")
            return False
        return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", type=Path)
    args = ap.parse_args()
    if args.zip:
        return 0 if audit_zip(args.zip) else 1
    # Build synthetic negative controls at runtime, without a realistic record in git.
    controls = ["log_" + "id=123456789012", ".".join(("23", "45", "67", "89")),
                ":".join(("12", "34", "56", "78", "9a", "bc"))]
    if not all(findings(value.encode(), "synthetic") for value in controls):
        raise RuntimeError("privacy check did not detect a synthetic identifier")
    paths = tracked()
    if not paths:
        raise RuntimeError("no tracked files available for privacy check")
    ok = True
    for name in paths:
        if name not in BINARY_ASSETS:
            ok = check(name, (ROOT / name).read_bytes(), name) and ok
    if ok:
        print(f"Release privacy checks passed ({len(paths) - len(BINARY_ASSETS)} tracked text files)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
