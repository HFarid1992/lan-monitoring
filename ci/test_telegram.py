"""End-to-end test of the chat id picker, against a fake Telegram Bot API served locally.

usage: python ci/test_telegram.py

What it proves, without touching the real Telegram API:
  * getUpdates is read with the saved token, and the chats come back with their
    titles and ids, groups/channels first and private chats last,
  * the same chat appearing in several updates shows up once, with the newest title,
  * a private chat is marked private so the user can tell it apart from a group,
  * the bot token is never echoed back in the response,
  * a rejected token (401) and an active webhook (409) both come back as a readable
    reason instead of a silent failure,
  * with no token saved the answer says so, in the language the app is set to,
  * a token typed in the field is used before anything is saved,
  * the manual Chat ID field still works and the test message still goes out.
"""
import http.cookiejar
import http.server
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "app.py")
FAILS = []

GOOD_TOKEN = "123456789:AAHtesttokenxxxxxxxxxxxxxxxx"
BAD_TOKEN = "123456780:AAHbadxxxxxtokenxxxxxxxxxxxxx"
HOOK_TOKEN = "123456781:AAHhookxxxxxtokenxxxxxxxxxxxx"

GROUP_ID = -1001234567890
GROUP2_ID = -500600700
CHANNEL_ID = -1005550001111
PRIVATE_ID = 86314133

UPDATES = [
    {"update_id": 1, "message": {"message_id": 11, "date": 1000, "text": "بوت جاي",
                                 "chat": {"id": GROUP_ID, "type": "supergroup", "title": "شبكة الشركة"}}},
    {"update_id": 2, "message": {"message_id": 12, "date": 1200, "text": "شغال",
                                 "chat": {"id": GROUP_ID, "type": "supergroup", "title": "شبكة الشركة"}}},
    {"update_id": 3, "message": {"message_id": 13, "date": 1300, "text": "/start",
                                 "chat": {"id": PRIVATE_ID, "type": "private", "first_name": "Haitham",
                                          "last_name": "Farid", "username": "hfarid"}}},
    {"update_id": 4, "channel_post": {"message_id": 14, "date": 1400, "text": "تنبيه",
                                      "chat": {"id": CHANNEL_ID, "type": "channel",
                                               "title": "تنبيهات الشركة", "username": "evas_alerts"}}},
    {"update_id": 5, "my_chat_member": {"date": 1500,
                                        "chat": {"id": GROUP2_ID, "type": "group", "title": "IT Support"}}},
    {"update_id": 6, "edited_message": {"message_id": 15, "date": 1600, "text": "معدلة",
                                        "chat": {"id": GROUP_ID, "type": "supergroup", "title": "شبكة الشركة"}}},
]

SENT = []
SEEN_QUERIES = []


def check(ok, label):
    print(("PASS  " if ok else "FAIL  ") + label)
    if not ok:
        FAILS.append(label)


def app_version():
    with open(APP, encoding="utf-8") as fh:
        match = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', fh.read())
    if not match:
        raise SystemExit("cannot read APP_VERSION from app.py")
    return match.group(1)


def free_port():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


# --------------------------------------------------------------------------
# fake Telegram Bot API
# --------------------------------------------------------------------------
class FakeBot(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        parts = parsed.path.strip("/").split("/")
        if len(parts) < 2 or not parts[0].startswith("bot"):
            self._json(404, {"ok": False, "description": "not found"})
            return
        token = parts[0][3:]
        method = parts[1]
        if method != "getUpdates":
            self._json(404, {"ok": False, "description": "not found"})
            return
        SEEN_QUERIES.append(parsed.query)
        if token == BAD_TOKEN:
            self._json(401, {"ok": False, "error_code": 401, "description": "Unauthorized"})
            return
        if token == HOOK_TOKEN:
            self._json(409, {"ok": False, "error_code": 409,
                             "description": "Conflict: can't use getUpdates method while webhook is active"})
            return
        if token != GOOD_TOKEN:
            self._json(401, {"ok": False, "error_code": 401, "description": "Unauthorized"})
            return
        self._json(200, {"ok": True, "result": UPDATES})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length).decode("utf-8", "replace")
        parsed = urllib.parse.urlparse(self.path)
        parts = parsed.path.strip("/").split("/")
        if len(parts) >= 2 and parts[1] == "sendMessage":
            SENT.append(dict(urllib.parse.parse_qsl(raw)))
            self._json(200, {"ok": True, "result": {"message_id": 99,
                                                    "chat": {"id": int(SENT[-1].get("chat_id") or 0)}}})
            return
        self._json(404, {"ok": False, "description": "not found"})


# --------------------------------------------------------------------------
# app process
# --------------------------------------------------------------------------
class Client:
    def __init__(self, base):
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def call(self, path, body=None, timeout=60):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data,
                                     method="POST" if body is not None else "GET",
                                     headers={"Content-Type": "application/json"})
        try:
            resp = self.op.open(req, timeout=timeout)
            return resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()

    def j(self, path, body=None, timeout=60):
        status, raw = self.call(path, body, timeout=timeout)
        try:
            return status, json.loads(raw.decode("utf-8", "replace")), raw
        except ValueError:
            return status, {}, raw


class App:
    def __init__(self, data_dir, bot_base):
        os.makedirs(data_dir, exist_ok=True)
        self.port = free_port()
        self.base = "http://127.0.0.1:%d" % self.port
        env = dict(os.environ)
        env["LANMONITORING_DATA_DIR"] = data_dir
        env["LANMONITORING_TELEGRAM_API"] = bot_base
        env["LANMON_UPDATE_NO_STARTUP"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        self.log = open(os.path.join(data_dir, "app-stdout.log"), "wb")
        self.proc = subprocess.Popen([sys.executable, APP, "--host", "127.0.0.1", "--no-tls",
                                      "--port", str(self.port), "--no-browser"],
                                     env=env, stdout=self.log, stderr=subprocess.STDOUT, cwd=ROOT)
        self.client = Client(self.base)
        for _ in range(120):
            time.sleep(0.25)
            try:
                urllib.request.urlopen(self.base + "/api/auth-state", timeout=2)
                return
            except Exception:
                if self.proc.poll() is not None:
                    raise SystemExit("app exited during startup (see %s/app-stdout.log)" % data_dir)
        raise SystemExit("app did not answer on %s" % self.base)

    def login(self, password="tg-test-pw-1"):
        status, _, _ = self.client.j("/api/setup", {"password": password, "password2": password})
        if status != 200:
            status, _, _ = self.client.j("/api/login", {"password": password})
        return status == 200

    def stop(self):
        try:
            self.proc.terminate()
            self.proc.wait(timeout=15)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass
        try:
            self.log.close()
        except Exception:
            pass


def main():
    bot_port = free_port()
    bot_base = "http://127.0.0.1:%d" % bot_port
    server = http.server.ThreadingHTTPServer(("127.0.0.1", bot_port), FakeBot)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    time.sleep(0.3)

    tmp = tempfile.mkdtemp(prefix="lanmon-tg-")
    app = App(os.path.join(tmp, "data1"), bot_base)
    try:
        check(app.login(), "the app started and the password was set")

        # ---- nothing saved yet: the answer says so
        status, body, _ = app.client.j("/api/telegram/chats", {})
        check(status == 400 and body.get("ok") is False, "no token saved -> 400 with a reason (%s)" % status)
        check("bot token" in (body.get("detail") or ""), "the reason mentions the missing bot token")

        # ---- a token typed in the field is used before anything is saved
        status, body, raw = app.client.j("/api/telegram/chats", {"token": GOOD_TOKEN})
        check(status == 200 and body.get("ok") is True, "a typed token works without saving anything")
        check(GOOD_TOKEN not in raw.decode("utf-8", "replace"), "the token is not echoed back in the response")
        check(any("limit=100" in q for q in SEEN_QUERIES), "getUpdates was asked with limit=100")
        check(any("allowed_updates" in q for q in SEEN_QUERIES), "getUpdates was narrowed to message and membership updates")

        # ---- save the token the way the settings page does, then the picker uses it
        status, _, _ = app.client.j("/api/settings", {"tg_token": GOOD_TOKEN, "tg_chat": str(GROUP_ID)})
        check(status == 200, "the token and a manual chat id saved")
        status, body, raw = app.client.j("/api/telegram/chats", {})
        check(status == 200 and body.get("ok") is True, "with the token saved, the picker works with an empty body")
        chats = body.get("chats") or []
        ids = [c.get("id") for c in chats]
        types = [c.get("type") for c in chats]
        check(len(chats) == 4, "four distinct chats came back (got %d: %s)" % (len(chats), ids))
        check(sorted(ids) == sorted([GROUP_ID, GROUP2_ID, CHANNEL_ID, PRIVATE_ID]), "the ids are the four chats the bot saw")
        check(ids.count(GROUP_ID) == 1, "a chat that appeared in several updates is listed once")
        check(types[:2] == ["group", "group"], "the groups come first (%s)" % types)
        check(types[-1] == "private", "the private chat comes last (%s)" % types)
        by_id = {c.get("id"): c for c in chats}
        check(by_id.get(GROUP_ID, {}).get("title") == "شبكة الشركة", "the group title is the one from Telegram")
        check(by_id.get(GROUP2_ID, {}).get("title") == "IT Support", "the plain group title is right")
        check(by_id.get(PRIVATE_ID, {}).get("title") == "Haitham Farid", "the private chat shows the person's name")
        check(by_id.get(PRIVATE_ID, {}).get("type") == "private", "the private chat is marked private, not group")
        check(by_id.get(CHANNEL_ID, {}).get("title") == "تنبيهات الشركة", "the channel title is right")
        check(all(c.get("id") is not None and c.get("title") for c in chats), "every chat has an id and a title")

        # ---- picking a chat id and saving it still works the old way
        picked = str(CHANNEL_ID)
        status, _, _ = app.client.j("/api/settings", {"tg_chat": picked, "tg_enabled": True})
        check(status == 200, "a picked chat id is accepted by the settings save")
        status, body, _ = app.client.j("/api/state")
        state = body or {}
        check((state.get("settings") or {}).get("tg_chat") == picked, "the picked id is what the app stored")
        SENT.clear()
        status, body, _ = app.client.j("/api/telegram/test", {})
        check(status == 200 and body.get("ok") is True, "the test message still goes out with the picked id")
        check(SENT and SENT[-1].get("chat_id") == picked, "the test message went to the picked chat (%s)" % (SENT[-1].get("chat_id") if SENT else "none"))

        # ---- a rejected token and an active webhook come back as a readable reason
        status, body, _ = app.client.j("/api/telegram/chats", {"token": BAD_TOKEN})
        check(status == 400 and body.get("ok") is False, "a rejected token is a clean 400")
        check("Unauthorized" in (body.get("detail") or ""), "the reason carries Telegram's own words (%s)" % (body.get("detail") or "")[:60])
        status, body, _ = app.client.j("/api/telegram/chats", {"token": HOOK_TOKEN})
        check(status == 400 and "webhook" in (body.get("detail") or ""), "an active webhook is reported, not swallowed")

        # ---- the no-token reason follows the app language
        status, _, _ = app.client.j("/api/settings", {"lang": "en", "tg_enabled": False, "clear_token": True})
        check(status == 200, "the token can be cleared once alerts are off")
        status, body, _ = app.client.j("/api/telegram/chats", {})
        check(status == 400 and "No bot token" in (body.get("detail") or ""),
              "with English set, the no-token reason is English (%s)" % (body.get("detail") or "")[:60])
        app.client.j("/api/settings", {"lang": "ar", "tg_token": GOOD_TOKEN})
    finally:
        app.stop()
        server.shutdown()

    # ---- the version label in the packaged page must be the current one
    with open(os.path.join(ROOT, "web", "index.html"), encoding="utf-8") as fh:
        html = fh.read()
    labels = re.findall(r"(?:الإصدار|Version)\s+(\d+\.\d+\.\d+)", html)
    check(len(labels) >= 2 and all(v == app_version() for v in labels),
          "the page carries the Arabic and English version labels, both %s" % app_version())
    check('id="tgChatsBtn"' in html and "/api/telegram/chats" in html,
          "the picker button and its endpoint are in the page")

    shutil.rmtree(tmp, ignore_errors=True)
    print()
    if FAILS:
        print("%d check(s) failed:" % len(FAILS))
        for name in FAILS:
            print("  - " + name)
        raise SystemExit(1)
    print("all telegram picker checks passed")


if __name__ == "__main__":
    main()
