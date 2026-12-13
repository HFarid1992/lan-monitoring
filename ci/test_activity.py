"""v1.8.2: تفاصيل سجل النشاط بتتخزن بالعربي والإنجليزي مع بعض.

Run in the build job: python ci/test_activity.py

المشكلة اللي التست ده بيحرسها: السطر كان بيتخزن بالنص المترجم وقت العملية،
فالسطر اللي بيتكتب والواجهة إنجليزي كان بيفضل إنجليزي لما المستخدم يحوّل
عربي (والعكس). الفحص اللي في البوابة (ci/ui_audit.py) هو اللي كشفها.

What it proves:
  * كل نص تفاصيل عربي في الكود ليه ترجمة إنجليزي في القاموس.
  * القالب اللي فيه %s بيتحط فيه الوسيط بعد الترجمة، فالترتيب صح في اللغتين.
  * السطر المتخزن بيتعرض بلغة الواجهة الحالية، مش بلغة الوقت اللي اتكتب فيه.
"""
import ast
import importlib.util
import io
import json
import os
import sys
import tempfile

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "app.py")
FAILS = []
ARABIC = [chr(code) for code in range(0x0600, 0x0700)]


def check(ok, label):
    print(("PASS  " if ok else "FAIL  ") + label)
    if not ok:
        FAILS.append(label)


def has_arabic(text):
    return any(ch in ARABIC for ch in str(text or ""))


def load_app(data_dir):
    os.environ["LANMONITORING_DATA_DIR"] = data_dir
    os.environ["LANMON_UPDATE_NO_STARTUP"] = "1"
    spec = importlib.util.spec_from_file_location("lanmon_app_activity", APP)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


work = tempfile.mkdtemp(prefix="lanmon-activity-")
data = os.path.join(work, "data")
os.makedirs(data, exist_ok=True)
app = load_app(data)

# ---- القاموس: العربي والإنجليزي في الاتجاهين
check(app.act_pair("دخول ناجح") == ("دخول ناجح", "Signed in"),
      "an Arabic detail gets its English form")
check(app.act_pair("Signed in") == ("دخول ناجح", "Signed in"),
      "an English detail comes back to Arabic")
check(app.act_pair("اتضاف حساب: %s", ("hassan",)) == ("اتضاف حساب: hassan", "Account added: hassan"),
      "a template takes its argument after the translation, in both languages")
check(app.act_pair("اتعلم %d حادثة كمقروءة", (2,)) == ("اتعلم 2 حادثة كمقروءة", "2 incidents marked read"),
      "a count template reads right in both languages")
check(app.act_pair("192.0.2.10: boom") == ("192.0.2.10: boom", "192.0.2.10: boom"),
      "a free text detail (a device name, an error) is left as it is")

# ---- السطر المتخزن بيتعرض بلغة الواجهة الحالية
login_ar, login_en = app.act_pair("دخول ناجح")
app.activity_append("act.login_ok", "127.0.0.1", "ok", login_ar,
                    user="admin", detail_en=login_en)
app.activity_append("act.settings", "127.0.0.1", "ok", "اتغيرت إعدادات: lang",
                    user="admin", detail_en="Settings changed: lang")

def details_by_action():
    rows = app.activity_localize(app.activity_read(None, None, "all", 50))
    return {row["action"]: row.get("detail") for row in rows}, rows


app.set_lang("ar")
seen, rows = details_by_action()
check(seen.get("act.settings") == "اتغيرت إعدادات: lang",
      "the Arabic UI shows the Arabic detail")
check(seen.get("act.login_ok") == "دخول ناجح",
      "a row written in Arabic reads in Arabic")
check(not any(row.get("detail_en") for row in rows),
      "the second language is not shipped to the page")

app.set_lang("en")
seen, rows = details_by_action()
check(seen.get("act.settings") == "Settings changed: lang",
      "the English UI shows the English detail")
check(seen.get("act.login_ok") == "Signed in",
      "a row written in Arabic reads in English too")

# ---- البحث بيلاقي السطر بأي لغة
app.set_lang("ar")
check(len(app.activity_read(None, None, "all", 50, text="Settings changed")) == 1,
      "the detail search finds the English form while the UI is Arabic")
check(len(app.activity_read(None, None, "all", 50, text="دخول ناجح")) == 1,
      "the detail search finds the Arabic form")

# ---- كل تفاصيل عربي في الكود ليها ترجمة
source = io.open(APP, encoding="utf-8").read()
tree = ast.parse(source)
missing = []
counted = 0
for node in ast.walk(tree):
    if not isinstance(node, ast.Call):
        continue
    name = ""
    if isinstance(node.func, ast.Attribute):
        name = node.func.attr
    elif isinstance(node.func, ast.Name):
        name = node.func.id
    if name not in ("_log_activity", "activity_append"):
        continue
    index = 2
    if name == "activity_append":
        index = 3
    if len(node.args) <= index:
        continue
    value = node.args[index]
    if not (isinstance(value, ast.Constant) and isinstance(value.value, str)):
        continue
    text = value.value
    if not has_arabic(text):
        continue
    counted += 1
    if text not in app._I18N_EN:
        missing.append((node.lineno, text))
check(counted > 10, "the scan found the activity details in the code (%d)" % counted)
check(not missing, "every Arabic activity detail has an English translation: %s"
      % json.dumps(missing, ensure_ascii=False))

# v1.8.5: حالة الخدمة في الواجهة + سطر الإقلاع في اللوج
info = app.service_public()
check("running" in info and "installed" in info and "reason" in info,
      "the service state line has what the page needs (%s)" % sorted(info))
check(info.get("running") is False, "a plain process does not claim to be the service")
check(isinstance(info.get("reason"), str), "the reason is text, even when there is none")
app.log_write("startup", "service=no port=8080 data_dir=/tmp/x")
boot_log = io.open(app.LOG_PATH, encoding="utf-8").read()
check("service=no" in boot_log, "the boot line records whether this copy is the service")

print("")
if FAILS:
    print("FAILED: %d" % len(FAILS))
    for item in FAILS:
        print("  - " + item)
    sys.exit(1)
print("activity details: both languages, checked")
