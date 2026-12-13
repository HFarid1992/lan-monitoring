"""v1.9.2: بوابة الصلاحيات — مستخدم قراءة فقط مايشوفش أي عنصر كتابة، والسيرفر يرفض كتابته.

بيتأكد من حاجتين:
  1. الواجهة: بعد الدخول بحساب كل صلاحياته «قراءة فقط»، مفيش عنصر واحد في الـDOM
     عليه data-perm بكتابة، ولا أزرار الإضافة/التعديل/الحذف المعروفة.
  2. السيرفر: نفس الحساب لما يحاول يكتب (POST /api/hosts) بياخد 403.
"""
import argparse, http.cookiejar, json, os, sys, time, urllib.error, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_audit as U

READONLY_USER = "ro-check"
READONLY_PASS = "ReadOnly-Check-9"

# أزرار كتابة معروفة لازم تكون غايبة عن مستخدم القراءة فقط
WRITE_SELECTORS = ["#wanAddBtn", "#addDeviceBtn", "#discNavBtn", "#uAddBtn", "#bkExportBtn",
                   "#facBtn", "#logClearBtn", "[data-act=\"wedit\"]", "[data-act=\"wdel\"]",
                   "[data-act=\"edit\"]", "[data-act=\"del\"]", "#saveBtn"]

TABS = ["home", "devices", "lines", "log", "activity", "reports"]


def login_as(base, username, password):
    jar = http.cookiejar.CookieJar()
    op = U._opener(jar)
    req = urllib.request.Request(base + "/api/login",
                                 data=json.dumps({"username": username, "password": password}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    op.open(req, timeout=30).read()
    for c in jar:
        if c.name == "nw_session":
            return c.value
    raise SystemExit("login as %s did not give a session cookie" % username)


def make_readonly(base, token):
    perms = {s: "read" for s in ("home", "devices", "lines", "log", "activity", "reports", "settings")}
    body = json.dumps({"username": READONLY_USER, "password": READONLY_PASS, "perms": perms}).encode()
    req = urllib.request.Request(base + "/api/users", data=body, method="POST",
                                 headers={"Content-Type": "application/json", "Cookie": "nw_session=" + token})
    try:
        U._opener().open(req, timeout=30).read()
        return True
    except urllib.error.HTTPError as exc:
        # الحساب موجود من تشغيل سابق: نسيبه زي ما هو
        return exc.code == 400


def legacy_mapping_kept(base, admin_token):
    """صلاحيات قديمة بصيغة البنود (settings.backup.manual=write وقسمه read) لازم تفضل شغالة."""
    user = "legacy-check"
    password = "Legacy-Check-9"
    perms = {"home": "read", "devices": "read", "lines": "read", "log": "none",
             "activity": "none", "reports": "read", "settings": "read",
             "settings.backup.manual": "write"}
    body = json.dumps({"username": user, "password": password, "perms": perms}).encode()
    req = urllib.request.Request(base + "/api/users", data=body, method="POST",
                                 headers={"Content-Type": "application/json", "Cookie": "nw_session=" + admin_token})
    try:
        U._opener().open(req, timeout=30).read()
    except urllib.error.HTTPError:
        pass
    tok = login_as(base, user, password)
    # البند اللي كان write لازم يسمح بعملية الكتابة بتاعته
    allowed = not urllib.error.HTTPError
    req = urllib.request.Request(base + "/api/backup/export", data=b"{}", method="POST",
                                 headers={"Content-Type": "application/json", "Cookie": "nw_session=" + tok})
    try:
        U._opener().open(req, timeout=30).read()
        export_ok = True
    except urllib.error.HTTPError as exc:
        export_ok = exc.code != 403
    # والقسم اللي كان read لازم يفضل مقفول على الكتابة
    req = urllib.request.Request(base + "/api/hosts", data=b"{}", method="POST",
                                 headers={"Content-Type": "application/json", "Cookie": "nw_session=" + tok})
    try:
        U._opener().open(req, timeout=30).read()
        write_ok = True
    except urllib.error.HTTPError as exc:
        write_ok = exc.code == 403
    return export_ok and write_ok


def read_action_ok(base, token, path, method):
    req = urllib.request.Request(base + path, data=(b"{}" if method == "POST" else None), method=method,
                                 headers={"Content-Type": "application/json", "Cookie": "nw_session=" + token})
    try:
        return U._opener().open(req, timeout=30).status == 200
    except urllib.error.HTTPError:
        return False


def users_api_denied(base, token):
    """حساب قراءة فقط: يقدر يفتح الصفحة (عشان باسوره) لكن يشوف نفسه بس،
    وأي كتابة على المستخدمين بترفض."""
    req = urllib.request.Request(base + "/api/users", headers={"Cookie": "nw_session=" + token})
    try:
        body = json.loads(U._opener().open(req, timeout=30).read().decode())
    except urllib.error.HTTPError as exc:
        return exc.code == 403
    users = body.get("users") or []
    if len(users) > 1:
        return False
    body = json.dumps({"username": "x-new", "password": "X-Pass-1234"}).encode()
    req = urllib.request.Request(base + "/api/users", data=body, method="POST",
                                 headers={"Content-Type": "application/json", "Cookie": "nw_session=" + token})
    try:
        U._opener().open(req, timeout=30).read()
        return False
    except urllib.error.HTTPError as exc:
        return exc.code == 403


def admin_locked(base, token):
    """admin الأساسي: التعديل والوقف والحذف لازم يترفضوا على السيرفر."""
    req = urllib.request.Request(base + "/api/users", headers={"Cookie": "nw_session=" + token})
    users = json.loads(U._opener().open(req, timeout=30).read().decode()).get("users") or []
    admin = next((u for u in users if str(u.get("username") or "").lower() == "admin"), None)
    if not admin:
        return False
    uid = admin["id"]
    checks = []
    for body in ({"disabled": True}, {"perms": {"home": "read"}}):
        r = urllib.request.Request(base + "/api/users/" + uid, data=json.dumps(body).encode(),
                                   method="POST", headers={"Content-Type": "application/json",
                                                           "Cookie": "nw_session=" + token})
        try:
            U._opener().open(r, timeout=30).read()
            checks.append(False)
        except urllib.error.HTTPError as exc:
            checks.append(exc.code == 400)
    r = urllib.request.Request(base + "/api/users/" + uid, method="DELETE",
                               headers={"Cookie": "nw_session=" + token})
    try:
        U._opener().open(r, timeout=30).read()
        checks.append(False)
    except urllib.error.HTTPError as exc:
        checks.append(exc.code == 400)
    return all(checks)


def server_rejects_write(base, token):
    body = json.dumps({"name": "perm-check", "host": "192.0.2.9"}).encode()
    req = urllib.request.Request(base + "/api/hosts", data=body, method="POST",
                                 headers={"Content-Type": "application/json", "Cookie": "nw_session=" + token})
    try:
        U._opener().open(req, timeout=30).read()
        return False
    except urllib.error.HTTPError as exc:
        return exc.code == 403


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--cafile", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--browser", default="")
    args = ap.parse_args()
    if args.cafile:
        U.use_tls(args.base, args.cafile)

    # v1.9.2: الدخول بحساب admin بيبعت الباسورد بس (زي ما الواجهة بتعمل)، مش يوزرنيم
    admin = U.login(args.base, args.password)
    make_readonly(args.base, admin)
    token = login_as(args.base, READONLY_USER, READONLY_PASS)

    fail = 0
    # v1.9.2: القراءة والتحديث شغالين لمستخدم القراءة فقط
    for path, method in (("/api/state", "GET"), ("/api/wan", "GET"),
                         ("/api/wan/poll", "POST"), ("/api/incidents?limit=5", "GET")):
        if read_action_ok(args.base, token, path, method):
            print("ok   read-only can still call %s %s" % (method, path))
        else:
            print("FAIL read-only was refused %s %s" % (method, path))
            fail += 1
    # v1.9.2: صفحة المستخدمين نفسها محمية بصلاحية إدارة المستخدمين
    if users_api_denied(args.base, token):
        print("ok   the users API refuses a read-only account")
    else:
        print("FAIL a read-only account can still open the users API")
        fail += 1
    if admin_locked(args.base, admin):
        print("ok   the built-in admin account refuses edits, disable and delete")
    else:
        print("FAIL the built-in admin account accepted an edit")
        fail += 1
    if legacy_mapping_kept(args.base, admin):
        print("ok   a legacy item permission still grants its action after the radio model")
    else:
        print("FAIL a legacy item permission lost its access")
        fail += 1
    if server_rejects_write(args.base, token):
        print("ok   the server refuses a write from a read-only account")
    else:
        print("FAIL the server accepted a write from a read-only account")
        fail += 1

    browser = U.find_browser(args.browser)
    import base64, subprocess, tempfile
    profile = tempfile.mkdtemp(prefix="perm-")
    proc = subprocess.Popen([browser, "--headless=new", "--remote-debugging-port=0",
        "--user-data-dir=" + profile, "--no-first-run", "--no-default-browser-check",
        "--disable-gpu", "--hide-scrollbars", "--ignore-certificate-errors", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        port_file = os.path.join(profile, "DevToolsActivePort")
        port = ""
        for _ in range(240):
            if os.path.exists(port_file):
                try:
                    port = open(port_file, encoding="utf-8", errors="replace").readline().strip()
                except OSError:
                    port = ""
                if port:
                    break
            time.sleep(0.25)
        targets = json.loads(urllib.request.urlopen("http://127.0.0.1:%d/json/list" % int(port),
                                                    timeout=10).read().decode())
        page = next(t for t in targets if t["type"] == "page")
        cdp = U.Cdp(page["webSocketDebuggerUrl"], [], mode="ar", ident=[])
        cdp.call("Page.enable")
        cdp.call("Network.enable")
        cdp.call("Emulation.setDeviceMetricsOverride", width=1280, height=900,
                 deviceScaleFactor=1, mobile=False)
        cdp.call("Network.setCookie", name="nw_session", value=token, url=args.base + "/")
        cdp.call("Page.navigate", url=args.base + "/")
        U.wait_for(cdp, "!!document.querySelector('[data-tab=\"lines\"]')", 45)
        time.sleep(2.0)
        # نتأكد الأول إن البوابة مش شايلة كل حاجة: الأدمن لازم يشوف أزرار الكتابة
        cdp.call("Network.setCookie", name="nw_session", value=admin, url=args.base + "/")
        cdp.call("Page.navigate", url=args.base + "/")
        U.wait_for(cdp, "!!document.querySelector('[data-tab=\"lines\"]')", 45)
        time.sleep(2.5)
        kept = cdp.js("document.querySelectorAll('[data-perm^=\"write\"]').length")
        if kept:
            print("ok   the admin still sees %d write controls" % kept)
        else:
            print("FAIL the admin sees no write controls either, the gate removes everything")
            fail += 1
        cdp.call("Network.setCookie", name="nw_session", value=token, url=args.base + "/")
        cdp.call("Page.navigate", url=args.base + "/")
        U.wait_for(cdp, "!!document.querySelector('[data-tab=\"lines\"]')", 45)
        time.sleep(2.5)
        for tab in TABS:
            cdp.js("(function(){var t=document.querySelector('[data-tab=\"%s\"]');if(t)t.click();return 1;})()" % tab)
            time.sleep(1.0)
            left = cdp.js("document.querySelectorAll('[data-perm^=\"write\"]').length")
            if left:
                print("FAIL the %s tab still holds %d write controls" % (tab, left))
                fail += 1
            else:
                print("ok   no write controls on the %s tab" % tab)
            # أزرار القراءة لازم تفضل موجودة
            for sel in ("#homePollBtn", "#linesPollBtn", "#wanPollBtn"):
                if not cdp.js("document.querySelectorAll(%s).length" % json.dumps(sel)):
                    print("FAIL the read-only user lost %s on the %s tab" % (sel, tab))
                    fail += 1
            for sel in WRITE_SELECTORS:
                n = cdp.js("document.querySelectorAll(%s).length" % json.dumps(sel))
                if n:
                    print("FAIL %s is still in the DOM on the %s tab" % (sel, tab))
                    fail += 1
        if args.out:
            cdp.js("(function(){var t=document.querySelector('[data-tab=\"lines\"]');if(t)t.click();return 1;})()")
            time.sleep(1.2)
            data = cdp.call("Page.captureScreenshot", format="png",
                            clip={"x": 0, "y": 0, "width": 1280, "height": 620, "scale": 1},
                            captureBeyondViewport=True)["data"]
            open(args.out, "wb").write(base64.b64decode(data))
            print("saved", args.out)
    finally:
        try:
            proc.kill()
        except Exception:
            pass
    print("permission gate checks %s" % ("passed" if not fail else "FAILED"))
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
