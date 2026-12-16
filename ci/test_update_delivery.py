"""v1.7.1: how the update reaches the user, and the lines report series.

Run in the build job: python ci/test_update_delivery.py

What it proves (كل القرارات نفسها اللي الكود بياخدها، من غير شبكة ولا ويندوز):
  * الطلب من خدمة SYSTEM عمره ما بيبعت /CURRENTUSER للتسطيبة.
  * الطلب من سطح مكتب المستخدم بيفتح الويزارد هناك.
  * الطلب من جلسة صفر ومفيش مستخدم داخل: مفيش "اتفتحت" — التسطيبة بتتقدّم كتنزيل،
    ولينك التنزيل بيرجّع نفس الملف اللي اتأكدنا منه بترويسة attachment.
  * لينك التنزيل بيبطل بعد ما ينتهي، والتوكن الغلط بيترفض.
  * تقارير الخطوط: وقت الوقوع ونسبة التشغيل بيتحسبوا من أحداث الخط نفسه،
    والخط اللي لسه واقع بيتحسب لحد دلوقتي.
"""
import importlib.util
import json
import os
import shutil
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


def load_app(data_dir):
    os.environ["LANMONITORING_DATA_DIR"] = data_dir
    os.environ["LANMON_UPDATE_NO_STARTUP"] = "1"
    spec = importlib.util.spec_from_file_location("lanmon_app_delivery", APP)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


work = tempfile.mkdtemp(prefix="lanmon-delivery-")
data = os.path.join(work, "data")
os.makedirs(data, exist_ok=True)
app = load_app(data)

try:
    # ------------------------------------------------ 1) the /CURRENTUSER rule
    real_system = app._running_as_system
    try:
        app._running_as_system = lambda: True
        system_args = app._setup_args("C:\\Apps\\Lan Monitoring", include_current_user=True)
        check("/CURRENTUSER" not in system_args,
              "a SYSTEM process never passes /CURRENTUSER (%s)" % " ".join(system_args))
        check(any(a.startswith("/DIR=") for a in system_args),
              "the setup is still pointed at the same install folder")
        handoff_args = app._setup_args("C:\\Apps\\Lan Monitoring", include_current_user=False)
        check("/CURRENTUSER" not in handoff_args, "the handoff command line never passes /CURRENTUSER")
    finally:
        app._running_as_system = real_system
    user_args = app._setup_args("C:\\Apps\\Lan Monitoring", include_current_user=True)
    check("/CURRENTUSER" in user_args,
          "a request from the user's own desktop still installs for that user (%s)" % " ".join(user_args))

    # ------------------------------------- 2) the offer when nobody is signed in
    setup_path = os.path.join(work, "LanMonitoring-9.9.9-setup.exe")
    with open(setup_path, "wb") as fh:
        fh.write(b"MZ-fake-setup" * 100)
    size = os.path.getsize(setup_path)

    app.SETUP_OFFERS.clear()
    token = app.register_setup_offer(setup_path, "LanMonitoring-9.9.9-setup.exe", "9.9.9")
    got = app.get_setup_offer(token)
    check(bool(got) and got.get("path") == setup_path, "the verified setup is registered behind a token")
    check(app.get_setup_offer("not-a-real-token") is None, "an unknown token is refused")
    check(app.get_setup_offer("") is None, "an empty token is refused")

    # the handler serves the file itself, with an attachment name, to the browser
    class FakeHandler(app.Handler):
        def __init__(self, path):
            self.path = path
            self.sent = None

        def _json(self, code, obj, headers=None):
            self.sent = ("json", code, obj)

        def _send(self, code, body, ctype="application/json; charset=utf-8", headers=None):
            self.sent = ("file", code, bytes(body), ctype, dict(headers or {}))

    handler = FakeHandler("/api/update/setup?token=" + token)
    handler._handle_setup_download()
    kind, code, blob, ctype, headers = handler.sent
    check(kind == "file" and code == 200, "the download link answers with the file (%s %s)" % (kind, code))
    check(blob == open(setup_path, "rb").read(), "the download is byte for byte the verified setup")
    check("attachment" in str(headers.get("Content-Disposition") or ""),
          "the browser is told to save it (%s)" % headers.get("Content-Disposition"))
    check("LanMonitoring-9.9.9-setup.exe" in str(headers.get("Content-Disposition") or ""),
          "the saved file keeps the release name")

    handler2 = FakeHandler("/api/update/setup?token=expired")
    handler2._handle_setup_download()
    check(handler2.sent[0] == "json" and handler2.sent[1] == 410,
          "an expired or unknown link is refused with 410 (%s)" % (handler2.sent[:2],))

    # an offer that ran out of time is dropped, and its file goes with it
    app.SETUP_OFFERS[token]["at"] = time.time() - app.SETUP_OFFER_TTL - 10
    check(app.get_setup_offer(token) is None, "an old offer is not served any more")
    check(not os.path.exists(setup_path), "the old setup file is deleted with it")

    # the old offer deleted its file (that is the point), so put a fresh setup back
    with open(setup_path, "wb") as fh:
        fh.write(b"MZ-fake-setup" * 100)
    size = os.path.getsize(setup_path)

    # ------------------------------- 3) the decision: handoff when someone is in
    calls = {}

    def fake_handoff(path, args, workdir, session_id):
        calls["path"] = path
        calls["args"] = list(args)
        calls["session"] = session_id
        return True, "session %s, pid 4242" % session_id

    def fake_launch(path, args, workdir):
        calls["local"] = True
        return True

    real = (app._setup_updates_supported, app.update_check, app._http_download, app._http_read,
            app.current_session_id, app.active_console_session, app.active_console_session_detail,
            app.launch_setup_in_session, app._launch_setup, app.update_install_dir, app.FROZEN)
    try:
        app._setup_updates_supported = lambda: True
        app.FROZEN = True
        app.update_install_dir = lambda: "C:\\Apps\\Lan Monitoring"
        app.update_check = lambda force=False: {
            "ok": True, "latest": "9.9.9", "has_update": True,
            "setup_url": "http://127.0.0.1:9/setup.exe", "setup_name": "LanMonitoring-9.9.9-setup.exe",
            "sums_url": "http://127.0.0.1:9/checksums.txt"}
        digest = app.file_digest(setup_path, "md5")

        def fake_download(url, path):
            shutil.copy2(setup_path, path)
            return os.path.getsize(path)

        app._http_download = fake_download
        app._http_read = lambda url, timeout=30: (
            "LanMonitoring-9.9.9-setup.exe  %d  md5=%s\n" % (size, digest)).encode()

        # 3a) a service request with a user signed in: hand it to that session
        app.current_session_id = lambda: 0
        app.active_console_session_detail = lambda: (3, ["session 3 (active): user token ok"])
        app.launch_setup_in_session = fake_handoff
        calls.clear()
        result = app.update_apply()
        check(result.get("ok") is True and result.get("handoff") is True,
              "a request from session 0 hands the setup to the signed-in session (%s)" % result.get("error"))
        check(calls.get("session") == 3, "the handoff went to the signed-in session (%s)" % calls.get("session"))
        check("/CURRENTUSER" not in (calls.get("args") or []),
              "the SYSTEM process built that command line without /CURRENTUSER (%s)" % calls.get("args"))
        check(result.get("offer") is not True, "a real handoff is not reported as a download offer")

        # 3b) a service request with nobody signed in: offer the download, never a false success
        app.active_console_session_detail = lambda: (None, ["session 1 (active): no user token"])
        calls.clear()
        result = app.update_apply()
        check(result.get("ok") is True and result.get("offer") is True,
              "with no signed-in user the update offers the verified setup (%s)" % result.get("error"))
        check(result.get("handoff") is not True, "with no signed-in user it does not claim the wizard opened")
        check("download_url" in result and "/api/update/setup?token=" in str(result.get("download_url")),
              "the offer carries a download link (%s)" % result.get("download_url"))
        token2 = str(result.get("download_url") or "").split("token=")[-1]
        offer = app.get_setup_offer(token2)
        check(bool(offer) and os.path.exists(str(offer.get("path") or "")),
              "the offered setup is on disk and still verified")
        check(result.get("session") == 0, "the offer says which session asked (%s)" % result.get("session"))

        # 3c) a failed handoff falls back to the offer instead of pretending
        app.active_console_session_detail = lambda: (3, ["session 3 (active): user token ok"])
        app.launch_setup_in_session = lambda *a, **k: (False, "WTSQueryUserToken failed: 5")
        result = app.update_apply()
        check(result.get("offer") is True and result.get("handoff") is not True,
              "a failed handoff is reported as a download offer, not as success")

        # 3d) our own desktop: open it here
        app.current_session_id = lambda: 2
        app.launch_setup_in_session = fake_handoff
        app._launch_setup = fake_launch
        calls.clear()
        result = app.update_apply()
        check(result.get("ok") is True and result.get("handoff") is True and calls.get("local") is True,
              "from the user's own desktop the setup is opened right here")
        check(result.get("session") == 2, "the report names the session it opened in (%s)" % result.get("session"))
    finally:
        (app._setup_updates_supported, app.update_check, app._http_download, app._http_read,
         app.current_session_id, app.active_console_session, app.active_console_session_detail,
         app.launch_setup_in_session, app._launch_setup, app.update_install_dir, app.FROZEN) = real

    # ------------------------------------------- 4) the lines report series
    store = app.Store(app.BASE_DIR, data)
    app.STORE = store
    now = time.time()
    store.wan["lines"] = [
        {"id": "ln1", "name": "Line One", "ifname": "port1"},
        {"id": "ln2", "name": "Line Two", "ifname": "port2"},
    ]
    store.wan["events"] = [
        {"id": "e1", "line_id": "ln1", "line": "Line One", "at": now - 7200, "kind": "down"},
        {"id": "e2", "line_id": "ln1", "line": "Line One", "at": now - 3600, "kind": "up", "duration_s": 3600.0},
        {"id": "e3", "line_id": "ln2", "line": "Line Two", "at": now - 600, "kind": "down"},
    ]
    series = store.wan_history("day")
    rows = {row["id"]: row for row in series["lines"]}
    check(series["period"] == "day" and series["span_s"] == 86400, "the lines series uses the report periods")
    check(rows["ln1"]["down_s"] == 3600, "a line that went down and came back counts its own downtime (%s)" % rows["ln1"]["down_s"])
    check(rows["ln1"]["incidents"] == 1, "the outage is counted once (%s)" % rows["ln1"]["incidents"])
    check(rows["ln2"]["down_s"] >= 590, "a line that is still down counts up to now (%s)" % rows["ln2"]["down_s"])
    check(rows["ln2"]["availability"] < 100.0, "a line that is down now is below 100 percent (%s)" % rows["ln2"]["availability"])
    check(abs(rows["ln1"]["availability"] - (100.0 - 100.0 * 3600 / 86400.0)) < 0.2,
          "an hour down in a day is exactly that share of the day (%s)" % rows["ln1"]["availability"])
    week = store.wan_history("week")
    rows_week = {row["id"]: row for row in week["lines"]}
    check(rows_week["ln1"]["down_s"] == 3600, "the week series still counts the same outage")
    check(rows_week["ln1"]["availability"] > rows["ln1"]["availability"],
          "the same outage is a smaller share of a week than of a day")
    empty = store.wan_history("nonsense")
    check(empty["period"] == "day", "a period it does not know falls back to a day (%s)" % empty["period"])
finally:
    shutil.rmtree(work, ignore_errors=True)

if FAILS:
    print("\n%d check(s) failed:" % len(FAILS))
    for item in FAILS:
        print("  - " + item)
    sys.exit(1)
print("\nv1.7.1 update delivery checks passed")
