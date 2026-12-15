"""English UI audit: every visible string in the settings list, the network
section and the update window, plus a screenshot of each one.

The dashboard translates Arabic source text through the I18N table when the UI
language is English. A string that was added without a table entry stays Arabic
in an English UI, which is exactly what happened to the data-folder row in
1.7.1. This script renders the real page in a real browser, opens those three
places, lists every text node (and every title/placeholder/aria-label) that is
still Arabic, and saves a PNG of each screen so the result can be looked at.

usage: python ci/ui_audit.py --base http://127.0.0.1:8080 --password PW --out DIR
       [--browser <path to msedge.exe/chrome.exe>]
"""
import argparse
import http.cookiejar
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ARABIC = re.compile(r"[\u0600-\u06FF]")

AUDIT_JS = r"""
(function(){
  // v1.7.6: الفحص في الاتجاهين. عربي في واجهة إنجليزي غلط، وإنجليزي في واجهة
  // عربي غلط برضه. الاستثناء الوحيد هو اللي المستخدم بيكتبه بنفسه (أسماء الأجهزة
  // والخطوط) والكلمات المحايدة اللي مبتترجمش (ms, PDF, SNMP, IP, ...).
  var MODE = "__MODE__";
  var ALLOW = __ALLOW__;
  var NEUTRAL = __NEUTRAL__;
  // v1.8.2: أسماء حقول الإعدادات اللي بتظهر في تفاصيل سجل النشاط (lang, tg_token)
  // بيانات، مش نص واجهة. بتتشال بحدود الكلمة، مش كجزء من كلمة أكبر.
  var IDENT = __IDENT__;
  var AR = /[\u0600-\u06FF]/;
  NEUTRAL.sort(function(a, b){ return b.length - a.length; });
  IDENT.sort(function(a, b){ return b.length - a.length; });
  var LATIN = /[A-Za-z]{3,}/;
  function isData(t){
    for(var i = 0; i < ALLOW.length; i++){ if(ALLOW[i] && t.indexOf(ALLOW[i]) >= 0) return true; }
    return false;
  }
  // الكلمات المحايدة: أسماء البروتوكولات والوحدات والامتدادات — نفسها في اللغتين.
  function neutral(t){
    var out = t;
    for(var i = 0; i < NEUTRAL.length; i++){ out = out.split(NEUTRAL[i]).join(" "); }
    return out;
  }
  function dropIdentifiers(t){
    for(var i = 0; i < IDENT.length; i++){
      var re = new RegExp("(^|[^A-Za-z0-9_])" + IDENT[i].replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "($|[^A-Za-z0-9_])", "g");
      t = t.replace(re, " ");
    }
    return t;
  }
  function wrong(t){
    if(!t) return false;
    if(MODE === "en") return AR.test(t);
    // مسار ملف أو لينك جوه جملة: ده بيانات (فولدر النسخة الاحتياطية، عنوان الفحص)
    if(/(:\/\/|[A-Za-z]:\\|\/[\w.+-]+\/)/.test(t)) return false;
    return LATIN.test(dropIdentifiers(neutral(t)));
  }
  var res = {missing: [], skipped: []};
  function where(node){
    var el = node.parentElement, bits = [];
    while(el && bits.length < 3){
      if(el.id) bits.push("#" + el.id);
      else if(el.className && typeof el.className === "string") bits.push("." + el.className.trim().split(/\s+/).join("."));
      else bits.push(el.tagName.toLowerCase());
      el = el.parentElement;
    }
    return bits.join(" < ");
  }
  function consider(kind, text, node){
    if(!wrong(text)) return;
    var el = node.nodeType === 1 ? node : node.parentElement;
    if(!el) return;
    if(el.closest("script, style")) return;
    if(el.closest("[data-nt], #hLang") || isData(text)){ res.skipped.push({text: (text || "").trim().slice(0, 80), where: where(node)}); return; }
    res.missing.push({kind: kind, text: (text || "").trim().slice(0, 160), where: where(node)});
  }
  var w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, null, false);
  var n;
  while((n = w.nextNode())){ consider("text", n.nodeValue || "", n); }
  var els = document.querySelectorAll("[title],[placeholder],[aria-label]");
  for(var i = 0; i < els.length; i++){
    for(var a = 0; a < 3; a++){
      var attr = ["title", "placeholder", "aria-label"][a];
      consider(attr, els[i].getAttribute(attr) || "", els[i]);
    }
  }
  return res;
})()
"""


# كلمات بتفضل زي ما هي في اللغتين: أسماء بروتوكولات ووحدات وامتدادات ملفات.
NEUTRAL_WORDS = [
    "Mbps", "Kbps", "Gbps", "ms", "GB", "MB", "KB", "TB", "GHz", "MHz",
    "CSV", "PDF", "SNMP", "TCP", "UDP", "HTTP", "HTTPS", "ICMP", "DNS", "DHCP",
    "ARP", "LLDP", "LAN", "WAN", "VLAN", "MAC", "OID", "API", "URL", "ID", "IDs",
    "IP", "IPs", "ifIndex", "Port", "Ping", "ping", "OK", "JSON", "json", "txt",
    "APPDATA", "LanMonitoring", "Lan", "Monitoring", "Windows", "Telegram",
    "GitHub", "Excel", "RESTORE", "EVAS", "PDFs", "CSV,", "ms,",
    # أسماء منتجات ومصطلحات فنية بتفضل زي ما هي في اللغتين
    "Sophos", "syslog", "community", "SNMP", "ChaCha20", "Poly1305", "BotFather",
    # v1.9.23: مصطلحات شاشة السوفوس اللي بنقول للمستخدم يفعّلها بنفس الاسم
    "Log firewall traffic", "Firewall traffic", "Firewall", "firewall", "traffic",
    "PNG", "JPG", "WEBP", "GIF", "backups", "hosts.json", "incidents.json",
    "wan.json", "settings.json", "checksums.txt", "seed.json", "lanmonitoring.log",
    "logs/", "http://", "https://", "www.", "gstatic", "generate_204", "public",
    "English", "\u0627\u0644\u0639\u0631\u0628\u064a\u0629", "erp.company.local",
    "AAH", "Mbps", "min", "max", "services.msc", "msc", "Startup", "Chat ID",
    "crt", "pem", "der", "Backups", "https", "http", "README", "readme",
    "PowerShell", "Run with PowerShell", "powershell", "ps1",
    # v1.9.5: «Backup» اتشال من هنا — دي كانت تسمية قسم مش كلمة محايدة، وكانت
    # بتخلي الفحص يعدي على رأس قسم إنجليزي في واجهة عربي.
]


# الأطول الأول: عشان "hosts.json" تتشال قبل "json" و"checksums.txt" قبل "txt".
NEUTRAL_WORDS.sort(key=len, reverse=True)


# v1.7.6: الأداة بتتكلم HTTPS بشهادة موقعة ذاتيًا لكل تسطيب. الفحص بيقبل الشهادة
# دي بالذات (--cafile) أو بيتجاهل التحقق (--insecure) لو مش معانا.
SSL_CONTEXT = None


def use_tls(base, cafile="", insecure=False):
    global SSL_CONTEXT
    if not base.lower().startswith("https"):
        SSL_CONTEXT = None
        return
    if cafile:
        SSL_CONTEXT = ssl.create_default_context(cafile=cafile)
    elif insecure:
        SSL_CONTEXT = ssl._create_unverified_context()
    else:
        SSL_CONTEXT = ssl.create_default_context()


def _opener(jar=None):
    handlers = []
    if jar is not None:
        handlers.append(urllib.request.HTTPCookieProcessor(jar))
    if SSL_CONTEXT is not None:
        handlers.append(urllib.request.HTTPSHandler(context=SSL_CONTEXT))
    return urllib.request.build_opener(*handlers)


def find_browser(explicit):
    if explicit:
        return explicit
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    raise SystemExit("no browser found; pass --browser")


class Cdp:
    def __init__(self, ws_url, allow=None, mode="en", ident=None):
        self.allow = allow or []
        self.ident = ident or []
        self.mode = mode
        import websocket  # websocket-client
        self.ws = websocket.create_connection(ws_url, timeout=120)
        self.next_id = 0

    def call(self, method, **params):
        self.next_id += 1
        self.ws.send(json.dumps({"id": self.next_id, "method": method, "params": params}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == self.next_id:
                if "error" in msg:
                    raise RuntimeError("%s: %s" % (method, msg["error"]))
                return msg.get("result", {})

    def audit(self):
        js = (AUDIT_JS
              .replace("__ALLOW__", json.dumps(self.allow, ensure_ascii=False))
              .replace("__IDENT__", json.dumps(self.ident, ensure_ascii=False))
              .replace("__NEUTRAL__", json.dumps(NEUTRAL_WORDS, ensure_ascii=False))
              .replace("__MODE__", self.mode))
        return self.js(js)

    def js(self, expression):
        res = self.call("Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True)
        if res.get("exceptionDetails"):
            detail = res["exceptionDetails"]
            raise RuntimeError("JS error: %s" % (detail.get("exception", {}).get("description") or detail))
        return res.get("result", {}).get("value")

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass


def login(base, password):
    jar = http.cookiejar.CookieJar()
    op = _opener(jar)

    def post(path, body):
        req = urllib.request.Request(base + path, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            return op.open(req, timeout=30).status, op.open(urllib.request.Request(base + "/api/auth-state")).status
        except urllib.error.HTTPError as e:
            return e.code, None

    state = json.loads(op.open(base + "/api/auth-state", timeout=30).read().decode())
    if state.get("needs_setup"):
        post("/api/setup", {"password": password, "password2": password})
    post("/api/login", {"password": password})
    for c in jar:
        if c.name == "nw_session":
            return c.value
    raise SystemExit("login did not give a session cookie")


def set_lang(base, token, lang):
    body = json.dumps({"lang": lang}).encode()
    req = urllib.request.Request(base + "/api/settings", data=body, method="POST",
                                 headers={"Content-Type": "application/json",
                                          "Cookie": "nw_session=" + token})
    _opener().open(req, timeout=30).read()


def data_strings(base, token):
    """The user's own device names, so they are not reported as untranslated copy."""
    req = urllib.request.Request(base + "/api/state", headers={"Cookie": "nw_session=" + token})
    try:
        state = json.loads(_opener().open(req, timeout=30).read().decode("utf-8"))
    except Exception:
        return []
    names = []
    for host in state.get("hosts") or []:
        for key in ("name", "label", "host"):
            value = (host or {}).get(key)
            if isinstance(value, str) and value.strip() and value not in names:
                names.append(value.strip())
    # v1.7.6: أسماء خطوط الإنترنت برضه بيانات المستخدم، مش نصوص واجهة.
    for line in state.get("wan") or state.get("lines") or []:
        for key in ("name", "label"):
            value = (line or {}).get(key)
            if isinstance(value, str) and value.strip() and value not in names:
                names.append(value.strip())
    settings = state.get("settings") or {}
    brand = settings.get("brand_name")
    if isinstance(brand, str) and brand.strip() and brand not in names:
        names.append(brand.strip())
    return names


def identifier_strings(base, token):
    """أسماء حقول الإعدادات — بتظهر في تفاصيل سجل النشاط، وهي بيانات مش نص واجهة."""
    req = urllib.request.Request(base + "/api/state", headers={"Cookie": "nw_session=" + token})
    try:
        state = json.loads(_opener().open(req, timeout=30).read().decode("utf-8"))
    except Exception:
        return []
    keys = [str(key) for key in (state.get("settings") or {}).keys()]
    return [key for key in keys if key and len(key) > 2]


def wait_for(cdp, expression, seconds=30):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if cdp.js(expression):
                return True
        except Exception:
            pass
        time.sleep(0.25)
    return False


def click_action(cdp, ident):
    """الزرار ممكن يكون في القائمة الجانبية (data-act) أو على الصفحة (id)."""
    cdp.js("""(function(){var b=document.querySelector('[data-act="%s"]')||document.getElementById('%s'); if(b) b.click();})()""" % (ident, ident))


def shot(cdp, path, selector=None, pad=8):
    clip = None
    if selector:
        # إحداثيات الصفحة مش إحداثيات الشاشة: لو الصفحة متزحزحة، أو العنصر جوه
        # حاوية بتتزحزح لوحدها، الصورة كانت بتطلع فاضية.
        box = cdp.js("""(function(){var e=document.querySelector(%s); if(!e) return null;
            var r=e.getBoundingClientRect();
            return {x:r.x+window.scrollX,y:r.y+window.scrollY,width:r.width,height:r.height};})()""" % json.dumps(selector))
        if box and box.get("width"):
            clip = {"x": max(box["x"] - pad, 0), "y": max(box["y"] - pad, 0),
                    "width": box["width"] + pad * 2, "height": box["height"] + pad * 2, "scale": 1}
    # من غير قص، بنصوّر اللي على الشاشة بالظبط. «captureBeyondViewport» مع صفحة
    # عربية (rtl) كان بيرجّع صورة فاضية تقريبًا.
    params = {"format": "png", "captureBeyondViewport": bool(clip)}
    if clip:
        params["clip"] = clip
    data = cdp.call("Page.captureScreenshot", **params)["data"]
    import base64
    with open(path, "wb") as fh:
        fh.write(base64.b64decode(data))
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--browser", default="")
    ap.add_argument("--cafile", default="", help="the certificate the app generated (for https)")
    ap.add_argument("--insecure", action="store_true", help="do not verify the certificate")
    ap.add_argument("--lang", choices=["en", "ar"], default="en")
    ap.add_argument("--width", type=int, default=480)
    ap.add_argument("--height", type=int, default=1000)
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    use_tls(args.base, args.cafile, args.insecure)
    token = login(args.base, args.password)
    set_lang(args.base, token, args.lang)
    # v1.7.6: بيانات الاختبار نفسه (ردود SNMP والاكتشاف المتجاوب عليها تحت) مش نصوص واجهة.
    identifiers = identifier_strings(args.base, token)
    allow = data_strings(args.base, token) + [
        "read failed", "erp", "erp.company.local", "192.168.1.10", "192.168.1.11",
        "192.168.1.0/24", "aa:bb:cc:dd:ee:01", "Port1", "Port2", "lo", "WAN", "WAN2",
        # v1.9.3: أسماء الشاشات في السوفوس نفسه — بيانات، مش نص واجهة عندنا
        "Gateway IP", "Gateway name", "Network > Interfaces", "IPv4",
        "Backup Line B",
    ]
    browser = find_browser(args.browser)
    profile = tempfile.mkdtemp(prefix="uiaudit-")
    proc = subprocess.Popen([browser, "--headless=new", "--remote-debugging-port=0",
                             "--user-data-dir=" + profile, "--no-first-run", "--no-default-browser-check",
                             "--disable-gpu", "--hide-scrollbars", "--ignore-certificate-errors", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        port_file = os.path.join(profile, "DevToolsActivePort")
        # v1.7.9: الملف بيظهر قبل ما يتكتب أحيانًا، وعلى ويندوز بيتقفل للحظة
        # فالقراءة بترمي PermissionError. بنعيد المحاولة بدل ما الفحص يقع.
        port_text = ""
        for _ in range(240):
            if os.path.exists(port_file):
                try:
                    with open(port_file, "r", encoding="utf-8", errors="replace") as fh:
                        port_text = fh.readline().strip()
                except OSError:
                    port_text = ""
                if port_text:
                    break
            time.sleep(0.25)
        if not port_text:
            raise RuntimeError("the browser did not write its debugging port file")
        port = int(port_text)
        targets = json.loads(urllib.request.urlopen("http://127.0.0.1:%d/json/list" % port, timeout=10).read().decode())
        page = next(t for t in targets if t.get("type") == "page")
        cdp = Cdp(page["webSocketDebuggerUrl"], allow, mode=args.lang, ident=identifiers)
        cdp.call("Page.enable")
        cdp.call("Network.enable")
        cdp.call("Emulation.setDeviceMetricsOverride", width=args.width, height=args.height,
                 deviceScaleFactor=1, mobile=False)
        cdp.call("Network.setCookie", name="nw_session", value=token, url=args.base + "/")
        cdp.call("Page.navigate", url=args.base + "/")
        if not wait_for(cdp, "!!document.querySelector('#setBtn')", 45):
            raise SystemExit("the dashboard did not load")
        wait_for(cdp, "(function(){var s=document.querySelector('.sstate[data-for=\"network\"]'); return s && s.textContent.trim().length>0;})()", 20)
        time.sleep(1.5)

        report = {}
        # ---- the whole page, hidden sections included
        report["whole_page"] = cdp.audit()

        # ---- the settings list
        cdp.js("document.querySelector('#setBtn').click()")
        wait_for(cdp, "!document.querySelector('#setList').classList.contains('hidden')", 15)
        time.sleep(0.6)
        report["settings_list"] = cdp.audit()
        shot(cdp, os.path.join(args.out, "settings-list.png"), "#setList")
        report["settings_list_text"] = cdp.js("document.querySelector('#setList').innerText")

        # ---- Backup & Restore, and the factory default action inside it
        cdp.js("document.querySelector('#setBack').click()")
        time.sleep(0.6)
        # v1.8.9: قسم النسخ بقى أربع بنود — بنفتح «نسخة احتياطية يدوية» وبنفحص القسم كله
        cdp.js("document.querySelector('[data-set=\"backup.manual\"]').click()")
        time.sleep(0.8)
        # v1.7.3: القسم بيكمل رسمه بعد ما يتفتح، ولو الصورة اتاخدت قبل كده بتطلع
        # فاضية (خصوصًا في العربي، اللوحة بتقف على اليمين وبتفضل ضيقة).
        wait_for(cdp, """(function(){var p=document.querySelector('[data-sec="backup"]');
            if(!p) return false; var r=p.getBoundingClientRect();
            return r.width > 300 && (p.innerText || '').trim().length > 100;})()""", 20)
        time.sleep(0.6)
        report["backup_section"] = cdp.audit()
        report["backup_section_text"] = cdp.js("document.querySelector('[data-sec=\"backup\"]').innerText")
        shot(cdp, os.path.join(args.out, "settings-backup.png"))
        # v1.8.9: شاشة إعادة ضبط المصنع بقت لوحدها
        cdp.js("document.querySelector('[data-set=\"backup.factory\"]').click()")
        time.sleep(0.8)
        report["factory_section"] = cdp.audit()

        # v1.8.9: قسم النسخ بقى أربع بنود، وكل واحد شاشته لوحده. خانت الباسورد
        # عايشة جوه «نسخة احتياطية تلقائية»، فلازم نرجع لها قبل ما نفحصها.
        cdp.js("document.querySelector('[data-set=\"backup.auto\"]').click()")
        wait_for(cdp, """(function(){var p=document.querySelector('[data-sec="backup"][data-sub="auto"]');
            if(!p) return false; var r=p.getBoundingClientRect(); return r.width > 300;})()""", 20)
        time.sleep(0.6)

        # ---- v1.7.3: the automatic backup password box. بنفتح المفتاح عشان
        # الخانتين يبانوا، وبنصوّرهم، وبنفشل لو النص فضل عربي في واجهة إنجليزي.
        cdp.js("""(function(){var t=document.querySelector('#sAutoBackupPw');
            if(t){t.checked=true; t.dispatchEvent(new Event('change'));}})()""")
        time.sleep(0.6)
        cdp.js("(function(){var b=document.querySelector('#abPwBox'); if(b) b.scrollIntoView({block:'center'});})()")
        time.sleep(0.5)
        report["auto_backup_pw"] = cdp.js(r"""(function(){
            var box = document.querySelector('#abPwBox');
            if(!box) return {missing: true};
            var one = document.querySelector('#sAutoBackupPw1');
            var two = document.querySelector('#sAutoBackupPw2');
            var r = box.getBoundingClientRect(), st = getComputedStyle(box);
            return {visible: (!box.classList.contains('hidden') && st.display !== 'none'
                              && r.height > 0 && r.width > 0),
                    text: box.innerText,
                    fields: !!one && !!two,
                    types: [one ? one.type : "", two ? two.type : ""],
                    min_note: /8/.test(box.innerText || "")};
        })()""")
        shot(cdp, os.path.join(args.out, "settings-backup-password.png"), "#abPwBox")
        cdp.js("""(function(){var t=document.querySelector('#sAutoBackupPw');
            if(t){t.checked=false; t.dispatchEvent(new Event('change'));}})()""")
        time.sleep(0.4)

        # ---- the Log badge: hidden at zero, shown only when something is unread.
        # بنعلّم الحوادث كلها كمقروءة الأول، عشان نشوف حالة الصفر بنفس الطريقة
        # اللي المستخدم بيوصلها.
        cdp.js("""fetch('/api/incidents/read', {method:'POST',
            headers:{'Content-Type':'application/json'}, body: JSON.stringify({all:true})}).then(function(){})""")
        time.sleep(2.0)
        cdp.js("location.reload()")
        wait_for(cdp, "!!document.querySelector('#setBtn')", 40)
        time.sleep(2.0)
        report["log_badge"] = cdp.js(r"""(function(){
            var b = document.querySelector('#logBadge');
            if(!b) return {missing: true};
            var r = b.getBoundingClientRect(), st = getComputedStyle(b);
            return {cls: b.className, text: b.textContent, display: st.display,
                    w: Math.round(r.width), h: Math.round(r.height),
                    hidden: b.classList.contains('hidden'),
                    box: (r.width > 0 && r.height > 0 && st.display !== 'none')};
        })()""")
        # v1.7.3: صفر معناه مفيش شارة خالص — لا صندوق، ولا «0» باهت
        badge = report["log_badge"] or {}
        report["log_badge"]["hidden_when_zero"] = (
            bool(badge.get("hidden")) and not badge.get("box") and (badge.get("text") or "") == "")
        shot(cdp, os.path.join(args.out, "sidebar.png"), ".snav")

        # ---- the folder browser: the native dialog cannot open from a service process
        cdp.js("document.querySelector('#sAutoBackupPick').click()")
        wait_for(cdp, "!document.querySelector('#dirModal').classList.contains('hidden')", 15)
        wait_for(cdp, "document.querySelectorAll('#dirList .dirrow').length > 0", 25)
        time.sleep(0.5)
        report["folder_browser"] = cdp.audit()
        report["folder_browser_rows"] = cdp.js("document.querySelectorAll('#dirList .dirrow').length")
        report["folder_browser_path"] = cdp.js("document.querySelector('#dirPath').textContent")
        shot(cdp, os.path.join(args.out, "folder-browser.png"), "#dirModal")
        cdp.js("""(function(){
            var rows = document.querySelectorAll('#dirList .dirrow');
            if(rows.length) rows[rows.length - 1].click();
        })()""")
        time.sleep(1.5)
        report["folder_browser_inside_path"] = cdp.js("document.querySelector('#dirPath').textContent")
        report["folder_browser_inside_rows"] = cdp.js("document.querySelectorAll('#dirList .dirrow').length")
        shot(cdp, os.path.join(args.out, "folder-browser-inside.png"), "#dirModal")
        cdp.js("document.querySelector('#dirUse').click()")
        time.sleep(0.4)
        report["folder_field_after_use"] = cdp.js("document.querySelector('#sAutoBackupDir').value")
        report["folder_modal_closed"] = cdp.js("document.querySelector('#dirModal').classList.contains('hidden')")

        # ---- v1.9.5: the factory default choices are on the page itself, not in a modal
        cdp.js("document.querySelector('[data-set=\"backup.factory\"]').click()")
        wait_for(cdp, "!!document.querySelector('#facTree .fac-item')", 15)
        time.sleep(0.5)
        report["factory_dialog"] = cdp.audit()
        report["factory_dialog_text"] = cdp.js(
            "document.querySelector('[data-sec=\"backup\"][data-sub=\"factory\"]').innerText")
        report["factory_nothing_ticked_disabled"] = cdp.js("document.querySelector('#facGo').disabled")
        shot(cdp, os.path.join(args.out, "factory-default-empty.png"),
             '[data-sec="backup"][data-sub="factory"]')

        cdp.js("""(function(){
            ['fac_devices','fac_readings'].forEach(function(id){
                var el = document.getElementById(id);
                el.checked = true;
                el.dispatchEvent(new Event('change', {bubbles: true}));
            });
        })()""")
        time.sleep(0.4)
        report["factory_partial"] = {
            "typed_box_hidden": cdp.js("document.querySelector('#facTypeBox').classList.contains('hidden')"),
            "button_enabled": cdp.js("!document.querySelector('#facGo').disabled"),
            "button_label": cdp.js("document.querySelector('#facGo').textContent.trim()"),
        }
        shot(cdp, os.path.join(args.out, "factory-default-partial.png"),
             '[data-sec="backup"][data-sub="factory"]')

        cdp.js("""(function(){
            var boxes = document.querySelectorAll('#facTree input[type=checkbox]');
            for(var i = 0; i < boxes.length; i++){
                boxes[i].checked = true;
                boxes[i].dispatchEvent(new Event('change', {bubbles: true}));
            }
        })()""")
        time.sleep(0.4)
        report["factory_all"] = {
            "typed_box_shown": cdp.js("!document.querySelector('#facTypeBox').classList.contains('hidden')"),
            "button_disabled_before_typing": cdp.js("document.querySelector('#facGo').disabled"),
            "button_label": cdp.js("document.querySelector('#facGo').textContent.trim()"),
        }
        shot(cdp, os.path.join(args.out, "factory-default-all.png"),
             '[data-sec="backup"][data-sub="factory"]')
        cdp.js("""(function(){
            var t = document.querySelector('#facType');
            t.value = 'RESTORE';
            t.dispatchEvent(new Event('input', {bubbles: true}));
        })()""")
        time.sleep(0.3)
        report["factory_all"]["button_enabled_after_typing"] = cdp.js("!document.querySelector('#facGo').disabled")
        shot(cdp, os.path.join(args.out, "factory-default-typed.png"),
             '[data-sec="backup"][data-sub="factory"]')
        # نرجّع الاختيارات زي ما كانت قبل ما نكمل
        cdp.js("""(function(){
            var boxes = document.querySelectorAll('#facTree input[type=checkbox]');
            for(var i = 0; i < boxes.length; i++){
                boxes[i].checked = false;
                boxes[i].dispatchEvent(new Event('change', {bubbles: true}));
            }
        })()""")
        cdp.js("document.querySelector('#setModal').classList.add('hidden')")
        time.sleep(0.4)

        # ---- the update window, with the settings modal out of the way
        cdp.js("document.querySelector('#setModal').classList.add('hidden')")
        cdp.js("document.querySelector('#updBtn').click()")
        wait_for(cdp, "!document.querySelector('#updModal').classList.contains('hidden')", 15)
        time.sleep(1.0)
        report["update_window"] = cdp.audit()
        report["update_modal_text"] = cdp.js("document.querySelector('#updModal').innerText")
        shot(cdp, os.path.join(args.out, "update-window.png"), "#updModal")

        # ---- the download offer, the way 1.7.1 shows it (same strings, forced visible)
        cdp.js("""(function(){
            var box = document.querySelector('#updOfferBox');
            if(box) box.classList.remove('hidden');
        })()""")
        time.sleep(0.4)
        report["download_offer"] = cdp.audit()
        report["download_offer_text"] = cdp.js("document.querySelector('#updOfferBox').innerText")
        shot(cdp, os.path.join(args.out, "download-offer.png"), "#updModal")

        # ---- every link that leaves the app opens in a new tab, so a form in progress survives
        report["external_links"] = cdp.js(r"""(function(){
            var bad = [];
            var links = document.querySelectorAll('a[href]');
            for(var i = 0; i < links.length; i++){
                var a = links[i], href = a.getAttribute('href') || '';
                if(!href || href.charAt(0) === '#' || href.indexOf('javascript:') === 0) continue;
                var external = /^https?:/i.test(href);
                var sameTab = a.getAttribute('target') !== '_blank';
                var noRel = (a.getAttribute('rel') || '').indexOf('noopener') < 0;
                if(external && (sameTab || noRel)) bad.push(href);
            }
            return bad;
        })()""")

        # ---- v1.7.4: كل تاب وكل مودال، واحد واحد، بصورة وفحص نصوص.
        # الشكوى كانت نص عربي جنب زرار «اقرأ واجهات الفايروول (SNMP)» في مودال
        # «إضافة خط إنترنت»، والنص ده كان بيتبني بالجمع (رقم + مفتاح جدول)، فمفيش
        # ترجمة بتلاقيه. عشان كده بنفتح كل شاشة وبنمشي على نصوصها بالـDOM.
        cdp.js("document.querySelectorAll('.overlay').forEach(function(o){o.classList.add('hidden');})")
        time.sleep(0.5)
        screens = {}
        for tab in ("home", "devices", "lines", "log", "activity", "reports"):
            cdp.js("""(function(){var b=document.querySelector('[data-tab="%s"]'); if(b) b.click();})()""" % tab)
            time.sleep(1.6)
            screens["tab_" + tab] = cdp.audit()
            shot(cdp, os.path.join(args.out, "tab-%s.png" % tab))

        # ---- v1.8.3: قوائم التاب النشط بتفضل مفتوحة والاختيار مش بيقفلها
        subnav = {}
        for tab, pane_attr, panes in (("log", "data-logs", ("wan", "hist")),
                                      ("devices", "data-act", ("discNavBtn",)),
                                      ("lines", "data-act", ("diagBtn",))):
            cdp.js("""(function(){var b=document.querySelector('[data-tab="%s"]'); if(b) b.click();})()""" % tab)
            time.sleep(1.0)
            subnav[tab] = {"open_before": cdp.js(
                """(function(){var n=document.querySelector('#tabs .subnav[data-sub="%s"]');"""
                """ return !!(n && !n.classList.contains('hidden'));})()""" % tab)}
            for pane in panes:
                if pane_attr == "data-logs":
                    cdp.js("""(function(){var b=document.querySelector('#tabs .subnav .setrow[data-logs="%s"]'); if(b) b.click();})()""" % pane)
                else:
                    cdp.js("""(function(){var b=document.getElementById('%s'); if(b) b.click();})()""" % pane)
                    time.sleep(0.6)
                    cdp.js("""(function(){document.querySelectorAll('.overlay').forEach(function(o){o.classList.add('hidden');});})()""")
                time.sleep(0.6)
            subnav[tab]["open_after"] = cdp.js(
                """(function(){var n=document.querySelector('#tabs .subnav[data-sub="%s"]');"""
                """ return !!(n && !n.classList.contains('hidden'));})()""" % tab)
        report["subnav_holds"] = subnav

        # ---- v1.8.2: السجل أربع صفحات، فبنفحص كل واحدة لوحدها
        cdp.js("""(function(){var b=document.querySelector('[data-tab="log"]'); if(b) b.click();})()""")
        time.sleep(1.2)
        for pane in ("incidents", "wan", "hist", "app"):
            cdp.js("""(function(){var b=document.querySelector('#tabs .subnav .setrow[data-logs="%s"]'); if(b) b.click();})()""" % pane)
            time.sleep(1.6)
            screens["tab_log_" + pane] = cdp.audit()
            shot(cdp, os.path.join(args.out, "tab-log-%s.png" % pane))

        # ---- مودال الجهاز: فاضي، وبعدين كل نوع فحص عشان شرحه يترسم
        cdp.js("""(function(){var b=document.querySelector('[data-tab="devices"]'); if(b) b.click();})()""")
        time.sleep(1.0)
        click_action(cdp, "addDeviceBtn")
        wait_for(cdp, "!document.querySelector('#hostModal').classList.contains('hidden')", 15)
        time.sleep(0.8)
        report["host_modal"] = cdp.audit()
        shot(cdp, os.path.join(args.out, "modal-host.png"), "#hostModal")
        for kind in ("tcp", "http"):
            cdp.js("""(function(){var k=document.querySelector('#fKind');
                if(k){k.value=%s; k.dispatchEvent(new Event('change'));}})()""" % json.dumps(kind))
            time.sleep(0.6)
            screens["host_kind_" + kind] = cdp.audit()
            shot(cdp, os.path.join(args.out, "modal-host-%s.png" % kind), "#hostModal")
        cdp.js("""(function(){var b=document.querySelector('#cancelBtn'); if(b) b.click();})()""")
        time.sleep(0.4)

        # ---- مودال خط الإنترنت، مع قراءة SNMP متجاوب عليها من الاختبار نفسه
        click_action(cdp, "wanAddBtn")
        wait_for(cdp, "!document.querySelector('#wanModal').classList.contains('hidden')", 15)
        time.sleep(0.8)
        report["wan_modal"] = cdp.audit()
        shot(cdp, os.path.join(args.out, "modal-wan.png"), "#wanModal")
        cdp.js(r"""(function(){
            window.__realFetch = window.fetch;
            window.fetch = function(url, opts){
                if(String(url).indexOf('/api/wan/walk') >= 0){
                    return Promise.resolve(new Response(JSON.stringify({interfaces: [
                        {ifindex: 1, descr: "lo", alias: "", name: "lo", oper: "up", speed_mbps: 10},
                        {ifindex: 6, descr: "Port1", alias: "WAN", name: "Port1", oper: "up", speed_mbps: 1000, added: true},
                        {ifindex: 7, descr: "Port2", alias: "", name: "Port2", oper: "down", speed_mbps: null}
                    ]}), {status: 200, headers: {"Content-Type": "application/json"}}));
                }
                return window.__realFetch.apply(this, arguments);
            };
        })()""")
        cdp.js("document.querySelector('#wanWalkBtn').click()")
        wait_for(cdp, "document.querySelectorAll('#wanWalkBody tr').length > 0", 20)
        time.sleep(0.6)
        report["wan_walk"] = cdp.audit()
        report["wan_walk_msg"] = cdp.js("document.querySelector('#wanWalkMsg').textContent")
        shot(cdp, os.path.join(args.out, "modal-wan-interfaces.png"), "#wanModal")
        cdp.js(r"""(function(){
            window.fetch = function(url, opts){
                if(String(url).indexOf('/api/wan/walk') >= 0){
                    return Promise.resolve(new Response(JSON.stringify({interfaces: []}),
                        {status: 200, headers: {"Content-Type": "application/json"}}));
                }
                return window.__realFetch.apply(this, arguments);
            };
        })()""")
        cdp.js("document.querySelector('#wanWalkBtn').click()")
        time.sleep(1.4)
        report["wan_walk_empty"] = cdp.audit()
        report["wan_walk_empty_msg"] = cdp.js("document.querySelector('#wanWalkMsg').textContent")
        cdp.js(r"""(function(){
            window.fetch = function(url, opts){
                if(String(url).indexOf('/api/wan/walk') >= 0){
                    return Promise.resolve(new Response(JSON.stringify({error: "read failed"}),
                        {status: 500, headers: {"Content-Type": "application/json"}}));
                }
                return window.__realFetch.apply(this, arguments);
            };
        })()""")
        cdp.js("document.querySelector('#wanWalkBtn').click()")
        time.sleep(1.4)
        report["wan_walk_error"] = cdp.audit()
        cdp.js("window.fetch = window.__realFetch;")
        cdp.js("""(function(){var b=document.querySelector('#wanCancel'); if(b) b.click();})()""")
        time.sleep(0.4)

        # ---- مودال الاكتشاف، مع نتيجة متجاوب عليها عشان صفوفه وأزراره تترسم
        click_action(cdp, "discBtn")
        wait_for(cdp, "!document.querySelector('#discModal').classList.contains('hidden')", 15)
        time.sleep(0.6)
        report["discover_modal"] = cdp.audit()
        shot(cdp, os.path.join(args.out, "modal-discover.png"), "#discModal")
        cdp.js(r"""(function(){
            window.fetch = function(url, opts){
                if(String(url).indexOf('/api/discover') >= 0){
                    return Promise.resolve(new Response(JSON.stringify({subnet: "192.168.1.0/24", elapsed_s: 7,
                        hosts: [
                          {ip: "192.168.1.10", hostname: "erp", mac: "aa:bb:cc:dd:ee:01", ports: [80, 443],
                           kind: "server", monitored: false,
                           check: {kind: "ping", target: "192.168.1.10", port: null}},
                          {ip: "192.168.1.11", hostname: "", mac: "", ports: [],
                           kind: "printer", monitored: true,
                           check: {kind: "tcp", target: "192.168.1.11", port: 9100}}
                        ]}), {status: 200, headers: {"Content-Type": "application/json"}}));
                }
                return window.__realFetch.apply(this, arguments);
            };
        })()""")
        cdp.js("document.querySelector('#dScanBtn').click()")
        wait_for(cdp, "document.querySelectorAll('#dBody tr').length > 0", 20)
        time.sleep(0.8)
        cdp.js("""(function(){var c=document.querySelector('#dBody input[type=checkbox]');
            if(c){c.checked=true; c.dispatchEvent(new Event('change',{bubbles:true}));}})()""")
        time.sleep(0.5)
        report["discover_results"] = cdp.audit()
        report["discover_add_btn"] = cdp.js("document.querySelector('#dAddBtn').textContent")
        shot(cdp, os.path.join(args.out, "modal-discover-results.png"), "#discModal")
        cdp.js("window.fetch = window.__realFetch;")
        cdp.js("""(function(){var b=document.querySelector('#dClose'); if(b) b.click();})()""")
        time.sleep(0.4)
        report["screens"] = screens

        # ---- the saved language and theme must survive a reload, a tab switch and a modal.
        # ده اللي المستخدم شافه: الصفحة كانت عربي وبعد ما فتح حاجة بقت إنجليزي.
        expected_dir = "rtl" if args.lang == "ar" else "ltr"
        expected_theme = cdp.js("document.documentElement.getAttribute('data-theme')")
        before = cdp.js("document.documentElement.getAttribute('dir')")
        cdp.js("location.reload()")
        wait_for(cdp, "!!document.querySelector('#setBtn')", 45)
        time.sleep(2.0)
        after_reload = cdp.js("document.documentElement.getAttribute('dir')")
        theme_after_reload = cdp.js("document.documentElement.getAttribute('data-theme')")
        cdp.js("document.querySelector('[data-tab=\"log\"]').click()")
        time.sleep(1.0)
        after_tab = cdp.js("document.documentElement.getAttribute('dir')")
        cdp.js("document.querySelector('[data-tab=\"home\"]').click()")
        cdp.js("document.querySelector('#setBtn').click()")
        time.sleep(1.0)
        after_modal = cdp.js("document.documentElement.getAttribute('dir')")
        theme_after_modal = cdp.js("document.documentElement.getAttribute('data-theme')")
        label = cdp.js("(document.querySelector('#setBtn .tlabel') || {}).textContent")
        report["language_persist"] = {
            "expected_dir": expected_dir, "before": before, "after_reload": after_reload,
            "after_tab": after_tab, "after_modal": after_modal,
            "theme_expected": expected_theme, "theme_after_reload": theme_after_reload,
            "theme_after_modal": theme_after_modal, "settings_label": label,
        }
        held = all(value == expected_dir for value in (before, after_reload, after_tab, after_modal))
        theme_held = (theme_after_reload == expected_theme and theme_after_modal == expected_theme)
        report["language_persist"]["held"] = bool(held and theme_held)

        print(json.dumps(report, ensure_ascii=False, indent=2))
        # v1.7.6: الاتجاهين بيفشلوا النشر. قبل كده كان الإنجليزي هو اللي بيتحسب بس،
        # فالنص الإنجليزي في واجهة عربي كان بيعدي.
        bad = len(report["whole_page"]["missing"])
        if not report["log_badge"].get("hidden_when_zero"):
            bad += 1
            print("FAIL the Log badge still renders something at zero unread: %s" % report["log_badge"])
        pw = report.get("auto_backup_pw") or {}
        if not (pw.get("visible") and pw.get("fields") and pw.get("types") == ["password", "password"]):
            bad += 1
            print("FAIL the automatic backup password box is not there when the switch is on: %s" % pw)
        elif args.lang == "en" and any("\u0600" <= ch <= "\u06ff" for ch in (pw.get("text") or "")):
            bad += 1
            print("FAIL the automatic backup password box is still Arabic in the English UI: %s" % pw.get("text"))
        if report["external_links"]:
            bad += 1
            print("FAIL a link navigates the page away instead of opening a new tab: %s" % report["external_links"])
        bad_screens = {k: v.get("missing") for k, v in (report.get("screens") or {}).items() if v.get("missing")}
        for key in ("host_modal", "wan_modal", "wan_walk", "wan_walk_empty", "wan_walk_error",
                    "discover_modal", "discover_results", "settings_list", "network_section",
                    "backup_section", "folder_browser", "factory_dialog", "update_window",
                    "download_offer", "auto_backup_pw"):
            if (report.get(key) or {}).get("missing"):
                bad_screens[key] = report[key]["missing"]
        if bad_screens:
            bad += 1
            print("FAIL the wrong language is still rendered in the %s UI on: %s"
                  % (args.lang, json.dumps(bad_screens, ensure_ascii=False)[:1200]))
        if args.lang == "en":
            for key in ("wan_walk_msg", "wan_walk_empty_msg"):
                val = report.get(key) or ""
                if ARABIC.search(val):
                    bad += 1
                    print("FAIL %s is still Arabic: %s" % (key, val))
        else:
            for key in ("wan_walk_msg", "wan_walk_empty_msg", "settings_list_text",
                        "network_section_text", "backup_section_text", "update_modal_text",
                        "download_offer_text"):
                val = report.get(key) or ""
                cleaned = val
                for word in NEUTRAL_WORDS:
                    cleaned = cleaned.replace(word, " ")
                if re.search(r"[A-Za-z]{3,}", cleaned):
                    bad += 1
                    print("FAIL %s still has English in the Arabic UI: %s" % (key, cleaned[:300]))
        for tab, info in (report.get("subnav_holds") or {}).items():
            if info.get("open_before") and not info.get("open_after"):
                bad += 1
                print("FAIL the %s sub-list closed while choosing inside it: %s" % (tab, info))
        if not report["language_persist"]["held"]:
            bad += 1
            print("FAIL the %s UI did not hold its language and theme across a reload, a tab switch and a modal: %s"
                  % (args.lang, report["language_persist"]))
        print("\nLANGUAGE %s / WRONG-LANGUAGE STRINGS IN THE %s UI: %d (%d strings allowlisted as data)"
              % (args.lang, args.lang, bad, len(report["whole_page"]["skipped"])))
        return 1 if bad else 0
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=20)
        except Exception:
            proc.kill()
        shutil.rmtree(profile, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
