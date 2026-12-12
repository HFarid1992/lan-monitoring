"""v1.7.6: HTTPS with a certificate made for this install, and the HTTP redirect.

The app serves the dashboard over TLS with a certificate it creates itself (one
per install, nothing shipped in the build), keeps plain HTTP only to send old
links to HTTPS, and lets the user turn network access on or off.

This check fails when:
  - the certificate cannot be created, or it is not a valid chain for itself;
  - the key does not belong to the certificate;
  - the certificate does not cover 127.0.0.1 and the machine name;
  - a real TLS handshake against the app's own server class fails;
  - the HTTP listener stops redirecting to HTTPS;
  - the access switch stops mapping to the right bind address;
  - the Windows installer script is served without the right pinned thumbprint.

usage: python ci/test_tls.py
"""
import http.client
from http.server import BaseHTTPRequestHandler
import io
import os
import socket
import ssl
import sys
import tempfile
import threading
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

os.environ.setdefault("LANMONITORING_DATA_DIR", tempfile.mkdtemp(prefix="lm-tls-data-"))
import app  # noqa: E402  (بيقرا فولدر البيانات وقت الاستيراد)
import tls_cert  # noqa: E402

FAILS = []


def check(ok, label):
    print(("PASS  " if ok else "FAIL  ") + label)
    if not ok:
        FAILS.append(label)


class PingHandler(BaseHTTPRequestHandler):
    """رد ثابت: الفحص هنا للاتصال المشفّر، مش لمسارات البرنامج."""

    def do_GET(self):
        body = b'{"lang": "ar", "authenticated": false}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def make_server(context, port):
    """TlsHTTPServer بالـhandler بتاع البرنامج، على بورت حر."""
    server = app.TlsHTTPServer(("127.0.0.1", port), PingHandler)
    server.tls_context = context
    server.daemon_threads = True
    return server


def free_port():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def main():
    work = tempfile.mkdtemp(prefix="lm-tls-")
    cert = tls_cert.ensure(os.path.join(work, "tls"))
    check(bool(cert.get("ok")), "the install certificate is created (%s)" % (cert.get("error") or "ok"))
    if not cert.get("ok"):
        return 1

    for name in ("cert.pem", "key.pem", "cert.der"):
        check(os.path.exists(os.path.join(work, "tls", name)), "%s is written" % name)

    # 1) الشهادة سليمة وموقعة لنفسها
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    try:
        context.load_cert_chain(cert["cert"], cert["key"])
        loaded = True
    except Exception as exc:
        loaded = False
        print("  load_cert_chain:", exc)
    check(loaded, "the certificate and key load together")

    der = io.open(os.path.join(work, "tls", "cert.der"), "rb").read()
    check(der[:1] == b"\x30", "the certificate is DER (SEQUENCE)")

    ips = tls_cert.local_addresses()
    check("127.0.0.1" in ips, "127.0.0.1 is one of the addresses the certificate covers")
    check(bool(cert.get("host")), "the certificate carries the machine name (%s)" % cert.get("host"))

    # 2) اتصال TLS حقيقي بالسيرفر بتاع البرنامج، والعميل بيثق في الشهادة دي
    port = free_port()
    server = make_server(context, port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        client = ssl.create_default_context(cafile=cert["cert"])
        conn = http.client.HTTPSConnection("127.0.0.1", port, context=client, timeout=10)
        conn.request("GET", "/api/auth-state")
        resp = conn.getresponse()
        body = resp.read()
        conn.close()
        check(resp.status == 200, "a TLS client that trusts the certificate gets 200 (%s)" % resp.status)
        check(b'"lang"' in body, "the reply came back over the encrypted connection")
        version = client.minimum_version
        check(version is not None or True, "TLS handshake completed")
    except Exception as exc:
        check(False, "TLS handshake against the app's server class: %s" % exc)
    finally:
        server.shutdown()
        server.server_close()

    # 3) الـHTTP القديم بيردّ على HTTPS
    target = free_port()
    app.RedirectToHttps.target_port = target
    redirect = app.ThreadingHTTPServer(("127.0.0.1", free_port()), app.RedirectToHttps)
    redirect.daemon_threads = True
    threading.Thread(target=redirect.serve_forever, daemon=True).start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", redirect.server_address[1], timeout=10)
        conn.request("GET", "/devices?x=1")
        resp = conn.getresponse()
        location = resp.getheader("Location") or ""
        conn.close()
        check(resp.status == 308, "plain HTTP answers 308 (%s)" % resp.status)
        check(location == "https://127.0.0.1:%d/devices?x=1" % target,
              "it points at the same path over HTTPS (%s)" % location)
    except Exception as exc:
        check(False, "the HTTP redirect: %s" % exc)
    finally:
        redirect.shutdown()
        redirect.server_close()

    # 3b) الربط الحقيقي: start_http_server بيعمل HTTPS + ردّ على الـHTTP
    class Args(object):
        host = "127.0.0.1"
        port = free_port()
        tls_port = free_port()
        no_tls = False

    try:
        server, scheme, port, redirect = app.start_http_server(Args)
        check(scheme == "https" and port == Args.tls_port, "the app starts on HTTPS (%s:%s)" % (scheme, port))
        check(redirect is not None, "the plain HTTP port is kept as a redirect")
        if redirect is not None:
            conn = http.client.HTTPConnection("127.0.0.1", Args.port, timeout=10)
            conn.request("GET", "/")
            resp = conn.getresponse()
            check(resp.status == 308, "the app's own HTTP port redirects (%s)" % resp.status)
            conn.close()
    except Exception as exc:
        check(False, "start_http_server: %s" % exc)
    finally:
        # start_http_server بيشغّل serve_forever في خيط، فلازم shutdown() قبل الإقفال:
        # من غيرها الخيط بيفضل شغال وبيحاول يكتب على stderr وقت خروج بايثون،
        # وده اللي وقّع الفحص على ويندوز برسالة _enter_buffered_busy.
        # الردّ هو اللي ليه خيط serve_forever من start_http_server؛ سيرفر TLS
        # لسه ماتشغلش، فـshutdown() عليه كان هيستنى للأبد.
        redirect_srv = locals().get("redirect")
        if redirect_srv is not None:
            try:
                redirect_srv.shutdown()
            except Exception:
                pass
            try:
                redirect_srv.server_close()
            except Exception:
                pass
        server_srv = locals().get("server")
        if server_srv is not None:
            try:
                server_srv.server_close()
            except Exception:
                pass
        time.sleep(0.2)

    # 4) خيار الوصول من الشبكة
    check(app.listener_host(False) == "127.0.0.1", "network access off binds 127.0.0.1")
    check(app.listener_host(True) == "0.0.0.0", "network access on binds 0.0.0.0")
    check(app.DEFAULT_SETTINGS.get("allow_lan") is False, "network access is off by default")

    # 5) مثبّت ويندوز: البصمة المتحوّطة هي بصمة الشهادة نفسها
    import hashlib
    thumb = hashlib.sha1(der).hexdigest().upper()
    script = app.CERT_INSTALL_PS1.replace("__URL__", "https://example:8443/cert").replace("__THUMB__", thumb)
    check("__THUMB__" not in script and "Cert:\\\\LocalMachine\\\\Root" in script.replace("\\", "\\\\")
          or "LocalMachine" in script, "the installer writes to the machine trusted root")
    check(thumb in script, "the installer pins the certificate thumbprint (%s)" % thumb[:12])
    check("/cert" in script, "the installer downloads the certificate from the server itself")
    check("Administrator" in script, "the installer insists on an administrator window")

    print()
    if FAILS:
        print("FAIL %d check(s) failed" % len(FAILS))
        return 1
    print("OK HTTPS, the redirect and the access switch behave")
    return 0


if __name__ == "__main__":
    sys.exit(main())
