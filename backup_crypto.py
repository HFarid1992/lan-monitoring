"""Password-protected backup files for Lan Monitoring. Standard library only.

Cipher: ChaCha20-Poly1305 (RFC 8439), implemented here in pure Python so the portable
build keeps its no-dependency promise. It is checked against the RFC 8439 test vectors
in ci/test_backup.py on every build.
Key: PBKDF2-HMAC-SHA256 (600,000 iterations) from the password and a random 16-byte salt.
A wrong password and a modified file both fail the Poly1305 tag check, and nothing is
decrypted or returned in that case.
"""
import base64
import hashlib
import hmac
import json
import os
import struct
import zlib

FORMAT = "lanmonitoring-backup-encrypted"
FORMAT_VERSION = 1
KDF_ITERATIONS = 600000
MAX_FILE_BYTES = 32 * 1024 * 1024
MIN_PASSWORD_LEN = 8


class BackupError(Exception):
    """Message is safe to show to the user."""


# ---------------------------------------------------------------- ChaCha20 (RFC 8439)
_M32 = 0xFFFFFFFF


def _chacha_block(key_words, counter, nonce_words):
    s = [0x61707865, 0x3320646E, 0x79622D32, 0x6B206574] + key_words + [counter & _M32] + nonce_words
    x = list(s)
    for _ in range(10):
        for a, b, c, d in ((0, 4, 8, 12), (1, 5, 9, 13), (2, 6, 10, 14), (3, 7, 11, 15),
                           (0, 5, 10, 15), (1, 6, 11, 12), (2, 7, 8, 13), (3, 4, 9, 14)):
            xa, xb, xc, xd = x[a], x[b], x[c], x[d]
            xa = (xa + xb) & _M32; xd ^= xa; xd = ((xd << 16) & _M32) | (xd >> 16)
            xc = (xc + xd) & _M32; xb ^= xc; xb = ((xb << 12) & _M32) | (xb >> 20)
            xa = (xa + xb) & _M32; xd ^= xa; xd = ((xd << 8) & _M32) | (xd >> 24)
            xc = (xc + xd) & _M32; xb ^= xc; xb = ((xb << 7) & _M32) | (xb >> 25)
            x[a], x[b], x[c], x[d] = xa, xb, xc, xd
    return struct.pack("<16I", *[(x[i] + s[i]) & _M32 for i in range(16)])


def _chacha_xor(key, counter, nonce, data):
    kw = list(struct.unpack("<8I", key))
    nw = list(struct.unpack("<3I", nonce))
    out = bytearray(len(data))
    for i in range(0, len(data), 64):
        block = _chacha_block(kw, counter + i // 64, nw)
        chunk = data[i:i + 64]
        ks = int.from_bytes(block[:len(chunk)], "little")
        out[i:i + len(chunk)] = (int.from_bytes(chunk, "little") ^ ks).to_bytes(len(chunk), "little")
    return bytes(out)


def _poly1305(key, msg):
    r = int.from_bytes(key[:16], "little") & 0x0FFFFFFC0FFFFFFC0FFFFFFC0FFFFFFF
    s = int.from_bytes(key[16:32], "little")
    p = (1 << 130) - 5
    acc = 0
    for i in range(0, len(msg), 16):
        acc = ((acc + int.from_bytes(msg[i:i + 16] + b"\x01", "little")) * r) % p
    return ((acc + s) & ((1 << 128) - 1)).to_bytes(16, "little")


def _pad16(b):
    return b + b"\x00" * ((16 - len(b) % 16) % 16)


def _mac_input(aad, ct):
    return _pad16(aad) + _pad16(ct) + struct.pack("<QQ", len(aad), len(ct))


def aead_encrypt(key, nonce, plaintext, aad=b""):
    otk = _chacha_block(list(struct.unpack("<8I", key)), 0, list(struct.unpack("<3I", nonce)))[:32]
    ct = _chacha_xor(key, 1, nonce, plaintext)
    return ct + _poly1305(otk, _mac_input(aad, ct))


def aead_decrypt(key, nonce, data, aad=b""):
    if len(data) < 16:
        raise BackupError("bad")
    ct, tag = data[:-16], data[-16:]
    otk = _chacha_block(list(struct.unpack("<8I", key)), 0, list(struct.unpack("<3I", nonce)))[:32]
    if not hmac.compare_digest(_poly1305(otk, _mac_input(aad, ct)), tag):
        raise BackupError("bad")
    return _chacha_xor(key, 1, nonce, ct)


# ---------------------------------------------------------------- file format
def _b64(b):
    return base64.b64encode(b).decode("ascii")


def _unb64(s):
    return base64.b64decode(s.encode("ascii"), validate=True)


def _aad(header):
    return ("%s|%d|pbkdf2-hmac-sha256|%d|%s|%s" % (
        header["format"], header["format_version"], header["iterations"], header["salt"], header["nonce"])).encode("ascii")


def derive_key(password, salt, iterations):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations, 32)


def seal(obj, password, app_version=""):
    """JSON-able object -> bytes of the backup file."""
    if not isinstance(password, str) or len(password) < MIN_PASSWORD_LEN:
        raise BackupError("password too short")
    salt = os.urandom(16)
    nonce = os.urandom(12)
    header = {"format": FORMAT, "format_version": FORMAT_VERSION, "app": "Lan Monitoring",
              "app_version": app_version, "kdf": "pbkdf2-hmac-sha256", "iterations": KDF_ITERATIONS,
              "cipher": "chacha20-poly1305", "salt": _b64(salt), "nonce": _b64(nonce)}
    key = derive_key(password, salt, KDF_ITERATIONS)
    raw = zlib.compress(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 6)
    header["ciphertext"] = _b64(aead_encrypt(key, nonce, raw, _aad(header)))
    return json.dumps(header, indent=1).encode("ascii")


def open_sealed(file_bytes, password):
    """Backup file bytes -> object. Raises BackupError with a user-safe code:
    'format' (not our file / unsupported), 'password' (wrong password or modified file)."""
    if len(file_bytes) > MAX_FILE_BYTES:
        raise BackupError("format")
    try:
        header = json.loads(file_bytes.decode("utf-8"))
        if not isinstance(header, dict) or header.get("format") != FORMAT:
            raise ValueError
        if header.get("format_version") != FORMAT_VERSION or header.get("kdf") != "pbkdf2-hmac-sha256" \
                or header.get("cipher") != "chacha20-poly1305":
            raise ValueError
        iterations = header["iterations"]
        if not isinstance(iterations, int) or not (100000 <= iterations <= 5000000):
            raise ValueError
        salt, nonce, blob = _unb64(header["salt"]), _unb64(header["nonce"]), _unb64(header["ciphertext"])
        if len(salt) != 16 or len(nonce) != 12:
            raise ValueError
    except Exception:
        raise BackupError("format")
    key = derive_key(password if isinstance(password, str) else "", salt, iterations)
    try:
        raw = aead_decrypt(key, nonce, blob, _aad(header))
    except BackupError:
        raise BackupError("password")
    try:
        # bounded decompression: a backup never needs more than 200 MB unpacked
        d = zlib.decompressobj()
        text = d.decompress(raw, 200 * 1024 * 1024)
        if d.unconsumed_tail:
            raise ValueError
        return json.loads(text.decode("utf-8"))
    except Exception:
        raise BackupError("format")
