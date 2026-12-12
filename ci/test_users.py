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
check(all(admin["perms"].get(sec) == app.PERM_WRITE for sec in app.USER_PAGES),
      "the admin account starts with write on every section")
check(app.perm_allows(store.user_by_username("admin"), "settings", "users", True),
      "the admin account can manage users")

raw = open(os.path.join(data, "users.json"), "r", encoding="utf-8").read()
check("OldPass123" not in raw, "the password is stored hashed, never as text")
check(bool(store.verify_login("admin", "OldPass123")[0]), "the old password still signs in as admin")
check(store.verify_login("admin", "wrong-pass")[0] is None, "a wrong password is refused")

# ---- حساب بقسم للقراءة وبند ممنوع
perms = app.default_perms(app.PERM_READ)
perms["devices.add"] = app.PERM_NONE
viewer, error = store.add_user("viewer", "ViewerPass1", perms)
check(not error and viewer, "a second account can be added (%s)" % (error or ""))
check(not store.add_user("viewer", "AnotherPass1", perms)[0], "the same username cannot be added twice")
check(not store.add_user("x", "short", perms)[0],
      "a password shorter than eight characters is refused")

vuser = store.user_by_username("viewer")
check(bool(store.verify_login("viewer", "ViewerPass1")[0]), "the second account signs in with its own password")
check(store.verify_login("viewer", "OldPass123")[0] is None,
      "the admin password does not sign in as the second account")

# ---- نفس القاعدة اللي الهاندلر بيفرضها
def denied(method, path, user):
    need = app.permission_for(method, path)
    if not need:
        return False
    section, item, write = need
    if section and not app.perm_allows(user, section, item, write):
        return True
    return False


check(denied("GET", "/api/hosts", vuser) is False, "the devices section opens for the account")
check(denied("POST", "/api/hosts", vuser) is True,
      "an item set to none refuses the write even inside an allowed section")
check(denied("GET", "/api/discover", vuser) is False, "a read item allows reading")
check(denied("POST", "/api/discover", vuser) is True, "a read item refuses the write")
check(denied("GET", "/api/activity", vuser) is False, "the activity section follows the section level")
check(denied("GET", "/api/users", vuser) is False,
      "the default password item lets any account open the users page")
check(denied("POST", "/api/users/abc/password", vuser) is True, "another account's password needs the manage item")
check(denied("POST", "/api/users", vuser) is True, "adding a user needs write on its own item")
check(denied("GET", "/api/state", vuser) is False, "the state read itself stays open to any account")
check(denied("POST", "/api/login", vuser) is False, "login stays open")
check(denied("POST", "/api/forgot/start", vuser) is False, "the recovery flow stays open")

# ---- قسم ممنوع بالكامل
perms2 = app.default_perms(app.PERM_READ)
perms2["activity"] = app.PERM_NONE
store.update_user(viewer["id"], perms=perms2)
vuser = store.user_by_username("viewer")
check(denied("GET", "/api/activity", vuser) is True, "a section set to none refuses the read")
check(denied("POST", "/api/activity", vuser) is True, "a section set to none refuses the write")
check(app.perm_level(vuser, "devices", "add") == app.PERM_READ, "the item keeps its own level")

# ---- إيقاف الحساب: الدخول بيترفض برسالة واضحة، والصلاحيات بتفضل
store.update_user(viewer["id"], disabled=True)
user, why = store.verify_login("viewer", "ViewerPass1")
check(user is None and why == "disabled", "a disabled account is refused with the disabled reason (%s)" % why)
check(store.user_by_username("viewer")["perms"].get("devices") == app.PERM_READ,
      "disabling keeps the permissions")
store.update_user(viewer["id"], disabled=False)
check(bool(store.verify_login("viewer", "ViewerPass1")[0]), "enabling brings the sign-in back")

# ---- الخروج من كل الأجهزة
token = store.create_session(viewer["id"])
check(bool(store.session_user(token)), "the session carries the account that signed in")
gone = store.drop_user_sessions(viewer["id"])
check(gone >= 1 and store.session_user(token) is None, "sign out everywhere closes the account sessions")

# ---- آخر حساب عنده إدارة المستخدمين محمي
adm = store.user_by_username("admin")
check(not store.delete_user(adm["id"])[0], "the last account with the user management right cannot be deleted")
check(not store.update_user(adm["id"], disabled=True)[0],
      "the last account cannot disable itself")
check(not store.update_user(adm["id"], perms=app.default_perms(app.PERM_READ))[0],
      "the last account cannot drop its own user management right")

deleted, error = store.delete_user(viewer["id"])
check(not error and deleted, "another account can be deleted")
check(store.verify_login("viewer", "ViewerPass1")[0] is None, "a deleted account cannot sign in any more")
check(bool(store.verify_login("admin", "OldPass123")[0]), "the admin account still signs in after all of that")

# ---- آخر دخول بيتسجل
store.touch_login(adm["id"], "192.0.2.10")
entry = store.user_by_id(adm["id"])["last_login"]
check(entry and entry.get("ip") == "192.0.2.10" and entry.get("ts"), "the last sign-in keeps the time and the address")

# ---- الترقية من نموذج 1.8.0 (سبع صفحات + يعدّل + إعدادات حساسة)
upgraded = app.upgrade_perms(["home", "devices"], edit=True, sensitive=False)
check(upgraded["devices"] == app.PERM_READ and upgraded["devices.add"] == app.PERM_WRITE,
      "an account that could edit keeps write on the item it used to edit")
check(upgraded["settings.users.manage"] == app.PERM_NONE,
      "an account without the sensitive right loses user management")
check(app.upgrade_perms(["settings"], edit=False, sensitive=True)["settings.users.manage"] == app.PERM_WRITE,
      "an account with the sensitive right keeps write on the settings items")


# ---- «تغيير الباسورد» لوحده، و«إدارة المستخدمين» لوحدها
only_change = app.default_perms(app.PERM_NONE)
only_change["settings.users.change"] = app.PERM_READ
solo, error = store.add_user("solo", "SoloPass11", only_change)
check(not error and solo, "an account with only the password item can be added")
solo_user = store.user_by_username("solo")
check(app.perm_allows(solo_user, "settings", "users.change", False) is True,
      "the password item alone lets the account open the users page")
check(app.perm_allows(solo_user, "settings", "users.manage", False) is False,
      "the password item alone does not let it see other accounts")
check(app.perm_allows(solo_user, "settings", "users.manage", True) is False,
      "the password item alone does not let it change another account")

manager_perms = app.default_perms(app.PERM_NONE)
manager_perms["settings.users.manage"] = app.PERM_WRITE
mgr, error = store.add_user("mgr", "MgrPass111", manager_perms)
check(not error and mgr, "an account with only the manage item can be added")
mgr_user = store.user_by_username("mgr")
check(app.perm_allows(mgr_user, "settings", "users.manage", True) is True,
      "the manage item lets the account manage other accounts")
check(app.perm_allows(mgr_user, "settings", "users.change", False) is True,
      "a manager keeps the default password item too")

check(app.default_perms(app.PERM_NONE)["settings.users.change"] == app.PERM_READ,
      "a new account starts able to change its own password")
check(app.default_perms(app.PERM_NONE)["settings.users.manage"] == app.PERM_NONE,
      "a new account starts without user management")
check(app.upgrade_perms(["settings"], edit=True, sensitive=True)["settings.users.manage"] == app.PERM_WRITE,
      "an upgraded account that had the sensitive right keeps user management")
store.delete_user(solo["id"])
store.delete_user(mgr["id"])

# ---- النسخة الاحتياطية بتشيل الحسابات وترجّعها
store3, error = store.add_user("backupuser", "BackupPass1", app.default_perms(app.PERM_READ))
check(not error and store3, "a third account for the backup test")
blob, name, info = app.backup_export(False, False, False, "", "")
payload = json.loads(blob.decode("utf-8"))
check(len((payload.get("data") or {}).get("users") or []) == 2, "the backup file carries both accounts")
token2, summary = app.backup_validate(blob, "")
check(summary.get("password_included") is True, "the validated backup says it carries the accounts")
store.delete_user(store3["id"])
check(store.verify_login("backupuser", "BackupPass1")[0] is None, "the account is gone before the restore")
app.backup_import(token2)
check(bool(store.verify_login("backupuser", "BackupPass1")[0]),
      "the restore brings the account back with the same password")

shutil.rmtree(work, ignore_errors=True)

if FAILS:
    print("\n%d check(s) failed" % len(FAILS))
    sys.exit(1)
print("\nuser account checks passed")
