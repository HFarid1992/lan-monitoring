"""v1.6.4: التنبيه المتكرر، الملخص اليومي، النسخة الأسبوعية، والإيقاف المؤقت.

Run in the build job: python ci/test_alerts.py

What it proves (كل الحساب ده على الديسك، فبيفضل صح بعد إعادة تشغيل الأداة):
  * الجهاز اللي لسه واقع بيبعت تنبيه متكرر كل الفترة المضبوطة، مرة واحدة كل فترة،
    وما بيبعتش وهو موقوف مؤقتًا.
  * الملخص اليومي مستحق بعد الساعة المضبوطة، مرة واحدة في اليوم، والحالة محفوظة
    في digest.json، وبعد 3 محاولات فاشلة بيسكت لحد بكرة.
  * النسخة الأسبوعية بتتكتب بنفس اسم التصدير اليدوي في الفولدر المختار، وبتشيل
    الأقدم منها بس، وما بتلمسش أي ملف مش بتاعها ولا أي فولدر تاني.
  * الإيقاف المؤقت بيتحفظ كوقت نهاية (مش مؤقت في الذاكرة)، بيقفل الحادثة المفتوحة،
    وما بيعملش تنبيهات ولا سطور انقطاع، وبيرجع لوحده لما الوقت يخلص.
"""
import datetime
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
    spec = importlib.util.spec_from_file_location("lanmon_app_alerts", APP)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fresh_store(app, data_dir):
    store = app.Store(app.BASE_DIR, data_dir)
    app.STORE = store
    # v1.7.2: نصوص التنبيه والملخص بتتبني بلغة الإعدادات، والاختبار ده بيختبر
    # النسخة العربية. الـStore بيعيد ضبط اللغة من الإعدادات (وفولدر جديد بيبدأ
    # إنجليزي)، فبنثبّتها هنا بعد كل إنشاء.
    app.set_lang("ar")
    return store


def main():
    work = tempfile.mkdtemp(prefix="alerts-")
    data = os.path.join(work, "data")
    os.makedirs(data, exist_ok=True)
    app = load_app(data)
    store = fresh_store(app, data)
    store.settings["brand_name"] = "ExampleCo"

    try:
        # ---------------- التنبيه المتكرر ----------------
        host, error = store.add({"name": "سيرفر المبيعات", "target": "10.0.0.5", "kind": "ping", "port": ""})
        check(error is None, "a device is added (%s)" % error)
        host_id = host["id"]

        # v1.9.7: الحادثة بقت بتتفتح بعد فشل متتالي ومدة استمرار (الافتراضي 2 و30 ثانية).
        # القسم ده بيختبر التنبيه المتكرر مش عتبة الفتح، فبنخلي الفتح من أول فشل هنا،
        # والقسم اللي بعده بيختبر العتبة نفسها بالافتراضي بتاعها.
        store.settings["incident_fails"] = 1
        down = store.record(host_id, {"ok": False, "ms": None, "error": "timeout"})
        check(down and down["type"] == "down", "the first failed check raises a down event")
        with store.lock:
            raw = store._find(host_id)
            check(raw.get("repeat_at") is not None, "the repeat clock starts when the device goes down")

        now = app.now_ts()
        with store.lock:
            store._find(host_id)["repeat_at"] = now - 10
        check(store.repeat_alert_events(now) == [], "no repeat alert before the configured gap")
        with store.lock:
            store._find(host_id)["repeat_at"] = now - 31 * 60
        repeats = store.repeat_alert_events(now)
        check(len(repeats) == 1 and repeats[0]["type"] == "down_repeat",
              "one repeat alert once the gap has passed (%d)" % len(repeats))
        check(repeats and repeats[0]["gap_min"] == 30, "the alert says it repeats every 30 minutes")
        check(store.repeat_alert_events(now) == [], "the same repeat is not sent twice in a row")
        text = app.build_repeat_text(repeats)
        check("لسه واقع" in text and "سيرفر المبيعات" in text, "the repeat text names the device and says it is still down")

        store.settings["alert_repeat"] = False
        with store.lock:
            store._find(host_id)["repeat_at"] = now - 31 * 60
        check(store.repeat_alert_events(now) == [], "turning the switch off stops the repeats")
        store.settings["alert_repeat"] = True

        # ---------------- عتبة فتح الحادثة (v1.9.7) ----------------
        store.settings["incident_fails"] = 3
        host2, error = store.add({"name": "جهاز العتبة", "target": "10.0.0.9", "kind": "ping", "port": ""})
        check(error is None, "a second device is added for the threshold checks (%s)" % error)
        hid2 = host2["id"]
        real_now = app.now_ts
        clock = [real_now()]
        app.now_ts = lambda: clock[0]
        try:
            first = store.record(hid2, {"ok": False, "ms": None, "error": "timeout"})
            check(first is None, "one dropped packet raises no incident and no alert")
            clock[0] += 10
            second = store.record(hid2, {"ok": False, "ms": None, "error": "timeout"})
            check(second is None, "two failures with the threshold at three raise nothing")
            clock[0] += 10
            third = store.record(hid2, {"ok": False, "ms": None, "error": "timeout"})
            check(third and third["type"] == "down", "the third failure in a row opens the incident")
            with store.lock:
                inc = store._open_incident(hid2)
                started = inc["started_at"] if inc else None
            check(started is not None and abs(started - (clock[0] - 20)) < 0.5,
                  "the incident starts at the first failed probe, not the third (%s)" % started)
            clock[0] += 5
            back = store.record(hid2, {"ok": True, "ms": 12})
            check(back and back["type"] == "up", "the first success after that closes it")
            # حزمة واحدة ضاعت ورجعت: مفيش حادثة ولا تنبيه
            clock[0] += 60
            store.record(hid2, {"ok": False, "ms": None, "error": "timeout"})
            clock[0] += 5
            store.record(hid2, {"ok": True, "ms": 11})
            with store.lock:
                mine = [inc for inc in store.incidents if inc["host_id"] == hid2]
            check(len(mine) == 1, "a single blip logs nothing (incidents for this device: %d)" % len(mine))
            store.delete(hid2)
        finally:
            app.now_ts = real_now

        # ---------------- الإيقاف المؤقت ----------------
        paused, error = store.pause_host(host_id, 60)
        check(error is None and paused["paused"] is True, "pausing a device marks it paused")
        check(paused["status"] == "paused", "a paused device reports the paused status")
        check(paused["pause_until"] and paused["pause_until"] > now, "the pause stores an end time")
        with store.lock:
            check(store._open_incident(host_id) is None, "pausing closes the open incident")
            closed = [inc for inc in store.incidents if inc["host_id"] == host_id]
            check(closed and closed[-1].get("closed_reason") == "paused",
                  "the incident says it was closed because of the pause")
            store._find(host_id)["repeat_at"] = now - 31 * 60
        check(store.repeat_alert_events(now) == [], "a paused device sends no repeat alerts")

        # الإيقاف بيفضل بعد إعادة التشغيل: الوقت محفوظ في hosts.json
        store2 = fresh_store(app, data)
        with store2.lock:
            again = store2._find(host_id)
        check(again is not None and again.get("pause_until"), "the pause survives a restart (end time is on disk)")
        check(store2.is_paused(again) is True, "after a restart the device is still paused")
        check(store2.repeat_alert_events(app.now_ts()) == [], "and still sends no repeat alerts")

        # لما الوقت يخلص: الإيقاف بيتشال والفحص بيرجع عادي
        with store2.lock:
            store2._find(host_id)["pause_until"] = app.now_ts() - 5
        expired = store2.clear_expired_pause(store2._find(host_id))
        check(expired is True, "an expired pause is cleared")
        with store2.lock:
            check(store2._find(host_id).get("pause_until") is None, "the end time is gone from the file")
            check(store2.is_paused(store2._find(host_id)) is False, "the device is checked again")
        resumed, error = store2.resume_host(host_id)
        check(error is None and resumed["paused"] is False, "resuming early works too")
        store = store2

        # ---------------- الملخص اليومي ----------------
        settings = dict(store.settings)
        settings["digest_enabled"] = True
        settings["digest_time"] = "08:00"
        state = {"last_sent": None, "attempts": 0, "attempt_date": None, "last_attempt_at": None}
        before = datetime.datetime(2026, 12, 10, 7, 59)
        after = datetime.datetime(2026, 12, 10, 8, 0)
        check(app.digest_due(settings, state, before) is False, "no digest before its time")
        check(app.digest_due(settings, state, after) is True, "the digest is due at its time")
        check(app.digest_due(settings, state, datetime.datetime(2026, 12, 10, 23, 30)) is True,
              "a digest missed in the morning is still due later the same day")
        settings["digest_enabled"] = False
        check(app.digest_due(settings, state, after) is False, "turning the digest off stops it")
        settings["digest_enabled"] = True
        state = {"last_sent": "2026-12-10", "attempts": 0, "attempt_date": "2026-12-10", "last_attempt_at": None}
        check(app.digest_due(settings, state, after) is False, "one digest per day, not two")
        check(app.digest_due(settings, state, datetime.datetime(2026, 12, 11, 8, 5)) is True,
              "the next day it is due again")

        store.mark_digest("2026-12-10", ok=False, detail="telegram is off")
        store.mark_digest("2026-12-10", ok=False, detail="telegram is off")
        store.mark_digest("2026-12-10", ok=False, detail="telegram is off")
        third = dict(store.digest)
        check(third.get("attempts") == 3, "failed attempts are counted (%s)" % third.get("attempts"))
        check(app.digest_due(settings, third, datetime.datetime(2026, 12, 10, 23, 0)) is False,
              "after 3 failed tries it waits for tomorrow instead of retrying all day")
        store.mark_digest("2026-12-11", ok=True)
        store3 = fresh_store(app, data)
        check(store3.digest.get("last_sent") == "2026-12-11",
              "the digest state survives a restart (%s)" % store3.digest.get("last_sent"))
        check(app.digest_due(dict(store3.settings), store3.digest, datetime.datetime(2026, 12, 11, 9, 0)) is False,
              "and it does not send a second digest after the restart")

        digest_text = app.build_digest_text(store3)
        check("ملخص" in digest_text, "the digest text is built")
        check("الخطوط" in digest_text or "مفيش خطوط" in digest_text, "the digest mentions the line states")
        check("متوسط" in digest_text, "the digest has the average latency line")
        store = store3
        store.settings["brand_name"] = "ExampleCo"

        # ---------------- النسخة الأسبوعية ----------------
        folder = os.path.join(work, "backups")
        os.makedirs(folder, exist_ok=True)
        foreign = os.path.join(folder, "مهم-مش-بتاعنا.txt")
        with open(foreign, "w", encoding="utf-8") as handle:
            handle.write("do not delete me")
        old_own = "LanMonitoring-ExampleCo-backup-2026-01-01-v1.6.0-PLAIN.json"
        with open(os.path.join(folder, old_own), "w", encoding="utf-8") as handle:
            handle.write("{}")
        store.autobackup = {"dir": folder, "created": [old_own], "last_run": None}
        store.save_autobackup()

        ok, name, detail = app.run_auto_backup(store, folder=folder, keep=1, secrets=False)
        check(ok is True, "the weekly backup is written (%s)" % (detail if not ok else name))
        check(name is not None and name.startswith("LanMonitoring-ExampleCo-backup-") and name.endswith("-PLAIN.json"),
              "the file name is the same as the manual export (%s)" % name)
        check(name and ("-v%s-" % app.APP_VERSION) in name, "the name carries the current version")
        path = os.path.join(folder, name)
        check(os.path.isfile(path), "the file is really on disk")
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
        check(payload.get("format") == "lanmonitoring-backup-data", "the file is a real backup, not an empty shell")
        check(payload["data"].get("hosts"), "the backup carries the devices")
        check(not os.path.isfile(os.path.join(folder, old_own)), "the oldest copy it made itself is removed (keep=1)")
        check(os.path.isfile(foreign), "a file it did not create is never deleted")
        check(store.autobackup.get("last_run") == datetime.date.today().isoformat(),
              "the run date is saved so it does not run twice the same day")
        check(len(store.autobackup.get("created") or []) == 1, "only the kept copy stays in its own list")

        # فولدر تاني: مش بيمسح أي حاجة فيه حتى لو الاسم موجود في قائمته
        other = os.path.join(work, "other")
        os.makedirs(other, exist_ok=True)
        same_name = os.path.join(other, name)
        with open(same_name, "w", encoding="utf-8") as handle:
            handle.write("{}")
        store.autobackup = {"dir": folder, "created": [name], "last_run": None}
        store.save_autobackup()
        ok2, name2, _detail2 = app.run_auto_backup(store, folder=other, keep=1, secrets=False)
        check(ok2 is True, "the backup also runs into a second folder")
        check(os.path.isfile(same_name), "a file in another folder is not deleted just because its name is known")

        # الإيقاف/التشغيل والجدول الأسبوعي
        settings = dict(store.settings)
        settings.update({"auto_backup": True, "auto_backup_dir": folder, "auto_backup_keep": 8,
                         "auto_backup_dow": 6, "auto_backup_time": "09:00"})
        sunday = datetime.datetime(2026, 12, 13, 9, 30)
        check(sunday.weekday() == 6, "2026-12-13 is a Sunday")
        check(app.auto_backup_due(settings, {"last_run": None}, sunday) is True, "the weekly backup is due on its day")
        check(app.auto_backup_due(settings, {"last_run": "2026-12-13"}, sunday) is False,
              "and not twice on the same day")
        check(app.auto_backup_due(settings, {"last_run": None}, datetime.datetime(2026, 12, 13, 8, 59)) is False,
              "not before its time")
        check(app.auto_backup_due(settings, {"last_run": None}, datetime.datetime(2026, 12, 12, 10, 0)) is False,
              "not on another day")
        check(app.auto_backup_next_at(settings, datetime.datetime(2026, 12, 10, 12, 0)) ==
              datetime.datetime(2026, 12, 13, 9, 0), "the next run is the coming Sunday at 09:00")

        # الإعدادات: الفولدر والتحقق
        saved, error = store.set_settings({"auto_backup": True, "auto_backup_dir": ""})
        check(error is not None, "turning the weekly backup on without a folder is refused")
        missing = os.path.join(work, "new-folder")
        saved, error = store.set_settings({"auto_backup": True, "auto_backup_dir": missing})
        check(error is None and os.path.isdir(missing), "a folder that does not exist yet is created on save")
        check(saved.get("auto_backup") is True, "the weekly backup switch is saved")
        saved, error = store.set_settings({"alert_repeat_min": 4})
        check(error is not None, "a repeat interval below 5 minutes is refused")
        saved, error = store.set_settings({"digest_time": "8:00"})
        check(error is None and saved.get("digest_time") == "08:00", "the digest time is stored as HH:MM")
        saved, error = store.set_settings({"digest_time": "25:00"})
        check(error is not None, "an impossible digest time is refused")

        # الإعدادات دي بترجع زي ما هي بعد إعادة تشغيل
        store4 = fresh_store(app, data)
        check(store4.settings.get("auto_backup") is True, "the weekly backup switch survives a restart")
        check(store4.settings.get("auto_backup_dir") == missing, "the folder survives a restart")
        check(store4.settings.get("digest_time") == "08:00", "the digest time survives a restart")
    finally:
        shutil.rmtree(work, ignore_errors=True)

    if FAILS:
        print("\n%d check(s) failed:" % len(FAILS))
        for item in FAILS:
            print("  - " + item)
        return 1
    print("\nall v1.6.4 schedule checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
