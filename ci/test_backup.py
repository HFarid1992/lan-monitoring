"""Unit tests for the backup file format (pure stdlib, no exe needed).
Run in the build job: python ci/test_backup.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import backup_crypto as bc

fails = []


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


# ---- RFC 8439 section 2.8.2 test vector (ChaCha20-Poly1305 AEAD)
key = bytes(range(0x80, 0xA0))
nonce = bytes.fromhex("070000004041424344454647")
aad = bytes.fromhex("50515253c0c1c2c3c4c5c6c7")
pt = (b"Ladies and Gentlemen of the class of '99: If I could offer you only one tip for "
      b"the future, sunscreen would be it.")
out = bc.aead_encrypt(key, nonce, pt, aad)
check(out[-16:].hex() == "1ae10b594f09e26a7e902ecbd0600691", "RFC 8439 tag matches")
check(out[:16].hex() == "d31a8d34648e60db7b86afbc53ef7ec2", "RFC 8439 ciphertext start matches")
check(bc.aead_decrypt(key, nonce, out, aad) == pt, "RFC 8439 decrypt round trip")
try:
    bc.aead_decrypt(key, nonce, out[:-1] + bytes([out[-1] ^ 1]), aad)
    check(False, "tampered tag must be rejected")
except bc.BackupError:
    check(True, "tampered tag is rejected")

# ---- backup file round trip
obj = {"format": "lanmonitoring-backup-data", "format_version": 1, "app_version": "1.5.4",
       "included": {"telegram": False, "snmp": False},
       "data": {"hosts": [{"id": "h-1", "name": "راوتر الشركة", "target": "10.0.0.1"}],
                "settings": {"interval": 30, "alerts": True, "auth": {"salt": "s", "hash": "h"}},
                "wan": {"lines": [{"id": "w-1", "name": "خط 1"}], "events": []}, "incidents": []}}
blob = bc.seal(obj, "correct horse battery", "1.5.4")
check(bc.open_sealed(blob, "correct horse battery") == obj, "sealed file opens back to the same object")
check("راوتر".encode() not in blob and b"10.0.0.1" not in blob and b"interval" not in blob, "no readable content in the file")
check(bc.MIN_PASSWORD_LEN <= 8, "minimum password length is at least 8")

try:
    bc.open_sealed(blob, "wrong password here")
    check(False, "wrong password must be rejected")
except bc.BackupError as exc:
    check(str(exc) == "password", "wrong password is rejected with the password error")

hdr = json.loads(blob)
raw = bytearray(__import__("base64").b64decode(hdr["ciphertext"]))
raw[10] ^= 0xFF
hdr["ciphertext"] = __import__("base64").b64encode(bytes(raw)).decode()
try:
    bc.open_sealed(json.dumps(hdr).encode(), "correct horse battery")
    check(False, "modified ciphertext must be rejected")
except bc.BackupError as exc:
    check(str(exc) == "password", "modified ciphertext is rejected")

hdr2 = json.loads(blob)
hdr2["format"] = "something-else"
try:
    bc.open_sealed(json.dumps(hdr2).encode(), "correct horse battery")
    check(False, "foreign file must be rejected")
except bc.BackupError as exc:
    check(str(exc) == "format", "foreign file is rejected with the format error")

try:
    bc.seal(obj, "short", "1.5.4")
    check(False, "short password must be refused on export")
except bc.BackupError:
    check(True, "short password is refused on export")

for size in (0, 1, 63, 64, 65, 1000, 70000):
    payload = {"format": "lanmonitoring-backup-data", "blob": "x" * size}
    b = bc.seal(payload, "another good password")
    check(bc.open_sealed(b, "another good password") == payload, "round trip at %d bytes" % size)

# two exports of the same data never produce the same file (random salt and nonce)
a = bc.seal(obj, "correct horse battery")
b = bc.seal(obj, "correct horse battery")
check(a != b, "each export uses a fresh salt and nonce")

if fails:
    print("\n%d FAILURES" % len(fails))
    sys.exit(1)
print("\nALL BACKUP TESTS PASSED")
