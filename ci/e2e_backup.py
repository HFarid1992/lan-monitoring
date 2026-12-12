"""End-to-end test of backup/restore, startup API and the served footer, against a built exe.
usage: python ci/e2e_backup.py <exe> <workdir> <expected-version>
"""
import hashlib, http.cookiejar, json, os, shutil, subprocess, sys, time, urllib.request, urllib.error, zlib, base64

EXE, WORK, VERSION = sys.argv[1], os.path.abspath(sys.argv[2]), sys.argv[3]
DATA = os.path.join(WORK, "data")
BASE = "http://127.0.0.1:8080"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import backup_crypto as bc


class Client:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def call(self, path, body=None, method=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(BASE + path, data=data, method=method or ("POST" if body is not None else "GET"),
                                     headers={"Content-Type": "application/json"})
        try:
            r = self.op.open(req, timeout=60)
            return r.status, r.read(), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read(), dict(e.headers)

    def j(self, path, body=None):
        st, raw, _ = self.call(path, body)
        return st, json.loads(raw.decode("utf-8"))


proc = None


def start():
    global proc
    env = dict(os.environ, LANMONITORING_DATA_DIR=DATA)
    proc = subprocess.Popen([EXE, "--server", "--no-browser", "--no-tls"], env=env)
    for _ in range(60):
        time.sleep(1)
        try:
            urllib.request.urlopen(BASE + "/api/auth-state", timeout=3)
            return
        except Exception:
            pass
    raise SystemExit("server did not start")


def stop():
    global proc
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    for _ in range(30):
        time.sleep(0.5)
        try:
            urllib.request.urlopen(BASE + "/api/ping", timeout=1)
        except Exception:
            break
    time.sleep(1)


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        raise SystemExit(1)


def fingerprint(cl):
    """What the user sees: device list and the settings that matter. The app keeps
    writing check history into hosts.json by design, so file bytes are not a fair test."""
    st, stt = cl.j("/api/state")
    hosts = stt.get("hosts") or []
    stg = stt.get("settings") or {}
    return {"count": len(hosts), "names": sorted(h.get("name", "") for h in hosts),
            "interval": stg.get("interval"), "card": stg.get("card_size"),
            "tg_has_token": stg.get("tg_has_token"), "tg_chat": stg.get("tg_chat"),
            "brand": stg.get("brand_name"), "brand_has_logo": stg.get("brand_has_logo")}


def file_hashes():
    out = {}
    for n in ("hosts.json", "settings.json", "wan.json", "incidents.json"):
        p = os.path.join(DATA, n)
        out[n] = hashlib.sha256(open(p, "rb").read()).hexdigest() if os.path.exists(p) else None
    return out


shutil.rmtree(WORK, ignore_errors=True)
os.makedirs(DATA)
HOSTS = [{"id": "h-1", "name": "Router Alpha", "target": "192.0.2.1", "kind": "ping", "port": None},
         {"id": "h-2", "name": "Server Beta", "target": "192.0.2.2", "kind": "tcp", "port": 443}]
WAN = {"lines": [{"id": "w-1", "name": "Line One", "ifindex": 3, "role": "wan"}], "events": []}
INC = {"version": 1, "incidents": [{"id": "i-1", "host_id": "h-1", "host_name": "Router Alpha", "target": "192.0.2.1",
                                    "started_at": 1700000000.0, "ended_at": 1700000300.0}]}
json.dump(HOSTS, open(os.path.join(DATA, "hosts.json"), "w"))
json.dump(WAN, open(os.path.join(DATA, "wan.json"), "w"))
json.dump(INC, open(os.path.join(DATA, "incidents.json"), "w"))
json.dump({"interval": 45, "slow_ms": 250, "tg_enabled": True, "tg_token": "111111:SECRET-TOKEN-ONE", "tg_chat": "12345",
           "snmp_enabled": True, "snmp_host": "198.51.100.9", "snmp_community": "SECRET-COMMUNITY", "snmp_port": 161,
           "snmp_interval": 40, "card_size": "lg"}, open(os.path.join(DATA, "settings.json"), "w"))

# ---- machine A
start()
A = Client()
PW_A = "dashboard-pass-A1"
check(A.j("/api/setup", {"password": PW_A, "password2": PW_A})[0] == 200, "A: dashboard password set")
st, page, _ = A.call("/")
check(VERSION.encode() in page, "A: served page carries version %s" % VERSION)
st, state = A.j("/api/startup")
check(st == 200 and "supported" in state, "A: /api/startup answers %s" % state)
# ---- Start with Windows: the switch and the CLI flags must agree
def lnk_exists():
    r = subprocess.run(["powershell", "-NoProfile", "-Command",
                        "$p=Join-Path ([Environment]::GetFolderPath('Startup')) 'LanMonitoring.lnk'; if(Test-Path -LiteralPath $p){'yes'}else{'no'}"],
                       capture_output=True, text=True)
    return "yes" in (r.stdout or "")


st, r = A.j("/api/startup", {"enabled": True})
check(st == 200 and r.get("enabled") is True, "switch on: /api/startup reports enabled (%s)" % r)
check(lnk_exists(), "switch on: the Startup shortcut really exists")
st, r = A.j("/api/startup")
check(st == 200 and r.get("enabled") is True, "state survives a re-read (persisted, not just in memory)")
st, r = A.j("/api/startup", {"enabled": False})
check(st == 200 and r.get("enabled") is False, "switch off: /api/startup reports disabled (%s)" % r)
check(not lnk_exists(), "switch off: the Startup shortcut is gone")
subprocess.run([EXE, "--enable-startup"], timeout=90)
st, r = A.j("/api/startup")
check(st == 200 and r.get("enabled") is True and lnk_exists(), "--enable-startup shows as ON in the switch (same mechanism)")
subprocess.run([EXE, "--disable-startup"], timeout=90)
st, r = A.j("/api/startup")
check(st == 200 and r.get("enabled") is False and not lnk_exists(), "--disable-startup shows as OFF in the switch")

def tiny_png(rgb):
    """1x1 PNG بالألوان المطلوبة، عشان نتأكد إن اللوجو اللي رجع هو نفسه اللي اترفع."""
    raw = zlib.compress(b"\x00" + bytes(rgb))
    def chunk(kind, body):
        return (len(body).to_bytes(4, "big") + kind + body
                + (zlib.crc32(kind + body) & 0xffffffff).to_bytes(4, "big"))
    ihdr = chunk(b"IHDR", (1).to_bytes(4, "big") + (1).to_bytes(4, "big") + bytes([8, 2, 0, 0, 0]))
    return b"\x89PNG\r\n\x1a\n" + ihdr + chunk(b"IDAT", raw) + chunk(b"IEND", b"")


def logo_bytes(cl):
    st, body, hdr = cl.call("/logo")
    return st, body


COMPANY = "ACME Net"
LOGO_A = tiny_png((200, 20, 30))

# ---- branding: company name and logo (new in 1.5.6)
st, r = A.j("/api/settings", {"brand_name": ""})
check(st == 400, "A: an empty company name is refused")
st, r = A.j("/api/settings", {"brand_name": COMPANY})
check(st == 200, "A: company name saved (%s)" % r)
st, r = A.j("/api/branding/logo", {"logo": "data:text/plain;base64,aGVsbG8="})
check(st == 400, "A: a non-image file is refused as a logo")
st, r = A.j("/api/branding/logo", {"logo": "data:image/png;base64," + base64.b64encode(b"not really a png" * 10).decode()})
check(st == 400, "A: a fake PNG (wrong file signature) is refused")
st, r = A.j("/api/branding/logo", {"logo": "data:image/png;base64," + base64.b64encode(LOGO_A).decode()})
check(st == 200 and r.get("has_logo") is True, "A: PNG logo accepted (%s)" % r)
st, state = A.j("/api/auth-state")
check(state.get("tagline") == COMPANY, "A: sign-in page shows the company name, not the default (%r)" % state.get("tagline"))
check(state.get("has_logo") is True, "A: /api/auth-state reports a logo")
st, body = logo_bytes(A)
check(st == 200 and body == LOGO_A, "A: /logo serves exactly the uploaded bytes (%d bytes)" % len(body))
st, stt = A.j("/api/state")
check(stt["settings"].get("brand_name") == COMPANY and stt["settings"].get("brand_has_logo") is True, "A: /api/state carries the name and a has-logo flag")
check("brand_logo" not in stt["settings"], "A: the logo bytes are not shipped inside /api/state (it is polled constantly)")

BP = "backup-pass-123"
# export refuses mismatching / short passwords
check(A.j("/api/backup/export", {"protect": True, "password": BP, "password2": "other-pass-xyz"})[0] == 400, "A: export rejects mismatching passwords")
check(A.j("/api/backup/export", {"protect": True, "password": "short", "password2": "short"})[0] == 400, "A: export rejects short password")
st, blob, hdr = A.call("/api/backup/export", {"protect": True, "password": BP, "password2": BP, "include_telegram": False, "include_snmp": False})
check(st == 200, "A: encrypted export (token off, snmp off) returned a file")
open(os.path.join(WORK, "backup.json"), "wb").write(blob)
for secret in (b"Router Alpha", b"Server Beta", b"SECRET-TOKEN", b"SECRET-COMMUNITY", b"192.0.2.1", b"dashboard", b"hosts", b"tg_token"):
    check(secret not in blob, "file does not contain readable %r" % secret)
hdr_json = json.loads(blob)
raw_ct = base64.b64decode(hdr_json["ciphertext"])
check(b"Router Alpha" not in raw_ct, "ciphertext has no readable device name")
try:
    zlib.decompress(raw_ct)
    check(False, "ciphertext must not be a plain zlib stream")
except zlib.error:
    check(True, "ciphertext is not decompressible without the password")
import zipfile
check(not zipfile.is_zipfile(os.path.join(WORK, "backup.json")), "file is not a zip")
# the same export, decrypted by the test, shows toggles were honoured
payload_a = bc.open_sealed(blob, BP)
check("tg_token" not in payload_a["data"]["settings"] and "snmp_community" not in payload_a["data"]["settings"], "toggles off: no token and no community in the payload")
check(payload_a["included"] == {"telegram": False, "snmp": False}, "payload records what was included")
# plain export works and is readable
st, plain, _ = A.call("/api/backup/export", {"protect": False, "include_telegram": True, "include_snmp": True})
check(st == 200 and b"Router Alpha" in plain and b"SECRET-TOKEN" in plain, "plain export (token+snmp on) is readable and complete")
check(COMPANY.encode() in plain, "plain export carries the company name")
check(payload_a["data"]["settings"].get("brand_logo", "").startswith("data:image/png;base64,"), "encrypted export carries the logo image itself, not a path")
stop()

B_TOKEN = "999999:CURRENT-ON-B-machine-token-1"

# ---- machine B: wiped, fresh
shutil.rmtree(DATA)
os.makedirs(DATA)
start()
B = Client()
PW_B = "other-dashboard-B2"
check(B.j("/api/setup", {"password": PW_B, "password2": PW_B})[0] == 200, "B: fresh machine, own dashboard password")
check(B.j("/api/settings", {"tg_token": B_TOKEN, "tg_chat": "777777", "tg_enabled": True})[0] == 200, "B: has its own Telegram token")
before = fingerprint(B)
text = open(os.path.join(WORK, "backup.json"), encoding="utf-8").read()
st, r = B.j("/api/backup/validate", {"file": text, "password": "wrong-password-1"})
check(st == 400 and "Wrong password" in r["error"] or "غلط" in r["error"], "B: wrong password fails cleanly (%s)" % st)
st, r = B.j("/api/backup/validate", {"file": text[:-40] + "AAAA" + text[-36:], "password": BP})
check(st == 400, "B: tampered file is rejected")
st, r = B.j("/api/backup/validate", {"file": json.dumps({"format": "something-else"}), "password": BP})
check(st == 400, "B: foreign file is rejected")
st, r = B.j("/api/backup/validate", {"file": "not json at all", "password": BP})
check(st == 400, "B: garbage is rejected")
st, r = B.j("/api/backup/import", {"token": "made-up"})
check(st == 400, "B: import without a validated token is refused")
check(fingerprint(B) == before and not os.path.exists(os.path.join(DATA, "backups")), "B: nothing was written by any failed attempt (same devices, same settings, no backups folder)")
st, r = B.j("/api/backup/validate", {"file": text, "password": BP})
check(st == 200, "B: right password validates")
s = r["summary"]
check(s["hosts"] == 2 and s["lines"] == 1 and s["incidents"] >= 1 and s["telegram_included"] is False and s["snmp_included"] is False and s["password_included"], "B: summary lists the 2 devices, the line, the incidents, and says token/snmp were not included: %s" % s)
check(fingerprint(B) == before, "B: validate alone still wrote nothing")
st, r = B.j("/api/backup/import", {"token": r["token"]})
check(st == 200 and r["restart_required"] and os.path.isdir(r["backup_dir"]) and os.listdir(r["backup_dir"]), "B: import done, previous data copied to backups folder")
time.sleep(35)   # let the app's own timers run: they must not overwrite the imported files
stop()

# ---- machine B after restart
start()
C = Client()
check(C.j("/api/login", {"password": PW_B})[0] == 401, "B: its own old dashboard password no longer works (restored password replaced it)")
check(C.j("/api/login", {"password": PW_A})[0] == 200, "B: login with the ORIGINAL dashboard password works after restore")
st, blob2, _ = C.call("/api/backup/export", {"protect": True, "password": BP, "password2": BP, "include_telegram": True, "include_snmp": True})
p2 = bc.open_sealed(blob2, BP)["data"]
p1 = bc.open_sealed(blob, BP)["data"]
ident = lambda hs: [{k: h.get(k) for k in ("id", "name", "target", "port", "kind")} for h in hs]
check(ident(p2["hosts"]) == ident(p1["hosts"]) == ident(HOSTS), "devices (id, name, address, port, check type) came back identical: %s" % [h["name"] for h in p2["hosts"]])
check(p2["wan"]["lines"] == p1["wan"]["lines"], "internet lines identical")
ids1 = {i.get("id") for i in p1["incidents"]}
ids2 = {i.get("id") for i in p2["incidents"]}
check(bool(ids1) and ids1 <= ids2, "every incident from the backup came back (%d of %d, plus any new ones on this machine)" % (len(ids1), len(ids2)))
check([i for i in p2["incidents"] if i.get("id") in ids1] == [i for i in p1["incidents"] if i.get("id") in ids1], "the imported incident records are identical")
for key, val in p1["settings"].items():
    check(p2["settings"].get(key) == val, "setting %s restored (%r)" % (key, val if key != "auth" else "<hash>"))
check(p2["settings"]["tg_token"] == B_TOKEN and p2["settings"]["tg_chat"] == "777777", "Telegram token/chat left at this machine's own values (not in the file)")
check(p2["settings"]["snmp_community"] == "" and p2["settings"]["snmp_host"] == "", "SNMP settings left at this machine's values (empty here), not taken from the file")
check(p2["settings"]["interval"] == 45 and p2["settings"]["card_size"] == "lg", "ordinary settings restored (interval 45, card size lg)")
st, state = C.j("/api/auth-state")
check(state.get("tagline") == COMPANY, "B: the company name came back from the backup (%r)" % state.get("tagline"))
st, body = logo_bytes(C)
check(st == 200 and body == LOGO_A, "B: /logo serves the imported logo, byte for byte")
st, r = C.j("/api/branding/logo", {"reset": True})
check(st == 200 and r.get("has_logo") is True, "B: restoring the default logo falls back to the one shipped with the program")
st, state = C.j("/api/auth-state")
check(state.get("has_logo") is True, "B: the bundled logo is served after the reset")
st, body = logo_bytes(C)
check(st == 200 and body != LOGO_A and body[:8] == b"\x89PNG\r\n\x1a\n", "B: after reset the served logo is the bundled PNG, not the imported one")
stop()
print("E2E BACKUP OK")
