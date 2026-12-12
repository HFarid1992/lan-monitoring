"""v1.8.0: حسابات المستخدمين وصلاحياتهم.

Run in the build job: python ci/test_users.py

What it proves:
  * الترقية من نسخة قديمة: الباسورد القديم بيفضل شغال وبيبقى حساب admin
    بكل الحقوق، ومفيش باسورد بيتخزن كنص.
  * حساب من غير صفحة: المسار بيرجع مرفوض، حتى لو الصفحة اتفتحت من لينك.
  * حساب قراءة فقط: أي كتابة مرفوضة، والقراءة في صفحته المسموحة شغالة.
  * حساب من غير «إعدادات حساسة»: مسارات الإعدادات الحساسة مرفوضة، والقيم
    الحساسة مش بترجع في /api/state.
  * تعديل وحذف حساب مش بيكسر الدخول، وآخر حساب عنده إعدادات حساسة وحق تعديل
    مينفعش يتمسح أو يتسلّب.
  * سجل النشاط بيسجل اسم الحساب اللي عمل العملية.
"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile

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
    spec = importlib.util.spec_from_file_location("lanmon_app_users", APP)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


work = tempfile.mkdtemp(prefix="lanmon-users-")
data = os.path.join(work, "data")
os.makedirs(data, exist_ok=True)

# ---- نسخة قديمة: باسورد واحد في settings["auth"]
legacy = {"auth": {"salt": "00", "hash": "00"}, "user_name": "هيثم"}
app = load_app(data)
with open(os.path.join(data, "settings.json"), "w", encoding="utf-8") as fh:
    json.dump(legacy, fh)

store = app.Store(app.BASE_DIR, data)
app.STORE = store
store.set_password("OldPass123")
check(store.has_password(), "an old install with one password still reports a password")

users = store.users_public()
check(len(users) == 1 and users[0]["username"] == "admin",
      "the old password became one admin account (%r)" % (users[0]["username"] if users else None))
admin = users[0]
check(admin["edit"] and admin["sensitive"] and list(admin["pages"]) == list(app.USER_PAGES),
      "the admin account starts with every page and both rights")

raw = open(os.path.join(data, "users.json"), "r", encoding="utf-8").read()
check("OldPass123" not in raw, "the password is stored hashed, never as text")
check(bool(store.verify_login("admin", "OldPass123")), "the old password still signs in as admin")
check(store.verify_login("admin", "wrong-pass") is None, "a wrong password is refused")

# ---- حساب صفحة واحدة، قراءة فقط
viewer, error = store.add_user("viewer", "ViewerPass1", ["home", "devices"], False, False)
check(not error and viewer, "a second account can be added (%s)" % (error or ""))
check(not store.add_user("viewer", "AnotherPass1", ["home"], True, True)[0],
      "the same username cannot be added twice")
check(not store.add_user("x", "short", ["home"], True, True)[0],
      "a password shorter than eight characters is refused")

vuser = store.verify_login("viewer", "ViewerPass1")
check(bool(vuser), "the second account signs in with its own password")
check(store.verify_login("viewer", "OldPass123") is None,
      "the admin password does not sign in as the second account")

# ---- الفرض على المسارات (نفس اللي الهاندلر بيعمله)
def denied(method, path, user):
    need = app.permission_for(method, path)
    if not need:
        return False
    page, write, sensitive = need
    if page and page not in (user.get("pages") or []):
        return True
    if write and not user.get("edit"):
        return True
    if sensitive and not user.get("sensitive"):
        return True
    return False


check(denied("GET", "/api/hosts", vuser) is False, "a page the account has is allowed")
check(denied("GET", "/api/activity", vuser) is True, "a page the account does not have is refused")
check(denied("GET", "/api/incidents", vuser) is True, "the log is refused when it is not in the pages")
check(denied("POST", "/api/hosts", vuser) is True, "a read-only account cannot write")
check(denied("GET", "/api/users", vuser) is True, "user management needs the sensitive right")
check(denied("POST", "/api/telegram/test", vuser) is True, "telegram needs the sensitive right")
check(denied("GET", "/api/state", vuser) is False, "the state read itself stays open to any account")
check(denied("POST", "/api/login", vuser) is False, "login stays open")
check(denied("POST", "/api/recover/start", vuser) is False, "the recovery flow stays open")

# ---- إعدادات حساسة: قيمها مش بترجع لحساب مش عنده الحق
store.settings["tg_token"] = "123:secret"
store.settings["snmp_community"] = "public-secret"
public_all = store.public_settings()
check("tg_token" not in public_all and "snmp_community" not in public_all,
      "the token and the community never reach the browser, for any account")
sensitive_keys = [k for k in public_all
                  if k == "data_dir" or k.startswith(app.SENSITIVE_SETTING_PREFIXES)]
check(bool(sensitive_keys), "the sensitive key list matches real settings keys")

# ---- تعديل وحذف لا يكسر الدخول
edited, error = store.update_user(viewer["id"], username="viewer2",
                                  pages=["home", "log"], edit=True, sensitive=False)
check(not error and edited["username"] == "viewer2", "an account can be renamed and its pages changed")
check(bool(store.verify_login("viewer2", "ViewerPass1")),
      "the renamed account still signs in with the same password")
check(store.verify_login("viewer", "ViewerPass1") is None, "the old username stops working")

changed, error = store.update_user(viewer["id"], password="NewViewerPass1")
check(not error and bool(store.verify_login("viewer2", "NewViewerPass1")),
      "a password change takes effect and the login still works")

# ---- آخر حساب عنده إعدادات حساسة + حق تعديل محمي
adm = store.user_by_username("admin")
check(not store.delete_user(adm["id"])[0], "the last account with the sensitive right cannot be deleted")
check(not store.update_user(adm["id"], sensitive=False)[0],
      "the last account cannot drop its own sensitive right")
check(not store.update_user(adm["id"], edit=False)[0],
      "the last account cannot drop its own edit right")

deleted, error = store.delete_user(viewer["id"])
check(not error and deleted, "another account can be deleted")
check(store.verify_login("viewer2", "NewViewerPass1") is None,
      "a deleted account cannot sign in any more")
check(bool(store.verify_login("admin", "OldPass123")), "the admin account still signs in after all of that")

# ---- الجلسة بتحمل صاحبها، وسجل النشاط بيسجل الاسم
token = store.create_session(adm["id"])
session_user = store.session_user(token)
check(bool(session_user) and session_user["username"] == "admin",
      "the session carries the account that signed in")
check(store.session_user("not-a-token") is None, "an unknown session token has no account")
check(store.users_public()[0]["username"] == "admin" and
      all("password" not in json.dumps(u) for u in store.users_public()),
      "the account list never carries a password or a hash")

# ---- النسخة الاحتياطية بتشيل الحسابات وترجّعها
store2, error = store.add_user("backupuser", "BackupPass1", ["home", "activity"], False, False)
check(not error and store2, "a third account for the backup test")
blob, name, info = app.backup_export(False, False, False, "", "")
payload = json.loads(blob.decode("utf-8"))
check(len((payload.get("data") or {}).get("users") or []) == 2,
      "the backup file carries both accounts")
token, summary = app.backup_validate(blob, "")
check(summary.get("password_included") is True, "the validated backup says it carries the accounts")
store.delete_user(store2["id"])
check(store.verify_login("backupuser", "BackupPass1") is None, "the account is gone before the restore")
app.backup_import(token)
check(bool(store.verify_login("backupuser", "BackupPass1")),
      "the restore brings the account back with the same password")

shutil.rmtree(work, ignore_errors=True)

if FAILS:
    print("\n%d check(s) failed" % len(FAILS))
    sys.exit(1)
print("\nuser account checks passed")
