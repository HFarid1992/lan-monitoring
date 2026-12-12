"""v1.7.6: شهادة TLS لكل تسطيب، من غير أي مكتبة خارجية.

بايثون stdlib مفيهاش توليد مفاتيح RSA ولا بناء شهادات X.509، فالشغل متقسم:
  - المفتاح: PowerShell/.NET بيولّده (RSACryptoServiceProvider) وبيطلع أرقامه.
  - الشهادة: بنبنيها هنا (DER) وبنوقّعها بـSHA-256/RSA بحسابية الأعداد الصحيحة.
  - الاستيراد في trusted root بتاع الجهاز: PowerShell (محتاج صلاحية مسؤول).
وعلى لينكس (بيئة الاختبار) بنستخدم openssl لو موجود، وإلا بنقول إن HTTPS مش متاح.

الشهادة بتتولد لكل تسطيب على حدة جوه فولدر البيانات، ومفيش أي شهادة مشحونة مع البرنامج.
"""
import base64
import datetime
import hashlib
import json
import os
import random
import re
import socket
import subprocess
import sys

CERT_FILE = "cert.pem"
KEY_FILE = "key.pem"
DER_FILE = "cert.der"
DAYS_VALID = 3650


# ---------------------------------------------------------------------------
# DER
# ---------------------------------------------------------------------------
def _len(n):
    if n < 0x80:
        return bytes([n])
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(raw)]) + raw


def _tlv(tag, body):
    return bytes([tag]) + _len(len(body)) + body


def der_int(value):
    if value == 0:
        return _tlv(0x02, b"\x00")
    raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
    if raw[0] & 0x80:
        raw = b"\x00" + raw
    return _tlv(0x02, raw)


def der_seq(*parts):
    return _tlv(0x30, b"".join(parts))


def der_set(*parts):
    return _tlv(0x31, b"".join(parts))


def der_oid(dotted):
    bits = [int(x) for x in dotted.split(".")]
    body = bytes([bits[0] * 40 + bits[1]])
    for value in bits[2:]:
        chunk = [value & 0x7F]
        value >>= 7
        while value:
            chunk.append(0x80 | (value & 0x7F))
            value >>= 7
        body += bytes(reversed(chunk))
    return _tlv(0x06, body)


def der_utf8(text):
    return _tlv(0x0C, text.encode("utf-8"))


def der_ia5(text):
    return _tlv(0x16, text.encode("ascii"))


def der_bitstring(data, unused=0):
    return _tlv(0x03, bytes([unused]) + data)


def der_octets(data):
    return _tlv(0x04, data)


def der_bool(value):
    return _tlv(0x01, b"\xff" if value else b"\x00")


def der_explicit(number, body):
    return _tlv(0xA0 | number, body)


def der_time(when):
    if when.year < 2050:
        return _tlv(0x17, when.strftime("%y%m%d%H%M%SZ").encode("ascii"))
    return _tlv(0x18, when.strftime("%Y%m%d%H%M%SZ").encode("ascii"))


def _name(common_name, org):
    return der_seq(
        der_set(der_seq(der_oid("2.5.4.10"), der_utf8(org))),
        der_set(der_seq(der_oid("2.5.4.3"), der_utf8(common_name))),
    )


# ---------------------------------------------------------------------------
# الشهادة
# ---------------------------------------------------------------------------
SHA256_RSA = "1.2.840.113549.1.1.11"
RSA_ENCRYPTION = "1.2.840.113549.1.1.1"
DIGEST_INFO_SHA256 = bytes.fromhex("3031300d060960864801650304020105000420")


def _rsa_public(key):
    return der_seq(der_int(key["n"]), der_int(key["e"]))


def _sign(key, data):
    """توقيع PKCS#1 v1.5 بـSHA-256 باستخدام d وn مباشرة."""
    digest = hashlib.sha256(data).digest()
    info = DIGEST_INFO_SHA256 + digest
    size = (key["n"].bit_length() + 7) // 8
    padding = b"\xff" * (size - len(info) - 3)
    block = b"\x00\x01" + padding + b"\x00" + info
    return pow(int.from_bytes(block, "big"), key["d"], key["n"]).to_bytes(size, "big")


def build_certificate(key, common_name, dns_names, ip_addresses, days=DAYS_VALID, org="Lan Monitoring"):
    """شهادة موقعة ذاتيًا، صالحة كشهادة سيرفر وكـroot على أجهزة العميل."""
    now = datetime.datetime.utcnow()
    not_before = now - datetime.timedelta(days=1)
    not_after = now + datetime.timedelta(days=days)
    serial = random.getrandbits(120) | 1

    san = []
    for name in dns_names:
        if name:
            san.append(_tlv(0x82, name.encode("ascii")))     # dNSName
    for ip in ip_addresses:
        if ip:
            san.append(_tlv(0x87, socket.inet_aton(ip)))     # iPAddress

    extensions = der_explicit(3, der_seq(
        # basicConstraints: شهادة CA عشان تتعامل كـroot على جهاز العميل
        der_seq(der_oid("2.5.29.19"), der_bool(True), der_octets(der_seq(der_bool(True)))),
        # keyUsage: digitalSignature + keyEncipherment + keyCertSign
        der_seq(der_oid("2.5.29.15"), der_bool(True), der_octets(der_bitstring(bytes([0xA4]), 2))),
        # extendedKeyUsage: serverAuth
        der_seq(der_oid("2.5.29.37"), der_octets(der_seq(der_oid("1.3.6.1.5.5.7.3.1")))),
        # subjectAltName
        der_seq(der_oid("2.5.29.17"), der_octets(der_seq(*san))),
        # subjectKeyIdentifier = SHA-1 للمفتاح العام
        der_seq(der_oid("2.5.29.14"), der_octets(der_octets(
            hashlib.sha1(_rsa_public(key)).digest()))),
    ))

    tbs = der_seq(
        der_explicit(0, der_int(2)),
        der_int(serial),
        der_seq(der_oid(SHA256_RSA), b"\x05\x00"),
        _name(common_name, org),
        der_seq(der_time(not_before), der_time(not_after)),
        _name(common_name, org),
        der_seq(der_seq(der_oid(RSA_ENCRYPTION), b"\x05\x00"), der_bitstring(_rsa_public(key))),
        extensions,
    )
    signature = _sign(key, tbs)
    return der_seq(tbs, der_seq(der_oid(SHA256_RSA), b"\x05\x00"), der_bitstring(signature))


def _pem(kind, der):
    body = base64.encodebytes(der).decode("ascii").replace("\n", "")
    chunks = [body[i:i + 64] for i in range(0, len(body), 64)]
    return "-----BEGIN %s-----\n%s\n-----END %s-----\n" % (kind, "\n".join(chunks), kind)


def private_key_der(key):
    return der_seq(
        der_int(0), der_int(key["n"]), der_int(key["e"]), der_int(key["d"]),
        der_int(key["p"]), der_int(key["q"]), der_int(key["dp"]), der_int(key["dq"]),
        der_int(key["qi"]),
    )


# ---------------------------------------------------------------------------
# المفاتيح
# ---------------------------------------------------------------------------
POWERSHELL_KEYGEN = r"""
$ErrorActionPreference = 'Stop'
$rsa = New-Object System.Security.Cryptography.RSACryptoServiceProvider 2048
$p = $rsa.ExportParameters($true)
function B($v) { if ($v -eq $null) { return '' } ; return [Convert]::ToBase64String($v) }
@{ n = B $p.Modulus; e = B $p.Exponent; d = B $p.D; p = B $p.P; q = B $p.Q
   dp = B $p.DP; dq = B $p.DQ; qi = B $p.InverseQ } | ConvertTo-Json -Compress
"""


def _run_powershell(script, timeout=60):
    for exe in ("powershell.exe", "pwsh.exe", "powershell", "pwsh"):
        try:
            done = subprocess.run(
                [exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            continue
        if done.returncode == 0:
            return done.stdout.decode("utf-8", "replace")
    return ""


def _b64int(value):
    if not value:
        return 0
    return int.from_bytes(base64.b64decode(value), "big")


def new_key_windows():
    out = _run_powershell(POWERSHELL_KEYGEN).strip()
    if not out:
        return None
    try:
        raw = json.loads(out)
    except ValueError:
        return None
    key = {name: _b64int(raw.get(name)) for name in ("n", "e", "d", "p", "q", "dp", "dq", "qi")}
    if not key["n"] or not key["d"]:
        return None
    return key


def new_key_openssl():
    """على لينكس (بيئة الاختبار) — openssl بيولّد المفتاح وبنقرا أرقامه."""
    try:
        done = subprocess.run(["openssl", "genrsa", "2048"], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    try:
        text = subprocess.run(["openssl", "rsa", "-text", "-noout"], input=done.stdout,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60).stdout.decode()
    except (OSError, subprocess.SubprocessError):
        return None
    fields = {}
    current = None
    for line in text.splitlines():
        line = line.strip()
        if line.endswith(":") and line.count(":") == 1 and " " not in line:
            current = line[:-1]
            fields.setdefault(current, [])
        elif current and line and all(c in "0123456789abcdefABCDEF:" for c in line):
            fields[current].append(line.replace(":", ""))
    match = re.search(r"publicExponent:\s*(\d+)", text)
    if not match:
        return None
    try:
        return {
            "n": int("".join(fields["modulus"]), 16),
            "e": int(match.group(1)),
            "d": int("".join(fields["privateExponent"]), 16),
            "p": int("".join(fields["prime1"]), 16),
            "q": int("".join(fields["prime2"]), 16),
            "dp": int("".join(fields["exponent1"]), 16),
            "dq": int("".join(fields["exponent2"]), 16),
            "qi": int("".join(fields["coefficient"]), 16),
        }
    except (KeyError, IndexError, ValueError):
        return None


def new_key():
    key = new_key_windows()
    if key is None:
        key = new_key_openssl()
    return key


# ---------------------------------------------------------------------------
# الاستيراد في trusted root
# ---------------------------------------------------------------------------
def trust_windows(der_path):
    """يستورد الشهادة في LocalMachine\\Root. محتاج صلاحية مسؤول (السيرفس عندها)."""
    script = ("$ErrorActionPreference = 'Stop'; "
              "$c = Import-Certificate -FilePath '%s' -CertStoreLocation Cert:\\LocalMachine\\Root; "
              "Write-Output $c.Thumbprint" % der_path.replace("'", "''"))
    out = _run_powershell(script).strip()
    return out or ""


# ---------------------------------------------------------------------------
# الإدارة
# ---------------------------------------------------------------------------
def local_addresses():
    """عناوين الجهاز اللي الشهادة لازم تشملها."""
    found = []
    try:
        host = socket.gethostname()
        for info in socket.getaddrinfo(host, None):
            addr = info[4][0]
            if addr and addr not in found and ":" not in addr:
                found.append(addr)
    except Exception:
        pass
    for probe in (("8.8.8.8", 80), ("1.1.1.1", 80)):
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.connect(probe)
            addr = sock.getsockname()[0]
            if addr and addr not in found:
                found.append(addr)
        except Exception:
            pass
        finally:
            if sock is not None:
                sock.close()
    if "127.0.0.1" not in found:
        found.append("127.0.0.1")
    return found


def ensure(directory, force=False):
    """الشهادة والمفتاح بتاع التسطيب ده. بيرجع dict فيه المسارات والحالة."""
    os.makedirs(directory, exist_ok=True)
    cert_path = os.path.join(directory, CERT_FILE)
    key_path = os.path.join(directory, KEY_FILE)
    der_path = os.path.join(directory, DER_FILE)
    state = {"ok": False, "cert": cert_path, "key": key_path, "der": der_path,
             "created": False, "trusted": "", "error": ""}
    if not force and os.path.exists(cert_path) and os.path.exists(key_path) and os.path.exists(der_path):
        state["ok"] = True
        state["host"] = (socket.gethostname() or "lanmonitoring").split(".")[0]
        state["ips"] = local_addresses()
        return state
    key = new_key()
    if key is None:
        state["error"] = "no key generator (PowerShell/openssl)"
        return state
    host = socket.gethostname() or "lanmonitoring"
    try:
        host = host.split(".")[0]
    except Exception:
        host = "lanmonitoring"
    ips = local_addresses()
    der = build_certificate(key, host, [host, host + ".local", "localhost"], ips)
    with open(cert_path, "w", encoding="ascii", newline="\n") as fh:
        fh.write(_pem("CERTIFICATE", der))
    with open(key_path, "w", encoding="ascii", newline="\n") as fh:
        fh.write(_pem("RSA PRIVATE KEY", private_key_der(key)))
    with open(der_path, "wb") as fh:
        fh.write(der)
    try:
        os.chmod(key_path, 0o600)
    except Exception:
        pass
    state.update({"ok": True, "created": True, "host": host, "ips": ips})
    if sys.platform.startswith("win"):
        state["trusted"] = trust_windows(der_path)
    return state


def summary(directory):
    """حالة الشهادة من غير ما يتولّد حاجة — للواجهة."""
    cert_path = os.path.join(directory, CERT_FILE)
    der_path = os.path.join(directory, DER_FILE)
    if not (os.path.exists(cert_path) and os.path.exists(der_path)):
        return {"ready": False, "cert": "", "der": "", "host": "", "expires": ""}
    return {"ready": True, "cert": cert_path, "der": der_path,
            "host": (socket.gethostname() or "").split(".")[0],
            "expires": ""}
