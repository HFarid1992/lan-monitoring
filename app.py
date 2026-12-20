#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Lan Monitoring — أداة بسيطة لمراقبة الأجهزة والسيرفرات من المتصفح.

Python 3 قياسي بس (مفيش pip). بتشتغل على ويندوز ولينكس وماك.
الفكرة: سيرفر ويب صغير على 0.0.0.0:8080، بيفحص الأجهزة اللي انت كاتبها
(ping / TCP / HTTP) كل فترة، وبيوري النتيجة في صفحة عربية بتحدّث نفسها.
"""

import argparse
import base64
import concurrent.futures
import datetime
import hashlib
import html as html_mod
import hmac
import ipaddress
import json
import os
import queue
import re
import socketserver
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import uuid
import webbrowser
import zipfile
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlparse
import urllib.parse
import urllib.request

# v1.7.6: وحدة الشهادة جنب app.py. بنضيف فولدر البرنامج للمسار عشان تشتغل حتى
# لما حد يستورد app.py من مكان تاني (زي اختبارات الـci).
_APP_DIR = os.path.dirname(os.path.abspath(__file__))
if _APP_DIR not in sys.path:
    sys.path.insert(0, _APP_DIR)
import tls_cert

FROZEN = bool(getattr(sys, "frozen", False))
if FROZEN:
    # PyInstaller one-file: الملفات (web/ والصور وغيرها) بتتفك في sys._MEIPASS.
    BASE_DIR = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
APP_NAME = "Lan Monitoring"
APP_SLUG = "LanMonitoring"
OLD_APP_SLUG = "Lan Monitoring"
DATA_FILES = ("hosts.json", "settings.json", "wan.json", "incidents.json", "sessions.json")


def _user_data_root():
    """مكان بيانات المستخدم: %APPDATA% على ويندوز، و~/.local/share على لينكس/ماك."""
    if os.name == "nt":
        return os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")


def _migrate_data(target):
    """أول تشغيل: ننقل بيانات Lan Monitoring القديمة لو فولدر البيانات الجديد فاضي.

    المصادر بالترتيب: %APPDATA%\\Lan Monitoring، وبعدين فولدر الأداة نفسه (النسخة
    المحمولة القديمة اللي كانت بتحفظ البيانات جنب app.py). الفولدر القديم
    مبيتلمسش خالص.
    """
    has_target = (os.path.exists(os.path.join(target, "hosts.json"))
                  or os.path.exists(os.path.join(target, "settings.json")))
    sources = []
    old_appdata = os.path.join(_user_data_root(), OLD_APP_SLUG)
    if os.path.abspath(old_appdata) != os.path.abspath(target):
        sources.append(old_appdata)
    sources.append(BASE_DIR)
    for src in sources:
        try:
            if not os.path.isdir(src) or os.path.abspath(src) == os.path.abspath(target):
                continue
            found = [name for name in DATA_FILES if os.path.exists(os.path.join(src, name))]
            if not found:
                continue
        except Exception:
            continue
        if has_target:
            return ("skip", src, found)
        try:
            os.makedirs(target, exist_ok=True)
            for name in found:
                shutil.copy2(os.path.join(src, name), os.path.join(target, name))
        except Exception:
            continue
        return ("copy", src, found)
    return None


def _argv_value(flag):
    """قيمة --flag من سطر الأوامر (بيفضل شغال حتى قبل argparse)."""
    argv = list(sys.argv[1:])
    for index, item in enumerate(argv):
        if item == flag and index + 1 < len(argv):
            return argv[index + 1]
        if item.startswith(flag + "="):
            return item.split("=", 1)[1]
    return ""


def _resolve_data_dir():
    # v1.7.0: --data-dir بيغلب كل حاجة، لأن الخدمة بتشتغل بحساب SYSTEM
    # و%APPDATA% بتاعها مش بتاع المستخدم اللي سطّب الأداة.
    from_cli = (_argv_value("--data-dir") or "").strip()
    if from_cli:
        return os.path.abspath(from_cli)
    override = (os.environ.get("LANMONITORING_DATA_DIR")
                or os.environ.get("NETWATCH_DATA_DIR") or "").strip()
    if override:
        return os.path.abspath(override)
    return os.path.join(_user_data_root(), APP_SLUG)


DATA_DIR = _resolve_data_dir()

# v1.8.7: من إمتى والسيرفر شغال (بيتعرض في الشريط العلوي)
PROCESS_START = time.time()


def display_path(path):
    """مسار مقروء للمستخدم: %APPDATA%\LanMonitoring بدل المسار الكامل على ويندوز."""
    if not path:
        return ""
    appdata = os.environ.get("APPDATA") or ""
    if appdata:
        low, base = path.replace("/", "\\").lower(), appdata.replace("/", "\\").lower()
        if low == base:
            return "%APPDATA%"
        if low.startswith(base + "\\"):
            return "%APPDATA%\\" + path.replace("/", "\\")[len(appdata):].lstrip("\\")
        return ""
    # v1.8.7: مش ويندوز؟ منعرضش مسار نظام خام للمستخدم؛ الواجهة بتقول «فولدر backups».
    return ""

try:
    os.makedirs(DATA_DIR, exist_ok=True)
except Exception:
    DATA_DIR = BASE_DIR
MIGRATED_FROM = _migrate_data(DATA_DIR)
HOSTS_FILE = os.path.join(DATA_DIR, "hosts.json")
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")
SEED_FILE = os.path.join(BASE_DIR, "seed.json")
INCIDENTS_FILE = os.path.join(DATA_DIR, "incidents.json")
SESSIONS_FILE = os.path.join(DATA_DIR, "sessions.json")
WEB_DIR = os.path.join(BASE_DIR, "web")


def _peek_setting(key, default=None):
    """قيمة إعداد من الملف قبل ما الـStore يقوم (الاستقبال بيتربط قبل تحميل الإعدادات)."""
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict) and key in data:
            return data[key]
    except (OSError, ValueError):
        pass
    return default

APP_VERSION = "1.9.26"

# --------------------------------------------------------------------------
# الترجمة — عربي (افتراضي) وإنجليزي
# كل نص ظاهر للمستخدم بيتحول من العربي للإنجليزي بالقاموس ده.
# --------------------------------------------------------------------------
_I18N_EN = {
    # ---- v1.6.4: التنبيه المتكرر، الملخص اليومي، النسخة الأسبوعية، الإيقاف المؤقت ----
    '🔁 الجهاز لسه واقع\n\nالجهاز: %s\nالعنوان: %s (%s)\nواقع من: %s\nمدة الانقطاع: %s\nالتنبيه ده بيتكرر كل %d دقيقة لحد ما يرجع.':
        '🔁 Still down\n\nDevice: %s\nAddress: %s (%s)\nDown since: %s\nOutage so far: %s\nThis alert repeats every %d minutes until it comes back.',
    '🔁 %d أجهزة لسه واقعة\n': '🔁 %d devices still down\n',
    '• %s — %s — واقعة من %s (%s)': '• %s — %s — down since %s (%s)',
    '📋 ملخص Lan Monitoring اليومي': '📋 Lan Monitoring daily digest',
    'الوقت: %s': 'Time: %s',
    # v1.9.2: رسايل تليجرام الجديدة
    'Lan Monitoring — السيرفيس بدأ': 'Lan Monitoring — the service started',
    'Lan Monitoring — السيرفيس وقف': 'Lan Monitoring — the service stopped',
    'نسخة احتياطية يدوية': 'A manual backup',
    'إعادة ضبط المصنع': 'Factory reset',
    'البنود: %s': 'Items: %s',
    'نسخة احتياطية تلقائية': 'An automatic backup',
    'استعادة نسخة احتياطية': 'A backup restore',
    '\nتمت بنجاح\nالوقت: %s': '\nFinished successfully\nTime: %s',
    '\nفشلت: %s\nالوقت: %s': '\nFailed: %s\nTime: %s',
    'جهاز جديد': 'A new device',
    'تعديل جهاز': 'A device was edited',
    'حذف جهاز': 'A device was deleted',
    'تغيير جهاز': 'A device changed',
    '\nالجهاز: %s\nالوقت: %s': '\nDevice: %s\nTime: %s',
    '\nالجهاز: %s\nالعنوان: %s\nالوقت: %s': '\nDevice: %s\nAddress: %s\nTime: %s',
    'تفريغ السجلات': 'The logs were cleared',
    'سجل الانقطاعات': 'the incident log',
    'سجل الأجهزة': 'the device history',
    'سجل القراءات': 'the readings log',
    'سجل الخطوط': 'the line events log',
    'سجل النشاط': 'the activity log',
    '\nالسجل: %s\nالوقت: %s': '\nLog: %s\nTime: %s',
    'شهادة HTTPS اتجددت': 'The HTTPS certificate was renewed',
    'تجديد شهادة HTTPS فشل': 'Renewing the HTTPS certificate failed',
    '\nالسبب: %s\nالوقت: %s': '\nReason: %s\nTime: %s',
    'الأجهزة: %d — شغال %d — بطيء %d — واقع %d': 'Devices: %d — up %d — slow %d — down %d',
    'موقوف مؤقتًا: %s': 'Paused: %s',
    'واقعة دلوقتي: %s': 'Down right now: %s',
    'مفيش جهاز واقع دلوقتي ✅': 'No device is down right now ✅',
    'مفيش خط واقع دلوقتي ✅': 'No line is down right now ✅',
    'انقطاعات آخر ٢٤ ساعة: %d — إجمالي الوقوع: %s': 'Incidents in the last 24 hours: %d — total downtime: %s',
    'متوسط زمن الاستجابة: %s': 'Average response time: %s',
    'الخطوط: %s': 'Lines: %s',
    'مفيش قراءة': 'no reading',
    'التنبيه المتكرر لازم يكون رقم بالدقايق': 'The repeat interval must be a number of minutes',
    'التنبيه المتكرر لازم يكون بين 5 و1440 دقيقة': 'The repeat interval must be between 5 and 1440 minutes',
    'وقت الملخص لازم يكون زي 08:00': 'The digest time must look like 08:00',
    'وقت النسخة لازم يكون زي 09:00': 'The backup time must look like 09:00',
    'عدد النسخ المحفوظة لازم يكون رقم': 'The number of copies to keep must be a number',
    'عدد النسخ المحفوظة لازم يكون بين 1 و60': 'The number of copies to keep must be between 1 and 60',
    'يوم النسخة لازم يكون من 0 لـ6': 'The backup day must be between 0 and 6',
    'مش قادر أفتح الفولدر ده: %s': 'Cannot open this folder: %s',
    'اختار فولدر النسخة قبل ما تشغّل النسخة الأسبوعية': 'Pick the backup folder before turning on the weekly backup',
    'اختار فولدر النسخة الأول': 'Pick the backup folder first',
    'مش قادر أفتح فولدر النسخة %s: %s': 'Cannot open the backup folder %s: %s',
    'مش قادر أكتب النسخة في %s: %s': 'Cannot write the backup in %s: %s',
    'مدة الإيقاف لازم تكون رقم بالدقايق': 'The pause length must be a number of minutes',
    'مدة الإيقاف لازم تكون بين دقيقة و30 يوم': 'The pause length must be between one minute and 30 days',
    'إيقاف مؤقت لـ«%s» لحد %s': 'Paused "%s" until %s',
    'رجّع الفحص لـ«%s»': 'Resumed checking "%s"',
    'الجهاز موقوف مؤقتًا لحد %s': 'The device is paused until %s',
    'ملخص يومي': 'daily digest',
    'نسخة أسبوعية': 'weekly backup',
    '%d ثانية': '%d sec',
    '%d دقيقة': '%d min',
    '%d دقيقة و%d ثانية': '%d min %d sec',
    '%d ساعة': '%d hr',
    '%d ساعة و%d دقيقة': '%d hr %d min',
    '%d مرات': '%d times',
    '%d يوم': '%d days',
    '%d يوم و%d ساعة': '%d days %d hr',
    'Lan Monitoring شغال ✓': 'Lan Monitoring is running ✓',
    'Lan Monitoring مش قادر يفتح البورت %d.\nممكن تكون نسخة تانية شغالة بالفعل.\nالتفاصيل في logs/lanmonitoring.log': 'Lan Monitoring could not open port %d.\nAnother copy may already be running.\nDetails are in logs/lanmonitoring.log',
    'Lan Monitoring — أداة بسيطة لمراقبة الأجهزة والسيرفرات من المتصفح.\n\nPython 3 قياسي بس (مفيش pip). بتشتغل على ويندوز ولينكس وماك.\nالفكرة: سيرفر ويب صغير على 0.0.0.0:8080، بيفحص الأجهزة اللي بتضيفها كل شوية، وبيوريك حالتها في المتصفح.': 'Lan Monitoring - a small tool to monitor network devices and servers from the browser.\n\nStandard Python 3 only (no pip). Runs on Windows, Linux and macOS.\nThe idea: a small web server on 0.0.0.0:8080 that checks the devices you add every so often and shows their state in the browser.',
    'Lan Monitoring — مراقبة الأجهزة والسيرفرات': 'Lan Monitoring - device and server monitoring',
    '[Lan Monitoring] أول تشغيل: حطيت أمثلة من seed.json في hosts.json': '[Lan Monitoring] First run: added the examples from seed.json to hosts.json',
    '[Lan Monitoring] اتضاف %d جهاز من الاكتشاف': '[Lan Monitoring] %d device(s) added from discovery',
    '[Lan Monitoring] اتعمل باسورد الأدمن ✓': '[Lan Monitoring] admin password set ✓',
    '[Lan Monitoring] اكتشاف على %s: %d جهاز في %s ثانية': '[Lan Monitoring] discovery on %s: %d device(s) in %s seconds',
    '[Lan Monitoring] محاولة دخول غلط من %s': '[Lan Monitoring] failed login attempt from %s',
    '[Lan Monitoring] مستقبل syslog شغال على UDP %d': '[Lan Monitoring] syslog receiver listening on UDP %d',
    '[Lan Monitoring] وقفت.': '[Lan Monitoring] stopped.',
    '[تنبيه] hosts.json كان فيه مشكلة، اتحفظ نسخة باسم hosts.json.broken': '[warn] hosts.json had a problem; a copy was saved as hosts.json.broken',
    '[تنبيه] incidents.json فيه مشكلة، هنبدأ بسجل جديد: %s': '[warn] incidents.json has a problem; starting a new log: %s',
    '[تنبيه] settings.json فيه مشكلة، هنستخدم الإعدادات الافتراضية: %s': '[warn] settings.json has a problem; using default settings: %s',
    '[تنبيه] syslog: %s': '[warn] syslog: %s',
    '[تنبيه] wan.json فيه مشكلة، هنبدأ من جديد: %s': '[warn] wan.json has a problem; starting over: %s',
    '[Lan Monitoring] تسجيل دخول ناجح\nالوقت: %s\nالجهاز: %s': '[Lan Monitoring] Sign-in succeeded\nTime: %s\nFrom: %s',
    '[Lan Monitoring] محاولة دخول فاشلة\nالوقت: %s\nالجهاز: %s': '[Lan Monitoring] Sign-in attempt failed\nTime: %s\nFrom: %s',
    'بتاريخ': 'Date',
    'النوع': 'Type',
    'العنوان': 'Address',
    'النتيجة': 'Result',
    'التفاصيل': 'Details',
    'نجحت': 'ok',
    'فشلت': 'failed',
    '[تنبيه] تليجرام: %s': '[warn] telegram: %s',
    '[تنبيه] قراءة الخطوط: %s': '[warn] reading the lines: %s',
    '[تنبيه] مشكلة في تنبيه تليجرام: %s': '[warn] telegram alert problem: %s',
    '[تنبيه] مشكلة في فحص الإنترنت: %s': '[warn] internet check problem: %s',
    '[تنبيه] مشكلة في قراءة الخطوط: %s': '[warn] line reading problem: %s',
    '[تنبيه] مقدرتش أقرا seed.json: %s': '[warn] could not read seed.json: %s',
    '[خطأ] مش قادر أفتح البورت %d: %s': '[error] cannot open port %d: %s',
    'ping الراوتر بتاع الخط اللي شايل الترافيك.': 'Ping for the router of the line carrying the traffic.',
    'رد تليجرام مش مفهوم': 'Telegram sent a reply that could not be read',
    'تليجرام رفض الطلب: %s': 'Telegram rejected the request: %s',
    'مفيش bot token — اكتبه في الخانة الأول، أو احفظه': 'No bot token yet - type it in the field first, or save it',
    'ping على الإنترنت نفسه — إشارة مستقلة عن الـHTTP وعن ping الراوتر.': 'Ping to the internet itself - a signal independent of the HTTP check and of the router ping.',
    'syslog من Sophos': 'syslog from Sophos',
    '· شغال:': '· Up:',
    '،': ',',
    'آخر الحوادث، الأحدث الأول.': 'Latest incidents, newest first.',
    'آخر رسائل syslog الخام بعدد السطور اللي المستخدم اختاره.': 'The latest raw syslog lines, as many as the user chose.',
    'آخر رسالة جيت واي من السوفوس': 'Last gateway message from Sophos',
    'آخر مرة الإنترنت كان شغال: %s': 'Internet was last up at: %s',
    'أعلى حركة رفع في آخر قراءة': 'Highest upload traffic in the last reading',
    'أقرب IP للجهاز على الشبكة المحلية (مش بيبعت ولا بايت فعليًا).': 'The closest IP of this machine on the local network (no bytes are actually sent).',
    'أقصى 5 عناوين لفحص الإنترنت': 'Up to 5 addresses for the internet check',
    'أقصى عدد في المرة الواحدة 60 جهاز': 'At most 60 devices at a time',
    'أقل مدة انقطاع لازم تكون بين 0 و 3600 ثانية': 'The minimum outage must be between 0 and 3600 seconds',
    'أقل مدة انقطاع لازم تكون رقم بالثواني': 'The minimum outage must be a number of seconds',
    'أمر ping مش موجود على الجهاز': 'The ping command is not available on this machine',
    'أوسع من /24 مرفوض. /24 يعني 254 جهاز بالكتير': 'Anything wider than /24 is rejected. /24 means 254 devices at most',
    'أول خط شغال': 'First line that is up',
    'أي استثناء مش متوقع في أي خيط يتحفظ بالـtraceback بتاعه في lanmonitoring.log.': 'Any unexpected exception in any thread is saved with its traceback in lanmonitoring.log.',
    'إجمالي الترافيك (Mbps)': 'Total traffic (Mbps)',
    'إجمالي ثواني الوقوع لجهاز من وقت معين لحد دلوقتي.': 'Total down seconds for a device from a given time until now.',
    'إشارة واحدة بقت «واقعة»: فشل متكرر + استمرار المدة.': 'A single signal is "down": repeated failure plus the duration being met.',
    'إعادة تشغيل من الواجهة — بترجع (اتعمل؟، رسالة).': 'Restart from the UI - returns (done?, message).',
    'إعادة تشغيل يدوية للخيط %s': 'Manual restart of thread %s',
    'اتبعت كود استرجاع على شات تليجرام': 'A recovery code was sent to the Telegram chat',
    '\nالمستخدم: %s': '\nUser: %s',
    'دخول ناجح': 'Signed in',
    'جهاز جديد: %s (%s)': 'New device: %s (%s)',
    'اتضاف %d جهاز من الاكتشاف': '%d devices added from discovery',
    'اتعدل جهاز: %s': 'Device edited: %s',
    ' · الخانات: %s': ' · fields: %s',
    'اتمسح جهاز: %s': 'Device deleted: %s',
    'خط جديد: %s (%s)': 'New line: %s (%s)',
    'اتمسح خط: %s': 'Line deleted: %s',
    'اتغيرت إعدادات: %s': 'Settings changed: %s',
    'اتحفظت الإعدادات': 'Settings saved',
    'اتعلم %d حادثة كمقروءة': '%d incidents marked read',
    'اتمسح %d حادثة': '%d incidents deleted',
    'اتمسح سجل الانقطاعات': 'The incident log was cleared',
    'اتمسح سجل أحداث الخطوط': 'The line events log was cleared',
    'اتمسح سجل القراءات': 'The readings log was cleared',
    'اتمسح سجل القراءات (%d قراءة)': 'The readings log was cleared (%d readings)',
    'اسم الخط اتغيّر من %s لاسم الجيت وي: %s': 'The line was renamed from %s to the gateway name: %s',
    'اتعلم %d حدث خط كمقروء': '%d line events marked read',
    'اتمسح %d حدث خط': '%d line events deleted',
    'باسورد غلط': 'Wrong password',
    'خروج': 'Signed out',
    'اتضاف حساب: %s': 'Account added: %s',
    'اتعدل حساب: %s': 'Account edited: %s',
    'اتمسح حساب: %s': 'Account deleted: %s',
    'اسم المستخدم أو الباسورد غلط': 'Wrong username or password',
    'الصفحة دي مش مسموحة للحساب ده': 'This page is not allowed for this account',
    'الحساب ده للقراءة بس': 'This account is read-only',
    'الإعدادات الحساسة مش مسموحة للحساب ده': 'Sensitive settings are not allowed for this account',
    'اكتب اسم المستخدم': 'Type a username',
    'الباسورد لازم 8 حروف على الأقل': 'The password must be at least 8 characters',
    'الاسم ده مستخدم بالفعل': 'That username is already taken',
    'الحساب مش موجود': 'That account does not exist',
    'لازم يفضل حساب واحد على الأقل عنده إعدادات حساسة وحق التعديل': 'At least one account must keep sensitive settings and edit rights',
    'مينفعش تمسح آخر حساب عنده إعدادات حساسة وحق التعديل': 'You cannot delete the last account with sensitive settings and edit rights',
    'لازم يفضل حساب شغال عنده صلاحية إدارة المستخدمين': 'At least one enabled account must keep the user management right',
    'مينفعش تمسح آخر حساب شغال عنده صلاحية إدارة المستخدمين': 'You cannot delete the last enabled account with the user management right',
    'الحساب ده متوقف، رجع للأدمن': 'This account is disabled, contact the admin',
    'الحساب ده مش مسموح له بالحاجة دي': 'This account is not allowed to do that',
    'الحساب ده للقراءة بس في الحاجة دي': 'This account is read-only for that',
    'محاولة دخول على حساب متوقف': 'sign-in attempt on a disabled account',
    'اتوقف حساب: %s': 'Account disabled: %s',
    'اتفعل حساب: %s': 'Account enabled: %s',
    'اتغير باسورد: %s': 'Password changed: %s',
    'اتقفلت جلسات %s (%d)': 'Closed sessions for %s: %d',
    'مش مسموح بتغيير: %s': 'Not allowed to change: %s',
    'الحساب ده مش مسموح له بتغيير الإعداد ده': 'This account cannot change that setting',
    'الحساب ده مش مسموح له بتغيير باسورد حساب تاني': 'This account cannot change another account password',
    'الحساب ده مش مسموح له بتغيير الباسورد': 'This account cannot change the password',
    'غير معروف': 'unknown',
    # v1.9.7: قالب موحّد لكل تنبيه عملية (مين عملها ونتيجتها)
    'عدد الفشل المتتالي لازم يكون رقم': 'The consecutive-failure count must be a number',
    'عدد الفشل المتتالي لازم يكون بين 1 و 20': 'The consecutive-failure count must be between 1 and 20',
    'النتيجة: تم': 'Result: done',
    'النتيجة: فشل — %s': 'Result: failed — %s',
    'بواسطة: %s': 'By: %s',
    'البرنامج (تلقائي)': 'the program (automatic)',
    'الجهاز: %s': 'Device: %s',
    'العنوان: %s': 'Address: %s',
    'الخط: %s': 'Line: %s',
    'خط جديد': 'A new line',
    'تعديل خط': 'A line was edited',
    'حذف خط': 'A line was deleted',
    'تغيير خط': 'A line changed',
    'تجديد شهادة HTTPS': 'Renewing the HTTPS certificate',
    'السجل: %s': 'Log: %s',
        'الحساب: %s': 'Account: %s',
    'إضافة حساب': 'A user was added',
    'تعديل حساب': 'A user was edited',
    'تغيير باسورد حساب': 'A user password was changed',
    'إيقاف حساب': 'A user was disabled',
    'تشغيل حساب': 'A user was enabled',
    'حذف حساب': 'A user was deleted',
    'اتربط بواجهة تانية: ifIndex %d (%s) بدل %s': 'Linked to a different interface: ifIndex %d (%s) instead of %s',
    'اتعاد التشغيل': 'restarted',
    'اختار واجهة من القائمة الأول': 'Pick an interface from the list first',
    'استنى %d ثانية قبل ما تطلب كود تاني.': 'Wait %d seconds before requesting another code.',
    'اسم الجهاز من الـDNS العكسي، بحد زمني عشان ما يعلّقش الفحص.': 'The device name from reverse DNS, with a timeout so the check does not hang.',
    'اسم الخط طويل أوي (60 حرف بحد أقصى)': 'The line name is too long (60 characters max)',
    'اسم الخط مش فاضي': 'The line name cannot be empty',
    'اقفل الشباك ده أو اضغط Ctrl+C عشان توقف الأداة': 'Close this window or press Ctrl+C to stop the tool',
    'اكتب bot token و chat id الأول قبل ما تفعّل تنبيهات تليجرام': 'Enter the bot token and chat id first before enabling Telegram alerts',
    'اكتب اسم للجهاز الأول': 'Enter a device name first',
    'اكتب عنوان الجهاز (IP أو دومين)': 'Enter the device address (IP or domain)',
    'اكتب عنوان جهاز الـSNMP والـ community الأول قبل ما تفعّل قراءة الخطوط': 'Enter the SNMP host and community first before enabling line reading',
    'اكتب عنوان واحد على الأقل لفحص الإنترنت': 'Enter at least one address for the internet check',
    'الأجهزة: %d   |   الفحص كل %s ثانية': 'Devices: %d   |   Checking every %s seconds',
    'الإشارات دلوقتي:': 'Signals right now:',
    'الإشارات شغالة': 'All signals agree the internet is up',
    'الإشارات مش متفقين — فاشل:': 'Signals disagree - failing:',
    'الإشارات:': 'Signals:',
    'الإعدادات اللي بتروح للمتصفح، من غير الـ bot token ولا الـ hash بتاع الباسورد.': 'The settings sent to the browser, without the bot token or the password hash.',
    'الإنترنت رجع — الفحص من جهاز الأداة نجح': "Internet is back - the check from the tool's machine succeeded",
    'الإنترنت واقع': 'Internet is down',
    'الإنترنت واقع من جهاز الأداة — %s': "Internet is down from the tool's machine - %s",
    'الإنترنت واقع —': 'Internet is down -',
    'الاتصال اترفض (البورت مقفول)': 'Connection refused (port closed)',
    'الاسم طويل جدًا (60 حرف بحد أقصى)': 'The name is too long (60 characters max)',
    'الاسم مش بيتحوّل لـIP (DNS)': 'The name does not resolve to an IP (DNS)',
    'الاكتشاف بيدعم IPv4 بس': 'Discovery supports IPv4 only',
    'الاكتشاف وقع: %s': 'Discovery failed: %s',
    'الباسورد اتغيّر من شاشة الاسترجاع (كود تليجرام) — كل الجلسات القديمة اتقفلت': 'Password changed from the recovery screen (Telegram code) - all old sessions were closed',
    'الباسورد غلط': 'Wrong password',
    'الباسورد لازم %d حروف على الأقل': 'The password must be at least %d characters',
    'الباسورد متظبط بالفعل. سجّل دخول.': 'The password is already set. Please sign in.',
    'الباسوردين مش زي بعض': 'The passwords do not match',
    'البورت %d مستخدم من برنامج تاني على الجهاز ده. اختار بورت تاني (مثلاً 5514) وحطه في إعدادات الـsyslog في السوفوس.': 'Port %d is used by another program on this machine. Pick another port (for example 5514) and set it in the Sophos syslog settings.',
    'البورت (افتراضي 8080)': 'Port (default 8080)',
    'البورت لازم يكون بين 1 و 65535': 'The port must be between 1 and 65535',
    'البورت لازم يكون رقم': 'The port must be a number',
    'البيانات اللي وصلت مش صحيحة': 'The submitted data is not valid',
    'التحويل للخط الاحتياطي لسه يدوي — الأداة مش بتحوّل لوحدها. حوّل من السوفوس لو محتاج.': 'Switching to the backup line is still manual - the tool does not switch by itself. Switch from Sophos if you need to.',
    'الترافيك اتحول من %s لـ %s (من عدادات الواجهات)': 'Traffic moved from %s to %s (from the interface counters)',
    'الترتيب مش مطابق للأجهزة الموجودة، حدّث الصفحة وجرّب تاني': 'The order does not match the current devices; refresh the page and try again',
    'الترتيب مش مطابق للخطوط الموجودة، حدّث الصفحة وجرّب تاني': 'The order does not match the current lines; refresh the page and try again',
    'التلات إشارات متفقين: الإنترنت شغال': 'All three signals agree: the internet is up',
    'الثيم لازم يكون dark أو light': 'Theme must be dark or light',
    'حجم الكروت لازم يكون sm أو md أو lg': 'Card size must be sm, md or lg',
    'الجهاز اتحذف من الأداة': 'Device deleted',
    'الجهاز رجع جدول واجهات فاضي — اتأكد من الـ community': 'The device returned an empty interface table - check the community',
    'الجهاز رفض طلب SNMP (error-status %d)': 'The device rejected the SNMP request (error-status %d)',
    'الجهاز مش موجود': 'Device not found',
    'الخط أ': 'Line A',
    'الخط النشط دلوقتي': 'The line active right now',
    'الخط الوحيد الشغال': 'The only line that is up',
    'الخط ب': 'Line B',
    'الخط مش موجود': 'Line not found',
    'الخط: %s\nالواجهة: %s\nوقت الرجوع: %s\nمدة الانقطاع: %s': 'Line: %s\nInterface: %s\nBack up at: %s\nDowntime: %s',
    'الخط: %s\nالواجهة: %s\nوقت الوقوع: %s\nالمصدر: %s': 'Line: %s\nInterface: %s\nWent down at: %s\nSource: %s',
    'الخط: %s \n الواجهة: %s \n وقت الرجوع: %s \n مدة الانقطاع: %s': 'Line: %s \n Interface: %s \n Back up at: %s \n Downtime: %s',
    'الخط: %s \n الواجهة: %s \n وقت الوقوع: %s \n المصدر: %s': 'Line: %s \n Interface: %s \n Went down at: %s \n Source: %s',
    'الخطوة دي انتهت صلاحيتها. ابدأ من الأول.': 'This step has expired. Start again.',
    'الخيط %s كان واقف — اتعاد تشغيله (مرة %d)': 'Thread %s was stuck - restarted (time %d)',
    'الخيط %s واقف ومش بيتعاد لوحده — اقفل الأداة وافتحها': 'Thread %s is stuck and is not restarting itself - close the tool and start it again',
    'الخيط %s وقع من غير ما حد يمسكه: %s: %s\n%s': 'Thread %s died uncaught: %s: %s\n%s',
    'الخيط %s وقع من غير ما حد يمسكه: %s: %s \n %s': 'Thread %s died uncaught: %s: %s \n %s',
    'الخيط ده مش قابل لإعادة التشغيل من هنا': 'This thread cannot be restarted from here',
    'الخيط شغال أصلًا': 'The thread is already running',
    'الدخول محمي بباسورد أدمن.': 'Access is protected by an admin password.',
    'الرد جاي من صفحة تانية مش الصفحة الأصلية — ده غالباً يعني إن رصيد الباقة خلص أو المشغّل قافل الخدمة.': 'The reply came from a different page, not the original one - this usually means the plan balance ran out or the carrier blocked the service.',
    'الرد مش مفهوم — ممكن الفايروول شغال SNMP v3 مش v2c.': 'The reply was not understood - the firewall may be running SNMP v3 instead of v2c.',
    'الرسالة اتبعتت': 'Message sent',
    'السيرفر رد HTTP %d': 'The server returned HTTP %d',
    'الشبكة مش مفهومة. اكتبها بالشكل 192.168.1.0/24': 'Network not understood. Write it as 192.168.1.0/24',
    'العدادات واقفة': 'Counters are stale',
    'العدادات واقفة من %s ثانية': 'Counters stale for %s seconds',
    'العنوان اللي السيرفر يسمع عليه (افتراضي 0.0.0.0)': 'Address the server listens on (default 0.0.0.0)',
    'العنوان طويل جدًا': 'The address is too long',
    'العنوان فيه حروف مش مسموحة': 'The address contains invalid characters',
    'العنوان فيه حروف مش مسموحة (خليه IP أو دومين بس)': 'The address contains invalid characters (use an IP or a domain only)',
    'العنوان مش صحيح': 'Invalid address',
    'العنوان مش صحيح: %s': 'Invalid address: %s',
    'العنوان مش مفهوم، اكتب IP زي 192.168.1.1 أو دومين': 'Address not understood; enter an IP like 192.168.1.1 or a domain',
    'الـ chat id مش صح، خليه رقم زي 123456789 أو @channel': 'The chat id is not valid; use a number like 123456789 or @channel',
    'الـ community طويل أوي (64 حرف بحد أقصى)': 'The community string is too long (64 characters max)',
    'الفاصل لازم يكون بين 5 و 3600 ثانية': 'The interval must be between 5 and 3600 seconds',
    'الفاصل لازم يكون رقم بالثواني': 'The interval must be a number of seconds',
    'الفايروول بيرجع الواجهة بس مش بيرجع عدادات (ifTable/ifXTable) — الأرقام مش هتتحسب': 'The firewall returns the interface but no counters (ifTable/ifXTable) - the numbers will not be calculated',
    'الفايروول رد بجدول واجهات فاضي — اتأكد إن SNMP v2c مفعّل والـ community صح.': 'The firewall returned an empty interface table - make sure SNMP v2c is enabled and the community is correct.',
    'الفايروول رد ورفض الطلب — غالبًا الـ community غلط، أو SNMP متقفل على الواجهة دي.': 'The firewall replied but rejected the request - the community is probably wrong, or SNMP is disabled on that interface.',
    'الفحص علّق أكتر من المسموح': 'The check hung longer than allowed',
    'الفحص من جهاز الأداة نجح تاني': "The check from the tool's machine succeeded again",
    'القراءة فشلت. جرّب تتأكد من العنوان والـ community وإن SNMP v2c شغال.': 'The read failed. Check the address, the community and that SNMP v2c is running.',
    'الكود انتهت مدته (10 دقايق). اضغط «ابعت كود تاني».': 'The code has expired (10 minutes). Press "Send another code".',
    'الكود غلط. فاضل %d محاولات.': 'Wrong code. %d attempts left.',
    'الكود غلط. فاضل محاولتين.': 'Wrong code. Two attempts left.',
    'الكود غلط. فاضلة محاولة واحدة.': 'Wrong code. One attempt left.',
    'الكود غلط. مفيش محاولات فاضلة — اطلب كود جديد.': 'Wrong code. No attempts left - request a new code.',
    'اللغة لازم تكون ar أو en': 'Language must be ar or en',
    'المدة بين القراءتين قصيرة أوي — استنينا القراءة اللي بعدها': 'The gap between readings is too short - waited for the next reading',
    'المشرف لسه ماشتغلش': 'The supervisor is not running yet',
    'الواجهة %s %s': 'Interface %s %s',
    'الواجهة %s %s (SNMP)': 'Interface %s %s (SNMP)',
    'الواجهة دي متضافة بالفعل': 'This interface is already added',
    'الواجهة دي مربوطة بالفعل بالخط «%s»': 'This interface is already linked to the line "%s"',
    'الواجهة رقم %d مش موجودة على الجهاز': 'Interface %d does not exist on the device',
    'الواجهة رقم %s مش موجودة على الجهاز': 'Interface %s does not exist on the device',
    'الواجهة مش موجودة على الجهاز': 'The interface does not exist on the device',
    'الوضع الطبيعي (نفس الخط شايل الترافيك)': 'Normal (the same line is carrying the traffic)',
    'انتهت المهلة': 'Timed out',
    'انتهت المهلة (البورت مش بيرد)': 'Timed out (the port is not responding)',
    'بورت %d محتاج صلاحية مسؤول. شغّل الأداة كـRun as administrator، أو غيّر البورت لبورت عادي زي 5514 وحطه في إعدادات الـsyslog في السوفوس.': 'Port %d needs administrator rights. Run the tool as administrator, or change to a normal port such as 5514 and set it in the Sophos syslog settings.',
    'بورت الـSNMP لازم يكون بين 1 و 65535': 'The SNMP port must be between 1 and 65535',
    'بورت الـSNMP لازم يكون رقم': 'The SNMP port must be a number',
    'بورت الـsyslog لازم يكون بين 1 و 65535': 'The syslog port must be between 1 and 65535',
    'بورت الـsyslog لازم يكون رقم': 'The syslog port must be a number',
    'تحويل تاني بعد 10 ثواني من تنبيه (لازم يتمنع)': 'Another switch 10 seconds after an alert (must be blocked)',
    'تحويل حقيقي مستقر %d ثانية': 'A real switch stable for %d seconds',
    'تحويل سريع من غير استقرار %d ثانية': 'A brief switch without stability (%d seconds)',
    'تعذّر إرسال كود الاسترجاع على تليجرام: %s': 'Could not send the recovery code to Telegram: %s',
    'تعذّر إعادة تشغيل %s: %s': 'Could not restart %s: %s',
    'تعذّر تجهيز تنبيه تليجرام: %s': 'Could not prepare the Telegram alert: %s',
    'تعذّر تسجيل نتيجة %d جهاز في الدورة (الملف مقفول؟)': 'Could not record the result of %d device(s) in this cycle (file locked?)',
    'تعذّر تسجيل نتيجة «%s» (%s): %s': 'Could not record the result of "%s" (%s): %s',
    'تليجرام استلم الرسالة': 'Telegram received the message',
    'تليجرام رفض الرسالة: %s': 'Telegram rejected the message: %s',
    'تليجرام مش متظبط في الأداة، فمش هينفع نبعت كود.': 'Telegram is not configured in the tool, so a code cannot be sent.',
    'تنبيهات تليجرام مقفولة أو التوكن أو معرّف المحادثة ناقص': 'Telegram alerts are off, or the token/chat is missing',
    'جرّب بورت تاني:  python monitor.py --port 8081': 'Try another port:  python monitor.py --port 8081',
    'جهاز بدون اسم': 'Unnamed device',
    'جهاز محذوف': 'Deleted device',
    'حاجة مش مظبوطة. ابدأ من الأول.': 'Something is off. Start again.',
    'حد البطء لازم يكون بين 1 و 60000 مللي ثانية': 'The slow threshold must be between 1 and 60000 ms',
    'حد البطء لازم يكون رقم بالمللي ثانية': 'The slow threshold must be a number of milliseconds',
    'حدث %s على خط: %s': '%s event on line: %s',
    'حلقة الـsyslog وقعت: %s\n%s': 'The syslog loop crashed: %s\n%s',
    'خط %d': 'Line %d',
    'خط مش معروف': 'Unknown line',
    'خطأ مش متوقع: %s: %s\n%s': 'Unexpected error: %s: %s\n%s',
    'خطوط عندها عدادات حديثة': 'Lines with fresh counters',
    'دورة الفحص وقعت: %s\n%s': 'The check cycle crashed: %s\n%s',
    'راوتر الخط النشط': 'Router of the active line',
    'راوتر الخط النشط (%s)': 'Router of the active line (%s)',
    'رجعت': 'Back up',
    'رجعت تشتغل': 'Back up',
    'رد SNMP مش مفهوم: %s': 'Unreadable SNMP reply: %s',
    'ردّت صفحة تانية (بوابة المشغّل؟)': 'A different page answered (carrier portal?)',
    'رسالة الفايروول: %s': 'Firewall message: %s',
    'مش قادر أحدد الخط من الرسالة': 'Cannot tell which line this message is about',
    ' (اتربطت باسم الواجهة)': ' (matched by the interface name)',
    ' (اتربطت بالعنوان)': ' (matched by the address)',
    ' (اتربطت برقم البورت)': ' (matched by the port number)',
    ' (الرسالة تنطبق على أكتر من خط)': ' (the message fits more than one line)',
    'رقم الواجهة لازم يكون رقم': 'The interface index must be a number',
    'رقم الواجهة مش صحيح': 'Invalid interface index',
    'شكل الـ bot token مش صح، المفروض يبقى زي 123456789:AAH...': 'The bot token format is wrong; it should look like 123456789:AAH...',
    'صيغة البيانات مش صحيحة': 'The data format is not valid',
    'طلبت كود كتير. استنى %d دقيقة وجرب تاني.': 'You requested too many codes. Wait %d minutes and try again.',
    'ظبط عنوان جهاز الـSNMP والـ community الأول': 'Set the SNMP host and community first',
    'عدادات رجعت لورا (reset) — بدأنا قياس جديد': 'Counters went backwards (reset) - started a new measurement',
    'عدادات واقفة/قديمة (زي الحالة اللي شوفتها)': 'Stale/old counters (like the state you saw)',
    'عدد مرات الفشل لازم يكون بين 1 و 20': 'The failure count must be between 1 and 20',
    'عدد مرات الفشل لازم يكون رقم': 'The failure count must be a number',
    'عنوان جهاز الـSNMP مش صحيح (IP أو دومين)': 'The SNMP host address is invalid (IP or domain)',
    'غير اللي قبلها (%s)': 'Different from before (%s)',
    'غير معروفة': 'Unknown',
    'فاصل ping الإنترنت لازم يكون بين 5 و 3600 ثانية': 'The internet ping interval must be between 5 and 3600 seconds',
    'فاصل ping الإنترنت لازم يكون رقم بالثواني': 'The internet ping interval must be a number of seconds',
    'فاصل فحص الإنترنت لازم يكون بين 5 و 3600 ثانية': 'The internet check interval must be between 5 and 3600 seconds',
    'فاصل فحص الإنترنت لازم يكون رقم بالثواني': 'The internet check interval must be a number of seconds',
    'فاصل قراءة الخطوط لازم يكون بين 5 و 3600 ثانية': 'The line reading interval must be between 5 and 3600 seconds',
    'فاصل قراءة الخطوط لازم يكون رقم بالثواني': 'The line reading interval must be a number of seconds',
    'فاضي': 'Empty',
    'فحص HTTP': 'HTTP check',
    'فحص TCP محتاج رقم بورت': 'A TCP check needs a port number',
    'فحص TCP محتاج رقم بورت (زي 443 أو 3389)': 'A TCP check needs a port number (such as 443 or 3389)',
    'فشل': 'failed',
    'فشل الاتصال: %s': 'Connection failed: %s',
    'فشل الطلب: %s': 'Request failed: %s',
    'في شرط مش متوقع — بص على الجدول تحت': 'A condition did not behave as expected - see the table below',
    'قبل ما تسيب الأداة شغالة على شبكة الشركة.': 'before leaving the tool running on the company network.',
    'قفزة غير منطقية في العدادات (%s Mbps على وصلة %s) — اتخطت وبدأنا قياس جديد': 'Impossible jump in the counters (%s Mbps on a %s link) - skipped and started a new measurement',
    'كان شغال قبلها: %s': 'Was up before: %s',
    'كشف التحويل شغال: الحالة الطبيعية مطلعتش تنبيه، والتحويل الحقيقي طلّع تنبيه، والتحويل السريع والعدادات الواقفة والتنبيه المكرر اتمنعوا': 'Switch detection works: the normal state raised no alert, a real switch raised an alert, and the brief switch, stale counters and the duplicate alert were all blocked',
    'كل الشبكة': 'Whole network',
    'كلمات المطابقة طويلة أوي': 'The match keywords are too long',
    'كود استرجاع غلط (محاولة %d من %d)': 'Wrong recovery code (attempt %d of %d)',
    'كود الاسترجاع اتقبل — مسموح بتغيير الباسورد': 'Recovery code accepted - password change allowed',
    'لسه مفيش': 'Nothing yet',
    'لسه مفيش باسورد متظبط': 'No password set yet',
    'لسه مفيش تنبيه': 'No alert yet',
    'لسه مفيش فحص': 'No check yet',
    'محاولات كتير غلط. استنى دقيقة وجرّب تاني.': 'Too many failed attempts. Wait a minute and try again.',
    'محاولات كتير غلط. اطلب كود جديد.': 'Too many failed attempts. Request a new code.',
    'محاولات كود استرجاع كتير — اترفض الطلب': 'Too many recovery code attempts - request rejected',
    'محاولة تغيير باسورد بتذكرة غلط — اترفضت': 'Password change with a wrong ticket - rejected',
    'محتاج إعادة تشغيل الأداة': 'The tool needs a restart',
    'محتاج تسجيل دخول': 'Sign-in required',
    'مدة استقرار الوضع الجديد (ثانية)': 'Stability time of the new state (seconds)',
    'مدة الانقطاع: %s': 'Downtime: %s',
    'مرة واحدة': 'once',
    'مرتين': 'twice',
    'مستني نتيجة:': 'Waiting for a result:',
    'مش رسالة تحويل ولا لينك (لوج عادي، مش بيتحسب)': 'Neither a failover nor a link message (plain log, not counted)',
    'مش قادر أبعت على تليجرام: %s': 'Could not send to Telegram: %s',
    'مش قادر أبعت للفايروول أصلاً — العنوان غلط أو الجهاز مش على نفس الشبكة.': 'Cannot reach the firewall at all - wrong address, or the device is not on the same network.',
    'مش قادر أعرف شبكة الجهاز. اكتبها بنفسك زي 192.168.1.0/24': "Could not detect the machine's network. Type it yourself, e.g. 192.168.1.0/24",
    'مش قادر أفتح البورت %d: %s': 'Cannot open port %d: %s',
    'مش قادر أفتح بورت %d. جرّب بورت تاني (مثلاً 5514).': 'Cannot open port %d. Try another port (for example 5514).',
    'مش قادر أفتح بورت %d: %s': 'Cannot open port %d: %s',
    'مش قادر أقرا ملف اللوجو': 'Could not read the logo file',
    'مش قادر أوصل': 'Cannot connect',
    'مش قادر أوصل بالـSNMP: %s': 'Cannot connect over SNMP: %s',
    'مش قادر يوصل: %s': 'Cannot connect: %s',
    'مش معروف': 'Unknown',
    'مش مفهوم': 'Not understood',
    'مش موجود': 'Not found',
    'مشكلة في تشغيل ping: %s': 'Problem running ping: %s',
    'مصدر العدادات اتغير (%s → %s) — بدأنا قياس جديد بدل ما نحسب فرق غلط': 'The counter source changed (%s -> %s) - started a new measurement instead of computing a wrong delta',
    'مفيش bot token محفوظ': 'No bot token saved',
    'مفيش chat id محفوظ': 'No chat id saved',
    'مفيش أجهزة محددة': 'No devices selected',
    'مفيش ترتيب وصل': 'No order received',
    'مفيش خطوط مضافة': 'No lines added',
    'مفيش رد': 'No reply',
    'مفيش رد (الجهاز واقع أو الـICMP مقفول)': 'No reply (device is down or ICMP is blocked)',
    'مفيش رد في %d ثانية': 'No reply within %d seconds',
    'مفيش رد من الجهاز على SNMP (timeout) — اتأكد من العنوان والـ community': 'No SNMP reply from the device (timeout) - check the address and the community',
    'مفيش رد من الفايروول على SNMP. اتأكد من العنوان، وإن SNMP v2c مفعّل، وإن الجهاز اللي شغال عليه الأداة مسموح له في الفايروول. ولو الـ community غلط، السوفوس بيرمي الطلب من غير رد — فده احتمال قوي كمان.': 'No SNMP reply from the firewall. Check the address, that SNMP v2c is enabled, and that the machine running the tool is allowed on the firewall. If the community is wrong, Sophos drops the request without a reply - so that is a strong possibility too.',
    'مفيش قراءة عدادات': 'No counter reading',
    'مفيش كود شغال. اضغط «ابعت الكود» الأول.': 'No active code. Press "Send the code" first.',
    'مفيش لوجو': 'No logo',
    'مفيش وقت قراءة': 'No reading time',
    'مقدرتش أضيف الأجهزة': 'Could not add the devices',
    'ملف الواجهة web/%s مش موجود': 'UI file web/%s is missing',
    'من آخر تنبيه تحويل (ثانية)': 'Since the last switch alert (seconds)',
    'من الكمبيوتر :  ': 'From this PC  :  ',
    'من الموبايل   :  ': 'From a phone  :  ',
    'ميفتحش المتصفح لوحده': 'Do not open the browser automatically',
    'نسبة أخطاء %.2f%% (الحد %.2f%%)': 'Error rate %.2f%% (limit %.2f%%)',
    'نسبة الأخطاء لازم تكون بين 0 و 100': 'The error rate must be between 0 and 100',
    'نسبة الأخطاء لازم تكون رقم': 'The error rate must be a number',
    'نصيب الخط الجديد': 'New line share',
    'نصيب الخط القديم': 'Old line share',
    'نوع الفحص لازم يكون ping أو TCP أو HTTP': 'The check type must be ping, TCP or HTTP',
    'هدف ping الإنترنت مش صحيح (IP أو اسم زي 8.8.8.8)': 'The internet ping target is invalid (an IP or a name like 8.8.8.8)',
    'هدف الـping مش صحيح (IP أو اسم جهاز)': 'The ping target is invalid (an IP or a host name)',
    'وقعت': 'Down',
    '• %s — %s — مدة الانقطاع: %s': '• %s - %s - downtime: %s',
    '• %s: شغال%s': '• %s: up%s',
    '• %s: فاشل%s': '• %s: failing%s',
    '• %s: لسه مفيش نتيجة': '• %s: no result yet',
    '⚠ أول تشغيل: افتح اللينك ده واختار باسورد الأدمن': '⚠ First run: open this link and choose the admin password',
    '⚠️ %d أجهزة وقعت في نفس الوقت': '⚠️ %d devices went down at the same time',
    '⚠️ أخطاء عالية على خط الإنترنت\n\nالخط: %s\nنسبة الأخطاء: %.2f%% (الحد %.2f%%)\nالوقت: %s': '⚠️ High error rate on the internet line\n\nLine: %s\nError rate: %.2f%% (limit %.2f%%)\nTime: %s',
    '⚠️ جهاز واقع\n\nالجهاز: %s\nالعنوان: %s (%s)\nوقت الوقوع: %s': '⚠️ Device down\n\nDevice: %s\nAddress: %s (%s)\nDown since: %s',
    '✅ %d أجهزة رجعت تشتغل': '✅ %d devices are back up',
    '✅ تجربة من Lan Monitoring\nالتنبيهات على تليجرام شغالة تمام.\nالوقت: %s': '✅ Test from Lan Monitoring\nTelegram alerts are working.\nTime: %s',
    '✅ رجع اشتغل\n\nالجهاز: %s\nالعنوان: %s (%s)\nوقت الرجوع: %s\nمدة الانقطاع: %s': '✅ Back up\n\nDevice: %s\nAddress: %s (%s)\nBack at: %s\nDowntime: %s',
    '🔁 الترافيك اتحول بين الخطوط\n\nبقى شايل الترافيك:\n%s\nكان قبلها:\n%s\nنصيب الخط الجديد من الترافيك: %s%%\nالوقت: %s\nالمصدر: عدادات الواجهات (SNMP) - مش رسالة من السوفوس': '🔁 Traffic moved between the lines\n\nNow carrying the traffic:\n%s\nWas before:\n%s\nNew line share: %s%%\nTime: %s\nSource: interface counters (SNMP) - not a message from Sophos',
    '🔐 Lan Monitoring — كود استرجاع الباسورد\nالكود: %s\nصالح لمدة 10 دقايق.\nلو مش انت اللي طلبته، تجاهل الرسالة.': '🔐 Lan Monitoring - password recovery code\nThe code: %s\nValid for 10 minutes.\nIf you did not request it, ignore this message.',
    '🔴 الإنترنت واقع على الخط': '🔴 Internet is down on the line',
    'اسم الخط: %s': 'Line name: %s',
    'هدف الـping اتغيّر من %s لجيت وي البورت: %s': 'The ping target moved from %s to the port gateway: %s',
    '🔴 الراوتر مش بيرد على الخط': '🔴 The router is not answering on the line',
    '🔴 تنبيه: الراوتر لا يستجيب للبينج الداخلى': '🔴 Alert: the local router is not answering the ping',
    '🔴 تنبيه: انقطاع الإنترنت': '🔴 Alert: internet outage',
    '🟢 تنبيه: رجوع الإنترنت': '🟢 Alert: internet is back',
    '🟢 تنبيه: الراوتر استجاب للبينج الداخلى': '🟢 Alert: the local router is answering the ping again',
    '\nوقت الرجوع: %s\nمدة الانقطاع: %s': '\nBack at: %s\nDowntime: %s',
    '\n\nالخط: %s\nالواجهة: %s\nالآي بي الداخلى: %s\nوقت الرجوع: %s\nمدة الانقطاع: %s': '\n\nLine: %s\nInterface: %s\nLocal IP: %s\nBack at: %s\nDowntime: %s',
    '\n\nالخط: %s\nالواجهة: %s': '\n\nLine: %s\nInterface: %s',
    '\nالآي بي العام: %s': '\nPublic IP: %s',
    '\nوقت الانقطاع: %s': '\nDown at: %s',
    '\nرسالة الفايروول: %s': '\nFirewall message: %s',
    '\nالسبب: %s': '\nReason: %s',
    '\n\nالخط: %s\nالواجهة: %s\nالآي بي الداخلى: %s\nوقت الانقطاع: %s':
        '\n\nLine: %s\nInterface: %s\nLocal IP: %s\nDown at: %s',
    'احتمال حدوث مشكلة بالشبكة الداخلية': 'likely a problem on the local network',
    'احتمال حدوث مشكلة من مزود الإنترنت': 'likely a problem from the internet provider',
    'مش قادر أحدد مصدر المشكلة': 'cannot tell where the problem is',
    '🟢 الراوتر رد تاني على الخط': '🟢 The router is answering again',
    '\n\nالخط: %s\nعنوان الراوتر: %s\nالوقت: %s\n\nدي معلومة عن الراوتر نفسه — مش دليل على إن الإنترنت شغال أو واقع.':
        '\n\nThe line: %s\nRouter address: %s\nTime: %s\n\nThis is about the router itself - it is not proof that the internet is up or down.',
    '\n\nالخط: %s\nعنوان الراوتر: %s\nالوقت: %s\nمدة الانقطاع: %s\n\nدي معلومة عن الراوتر نفسه — مش دليل على إن الإنترنت شغال أو واقع.':
        '\n\nThe line: %s\nRouter address: %s\nTime: %s\nDowntime: %s\n\nThis is about the router itself - it is not proof that the internet is up or down.',
    '🔴 الإنترنت واقع على الشبكة (اللينك نفسه شغال)\n\nالخط اللي شايل الترافيك: %s\nإزاي عرفناه: %s\nالفحص فشل %s ورا بعض في %s': '🔴 Internet is down on the network (the link itself is up)\n\nLine carrying the traffic: %s\nHow we know: %s\nCheck failed %s times in a row in %s',
    '🔴 السوفوس أعلن وقوع جيت واي (تحويل)\n\nالجيت واي: %s\nالوقت: %s\nمش قادر أحدد الخط من الرسالة: مفيش خط في البرنامج بيطابق اسم الجيت وي ده ولا عنوانه\nرسالة الفايروول: %s': '🔴 Sophos reported a gateway down (failover)\n\nGateway: %s\nTime: %s\nCannot tell which line this message is about: no line in the program matches that gateway name or address\nFirewall message: %s',
    '🔴 لينك الواجهة واقع': '🔴 Interface link is down',
    '🟢 الإنترنت رجع على الشبكة\n\nالخط اللي شايل الترافيك: %s\nمدة الانقطاع: %s': '🟢 Internet is back on the network\n\nLine carrying the traffic: %s\nDowntime: %s',
    '🟢 السوفوس قال إن الجيت واي رجع\n\nالجيت واي: %s\nوقت الرجوع: %s\nرسالة الفايروول: %s': '🟢 Sophos reported the gateway is back\n\nGateway: %s\nBack at: %s\nFirewall message: %s',
    '🟢 رجع الإنترنت على الخط': '🟢 Internet is back on the line',
    '🟢 رجع لينك الواجهة': '🟢 Interface link is back up',
    "    قبل ما تسيب الأداة شغالة على شبكة الشركة.": "    before you leave the tool running on the company network.",
    "  Lan Monitoring شغال ✓": "  Lan Monitoring is running ✓",
    "  اقفل الشباك ده أو اضغط Ctrl+C عشان توقف الأداة": "  Close this window or press Ctrl+C to stop the tool",
    "  الأجهزة: %d   |   الفحص كل %s ثانية": "  Devices: %d   |   checking every %s seconds",
    "  الدخول محمي بباسورد أدمن.": "  Access is protected by an admin password.",
    "  من الكمبيوتر :  ": "  From this computer :  ",
    "  من الموبايل   :  ": "  From your phone   :  ",
    "  الوصول من الشبكة مقفول — الصفحة بتفتح من الجهاز ده بس. تقدر تفتحه من الإعدادات.":
      "  Network access is off - the page opens from this computer only. You can turn it on in the settings.",
    "  ⚠ أول تشغيل: افتح اللينك ده واختار باسورد الأدمن": "  ⚠ First run: open this link and set the admin password",
    " · شغال: ": " · up: ",
    " فشل": " failed",
    "[نقل بيانات] البيانات القديمة اتنسخت من %s لـ %s (الفولدر القديم زي ما هو).": "[data move] old data copied from %s to %s (the old folder is left as it is).",
    "[نقل بيانات] فولدر البيانات الجديد فيه بيانات بالفعل — هنشتغل بيه، والقديم في %s زي ما هو.": "[data move] the new data folder already has data — using it, and the old one in %s is left as it is.",
    "\\n[Lan Monitoring] وقفت.": "\\n[Lan Monitoring] stopped.",
    "\\nالإشارات:\\n": "\\nsignals:\\n",
    "\\nالتحويل للخط الاحتياطي لسه يدوي — الأداة مش بتحوّل لوحدها. ": "\\nswitching to the backup line is still manual — the tool does not switch by itself. ",
    "\\nالرد جاي من صفحة تانية مش الصفحة الأصلية — ده غالباً يعني ": "\\nthe reply came from a different page, not the original one — this usually means ",
    "\\nرسالة الفايروول: %s": "\\nfirewall message: %s",
    "\\nكان شغال قبلها: %s": "\\nwas up before that: %s",
    "\\nمدة الانقطاع: %s": "\\noutage duration: %s",
    "، ": ", ",
    "آخر مرة الإنترنت كان شغال: %s\\n": "last time the internet was up: %s\\n",
    "اسم الشركة مش فاضي": "company name is not empty",
    "الإشارات دلوقتي:\\n": "signals now:\\n",
    "الإشارات مش متفقين — فاشل: ": "signals disagree — failing: ",
    "الإنترنت واقع — ": "the internet is down — ",
    "الفايروول بيرجع الواجهة بس مش بيرجع عدادات (ifTable/ifXTable) — ": "the firewall returns the interface but no counters (ifTable/ifXTable) — ",
    "قفزة غير منطقية في العدادات (%s Mbps على وصلة %s) — اتخطت ": "implausible counter jump (%s Mbps on a %s link) — skipped ",
    "كشف التحويل شغال: الحالة الطبيعية مطلعتش تنبيه، والتحويل الحقيقي طلّع تنبيه، ": "failover detection works: the normal case raised no alert, and the real failover raised one, ",
    "مستني نتيجة: ": "waiting for a result: ",
    "⚠️ %d أجهزة وقعت في نفس الوقت\\n": "⚠️ %d devices went down at the same time\\n",
    "⚠️ أخطاء عالية على خط الإنترنت\\n\\n": "⚠️ high errors on the internet line\\n\\n",
    "⚠️ جهاز واقع\\n\\n": "⚠️ a device is down\\n\\n",
    "✅ %d أجهزة رجعت تشتغل\\n": "✅ %d devices are back up\\n",
    "✅ رجع اشتغل\\n\\n": "✅ it is back up\\n\\n",
    "🔁 الترافيك اتحول بين الخطوط\\n\\n": "🔁 traffic switched between the lines\\n\\n",
    "🔐 Lan Monitoring — كود استرجاع الباسورد\\n": "🔐 Lan Monitoring — password recovery code\\n",
    "🔴 الإنترنت واقع على الشبكة (اللينك نفسه شغال)\\n\\n": "🔴 the internet is down on the network (the link itself is up)\\n\\n",
    "🔴 السوفوس أعلن وقوع جيت واي (تحويل)\\n\\n": "🔴 Sophos reported a gateway down (failover)\\n\\n",
    "🟢 الإنترنت رجع على الشبكة\\n\\n": "🟢 the internet is back on the network\\n\\n",
    "🟢 السوفوس قال إن الجيت واي رجع\\n\\n": "🟢 Sophos said the gateway is back\\n\\n",
}

_LANG = {"value": "ar"}


def set_lang(value):
    """بتحدد لغة الواجهة: ar (افتراضي) أو en."""
    _LANG["value"] = "en" if str(value or "").strip().lower() == "en" else "ar"
    return _LANG["value"]


def get_lang():
    return _LANG["value"]


# v1.8.5: وقت تشغيل العملية. الحالة اللي وصلت قبل كده (البرنامج كان مقفول)
# بتتعرض «آخر حالة معروفة» بوقتها، مش حالة حالية.
PROCESS_STARTED_AT = time.time()


def t(text):
    """بترجع النص بالإنجليزي لو اللغة en، وغير كده بترجعه زي ما هو."""
    if _LANG["value"] != "en" or not isinstance(text, str):
        return text
    return _I18N_EN.get(text, text)

# v1.8.2: تفاصيل سجل النشاط كانت بتتخزن بالنص المترجم وقت العملية، فالسطر
# اللي بيتكتب والواجهة إنجليزي كان بيفضل إنجليزي لما المستخدم يحول عربي
# (والعكس). بقت تتخزن في اللغتين مع بعض، والعرض بيختار لغة الواجهة الحالية.
_I18N_AR = {}
for _ar_key, _en_value in _I18N_EN.items():
    if not isinstance(_en_value, str) or not _en_value:
        continue
    if _en_value in _I18N_AR:
        _I18N_AR[_en_value] = None      # أكتر من مفتاح بنفس الإنجليزي: مش واضح
    else:
        _I18N_AR[_en_value] = _ar_key


def act_pair(text, args=()):
    """(عربي، إنجليزي) لأي نص تفاصيل في سجل النشاط.

    النص ممكن يكون مفتاح عربي في القاموس، أو نص إنجليزي جاي من t() قبل
    كده، أو نص حر (اسم جهاز، رسالة خطأ). القالب اللي فيه %s بيتحول للغتين
    قبل ما يتحط فيه الوسيط، عشان الترتيب يفضل صح في اللغتين.
    """
    text = str(text or "")
    if text in _I18N_EN:
        ar, en = text, _I18N_EN[text]
    elif _I18N_AR.get(text):
        ar, en = _I18N_AR[text], text
    else:
        ar, en = text, text
    if args:
        try:
            ar = ar % args
            en = en % args
        except (TypeError, ValueError):
            pass
    return ar[:300], en[:300]


# v1.7.10: آخر محاولة تنبيه كانت بتتخزن نص كامل بلغة ثابتة، فالواجهة التانية
# كانت بتعرضها بلغة غلط. بقت تتخزن كود، والنص القديم المتخزن بيتحوّل لكود
# وقت العرض، عشان التسطيبات اللي عندها بيانات قديمة تبان صح كمان.
TG_OFF_TEXTS = (
    "تنبيهات تليجرام مقفولة أو التوكن/الـchat ناقص",
    "تنبيهات تليجرام مقفولة أو التوكن أو معرّف المحادثة ناقص",
    "Telegram alerts are off, or the token/chat is missing",
)


def tg_detail_code(value):
    """بتحوّل نص تليجرام القديم لكود، وأي نص تاني بترجعه زي ما هو."""
    text = "" if value is None else str(value)
    return "tg_off" if text in TG_OFF_TEXTS else text


# فحص الإنترنت الحقيقي: عناوين معروفة بترد رد معيّن، فلو المشغّل حاطط
# صفحة «الرصيد خلص» بدل الرد الأصلي، الفحص يفشل ويعرف إن الإنترنت مش شغال.
NET_DEFAULT_TARGETS = (
    "http://www.gstatic.com/generate_204,"
    "http://connectivitycheck.gstatic.com/generate_204,"
    "http://www.msftconnecttest.com/connecttest.txt"
)
NET_MARKERS = (
    ("generate_204", 204, None),
    ("connecttest.txt", 200, "Microsoft Connect Test"),
    ("ncsi.txt", 200, "Microsoft NCSI"),
)
NET_CHECK_TIMEOUT = 5.0

# v1.7.2: لغة وثيم التثبيت الجديد
DEFAULT_LANG = "en"
DEFAULT_THEME = "light"
# وملف إعدادات قديم من غير المفتاحين دول كان شغال بالعربي والغامق — الترقية
# مش بتغيّر اللي المستخدم شايفه.
LEGACY_LANG = "ar"
LEGACY_THEME = "dark"

DEFAULT_SETTINGS = {
    # v1.8.0: اسم واحد للبرنامج كله — بيتسجل مع كل سطر في سجل النشاط
    "user_name": "",
    "interval": 30,
    "slow_ms": 300,
    "alerts": True,
    # v1.9.7: الحادثة مش بتتفتح على حزمة ضايعة — عدد فشل متتالي، والمدة بتتحدد من الفاصل
    "incident_fails": 2,
    # ---- الشكل واللغة ----
    # v1.7.2: الافتراضي بقى إنجليزي وثيم فاتح. الملف المحفوظ عند المستخدم
    # بيتقرا زي ما هو، فمفيش حد بيتغيّر اختياره بالترقية.
    "lang": DEFAULT_LANG,
    "theme": DEFAULT_THEME,
    "card_size": "md",
    # v1.5.5: عمود التنقل الجانبي مطوي ولا مفتوح (بيتحفظ مع باقي الإعدادات)
    "nav_collapsed": False,
    # v1.7.6: الوصول من أجهزة تانية على الشبكة. مقفول = من الجهاز ده بس.
    "allow_lan": False,
    # v1.5.6: هوية الشركة — الاسم واللوجو (اللوجو data URL جوه فولدر البيانات،
    # فبيفضل بعد التحديث وبيدخل في النسخة الاحتياطية زي باقي الإعدادات)
    "brand_name": "Lan Monitoring",
    "brand_logo": "",
    "tg_enabled": False,
    "tg_token": "",
    "tg_chat": "",
    # v1.9.2: كل مجموعة تنبيهات ليها مفتاح لوحدها. الافتراضي مفتوح زي ما كان،
    # والمفتاح الرئيسي tg_enabled بيمسك الكل.
    "tg_devices": True,
    "tg_net": True,
    # v1.9.21: تنبيه تحول الترافيك وتنبيه وقوع الخط بقوا مفتاحين. tg_wan بقى
    # للتوافق بس (بيتقرا مرة واحدة وقت الترقية).
    "tg_wan": True,
    "tg_wan_shift": True,
    "tg_wan_down": True,
    # v1.9.23: تقرير استهلاك الأجهزة من سطور Firewall traffic
    "traffic_enabled": True,
    "traffic_retention_days": 90,
    "traffic_max_rows": 200000,
    "tg_login": True,
    "tg_user_changes": True,
    "tg_service": True,
    "tg_backup": True,
    "tg_hosts": True,
    "tg_logs": True,
    "tg_cert": True,
    # ---- خطوط الإنترنت ----
    "snmp_enabled": False,
    "snmp_host": "",
    "snmp_community": "",
    "snmp_port": 161,
    "snmp_interval": 30,
    "syslog_enabled": False,
    "syslog_port": 514,
    "wan_err_pct": 0,
    # ---- فحص الإنترنت الحقيقي (HTTP من جهاز الأداة) ----
    "net_check_enabled": True,
    "net_check_targets": NET_DEFAULT_TARGETS,
    "net_check_interval": 20,
    "net_check_fails": 3,
    "net_check_min_down": 60,
    "net_ping_enabled": True,
    "net_ping_target": "8.8.8.8",
    "net_ping_interval": 15,
    # ---- v1.6.4: التنبيه المتكرر والملخص اليومي ----
    "alert_repeat": True,
    "alert_repeat_min": 30,
    "digest_enabled": True,
    "digest_time": "08:00",
    # ---- v1.6.4: نسخة أسبوعية لوحدها في فولدر يختاره ----
    "auto_backup": False,
    "auto_backup_dir": "",
    "auto_backup_keep": 8,
    "auto_backup_dow": 6,
    "auto_backup_time": "09:00",
    "auto_backup_secrets": False,
    "auto_backup_snmp": False,
    # v1.7.3: باسورد اختياري للنسخة التلقائية. بيتحفظ على الجهاز عشان النسخة
    # تشتغل لوحدها في ميعادها، وبيتشال من أي نسخة بتتصدّر (مش بيتكتب جوه الملف).
    "auto_backup_password": "",
    "auto_backup_freq": "week",
    "auto_backup_daily_time": "09:00",
}
HISTORY_LEN = 20
# v1.8.0: مفيش تقليم تلقائي للسجلات. الأرقام دي سقف أمان للسطور البايظة بس
# (تاريخ غلط أو ملف مستورد تالف)، مش حد بيشيل سجل المستخدم.
INCIDENT_CAP = 200000
# v1.9.7: الحادثة مش بتتفتح على حزمة ضايعة واحدة — فشلين ورا بعض و30 ثانية استمرار،
# ووقت البداية بيفضل وقت أول فحص فاشل عشان المدة المسجلة تفضل صادقة.
INCIDENT_FAILS = 2
INCIDENT_MIN_DOWN = 30.0
INCIDENT_IMPORT_MAX = 200000
# v1.6.5: سجل بالساعة لكل جهاز، بيفضل 32 يوم — منه بيتبني شريط الـ24 ساعة والتقارير
# v1.7.11: آخر 24 ساعة بتفضل بتفاصيلها زي ما هي (history.json)، والأقدم بيتلخص
# سطر واحد لكل ساعة في history-rollup.json ويتحفظ 90 يوم، عشان تقارير الأسبوع
# والشهر والفترات المخصصة تلاقي بيانات وراها.
HISTORY_RAW_HOURS = 24
# v1.8.0: مفيش تقليم تلقائي لسجل القراءات. الـ20 سنة دي سقف أمان لسطر تاريخه
# بايظ، مش حد بيشيل قراءات المستخدم.
HISTORY_KEEP_HOURS = 24 * 365 * 20
HISTORY_CARD_BUCKETS = 30
HISTORY_PERIODS = {"day": (86400, 24), "week": (7 * 86400, 28), "month": (30 * 86400, 30)}
WAN_EVENT_CAP = 200
WAN_SHIFT_SETTLE = float(os.environ.get("LANMONITORING_SHIFT_SETTLE") or os.environ.get("NETWATCH_SHIFT_SETTLE") or 45)   # استقرار قبل إعلان التحويل
WAN_SHIFT_GAP = float(os.environ.get("LANMONITORING_SHIFT_GAP") or os.environ.get("NETWATCH_SHIFT_GAP") or 300)        # ما بينبّهش على تحويل تاني بسرعة
SYSLOG_CLASSIFIER_VERSION = 3    # v1.9.14: المطابقة التلقائية — الإحصاء القديم يتصفّر
SYSLOG_RAW_KEEP = 600            # آخر كام رسالة خام بنحتفظ بيها في الذاكرة (للعرض)
WAN_COUNTER_MAX_AGE = 90         # عدادات أقدم من كده بتعتبر واقفة ومش بتدخل في حساب النصيب
WAN_ERR_ALERT_GAP = 600          # ما بينشّر تنبيه أخطاء لنفس الخط أكتر من مرة كل 10 دقايق
TG_API_BASE = (os.environ.get("LANMONITORING_TELEGRAM_API") or os.environ.get("NETWATCH_TELEGRAM_API")
               or "https://api.telegram.org").rstrip("/")

# ---- تسجيل الدخول ----
# v1.8.1: الصلاحيات بقت لكل قسم ولكل بند جواه، وكل واحدة بمستوى:
# "none" (مفيش)، "read" (قراءة بس)، "write" (قراءة وكتابة).
PERM_NONE, PERM_READ, PERM_WRITE = "none", "read", "write"
PERM_LEVELS = (PERM_NONE, PERM_READ, PERM_WRITE)

# الأقسام وبنودها. القسم نفسه صلاحية، وكل بند تحته صلاحية لوحده.
USER_PAGES = ("home", "devices", "lines", "log", "activity", "reports", "settings")
SECTION_ITEMS = {
    "home": (),
    "devices": ("add", "discover"),
    "lines": ("add", "diag"),
    # v1.8.2: السجل بقى أربع صفحات، فكل واحدة بند في شجرة الصلاحيات.
    "log": ("incidents", "wan", "hist", "app"),
    "activity": (),
    "reports": (),
    # v1.9.0: النسخ الاحتياطي بقى أربع صلاحيات، كل عملية بصلاحيتها
    "settings": ("branding", "appearance", "monitoring", "telegram", "lines", "syslog",
                 "net", "network", "cert", "backup.manual", "backup.auto", "backup.restore",
                 "backup.factory", "users.change", "users.manage"),
}

# (بادئة المسار، القسم، بند القراءة، بند الكتابة) — None معناه القسم نفسه.
# مثال: /api/hosts بيقرا بقسم «الشبكة» وبيعمل POST ببند «إضافة جهاز».
API_PERMISSIONS = (
    ("/api/state", None, None, None),
    ("/api/hosts", "devices", None, "add"),
    ("/api/discover", "devices", "discover", "discover"),
    ("/api/wan/ports", "lines", None, "add"),
    ("/api/wan/port-add", "lines", None, "add"),
    ("/api/wan/lines", "lines", None, "add"),
    ("/api/wan/selftest", "lines", "diag", "diag"),
    ("/api/wan/interfaces", "lines", "diag", "diag"),
    ("/api/wan/walk", "lines", "diag", "diag"),
    # v1.8.2: جدول أحداث الخطوط بقى صفحة في السجل، فبنده تحت السجل مش تحت الخطوط
    ("/api/wan/events", "log", "wan", "wan"),
    ("/api/wan", "lines", None, None),
    ("/api/net", "lines", None, None),
    ("/api/syslog", "lines", None, None),
    ("/api/incidents", "log", "incidents", "incidents"),
    ("/api/history", "log", "hist", "hist"),
    ("/api/applog", "log", "app", "app"),
    ("/api/reports", "reports", None, None),
    ("/api/traffic/report", "lines", None, None),
    ("/api/activity", "activity", None, None),
    # v1.9.2: صفحة المستخدمين محمية بصلاحية إدارة المستخدمين للقراءة والكتابة
    ("/api/users", "settings", "users.manage", "users.manage"),
    ("/api/settings", "settings", None, None),
    ("/api/service", "settings", None, None),
    # v1.9.0: كل عملية نسخ بصلاحيتها هي — والتحقق على السيرفر نفسه
    ("/api/backup/export", "settings", "backup.manual", "backup.manual"),
    ("/api/backup/validate", "settings", "backup.restore", "backup.restore"),
    ("/api/backup/import", "settings", "backup.restore", "backup.restore"),
    ("/api/backup", "settings", "backup.manual", "backup.manual"),
    ("/api/autobackup", "settings", "backup.auto", "backup.auto"),
    ("/api/fs/list", "settings", "backup.auto", "backup.auto"),
    ("/api/pick-folder", "settings", "backup.auto", "backup.auto"),
    ("/api/reset/factory", "settings", "backup.factory", "backup.factory"),
    ("/api/tls", "settings", "cert", "cert"),
    ("/api/telegram", "settings", "telegram", "telegram"),
    ("/api/update", "settings", "monitoring", "monitoring"),
    ("/api/monitor", "settings", "monitoring", "monitoring"),
    ("/api/network", "settings", "network", "network"),
    ("/api/logo", "settings", "branding", "branding"),
    ("/api/brand", "settings", "branding", "branding"),
    ("/api/branding", "settings", "branding", "branding"),
)
PUBLIC_API = ("/api/login", "/api/logout", "/api/setup", "/api/auth-state")

# مفتاح الإعداد → بند الإعدادات اللي بيحكمه. أي مفتاح مش هنا بيتحكم بالقسم.
SETTING_ITEM = {
    "brand_name": "branding", "brand_logo": "branding", "logo": "branding",
    "traffic_enabled": "syslog", "traffic_retention_days": "syslog", "traffic_max_rows": "syslog",
    "theme": "appearance", "lang": "appearance", "card_size": "appearance",
    "nav_collapsed": "appearance", "user_name": "appearance",
    "interval": "monitoring", "slow_ms": "monitoring", "alerts": "monitoring",
    "alert_repeat": "monitoring", "alert_repeat_min": "monitoring",
    "digest_enabled": "monitoring", "digest_time": "monitoring",
    "incident_fails": "monitoring",
    "tg_enabled": "telegram", "tg_devices": "telegram", "tg_net": "telegram",
    "tg_wan": "telegram", "tg_wan_shift": "telegram", "tg_wan_down": "telegram",
    "tg_login": "telegram", "tg_user_changes": "telegram",
    "tg_service": "telegram", "tg_backup": "telegram", "tg_hosts": "telegram",
    "tg_logs": "telegram", "tg_cert": "telegram",
    "allow_lan": "network", "net_check_enabled": "net", "net_check_targets": "net",
    "net_check_interval": "net", "net_check_fails": "net", "net_check_min_down": "net",
    "net_ping_enabled": "net", "net_ping_target": "net", "net_ping_interval": "net",
    "auto_backup": "backup", "auto_backup_dir": "backup", "auto_backup_freq": "backup",
    "auto_backup_day": "backup", "auto_backup_time": "backup",
}

# إعدادات بتتشال من الرد بالكامل لحساب مش عنده كتابة على بندها
SENSITIVE_SETTING_PREFIXES = ("tg_", "snmp_", "auto_backup", "backup", "tls", "update_")


def permission_for(method, path):
    """(القسم، البند، كتابة؟) للمسار ده، أو None لو مسار مفتوح."""
    if not path.startswith("/api/"):
        return None
    if path in PUBLIC_API or path.startswith("/api/recover") or path.startswith("/api/forgot"):
        return None
    write = str(method or "GET").upper() not in ("GET", "HEAD")
    # v1.9.2: «قراءة الآن» بتعمل POST على /api/wan وهي بتقرا الحالة بس
    if path == "/api/wan" or path.startswith("/api/wan/poll"):
        write = False
    # v1.9.3: زرار «تحديث» في كارت الخط بيقرا الخط بس — مش كتابة
    if path.startswith("/api/wan/lines/") and path.rstrip("/").endswith("/poll"):
        write = False
    # v1.9.2: صفحة المستخدمين — فتحها وقراءتها متاح لأي حساب معاه «تغيير الباسورد»
    # (عشان يغيّر باسوره)، والسيرفر بيرجّع له نفسه بس. أي تعديل أو إدارة حساب تاني
    # محتاج «إدارة المستخدمين».
    if path == "/api/users":
        if not write:
            return ("settings", "users.change", False)
        return ("settings", "users.manage", True)
    if path.startswith("/api/users/"):
        return ("settings", "users.manage", True)
    for prefix, section, read_item, write_item in API_PERMISSIONS:
        if path == prefix or path.startswith(prefix + "/"):
            return (section, write_item if write else read_item, write)
    return ("settings", None, write)


def is_builtin_admin(user):
    """v1.9.2: الحساب الأساسي اللي بيتعمل في أول تشغيل — اسمه admin."""
    return str((user or {}).get("username") or "").strip().lower() == "admin"


def perm_level(user, section, item=None):
    """مستوى الحساب على قسم أو بند: البند الأول، وبعده القسم، وإلا ممنوع."""
    perms = (user or {}).get("perms") or {}
    if item:
        value = perms.get("%s.%s" % (section, item))
        if value in PERM_LEVELS:
            return value
    value = perms.get(section)
    if value in PERM_LEVELS:
        return value
    return PERM_NONE


def perm_allows(user, section, item, write):
    level = perm_level(user, section, item)
    if write:
        return level == PERM_WRITE
    return level in (PERM_READ, PERM_WRITE)


def default_perms(level=PERM_NONE, change_password=PERM_READ):
    """كل قسم وبنوده على نفس المستوى.

    v1.8.1: «تغيير الباسورد» مفتوح لكل حساب افتراضيًا (الحساب يغيّر باسورده
    هو بس)، و«إدارة المستخدمين» مقفولة إلا لما حد يفتحها.
    """
    perms = {}
    for section, items in SECTION_ITEMS.items():
        perms[section] = level
        for item in items:
            perms["%s.%s" % (section, item)] = level
    perms["settings.users.change"] = change_password
    return perms


def upgrade_perms(pages=None, edit=False, sensitive=False):
    """ترقية حساب من النموذج القديم (سبع صفحات + يعدّل + إعدادات حساسة)."""
    perms = default_perms(PERM_NONE)
    for section in (pages or []):
        if section in USER_PAGES:
            perms[section] = PERM_READ
    if edit:
        for section in (pages or []):
            for item in SECTION_ITEMS.get(section, ()):
                if section != "settings":
                    perms["%s.%s" % (section, item)] = PERM_WRITE
    perms["settings.users.change"] = PERM_WRITE if edit else PERM_READ
    if sensitive:
        for item in SECTION_ITEMS["settings"]:
            perms["settings.%s" % item] = PERM_WRITE
    if edit:
        for section in (pages or []):
            if section == "settings":
                for item in SECTION_ITEMS["settings"]:
                    perms["settings.%s" % item] = PERM_WRITE
    return perms


SESSION_COOKIE = "nw_session"
SESSION_TTL = 7 * 24 * 3600          # الجلسة بتفضل 7 أيام
SESSION_CAP = 50                     # أقصى عدد جلسات محفوظة
PBKDF2_ROUNDS = 200000
LOGIN_WINDOW = 60                    # نافذة عدّ المحاولات الغلط (ثواني)
LOGIN_MAX_FAILS = 5                  # أقصى محاولات غلط في النافذة
LOGO_NAMES = ("logo.png", "logo.jpg", "logo.jpeg")
# Do not display the old bundled logo left behind by an in-place upgrade.
LEGACY_BUNDLED_LOGO_SHA256 = '79202bb2f0431e7b9a6e7c71a28511fbb75d0d451571e256e4a0d21a2817d6c0'
TOOL_NAME = "Lan Monitoring"
TOOL_TAGLINE = "Lan Monitoring"
MIN_PASSWORD_LEN = 8
IS_WINDOWS = os.name == "nt"
CREATE_NO_WINDOW = 0x08000000 if IS_WINDOWS else 0
DETACHED_PROCESS = 0x00000008 if IS_WINDOWS else 0
CREATE_NEW_PROCESS_GROUP = 0x00000200 if IS_WINDOWS else 0


# --------------------------------------------------------------------------
# أدوات مساعدة
# --------------------------------------------------------------------------
def parse_day(text):
    """«2026-12-05» -> بداية اليوم بالتوقيت المحلي بالثواني، أو None."""
    text = str(text or "").strip()
    if not text:
        return None
    try:
        return int(time.mktime(time.strptime(text, "%Y-%m-%d")))
    except (ValueError, OverflowError, TypeError):
        return None



# --------------------------------------------------------------------------
# v1.7.6: حالة الصفحة قبل أول رسم
#
# الصفحة كانت بتنزل عربي و RTL و غامق دايمًا، واللغة والثيم المحفوظين بيتطبقوا
# بعد ما /api/state يرد — يعني اللي لغته إنجليزي كان بيشوف ومضة عربي والعكس.
# دلوقتي السيرفر بيحط القيم المحفوظة في <html> وهو بيقدّم الصفحة، والصفحة بتفضل
# مستخبية (data-boot) لحد ما نصوصها تتظبط، فمفيش ومضة في أي اتجاه.
# --------------------------------------------------------------------------
_PAGE_HTML_TAG = re.compile(r"<html\b[^>]*>", re.I)


def page_state():
    """اللغة والاتجاه والثيم وحجم الكروت المحفوظين."""
    settings = {}
    store = STORE
    if store is not None:
        try:
            with store.lock:
                settings = dict(store.settings or {})
        except Exception:
            settings = {}
    lang = "en" if str(settings.get("lang") or "").lower() == "en" else "ar"
    theme = "light" if str(settings.get("theme") or "").lower() == "light" else "dark"
    card = str(settings.get("card_size") or "md")
    if card not in ("sm", "md", "lg"):
        card = "md"
    return {"lang": lang, "dir": "ltr" if lang == "en" else "rtl", "theme": theme, "card": card}


def page_state_attrs(with_card=True):
    """سمات <html> من الحالة المحفوظة، ومعاها data-boot اللي بيخفي الصفحة."""
    state = page_state()
    attrs = 'lang="%s" dir="%s" data-theme="%s"' % (state["lang"], state["dir"], state["theme"])
    if with_card:
        attrs += ' data-card="%s"' % state["card"]
    attrs += ' data-boot="1"'
    return attrs


_PAGE_VERSION_LABEL = re.compile(r'(<span class="tlabel" id="updLabel"[^>]*>)[^<]*(</span>)')


def render_page(filename, with_card=True):
    """الصفحة زي ما هي على القرص، بس بأول <html> ونسخة الشريط الجانبي من الحالة المحفوظة.

    نسخة الإصدار في الشريط كانت بتتكتب بالعربي في الـHTML وبتتظبط بعد ما
    /api/state يرد، فكانت هي آخر حاجة بتفضل عربي لحظة في واجهة إنجليزي.
    """
    with open(os.path.join(WEB_DIR, filename), "rb") as fh:
        text = fh.read().decode("utf-8")
    state = page_state()
    text = _PAGE_HTML_TAG.sub("<html %s>" % page_state_attrs(with_card), text, count=1)
    label = ("v%s" % APP_VERSION) if state["lang"] == "en" else ("الإصدار %s" % APP_VERSION)
    text = _PAGE_VERSION_LABEL.sub(lambda m: m.group(1) + label + m.group(2), text, count=1)
    return text.encode("utf-8")


def now_ts():
    return time.time()


def iso_utc(ts):
    """الوقت بصيغة ISO بالـUTC، مثال: 2026-12-09T02:15:30Z."""
    if ts is None:
        return None
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def local_str(ts):
    """نفس الوقت بعرض محلي مقروء: 2026-12-09 04:15:30."""
    if ts is None:
        return None
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def human_duration(sec):
    """مدة بالعربي: 2 دقيقة و10 ثانية."""
    try:
        sec = int(round(float(sec or 0)))
    except (TypeError, ValueError):
        sec = 0
    if sec < 0:
        sec = 0
    if sec < 60:
        return t("%d ثانية") % sec
    if sec < 3600:
        minutes, seconds = divmod(sec, 60)
        return (t("%d دقيقة و%d ثانية") % (minutes, seconds)) if seconds else (t("%d دقيقة") % minutes)
    if sec < 86400:
        hours, rest = divmod(sec, 3600)
        minutes = rest // 60
        return (t("%d ساعة و%d دقيقة") % (hours, minutes)) if minutes else (t("%d ساعة") % hours)
    days, rest = divmod(sec, 86400)
    hours = rest // 3600
    return (t("%d يوم و%d ساعة") % (days, hours)) if hours else (t("%d يوم") % days)


# --------------------------------------------------------------------------
# v1.6.4: الملخص اليومي والنسخة الأسبوعية — الوقت بيتحسب من الساعة كل مرة،
# مش من عداد، عشان يفضل مظبوط لو الأداة اتقفلت وفتحت تاني.
# --------------------------------------------------------------------------
def _clean_hhmm(value, fallback="08:00"):
    """وقت على شكل HH:MM، وأي حاجة غلط بترجع الوقت الافتراضي."""
    text = str(value or "").strip()
    match = re.match(r"^(\d{1,2}):(\d{2})$", text)
    if not match:
        return fallback
    hh, mm = int(match.group(1)), int(match.group(2))
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        return fallback
    return "%02d:%02d" % (hh, mm)


def _today_at(now_dt, hhmm):
    """الساعة المطلوبة النهارده بالتوقيت المحلي للجهاز."""
    hh, mm = [int(part) for part in _clean_hhmm(hhmm).split(":")]
    return now_dt.replace(hour=hh, minute=mm, second=0, microsecond=0)


def _next_daily_at(now_dt, hhmm):
    """أقرب مرة جاية للساعة دي: النهارده لو لسه مجتش، وإلا بكرة."""
    target = _today_at(now_dt, hhmm)
    if target <= now_dt:
        target += datetime.timedelta(days=1)
    return target


def auto_backup_freq(settings):
    """كل يوم ولا كل أسبوع؟ أي حاجة غريبة بترجع أسبوع، زي السلوك القديم."""
    freq = str((settings or {}).get("auto_backup_freq") or "week").strip().lower()
    return "day" if freq == "day" else "week"


def auto_backup_next_at(settings, now_dt=None):
    """أقرب مرة للنسخة: كل أسبوع في اليوم والساعة، أو كل يوم في الساعة."""
    now_dt = now_dt or datetime.datetime.now()
    if auto_backup_freq(settings) == "day":
        return _next_daily_at(now_dt, (settings or {}).get("auto_backup_daily_time") or "09:00")
    try:
        dow = int((settings or {}).get("auto_backup_dow", 6))
    except (TypeError, ValueError):
        dow = 6
    if not (0 <= dow <= 6):
        dow = 6
    target = _today_at(now_dt, (settings or {}).get("auto_backup_time") or "09:00")
    target += datetime.timedelta(days=(dow - now_dt.weekday()) % 7)
    if target <= now_dt:
        target += datetime.timedelta(days=7)
    return target


def auto_backup_due(settings, state, now_dt=None):
    """النسخة مستحقة دلوقتي؟ اليوم صح، والساعة عدّت، ولسه معملهاش النهارده،
    وبعد 3 محاولات فاشلة بنستنى الأسبوع اللي بعده بدل ما نفضل نحاول."""
    now_dt = now_dt or datetime.datetime.now()
    if auto_backup_freq(settings) == "day":
        # كل يوم: الساعة عدّت النهارده، ولسه معملهاش، وبعد 3 محاولات فاشلة بنستنى بكرة
        if now_dt < _today_at(now_dt, (settings or {}).get("auto_backup_daily_time") or "09:00"):
            return False
        today = now_dt.date().isoformat()
        state = state or {}
        if state.get("last_run") == today:
            return False
        if state.get("attempt_date") == today:
            if int(state.get("attempts") or 0) >= 3:
                return False
            if now_ts() - float(state.get("last_attempt_at") or 0) < 600:
                return False
        return True
    try:
        dow = int((settings or {}).get("auto_backup_dow", 6))
    except (TypeError, ValueError):
        dow = 6
    if now_dt.weekday() != dow:
        return False
    if now_dt < _today_at(now_dt, (settings or {}).get("auto_backup_time") or "09:00"):
        return False
    today = now_dt.date().isoformat()
    state = state or {}
    if state.get("last_run") == today:
        return False
    if state.get("attempt_date") == today:
        if int(state.get("attempts") or 0) >= 3:
            return False
        if now_ts() - float(state.get("last_attempt_at") or 0) < 600:
            return False
    return True


def digest_due(settings, state, now_dt=None):
    """الملخص مستحق؟ الساعة عدّت النهارده، ولسه ما اتبعتش، ومحاولات النهارده أقل من 3."""
    now_dt = now_dt or datetime.datetime.now()
    if not (settings or {}).get("digest_enabled", True):
        return False
    if now_dt < _today_at(now_dt, (settings or {}).get("digest_time") or "08:00"):
        return False
    today = now_dt.date().isoformat()
    state = state or {}
    if state.get("last_sent") == today:
        return False
    if state.get("attempt_date") == today:
        if int(state.get("attempts") or 0) >= 3:
            return False
        if now_ts() - float(state.get("last_attempt_at") or 0) < 300:
            return False
    return True


# --------------------------------------------------------------------------
# تسجيل الدخول والأمان
# --------------------------------------------------------------------------
LOGIN_LOCK = threading.Lock()
LOGIN_FAILS = {}


def sha256_hex(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def hash_password(password, salt_hex=None, rounds=PBKDF2_ROUNDS):
    """بنحفظ الباسورد كـ hash مع salt عشوائي. الباسورد نفسه مش بيتخزن ولا بيتكتب في اللوج."""
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds)
    return {"algo": "pbkdf2_sha256", "salt": salt.hex(), "hash": digest.hex(), "rounds": rounds}


def verify_password(password, record):
    if not isinstance(record, dict) or not record.get("hash") or not record.get("salt"):
        return False
    try:
        rounds = int(record.get("rounds") or PBKDF2_ROUNDS)
        salt = bytes.fromhex(record["salt"])
        expected = bytes.fromhex(record["hash"])
    except (TypeError, ValueError):
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds)
    return hmac.compare_digest(digest, expected)


def login_allowed(ip):
    """حماية من التخمين: عدد محدود من المحاولات الغلط في الدقيقة."""
    now = time.time()
    with LOGIN_LOCK:
        recent = [t for t in LOGIN_FAILS.get(ip, []) if now - t < LOGIN_WINDOW]
        LOGIN_FAILS[ip] = recent
        return len(recent) < LOGIN_MAX_FAILS


def note_login_failure(ip):
    with LOGIN_LOCK:
        LOGIN_FAILS.setdefault(ip, []).append(time.time())


def clear_login_failures(ip):
    with LOGIN_LOCK:
        LOGIN_FAILS.pop(ip, None)


BRAND_NAME_MAX = 40
BRAND_LOGO_MAX_BYTES = 400 * 1024
BRAND_LOGO_TYPES = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif"}


def _clean_brand_name(value):
    """اسم الشركة: سطر واحد، من غير مسافات زيادة، وبحد أقصى 40 حرف."""
    text = " ".join(str(value or "").split())
    return text[:BRAND_NAME_MAX]


def _brand_logo_parts(data_url):
    """بيفصل data URL للوجو لـ(mime, bytes) أو (None, None) لو مش صالح."""
    text = str(data_url or "")
    if not text.startswith("data:image/"):
        return None, None
    try:
        header, _, payload = text.partition(",")
        mime = header[5:].split(";")[0].strip().lower()
        if mime not in BRAND_LOGO_TYPES or ";base64" not in header:
            return None, None
        blob = base64.b64decode(payload, validate=False)
    except Exception:
        return None, None
    if not blob or len(blob) > BRAND_LOGO_MAX_BYTES:
        return None, None
    if not _image_magic_ok(blob, mime):
        return None, None
    return mime, blob


def _image_magic_ok(blob, mime):
    head = blob[:12]
    if mime == "image/png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if mime == "image/jpeg":
        return head.startswith(b"\xff\xd8\xff")
    if mime == "image/gif":
        return head.startswith(b"GIF87a") or head.startswith(b"GIF89a")
    if mime == "image/webp":
        return head.startswith(b"RIFF") and blob[8:12] == b"WEBP"
    return False


def _clean_brand_logo(value):
    """اللوجو المخصص: data URL صالح أو فاضي (يعني اللوجو الافتراضي بتاع البرنامج)."""
    mime, blob = _brand_logo_parts(value)
    if not blob:
        return ""
    return "data:%s;base64,%s" % (mime, base64.b64encode(blob).decode("ascii"))


def brand_logo_bytes():
    """(mime, bytes) للوجو الشغال دلوقتي: المخصص الأول، وإلا اللي جنب البرنامج."""
    try:
        mime, blob = _brand_logo_parts((STORE.settings or {}).get("brand_logo") if STORE else "")
        if blob:
            return mime, blob
    except Exception:
        pass
    path = logo_path()
    if not path:
        return None, None
    ext = os.path.splitext(path)[1].lower()
    try:
        with open(path, "rb") as fh:
            return ("image/png" if ext == ".png" else "image/jpeg"), fh.read()
    except OSError:
        return None, None


def brand_name():
    """اسم الشركة اللي بيتعرض في الهيدر وفي صفحة الدخول."""
    try:
        name = _clean_brand_name((STORE.settings or {}).get("brand_name") if STORE else "")
        return name or TOOL_TAGLINE
    except Exception:
        return TOOL_TAGLINE


def logo_path():
    """لو فيه logo.png أو logo.jpg جنب app.py، هنعرضه في صفحة الدخول."""
    for name in LOGO_NAMES:
        path = os.path.join(BASE_DIR, name)
        if not os.path.isfile(path):
            continue
        if name == "logo.png":
            try:
                with open(path, "rb") as fh:
                    digest = hashlib.sha256(fh.read()).hexdigest()
                if digest == LEGACY_BUNDLED_LOGO_SHA256:
                    continue
            except OSError:
                continue
        return path
    return None


# --------------------------------------------------------------------------
# تنبيهات تليجرام
# --------------------------------------------------------------------------
def send_telegram(token, chat_id, text, timeout=10):
    """بيبعت رسالة عبر Bot API. أي فشل بيرجع (False, السبب) ومش بيرمي exception."""
    try:
        url = "%s/bot%s/sendMessage" % (TG_API_BASE, token)
        payload = urllib.parse.urlencode(
            {"chat_id": chat_id, "text": text, "disable_web_page_preview": "true"}
        ).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=payload,
            method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        with urllib.request.urlopen(request, timeout=timeout, context=ssl_context()) as response:
            body = response.read(4096).decode("utf-8", "replace")
        try:
            parsed = json.loads(body)
            if not parsed.get("ok", False):
                return False, t("تليجرام رفض الرسالة: %s") % parsed.get("description", "")
        except ValueError:
            pass
        return True, t("تليجرام استلم الرسالة")
    except HTTPError as exc:
        detail = ""
        try:
            detail = exc.read(2048).decode("utf-8", "replace")
        except Exception:
            pass
        return False, "HTTP %d %s" % (exc.code, detail[:200])
    except Exception as exc:
        return False, "%s" % exc


TG_CHAT_ORDER = {"group": 0, "channel": 1, "private": 2, "other": 3}


def telegram_list_chats(token, timeout=20):
    """بنجيب المحادثات اللي البوت شافها من getUpdates.

    بيرجع (ok, detail, chats). كل محادثة فيها id وtitle ونوع (group / channel /
    private)، والجروبات الأول عشان المستخدم ميكتبش رقم محادثته الخاصة بالغلط.
    """
    token = (token or "").strip()
    if not token:
        return False, t("مفيش bot token — اكتبه في الخانة الأول، أو احفظه"), []
    url = "%s/bot%s/getUpdates" % (TG_API_BASE, token)
    query = urllib.parse.urlencode({
        "timeout": "0",
        "limit": "100",
        "allowed_updates": json.dumps(["message", "edited_message", "channel_post", "my_chat_member"]),
    })
    try:
        with urllib.request.urlopen(url + "?" + query, timeout=timeout, context=ssl_context()) as response:
            body = response.read(1 << 20).decode("utf-8", "replace")
    except HTTPError as exc:
        detail = ""
        try:
            detail = exc.read(2048).decode("utf-8", "replace")
        except Exception:
            pass
        return False, "HTTP %d %s" % (exc.code, detail[:300]), []
    except Exception as exc:
        return False, "%s" % exc, []
    try:
        parsed = json.loads(body)
    except ValueError:
        return False, t("رد تليجرام مش مفهوم"), []
    if not parsed.get("ok"):
        return False, t("تليجرام رفض الطلب: %s") % (parsed.get("description") or ""), []
    found = {}
    for update in parsed.get("result") or []:
        if not isinstance(update, dict):
            continue
        obj = None
        for key in ("message", "edited_message", "channel_post", "my_chat_member"):
            if isinstance(update.get(key), dict):
                obj = update[key]
                break
        chat = (obj or {}).get("chat") or {}
        if not isinstance(chat, dict) or chat.get("id") is None:
            continue
        raw_type = str(chat.get("type") or "")
        kind = raw_type if raw_type in ("group", "supergroup", "channel", "private") else "other"
        if kind == "supergroup":
            kind = "group"
        name = (chat.get("title") or "").strip()
        if not name:
            name = " ".join(x for x in [(chat.get("first_name") or "").strip(),
                                        (chat.get("last_name") or "").strip()] if x).strip()
        if not name:
            name = (chat.get("username") or "").strip()
        at = obj.get("date") or 0
        old = found.get(chat["id"])
        if old is None or at >= old["last_at"]:
            found[chat["id"]] = {"id": chat["id"], "type": kind, "raw_type": raw_type,
                                 "title": name, "username": (chat.get("username") or "").strip(),
                                 "last_at": at}
    chats = sorted(found.values(), key=lambda c: (TG_CHAT_ORDER.get(c["type"], 3), -(c.get("last_at") or 0)))
    return True, "", chats


def host_address(event):
    address = event.get("target") or ""
    if event.get("port"):
        address = "%s:%s" % (address, event["port"])
    return address


def build_down_text(events):
    if len(events) == 1:
        ev = events[0]
        return (
            t("⚠️ جهاز واقع\n\n"
            "الجهاز: %s\n"
            "العنوان: %s (%s)\n"
            "وقت الوقوع: %s")
            % (ev["name"], host_address(ev), (ev.get("kind") or "").upper(), local_str(ev["at"]))
        )
    lines = [t("⚠️ %d أجهزة وقعت في نفس الوقت\n") % len(events)]
    for ev in events:
        lines.append("• %s — %s — %s" % (ev["name"], host_address(ev), local_str(ev["at"])))
    return "\n".join(lines)


def build_up_text(events):
    if len(events) == 1:
        ev = events[0]
        return (
            t("✅ رجع اشتغل\n\n"
            "الجهاز: %s\n"
            "العنوان: %s (%s)\n"
            "وقت الرجوع: %s\n"
            "مدة الانقطاع: %s")
            % (
                ev["name"],
                host_address(ev),
                (ev.get("kind") or "").upper(),
                local_str(ev["at"]),
                human_duration(ev.get("duration_s")),
            )
        )
    lines = [t("✅ %d أجهزة رجعت تشتغل\n") % len(events)]
    for ev in events:
        lines.append(t("• %s — %s — مدة الانقطاع: %s") % (ev["name"], host_address(ev), human_duration(ev.get("duration_s"))))
    return "\n".join(lines)


def build_repeat_text(events):
    """تنبيه متكرر: الجهاز لسه واقع بقاله قد إيه — بيتكرر كل فترة لحد ما يرجع."""
    if len(events) == 1:
        ev = events[0]
        return (
            t("🔁 الجهاز لسه واقع\n\nالجهاز: %s\nالعنوان: %s (%s)\nواقع من: %s\nمدة الانقطاع: %s\nالتنبيه ده بيتكرر كل %d دقيقة لحد ما يرجع.")
            % (
                ev["name"],
                host_address(ev),
                (ev.get("kind") or "").upper(),
                local_str(ev.get("started_at") or ev["at"]),
                human_duration(ev.get("duration_s")),
                int(ev.get("gap_min") or 30),
            )
        )
    lines = [t("🔁 %d أجهزة لسه واقعة\n") % len(events)]
    for ev in events:
        lines.append(
            t("• %s — %s — واقعة من %s (%s)")
            % (ev["name"], host_address(ev), local_str(ev.get("started_at") or ev["at"]),
               human_duration(ev.get("duration_s")))
        )
    return "\n".join(lines)


def build_digest_text(store, now=None):
    """الملخص اليومي: الأجهزة الواقعة، انقطاعات آخر ٢٤ ساعة، متوسط التأخير، وحالة الخطوط."""
    now = now_ts() if now is None else now
    with store.lock:
        hosts = [store._public(h) for h in store.hosts]
        incidents = [dict(inc) for inc in store.incidents]
        lines = [dict(line) for line in (store.wan.get("lines") or [])]
    down = [h for h in hosts if h["status"] == "down"]
    paused = [h for h in hosts if h.get("paused")]
    slow = [h for h in hosts if h["status"] == "slow"]
    up = [h for h in hosts if h["status"] == "up"]
    lat = [float(h["ms"]) for h in hosts if h.get("ms") is not None and h["status"] in ("up", "slow")]
    avg = (t("%d مللي") % round(sum(lat) / len(lat))) if lat else t("مفيش قراءة")
    since = now - 86400
    day = [inc for inc in incidents if (inc.get("ended_at") or now) >= since]
    downtime = 0.0
    for inc in day:
        end = inc.get("ended_at")
        end = now if end is None else end
        span = min(end, now) - max(float(inc["started_at"]), since)
        if span > 0:
            downtime += span
    out = [t("📋 ملخص Lan Monitoring اليومي"), t("الوقت: %s") % local_str(now), ""]
    out.append(t("الأجهزة: %d — شغال %d — بطيء %d — واقع %d") % (len(hosts), len(up), len(slow), len(down)))
    if paused:
        out.append(t("موقوف مؤقتًا: %s") % "، ".join(h["name"] for h in paused))
    if down:
        names = []
        for h in down:
            inc = h.get("last_incident") or {}
            if inc.get("open"):
                names.append("%s (%s)" % (h["name"], human_duration(inc.get("duration_s"))))
            else:
                names.append(h["name"])
        out.append(t("واقعة دلوقتي: %s") % "، ".join(names))
    else:
        out.append(t("مفيش جهاز واقع دلوقتي ✅"))
    out.append(t("انقطاعات آخر ٢٤ ساعة: %d — إجمالي الوقوع: %s") % (len(day), human_duration(downtime)))
    out.append(t("متوسط زمن الاستجابة: %s") % avg)
    if lines:
        states = []
        for line in lines:
            status = line.get("status")
            label = t("شغال") if status == "up" else (t("واقع") if status == "down" else t("مفيش قراءة"))
            states.append("%s: %s" % (wan_display_name(line), label))
        out.append(t("الخطوط: %s") % " · ".join(states))
        # v1.9.3: طمأنة تحت سطر الخطوط زي سطر الأجهزة — بس لما مفيش خط واقع.
        # الأساس نفس الحالة اللي السطر فوقه بيعرضها (status)، فمفيش تناقض.
        if not any(line.get("status") == "down" for line in lines):
            out.append(t("مفيش خط واقع دلوقتي ✅"))
    else:
        out.append(t("مفيش خطوط مضافة."))
    return "\n".join(out)


def atomic_write_json(path, data):
    """بنكتب في ملف مؤقت وبعدين بنستبدل، عشان hosts.json ميبوظش لو الكهربا قطعت.

    على ويندوز الملف ساعات بيكون مقفول للحظة (أنتي فيرس، فهرسة، مزامنة سحابة)
    فـos.replace بيرمي PermissionError. بنحاول كام مرة قبل ما نستسلم، عشان
    فشل كتابة عابر مايوقفش الفحص.
    """
    if IMPORT_PENDING.get("on") and os.path.abspath(path) in IMPORT_PENDING.get("paths", ()):
        return   # بعد استيراد نسخة احتياطية: مننكتبش فوقها لحد إعادة التشغيل
    tmp = path + ".tmp"
    last = None
    for attempt in range(4):
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
            return
        except OSError as exc:
            last = exc
            time.sleep(0.12 * (attempt + 1))
    raise last


def local_ip():
    """أقرب IP للجهاز على الشبكة المحلية (مش بيبعت ولا بايت فعليًا)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        try:
            s.close()
        except Exception:
            pass


def safe_print(text=""):
    """الطباعة على كونسول ويندوز ممكن تفشل مع العربي لو الكود بيج مش UTF-8."""
    try:
        print(text)
    except Exception:
        try:
            print(text.encode("ascii", "replace").decode("ascii"))
        except Exception:
            pass


LOG_DIR = os.path.join(DATA_DIR, "logs")
LOG_PATH = os.path.join(LOG_DIR, "lanmonitoring.log")
# v1.8.2: سجل البرنامج كان ملف واحد ميجا + نسخة واحدة مدوّرة (٢ ميجا تاريخ).
# بقى 5 ميجا للملف و5 نسخ مدوّرة = 30 ميجا تاريخ محفوظ، ومفيش حاجة بتتمسح
# غير أقدم ملف لما الأحدث يعدّي الحد.
LOG_MAX_BYTES = 5_000_000
LOG_BACKUPS = 5
LOG_LOCK = threading.Lock()
# آخر قراءة للسجل كامل، عشان «عرض المزيد» ما يعيدش قراءة الملفات كل مرة.
LOG_CACHE = {"sig": None, "lines": []}


def log_write(kind, text):
    """سطر واحد في logs/lanmonitoring.log — من غير أي طباعة (مفيش لفة على نفسه)."""
    try:
        line = "%s [%s] %s\n" % (local_str(now_ts()), kind, str(text or "").strip())
    except Exception:
        line = "[%s] %s\n" % (kind, str(text or "").strip())
    try:
        with LOG_LOCK:
            try:
                os.makedirs(LOG_DIR, exist_ok=True)
            except Exception:
                pass
            try:
                if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > LOG_MAX_BYTES:
                    _rotate_log_files()
            except Exception:
                pass
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write(line)
    except Exception:
        pass


class _TeeStream:
    """بيكتب في الكونسول (لو موجود) وفي اللوج في نفس الوقت.

    في الوضع المخفي (pythonw) مفيش كونسول أصلاً، فاللوج هو الطريق الوحيد.
    """

    def __init__(self, real, kind):
        self.real = real
        self.kind = kind
        self.buf = ""

    def write(self, text):
        if not text:
            return 0
        if self.real is not None:
            try:
                self.real.write(text)
            except Exception:
                pass
        try:
            self.buf += str(text)
            while "\n" in self.buf:
                line, self.buf = self.buf.split("\n", 1)
                if line.strip():
                    log_write(self.kind, line)
        except Exception:
            self.buf = ""
        return len(text)

    def flush(self):
        if self.real is not None:
            try:
                self.real.flush()
            except Exception:
                pass
        if self.buf.strip():
            log_write(self.kind, self.buf)
            self.buf = ""

    def isatty(self):
        return False

    def fileno(self):
        raise OSError("no fileno")

    def reconfigure(self, **kwargs):
        if self.real is not None and hasattr(self.real, "reconfigure"):
            try:
                self.real.reconfigure(**kwargs)
            except Exception:
                pass


def install_log_streams():
    """كل مخرجات الكونسول (وكذلك أي traceback) بتتسجل في logs/lanmonitoring.log."""
    try:
        sys.stdout = _TeeStream(sys.stdout, "out")
        sys.stderr = _TeeStream(sys.stderr, "err")
    except Exception:
        pass


def _rotate_log_files():
    """بيدوّر ملف السجل: الأقدم بيتمسح، والباقي بيتزحزح خطوة.

    v1.8.2: 5 نسخ مدوّرة بدل واحدة، فالتاريخ المحفوظ بقى 6 ملفات × 5 ميجا.
    """
    for index in range(LOG_BACKUPS - 1, 0, -1):
        older = "%s.%d" % (LOG_PATH, index)
        newer = "%s.%d" % (LOG_PATH, index + 1)
        try:
            if os.path.exists(older):
                os.replace(older, newer)
        except Exception:
            pass
    try:
        os.replace(LOG_PATH, LOG_PATH + ".1")
    except Exception:
        pass


def log_files():
    """ملفات سجل البرنامج من الأحدث للأقدم (الملف الحالي ثم النسخ المدوّرة)."""
    paths = [LOG_PATH]
    for index in range(1, LOG_BACKUPS + 1):
        paths.append("%s.%d" % (LOG_PATH, index))
    return [path for path in paths if os.path.isfile(path)]


def log_read(offset=0, limit=200):
    """سجل البرنامج كله، الأحدث الأول، بالصفحات — مش آخر عدد سطور بس.

    v1.8.2: بيقرا الملف الحالي وكل النسخ المدوّرة، ويرجّع صفحة منها مع
    العدد الكلي، عشان «عرض المزيد» يوصل لآخر التاريخ المحفوظ.
    """
    try:
        offset = max(0, int(offset or 0))
    except (TypeError, ValueError):
        offset = 0
    try:
        limit = max(1, min(2000, int(limit or 200)))
    except (TypeError, ValueError):
        limit = 200
    files = log_files()
    sig = tuple((path, os.path.getsize(path), int(os.path.getmtime(path))) for path in files)
    if LOG_CACHE.get("sig") != sig:
        lines = []
        for path in files:
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as fh:
                    chunk = fh.read()
            except OSError:
                continue
            lines.extend(reversed(chunk.splitlines()))
        LOG_CACHE["sig"] = sig
        LOG_CACHE["lines"] = lines
    lines = LOG_CACHE["lines"]
    page = lines[offset:offset + limit]
    return {"path": LOG_PATH, "exists": bool(files), "files": [os.path.basename(f) for f in files],
            "lines": page, "total": len(lines), "offset": offset, "limit": limit,
            "has_more": offset + len(page) < len(lines)}


def log_tail(lines=200):
    """آخر سطور سجل البرنامج (الأحدث الأول) — متوافق مع اللي كان قبل 1.8.2."""
    data = log_read(0, lines)
    data["lines"] = list(reversed(data["lines"]))
    return data


# ---- v1.8.2: أرشفة السجلات القديمة مرة واحدة بعد الترقية ----
LOGS_ARCHIVE_PATH = os.path.join(DATA_DIR, "logs-old.zip")
LOGS_CLEARED_MARK = os.path.join(DATA_DIR, "logs-cleared.json")
LOGS_CLEAR_VERSION = "1.8.2"


def _archive_log_sources(store):
    """(الملف، الاسم جوه الأرشيف) لكل حاجة هتتأرشف وتتفضّي."""
    items = []
    for path in (store.incidents_path, store.history_path, store.rollup_path,
                 ACTIVITY_PATH, ACTIVITY_PATH + ".1"):
        try:
            if os.path.isfile(path) and os.path.getsize(path) > 0:
                items.append((path, os.path.basename(path)))
        except OSError:
            continue
    for path in log_files():
        items.append((path, "logs/" + os.path.basename(path)))
    return items


def archive_and_clear_logs(store=None):
    """v1.8.2: أول تشغيل بعد الترقية — السجلات القديمة تتأرشف في logs-old.zip وتتفضّي.

    مرة واحدة بس: بعد النجاح بيتكتب logs-cleared.json في فولدر البيانات، ووجود
    الملف ده معناه إن الهجرة اتعملت، فمفيش أي سجل جديد بيتلمس بعد كده.

    اللي بيتفضّى: الانقطاعات المقفولة، أحداث الخطوط، سجل القراءات، المجمّع
    بالساعة، سجل النشاط، وملفات سجل البرنامج (كل المدوّرة).
    اللي بيفضل زي ما هو: الأجهزة، الخطوط وإعداداتها، الإعدادات، الحسابات،
    والنسخ الاحتياطية القديمة. الحوادث المفتوحة بتفضل لأنها حالة الأجهزة
    دلوقتي مش تاريخ.
    """
    store = store if store is not None else globals().get("STORE")
    if store is None:
        return {"done": False, "reason": "no store"}
    if os.path.exists(LOGS_CLEARED_MARK):
        return {"done": False, "reason": "already"}
    # التفريغ ده للترقية بس: الفولدر اللي فيه باسورد أو حسابات أصلًا هو تسطيب
    # شغال، أما فولدر جديد فمفيش فيه سجلات قديمة تتأرشف. العلامة بتتكتب في
    # الحالتين عشان ما يتحاولش تاني.
    try:
        had_accounts = os.path.isfile(store.users_path) or bool((store.settings or {}).get("auth"))
    except Exception:
        had_accounts = False
    if not had_accounts:
        try:
            atomic_write_json(LOGS_CLEARED_MARK, {"version": LOGS_CLEAR_VERSION,
                                                  "at": int(now_ts()),
                                                  "reason": "fresh install, nothing to archive"})
        except Exception:
            pass
        return {"done": False, "reason": "fresh"}
    items = _archive_log_sources(store)
    archived = []
    if items:
        try:
            with zipfile.ZipFile(LOGS_ARCHIVE_PATH, "w", zipfile.ZIP_DEFLATED) as zf:
                for path, name in items:
                    try:
                        zf.write(path, name)
                        archived.append(name)
                    except OSError:
                        continue
        except Exception as exc:
            # الأرشيف فشل: منمسحش حاجة ومنعلّمش، عشان نحاول تاني التشغيل اللي بعده
            log_write("logs", "v%s: archiving the old logs failed, nothing was cleared: %s"
                      % (LOGS_CLEAR_VERSION, exc))
            return {"done": False, "error": str(exc)[:200]}
    cleared = []
    try:
        with store.lock:
            before = len(store.incidents)
            store.incidents = [inc for inc in store.incidents if inc.get("ended_at") is None]
            if len(store.incidents) != before:
                store.save_incidents()
                cleared.append("incidents")
            if store.wan.get("events"):
                store.wan["events"] = []
                store.save_wan()
                cleared.append("wan events")
            if store.history:
                store.history = {}
                store.save_history()
                cleared.append("readings")
            if store.rollup:
                store.rollup = {}
                store.save_rollup()
                cleared.append("readings rollup")
    except Exception as exc:
        log_write("logs", "v%s: clearing the old logs failed: %s" % (LOGS_CLEAR_VERSION, exc))
        return {"done": False, "error": str(exc)[:200]}
    for path in (ACTIVITY_PATH, ACTIVITY_PATH + ".1"):
        try:
            if os.path.isfile(path):
                os.remove(path)
                if "activity" not in cleared:
                    cleared.append("activity")
        except OSError:
            pass
    for path in log_files():
        try:
            os.remove(path)
        except OSError:
            pass
    LOG_CACHE["sig"] = None
    LOG_CACHE["lines"] = []
    stamp = local_str(now_ts())
    payload = {"version": LOGS_CLEAR_VERSION, "at": int(now_ts()), "when": stamp,
               "archive": os.path.basename(LOGS_ARCHIVE_PATH) if items else "",
               "archived": archived, "cleared": cleared}
    try:
        atomic_write_json(LOGS_CLEARED_MARK, payload)
    except Exception:
        pass
    # السطر ده بيتكتب بعد التفريغ، فبيلاقي مكانه في السجل الجديد
    log_write("logs", "v%s: old logs archived to %s (%d files) and cleared once: %s"
              % (LOGS_CLEAR_VERSION, os.path.basename(LOGS_ARCHIVE_PATH) if items else "(nothing to archive)",
                 len(archived), ", ".join(cleared) or "nothing"))
    return {"done": True, "archived": archived, "cleared": cleared, "when": stamp}


# ---- v1.8.3: أرشفة الخطوط والسجلات القديمة مرة واحدة ----
LINES_ARCHIVE_PATH = os.path.join(DATA_DIR, "logs-lines-old.zip")
LINES_CLEARED_MARK = os.path.join(DATA_DIR, "logs-lines-cleared.json")
LINES_CLEAR_VERSION = "1.8.3"


def archive_and_clear_lines_logs(store=None):
    """v1.8.3: أول تشغيل بعد الترقية — أرشفة الخطوط والسجلات القديمة ثم تفريغها.

    المستخدم عايز يعرّف خطوط الإنترنت من الأول بعد ما يفعّل الـHealth Check،
    فالقائمة بتتفضّى هي والسجلات القديمة. علم الملف ده مستقل عن علم 1.8.2.

    بيتفضّى: خطوط الإنترنت في wan.json (الخطوط وإعداداتها وكلماتها وعداداتها)
    + نفس اللي 1.8.2 بيفضّيه من السجلات.
    بيفضل: الأجهزة، الإعدادات، الحسابات، والنسخ الاحتياطية القديمة.
    """
    store = store if store is not None else globals().get("STORE")
    if store is None:
        return {"done": False, "reason": "no store"}
    if os.path.exists(LINES_CLEARED_MARK):
        return {"done": False, "reason": "already"}
    try:
        had_accounts = os.path.isfile(store.users_path) or bool((store.settings or {}).get("auth"))
    except Exception:
        had_accounts = False
    if not had_accounts:
        try:
            atomic_write_json(LINES_CLEARED_MARK, {"version": LINES_CLEAR_VERSION,
                                                   "at": int(now_ts()),
                                                   "reason": "fresh install, nothing to archive"})
        except Exception:
            pass
        return {"done": False, "reason": "fresh"}
    items = _archive_log_sources(store)
    wan_path = getattr(store, "wan_path", "")
    try:
        if wan_path and os.path.isfile(wan_path) and os.path.getsize(wan_path) > 0:
            items.append((wan_path, os.path.basename(wan_path)))
    except OSError:
        pass
    archived = []
    if items:
        try:
            with zipfile.ZipFile(LINES_ARCHIVE_PATH, "w", zipfile.ZIP_DEFLATED) as zf:
                for path, arcname in items:
                    try:
                        zf.write(path, arcname)
                        archived.append(arcname)
                    except OSError:
                        continue
        except Exception as exc:
            log_write("logs", "v%s: archiving the lines and logs failed, nothing was cleared: %s"
                      % (LINES_CLEAR_VERSION, exc))
            return {"done": False, "error": str(exc)[:200]}
    cleared = []
    try:
        with store.lock:
            if store.wan.get("lines") or store.wan.get("events") or store.wan.get("sophos"):
                store.wan["lines"] = []
                store.wan["events"] = []
                store.wan["sophos"] = {}
                store.wan["active_share"] = {}
                store.wan["shift_alert_at"] = None
                store.save_wan()
                cleared.append("internet lines")
            before = len(store.incidents)
            store.incidents = [inc for inc in store.incidents if inc.get("ended_at") is None]
            if len(store.incidents) != before:
                store.save_incidents()
                cleared.append("incidents")
            if store.history:
                store.history = {}
                store.save_history()
                cleared.append("readings")
            if store.rollup:
                store.rollup = {}
                store.save_rollup()
                cleared.append("readings rollup")
    except Exception as exc:
        log_write("logs", "v%s: clearing the lines and logs failed: %s" % (LINES_CLEAR_VERSION, exc))
        return {"done": False, "error": str(exc)[:200]}
    for path in (ACTIVITY_PATH, ACTIVITY_PATH + ".1"):
        try:
            if os.path.isfile(path):
                os.remove(path)
                if "activity" not in cleared:
                    cleared.append("activity")
        except OSError:
            pass
    for path in log_files():
        try:
            os.remove(path)
        except OSError:
            pass
    LOG_CACHE["sig"] = None
    LOG_CACHE["lines"] = []
    stamp = local_str(now_ts())
    try:
        atomic_write_json(LINES_CLEARED_MARK, {"version": LINES_CLEAR_VERSION, "at": int(now_ts()),
                                               "when": stamp,
                                               "archive": os.path.basename(LINES_ARCHIVE_PATH) if items else "",
                                               "archived": archived, "cleared": cleared})
    except Exception:
        pass
    log_write("logs", "v%s: the old internet lines and logs were archived to %s (%d files) and cleared once: %s"
              % (LINES_CLEAR_VERSION,
                 os.path.basename(LINES_ARCHIVE_PATH) if items else "(nothing to archive)",
                 len(archived), ", ".join(cleared) or "nothing"))
    return {"done": True, "archived": archived, "cleared": cleared, "when": stamp}


# ---- سجل النشاط (v1.7.7) ----
# كل عملية بتتسجل هنا بسطر JSON: الوقت، العملية، الـIP، والنتيجة. الباسورد
# وكلمات السر عمرها ما بتوصل للسجل — اللي بيتسجل هو اسم العملية وبس.
ACTIVITY_PATH = os.path.join(DATA_DIR, "activity.jsonl")
ACTIVITY_MAX_BYTES = 4 * 1024 * 1024
ACTIVITY_LOCK = threading.Lock()

# كل مسار API بيقابل مفتاح في القاموس (i18n)، فالواجهة بتعرضه بلغتها.
ACTIVITY_ACTIONS = {
    "/api/autobackup/run": "act.autobackup",
    "/api/backup/export": "act.backup_export",
    "/api/backup/import": "act.backup_import",
    "/api/branding/logo": "act.branding",
    "/api/discover": "act.discover",
    "/api/hosts/bulk": "act.hosts_bulk",
    "/api/hosts/reorder": "act.hosts_reorder",
    "/api/hosts/order/reset": "act.hosts_order_reset",
    "/api/incidents/clear": "act.incidents_clear",
    "/api/incidents/read": "act.incidents_read",
    "/api/monitor/restart": "act.monitor_restart",
    "/api/net/check": "act.net_check",
    "/api/pick-folder": "act.pick_folder",
    "/api/reset/factory": "act.factory_reset",
    "/api/setup": "act.setup",
    "/api/telegram/test": "act.telegram_test",
    "/api/telegram/chats": "act.telegram_chats",
    "/api/tls/regenerate": "act.tls_regenerate",
    "/api/update/apply": "act.update_apply",
    "/api/wan/events/clear": "act.wan_events_clear",
    "/api/history/clear": "act.hist_clear",
    "/api/wan/lines/rename": "act.line_rename",
    "/api/wan/lines/reorder": "act.lines_reorder",
    "/api/wan/poll": "act.wan_poll",
    "/api/wan/walk": "act.wan_walk",
    "/api/login": "act.login_ok",
    "/api/logout": "act.logout",
    "/api/forgot/start": "act.forgot_start",
    "/api/forgot/verify": "act.forgot_verify",
    "/api/forgot/reset": "act.forgot_reset",
}

ACTIVITY_PREFIXES = (
    ("/api/hosts/", "act.host"),
    ("/api/incidents/", "act.incident"),
    ("/api/wan/lines/", "act.line"),
    ("/api/settings", "act.settings"),
    ("/api/telegram", "act.telegram"),
    ("/api/backup", "act.backup"),
    ("/api/forgot", "act.forgot"),
)


def activity_action(path):
    """مفتاح العملية اللي بيتخزن في السجل — مفتاح قاموس، مش نص جاهز."""
    if path in ACTIVITY_ACTIONS:
        return ACTIVITY_ACTIONS[path]
    for prefix, key in ACTIVITY_PREFIXES:
        if path.startswith(prefix):
            return key
    return "act.other"


def activity_user():
    """اسم المستخدم الوحيد المسجل في الإعدادات، أو "" لو لسه ماتسجلش."""
    try:
        return str((STORE.settings or {}).get("user_name") or "").strip()
    except Exception:
        return ""


def activity_append(action, ip, result="ok", detail="", user=None, target="", detail_en=""):
    """بيضيف سطر للسجل. أي استثناء هنا مش بيوقف العملية نفسها.

    v1.8.0: كل سطر بياخد اسم المستخدم، والتفاصيل بقت تتحسب من مسار العملية
    نفسه (اسم الجهاز أو الخط وإيه اللي اتغير)، مش كود HTTP.
    """
    entry = {
        "ts": int(now_ts()),
        "action": str(action or "act.other"),
        "ip": str(ip or ""),
        "user": (activity_user() if user is None else str(user or ""))[:60],
        "result": str(result or "ok"),
        # v1.7.14: «على إيه» — اسم الجهاز أو الخط اللي العملية عليه
        "target": str(target or "")[:120],
        "detail": str(detail or "")[:300],
    }
    # v1.8.2: نفس التفاصيل بالإنجليزي — بيتخزن بس لو مختلف عن العربي.
    if detail_en and str(detail_en) != entry["detail"]:
        entry["detail_en"] = str(detail_en)[:300]
    try:
        line = json.dumps(entry, ensure_ascii=False) + "\n"
        with ACTIVITY_LOCK:
            try:
                os.makedirs(DATA_DIR, exist_ok=True)
            except Exception:
                pass
            try:
                if os.path.exists(ACTIVITY_PATH) and os.path.getsize(ACTIVITY_PATH) > ACTIVITY_MAX_BYTES:
                    os.replace(ACTIVITY_PATH, ACTIVITY_PATH + ".1")
            except Exception:
                pass
            with open(ACTIVITY_PATH, "a", encoding="utf-8") as fh:
                fh.write(line)
    except Exception:
        pass


def activity_localize(rows):
    """v1.8.2: التفاصيل بتتعرض بلغة الواجهة الحالية من النسختين المتخزنتين.

    قبل كده كانت بتتخزن بلغة الوقت اللي العملية اتعملت فيه، فالسطر اللي
    بيتكتب والواجهة إنجليزي كان بيفضل إنجليزي لما تتحول عربي.
    """
    english = get_lang() == "en"
    for row in rows or []:
        other = row.pop("detail_en", "")
        if english and other:
            row["detail"] = other
    return rows


def activity_read(since=None, until=None, action=None, limit=2000, user=None, text=None):
    """سطور السجل من الأحدث للأقدم، مع فلتر بالتاريخ والنوع والحساب والتفاصيل."""
    rows = []
    for path in (ACTIVITY_PATH + ".1", ACTIVITY_PATH):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                for raw in fh:
                    raw = raw.strip()
                    if not raw:
                        continue
                    try:
                        row = json.loads(raw)
                    except ValueError:
                        continue
                    ts = int(row.get("ts") or 0)
                    if since and ts < since:
                        continue
                    if until and ts > until:
                        continue
                    if action and action != "all" and row.get("action") != action:
                        continue
                    if user and user != "all" and str(row.get("user") or "") != user:
                        continue
                    if text:
                        needle = str(text).strip().lower()
                        hay = " ".join(str(row.get(key) or "") for key in
                                       ("detail", "detail_en", "target", "user", "action")).lower()
                        if needle not in hay:
                            continue
                    rows.append(row)
        except OSError:
            continue
    rows.sort(key=lambda item: item.get("ts") or 0, reverse=True)
    try:
        limit = max(1, min(5000, int(limit or 2000)))
    except (TypeError, ValueError):
        limit = 2000
    return rows[:limit]


def notify_user_change(action, username, actor=""):
    """v1.8.1: تنبيه تليجرام عند أي تغيير في الحسابات، فيه اللي عملها والحساب المستهدف."""
    try:
        alert_user_change(action, username, actor)
    except Exception as exc:
        app_log("telegram", "user change alert failed: %s: %s" % (type(exc).__name__, exc))


# v1.9.2: مجموعات تنبيهات تليجرام — كل مجموعة ليها مفتاح لوحدها، والمفتاح
# الرئيسي (tg_enabled) بيمسك الكل. الافتراضي لكل مجموعة مفتوح.
TG_GROUPS = ("tg_devices", "tg_net", "tg_wan", "tg_wan_shift", "tg_wan_down",
             "tg_login", "tg_user_changes",
             "tg_service", "tg_backup", "tg_hosts", "tg_logs", "tg_cert")


def tg_target(group=None):
    """(token, chat) لو الإرسال مسموح للمجموعة دي دلوقتي، وغير كده (None, None)."""
    try:
        with STORE.lock:
            settings = dict(STORE.settings)
    except Exception:
        return None, None
    if not settings.get("tg_enabled"):
        return None, None
    if group and not settings.get(group, True):
        return None, None
    token = (settings.get("tg_token") or "").strip()
    chat = (settings.get("tg_chat") or "").strip()
    if not token or not chat:
        return None, None
    return token, chat


def tg_send(group, text):
    """بيبعت رسالة تليجرام في الخلفية لمجموعة معينة ويسجل النتيجة."""
    token, chat = tg_target(group)
    if not token:
        return False

    def _run():
        try:
            ok, detail = send_telegram(token, chat, text)
            try:
                STORE.set_tg_last(ok, detail)
            except Exception:
                pass
            if not ok:
                safe_print(t("[تنبيه] تليجرام: %s") % detail)
        except Exception as exc:
            safe_print(t("[تنبيه] مشكلة في تنبيه تليجرام: %s") % exc)

    try:
        threading.Thread(target=_run, daemon=True, name="lanmonitoring-tg-%s" % (group or "msg")).start()
    except Exception:
        pass
    return True


def alert_service(action):
    """السيرفيس بدأ أو وقف — حدث من النظام نفسه، مش عملية مستخدم."""
    head = t("Lan Monitoring — السيرفيس بدأ") if action == "start" else t("Lan Monitoring — السيرفيس وقف")
    tg_send("tg_service", head + t("\nالوقت: %s") % local_str(now_ts()))


def _actor_name(actor):
    """اسم اللي عمل العملية، أو «البرنامج (تلقائي)» لو العملية من غير مستخدم."""
    name = str(actor or "").strip()
    return name or t("البرنامج (تلقائي)")


def act_text(title, rows=(), actor=None, ok=True, reason=""):
    """قالب واحد لكل تنبيه عملية بتغيّر بيانات.

    العملية، تفاصيلها، نتيجتها، مين عملها، ووقتها — بنفس الترتيب في كل تنبيه،
    عشان أي رسالة تتقرا من غير ما تسأل «مين عمل ده؟» أو «نجحت ولا لأ؟».
    """
    lines = []
    if title:
        lines.append(str(title))
    for row in rows:
        if row:
            lines.append(str(row))
    if ok:
        lines.append(t("النتيجة: تم"))
    else:
        lines.append(t("النتيجة: فشل — %s") % (str(reason or "").strip() or t("غير معروف")))
    lines.append(t("بواسطة: %s") % _actor_name(actor))
    lines.append(t("الوقت: %s") % local_str(now_ts()))
    return "\n".join(lines)


def alert_backup(ok, kind="manual", detail="", actor=None):
    """نتيجة نسخة احتياطية يدوية أو تلقائية."""
    if kind == "auto":
        head = t("نسخة احتياطية تلقائية")
    elif kind == "restore":
        head = t("استعادة نسخة احتياطية")
    else:
        head = t("نسخة احتياطية يدوية")
    tg_send("tg_backup", act_text(head, [], actor, ok, detail))


def alert_restore(actor=None, ok=True, reason=""):
    """استعادة نسخة احتياطية — بتستبدل بيانات، فمين عملها جزء من الخبر."""
    tg_send("tg_backup", act_text(t("استعادة نسخة احتياطية"), [], actor, ok, reason))


def alert_factory(actor=None, ok=True, reason="", scopes=""):
    """إعادة ضبط المصنع."""
    rows = [t("البنود: %s") % scopes] if scopes else []
    tg_send("tg_backup", act_text(t("إعادة ضبط المصنع"), rows, actor, ok, reason))


def alert_host_change(action, name, target="", actor=None, ok=True, reason=""):
    """إضافة أو تعديل أو حذف جهاز."""
    heads = {"add": t("جهاز جديد"), "edit": t("تعديل جهاز"), "delete": t("حذف جهاز")}
    rows = [t("الجهاز: %s") % (name or "?")]
    if target:
        rows.append(t("العنوان: %s") % target)
    tg_send("tg_hosts", act_text(heads.get(action, t("تغيير جهاز")), rows, actor, ok, reason))


def alert_line_change(action, name, actor=None, ok=True, reason=""):
    """إضافة أو تعديل أو حذف خط إنترنت."""
    heads = {"add": t("خط جديد"), "edit": t("تعديل خط"), "delete": t("حذف خط")}
    tg_send("tg_hosts", act_text(heads.get(action, t("تغيير خط")),
                                 [t("الخط: %s") % (name or "?")], actor, ok, reason))


def alert_logs(kind, actor=None, ok=True, reason=""):
    """تفريغ سجل من السجلات."""
    labels = {"incidents": t("سجل الانقطاعات"), "history": t("سجل القراءات"),
              "lines": t("سجل الخطوط"), "activity": t("سجل النشاط")}
    tg_send("tg_logs", act_text(t("تفريغ السجلات"),
                                [t("السجل: %s") % labels.get(kind, kind)], actor, ok, reason))


def alert_cert(ok, detail="", actor=None):
    """تجديد شهادة HTTPS."""
    tg_send("tg_cert", act_text(t("تجديد شهادة HTTPS"), [], actor, ok, detail))


def alert_login(ip, ok, username=""):
    """تنبيه تليجرام على كل محاولة دخول — نجحت أو فشلت."""
    try:
        with STORE.lock:
            settings = dict(STORE.settings)
    except Exception:
        settings = {}
    token, chat = tg_target("tg_login")
    if not token:
        return
    when = local_str(now_ts())
    # v1.8.0: اسم المستخدم في التنبيه كمان
    who = str(username or "").strip() or str(settings.get("user_name") or "").strip()
    if ok:
        text = t("[Lan Monitoring] تسجيل دخول ناجح\nالوقت: %s\nالجهاز: %s") % (when, ip)
    else:
        text = t("[Lan Monitoring] محاولة دخول فاشلة\nالوقت: %s\nالجهاز: %s") % (when, ip)
    if who:
        text += t("\nالمستخدم: %s") % who

    tg_send("tg_login", text)


USER_CHANGE_TITLES = {
    "add": "إضافة حساب",
    "edit": "تعديل حساب",
    "password": "تغيير باسورد حساب",
    "disable": "إيقاف حساب",
    "enable": "تشغيل حساب",
    "delete": "حذف حساب",
}


def alert_user_change(action, username, actor="", ok=True, reason=""):
    """تنبيه تليجرام عند تغيير حساب: مين عملها، الحساب المستهدف، والنتيجة."""
    try:
        with STORE.lock:
            settings = dict(STORE.settings)
    except Exception:
        settings = {}
    token, chat = tg_target("tg_user_changes")
    if not token:
        return
    title = USER_CHANGE_TITLES.get(action)
    if not title:
        return
    tg_send("tg_user_changes", act_text(t(title), [t("الحساب: %s") % (username or "?")],
                                        actor, ok, reason))


def app_log(kind, text):
    """سطر مهم يتسجل في اللوج (وبيتعرض في الكونسول لو فيه واحد)."""
    log_write(kind, text)
    real = getattr(sys, "__stdout__", None)
    if real is not None:
        try:
            real.write("%s [%s] %s\n" % (local_str(now_ts()), kind, str(text or "").strip()))
            real.flush()
        except Exception:
            pass


def install_crash_logging():
    """أي استثناء مش متوقع في أي خيط يتحفظ بالـtraceback بتاعه في lanmonitoring.log."""

    def _thread_hook(args):
        try:
            name = getattr(args.thread, "name", "?") if args.thread else "?"
            app_log("crash", t("الخيط %s وقع من غير ما حد يمسكه: %s: %s\n%s") % (
                name, args.exc_type.__name__, args.exc_value,
                "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))))
        except Exception:
            pass

    def _main_hook(exc_type, exc_value, exc_tb):
        try:
            app_log("crash", t("خطأ مش متوقع: %s: %s\n%s") % (
                exc_type.__name__, exc_value, "".join(traceback.format_exception(exc_type, exc_value, exc_tb))))
        except Exception:
            pass

    threading.excepthook = _thread_hook
    sys.excepthook = _main_hook


# --------------------------------------------------------------------------
# الفحوصات
# --------------------------------------------------------------------------
PING_TIME_RE = re.compile(r"[=<]\s*(\d+(?:[.,]\d+)?)\s*ms", re.IGNORECASE)


def parse_ping_ms(output):
    """بنطلع الزمن من مخرجات ping (إنجليزي أو عربي: time=12ms / الوقت<1ms)."""
    m = PING_TIME_RE.search(output or "")
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", "."))
    except ValueError:
        return None


DNS_PROBE_TIMEOUT = 2.0   # ثانية: أقصى وقت للاسم عشان يتحوّل لـIP قبل ما الفحص يبدأ


def resolve_ipv4(host, timeout_s=DNS_PROBE_TIMEOUT):
    """يحوّل اسم الجهاز لـIP بحد زمني صارم. بيرجع (ip, error).

    تحويل الاسم (getaddrinfo) مش بيحترم timeout الـsocket، فلو الـDNS معلّق
    الفحص كله كان ممكن يعلّق معاه. هنا التحويل في خيط لوحده وبنسيبه بعد
    المهلة، والدورة تكمل بخطأ مفهوم بدل ما تقف.
    """
    host = (host or "").strip()
    if not host:
        return None, t("العنوان فاضي")
    try:
        ipaddress.ip_address(host)
        return host, None
    except ValueError:
        pass
    box = {}

    def work():
        try:
            info = socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM)
            if info:
                box["ip"] = info[0][4][0]
            else:
                box["error"] = t("الاسم مش بيتحوّل لـIP (DNS)")
        except Exception:
            box["error"] = t("الاسم مش بيتحوّل لـIP (DNS)")

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(timeout_s)
    if thread.is_alive():
        return None, t("تحويل الاسم لـIP علّق أكتر من %s ثانية (DNS)") % int(timeout_s)
    if box.get("ip"):
        return box["ip"], None
    return None, box.get("error") or t("الاسم مش بيتحوّل لـIP (DNS)")


def check_ping(target, timeout_s=1.5):
    """بعت ping واحد. بيرجع (ok, ms, error)."""
    if IS_WINDOWS:
        cmd = ["ping", "-n", "1", "-w", str(int(timeout_s * 1000)), target]
    else:
        cmd = ["ping", "-c", "1", "-W", str(max(1, int(round(timeout_s)))), target]

    started = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout_s + 5,
            stdin=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        return False, None, t("الفحص علّق أكتر من المسموح")
    except FileNotFoundError:
        return False, None, t("أمر ping مش موجود على الجهاز")
    except Exception as exc:
        return False, None, t("مشكلة في تشغيل ping: %s") % exc

    elapsed_ms = (time.perf_counter() - started) * 1000.0
    out = (proc.stdout or b"").decode("utf-8", "replace")
    err = (proc.stderr or b"").decode("utf-8", "replace")
    text = out + "\n" + err

    if proc.returncode == 0:
        ms = parse_ping_ms(text)
        return True, (ms if ms is not None else round(elapsed_ms, 1)), None
    return False, None, t("مفيش رد (الجهاز واقع أو الـICMP مقفول)")


def check_tcp(target, port, timeout_s=2.0):
    """بيحاول يفتح اتصال TCP على البورت. بيرجع (ok, ms, error)."""
    started = time.perf_counter()
    # v1.6.9: التحويل بحد زمني، والاتصال بالـIP نفسه — مفيش DNS جوّه الـsocket
    ip, dns_error = resolve_ipv4(target)
    if ip is None:
        return False, None, dns_error
    try:
        with socket.create_connection((ip, int(port)), timeout=timeout_s):
            return True, round((time.perf_counter() - started) * 1000.0, 1), None
    except socket.timeout:
        return False, None, t("انتهت المهلة (البورت مش بيرد)")
    except socket.gaierror:
        return False, None, t("الاسم مش بيتحوّل لـIP (DNS)")
    except ConnectionRefusedError:
        return False, None, t("الاتصال اترفض (البورت مقفول)")
    except OSError as exc:
        return False, None, t("فشل الاتصال: %s") % exc


def net_target_expectation(url):
    """بيرجع (status متوقع, نص لازم يبقى في الرد) للعنوان."""
    low = (url or "").lower()
    for fragment, code, marker in NET_MARKERS:
        if fragment in low:
            return code, marker
    return None, None


def check_net_target(url, timeout_s=NET_CHECK_TIMEOUT):
    """بيتأكد إن الإنترنت شغال فعلاً عن طريق HTTP.

    بيرجع (ok, ms, detail, portal):
    portal = true لما حد يرد علينا بس مش الرد الأصلي (بوابة المشغّل مثلاً).
    """
    code, marker = net_target_expectation(url)
    request = urllib.request.Request(
        url, method="GET",
        headers={"User-Agent": "Lan Monitoring/1.1", "Cache-Control": "no-cache", "Pragma": "no-cache"},
    )
    started = time.perf_counter()
    status = None
    body = b""
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as response:
            status = getattr(response, "status", 200) or 200
            body = response.read(4096)
    except HTTPError as exc:
        status = exc.code
        try:
            body = exc.read(4096)
        except Exception:
            body = b""
    except socket.timeout:
        return False, None, t("مفيش رد في %d ثانية") % int(timeout_s), False
    except URLError as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, socket.gaierror):
            return False, None, t("الاسم مش بيتحوّل لـIP (DNS)"), False
        return False, None, t("مش قادر يوصل: %s") % reason, False
    except OSError as exc:
        return False, None, t("فشل الاتصال: %s") % exc, False

    ms = round((time.perf_counter() - started) * 1000.0, 1)
    text = ""
    try:
        text = body.decode("utf-8", "replace")
    except Exception:
        text = ""

    if marker:
        if status == code and marker.lower() in text.lower():
            return True, ms, None, False
        if status < 500:
            return False, ms, t("ردّت صفحة تانية (بوابة المشغّل؟)"), True
        return False, ms, t("السيرفر رد HTTP %d") % status, False
    if code is not None:
        if status == code:
            return True, ms, None, False
        if status < 500:
            return False, ms, t("ردّت صفحة تانية (بوابة المشغّل؟)"), True
        return False, ms, t("السيرفر رد HTTP %d") % status, False
    if status and 200 <= status < 400:
        return True, ms, None, False
    if status and status < 500:
        return False, ms, t("السيرفر رد HTTP %d") % status, True
    return False, ms, t("السيرفر رد HTTP %d") % (status or 0), False


def check_http(target, port, timeout_s=4.0):
    """بيطلب الصفحة. أي رد أقل من 500 بنعتبره شغال. بيرجع (ok, ms, error)."""
    if target.lower().startswith(("http://", "https://")):
        url = target
    else:
        host_part = target
        if port:
            host_part = "%s:%d" % (target, int(port))
        url = "http://%s/" % host_part

    # v1.6.9: الاسم بيتحوّل لـIP بحد زمني قبل الطلب. على http بنروح للـIP مباشرة
    # والاسم في Host، وعلى https بنسيب الاسم (شهادة الـTLS بتتقارن بالاسم) والتحويل
    # بقى في الكاش بعد التحويل اللي لسه حاصل.
    parts = urllib.parse.urlsplit(url)
    host_name = parts.hostname or ""
    ip, dns_error = resolve_ipv4(host_name)
    if ip is None:
        return False, None, dns_error
    extra_headers = {"User-Agent": "Lan Monitoring/1.0"}
    if parts.scheme == "http" and ip != host_name:
        netloc = ip if parts.port is None else "%s:%d" % (ip, parts.port)
        url = urllib.parse.urlunsplit((parts.scheme, netloc, parts.path or "/", parts.query, ""))
        extra_headers["Host"] = host_name
    req = urllib.request.Request(url, method="GET", headers=extra_headers)
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            try:
                resp.read(2048)
            except Exception:
                pass
            ms = round((time.perf_counter() - started) * 1000.0, 1)
            code = getattr(resp, "status", 200) or 200
            if code < 500:
                return True, ms, None
            return False, ms, t("السيرفر رد HTTP %d") % code
    except HTTPError as exc:
        ms = round((time.perf_counter() - started) * 1000.0, 1)
        if exc.code < 500:
            return True, ms, None
        return False, ms, t("السيرفر رد HTTP %d") % exc.code
    except URLError as exc:
        reason = getattr(exc, "reason", exc)
        return False, None, t("مش قادر يوصل: %s") % reason
    except socket.timeout:
        return False, None, t("انتهت المهلة")
    except Exception as exc:
        return False, None, t("فشل الطلب: %s") % exc


def run_check(host):
    """بينفّذ الفحص المناسب للجهاز. بيرجع dict فيه ok/ms/via/error."""
    kind = (host.get("kind") or "ping").lower()
    target = host.get("target") or ""
    port = host.get("port")

    if kind == "tcp":
        ok, ms, err = check_tcp(target, port or 80)
        return {"ok": ok, "ms": ms, "via": "tcp", "error": err}

    if kind == "http":
        ok, ms, err = check_http(target, port)
        return {"ok": ok, "ms": ms, "via": "http", "error": err}

    ok, ms, err = check_ping(target, 1.5)
    via = "ping"
    if not ok and port:
        # لو الـICMP مقفول على الجهاز أو على السيرفر، بنجرب بورت TCP بديل
        ok_tcp, ms_tcp, err_tcp = check_tcp(target, port, 2.0)
        if ok_tcp:
            return {"ok": True, "ms": ms_tcp, "via": "tcp", "error": None}
        err = err or err_tcp
    return {"ok": ok, "ms": ms, "via": via, "error": err}


# --------------------------------------------------------------------------
# اكتشاف الأجهزة على الشبكة المحلية
# --------------------------------------------------------------------------
DISCOVER_PORTS = (80, 443, 445, 3389, 22, 9100)
DISCOVER_PING_TIMEOUT = 0.8      # ثانية لكل ping
DISCOVER_TCP_TIMEOUT = 0.25      # ثانية لكل محاولة اتصال
DISCOVER_WORKERS = 96            # عدد العناوين اللي بتتفحص في نفس اللحظة
DISCOVER_MAX_ADDRESSES = 256     # /24 بالكتير
DISCOVER_DNS_TIMEOUT = 1.0
DISCOVER_DNS_WORKERS = 16


def local_ipv4():
    """IP الجهاز اللي البرنامج شغال عليه على الشبكة المحلية، أو None."""
    for probe in ("8.8.8.8", "1.1.1.1", "192.168.1.1"):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.settimeout(0.4)
            sock.connect((probe, 53))
            ip = sock.getsockname()[0]
        except OSError:
            ip = None
        finally:
            try:
                sock.close()
            except OSError:
                pass
        if ip and not ip.startswith("127."):
            return ip
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    return None


def default_subnet():
    """شبكة الجهاز نفسه على شكل /24."""
    ip = local_ipv4()
    if not ip:
        return None
    try:
        return ipaddress.ip_network(ip + "/24", strict=False)
    except ValueError:
        return None


def parse_subnet(raw):
    """(network, error). فاضي = شبكة الجهاز. بيرفض أوسع من /24 أو أي عنوان مش صحيح."""
    text = (raw or "").strip()
    if not text:
        net = default_subnet()
        if net is None:
            return None, t("مش قادر أعرف شبكة الجهاز. اكتبها بنفسك زي 192.168.1.0/24")
        return net, None
    if "/" not in text:
        # "192.168.1" و "192.168.1.0" معناهم نفس الشبكة /24
        text = (text + ".0/24") if text.count(".") == 2 else (text + "/24")
    try:
        net = ipaddress.ip_network(text, strict=False)
    except ValueError:
        return None, t("الشبكة مش مفهومة. اكتبها بالشكل 192.168.1.0/24")
    if net.version != 4:
        return None, t("الاكتشاف بيدعم IPv4 بس")
    if net.num_addresses > DISCOVER_MAX_ADDRESSES:
        return None, t("أوسع من /24 مرفوض. /24 يعني 254 جهاز بالكتير")
    return net, None


def arp_table():
    """قاموس IP -> MAC من جدول ARP (ويندوز: arp -a، لينكس: /proc/net/arp)."""
    table = {}
    if IS_WINDOWS:
        try:
            proc = subprocess.run(
                ["arp", "-a"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=8,
                stdin=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW,
            )
            text = (proc.stdout or b"").decode("utf-8", "replace")
        except Exception:
            return table
        for line in text.splitlines():
            found = re.search(r"(\d{1,3}(?:\.\d{1,3}){3})\s+([0-9a-fA-F]{2}(?:[-:][0-9a-fA-F]{2}){5})", line)
            if found:
                table[found.group(1)] = found.group(2).replace("-", ":").lower()
        return table

    try:
        with open("/proc/net/arp", encoding="utf-8") as handle:
            lines = handle.read().splitlines()[1:]
    except OSError:
        return table
    for line in lines:
        parts = line.split()
        if len(parts) >= 4 and re.match(r"^\d{1,3}(\.\d{1,3}){3}$", parts[0]):
            mac = parts[3].lower()
            if mac != "00:00:00:00:00:00":
                table[parts[0]] = mac
    return table


def reverse_dns(ip, timeout_s=DISCOVER_DNS_TIMEOUT):
    """اسم الجهاز من الـDNS العكسي، بحد زمني عشان ما يعلّقش الفحص."""
    box = {}

    def work():
        try:
            box["name"] = socket.gethostbyaddr(ip)[0]
        except Exception:
            pass

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(timeout_s)
    name = (box.get("name") or "").strip().rstrip(".")
    return name or None


def probe_port(ip, port, timeout_s=DISCOVER_TCP_TIMEOUT):
    """(open, alive). «الاتصال اترفض» معناه الجهاز شغال بس البورت مقفول."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.settimeout(timeout_s)
        sock.connect((ip, port))
        return True, True
    except ConnectionRefusedError:
        return False, True
    except OSError:
        return False, False
    finally:
        try:
            sock.close()
        except OSError:
            pass


def guess_kind(ip, ports):
    """تخمين نوع الجهاز من البورتات المفتوحة."""
    ports = set(ports)
    last = ip.rsplit(".", 1)[-1]
    if 9100 in ports:
        return "printer"
    if last in ("1", "254") and ports & set([80, 443, 22]):
        return "router"
    if ports & set([22, 80, 443]):
        return "server"
    if ports & set([445, 3389]):
        return "workstation"
    return "unknown"


def suggest_check(ip, ports):
    """نوع الفحص المقترح، مبني على البورتات اللي لقيناها."""
    ports = set(ports)
    if 80 in ports:
        return {"kind": "http", "target": "http://%s" % ip, "port": 80}
    if 443 in ports:
        return {"kind": "http", "target": "https://%s" % ip, "port": 443}
    for port in (445, 3389, 22, 9100):
        if port in ports:
            return {"kind": "tcp", "target": ip, "port": port}
    return {"kind": "ping", "target": ip, "port": None}


def scan_host(ip):
    """بيفحص عنوان واحد: ping + البورتات. بيرجع dict أو None لو مش حي."""
    ok, ms, _err = check_ping(ip, DISCOVER_PING_TIMEOUT)
    alive = ok
    open_ports = []
    for port in DISCOVER_PORTS:
        is_open, port_alive = probe_port(ip, port)
        if is_open:
            open_ports.append(port)
        if port_alive:
            alive = True
    if not alive:
        return None
    return {"ip": ip, "ms": ms, "ports": open_ports}


def scan_subnet(net):
    """بيفحص كل عناوين الشبكة بالتوازي. بيرجع (rows, elapsed_seconds)."""
    started = time.time()
    ips = [str(ip) for ip in net.hosts()]
    found = []
    lock = threading.Lock()

    def work(ip):
        try:
            row = scan_host(ip)
        except Exception:
            row = None
        if row:
            with lock:
                found.append(row)

    if ips:
        workers = max(1, min(DISCOVER_WORKERS, len(ips)))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(work, ips))

    arp = arp_table()
    names = {}
    live_ips = [row["ip"] for row in found]
    if live_ips:
        dns_workers = max(1, min(DISCOVER_DNS_WORKERS, len(live_ips)))
        with concurrent.futures.ThreadPoolExecutor(max_workers=dns_workers) as pool:
            for ip, name in zip(live_ips, pool.map(reverse_dns, live_ips)):
                names[ip] = name

    rows = []
    for row in found:
        ip = row["ip"]
        rows.append(
            {
                "ip": ip,
                "mac": arp.get(ip),
                "hostname": names.get(ip),
                "ports": row["ports"],
                "kind": guess_kind(ip, row["ports"]),
                "ms": row["ms"],
                "check": suggest_check(ip, row["ports"]),
            }
        )
    rows.sort(key=lambda item: [int(part) for part in item["ip"].split(".")])
    return rows, round(time.time() - started, 1)


# --------------------------------------------------------------------------
# خطوط الإنترنت: SNMP v2c (من غير أي مكتبة خارجية) + مستقبل syslog
# --------------------------------------------------------------------------
IF_DESCR = "1.3.6.1.2.1.2.2.1.2"
IF_SPEED = "1.3.6.1.2.1.2.2.1.5"
IF_ADMIN = "1.3.6.1.2.1.2.2.1.7"
IF_OPER = "1.3.6.1.2.1.2.2.1.8"
IF_IN_OCTETS = "1.3.6.1.2.1.2.2.1.10"
IF_IN_ERRORS = "1.3.6.1.2.1.2.2.1.14"
IF_OUT_OCTETS = "1.3.6.1.2.1.2.2.1.16"
IF_OUT_ERRORS = "1.3.6.1.2.1.2.2.1.20"
IF_HC_IN = "1.3.6.1.2.1.31.1.1.1.6"      # ifHCInOctets (64-bit) — أدق من ifTable
IF_HC_OUT = "1.3.6.1.2.1.31.1.1.1.10"    # ifHCOutOctets (64-bit)
IF_NAME = "1.3.6.1.2.1.31.1.1.1.1"
IF_HIGH_SPEED = "1.3.6.1.2.1.31.1.1.1.15"
IF_ALIAS = "1.3.6.1.2.1.31.1.1.1.18"
SNMP_TIMEOUT = 1.5
SNMP_WALK_MAX = 200
AVG_PACKET_BYTES = 1200.0        # لتقدير نسبة الأخطاء من عدد البايتات
# v1.9.3: عدادات الواجهات (اللي بتغذي التنزيل/الرفع في الكارت) بتتقرا كل
# 5 ثواني. البينج وقراءة العناوين والمسارات بتفضل على فاصل snmp_interval.
WAN_FAST_POLL_S = 5.0


# ---- ترميز/فك ترميز BER (ASN.1) ----
def _ber_len(size):
    if size < 0x80:
        return bytes([size])
    body = b""
    while size:
        body = bytes([size & 0xFF]) + body
        size >>= 8
    return bytes([0x80 | len(body)]) + body


def _ber_tlv(tag, payload):
    return bytes([tag]) + _ber_len(len(payload)) + payload


def _ber_int(value):
    if value == 0:
        body = b"\x00"
    else:
        body = b""
        number = int(value)
        while number > 0:
            body = bytes([number & 0xFF]) + body
            number >>= 8
        if body[0] & 0x80:
            body = b"\x00" + body
    return _ber_tlv(0x02, body)


def _ber_octets(text):
    data = text.encode("utf-8") if isinstance(text, str) else text
    return _ber_tlv(0x04, data)


def _ber_oid(oid):
    parts = [int(part) for part in oid.split(".") if part != ""]
    out = bytes([40 * parts[0] + parts[1]])
    for part in parts[2:]:
        if part < 0x80:
            out += bytes([part])
            continue
        chunk = [part & 0x7F]
        part >>= 7
        while part:
            chunk.append((part & 0x7F) | 0x80)
            part >>= 7
        out += bytes(reversed(chunk))
    return _ber_tlv(0x06, out)


def _ber_read(buf, pos):
    """بيرجع (tag, value, next_pos)."""
    tag = buf[pos]
    pos += 1
    length = buf[pos]
    pos += 1
    if length & 0x80:
        count = length & 0x7F
        length = int.from_bytes(buf[pos:pos + count], "big")
        pos += count
    return tag, buf[pos:pos + length], pos + length


def _ber_decode_int(raw):
    if not raw:
        return 0
    return int.from_bytes(raw, "big", signed=True)


def _ber_decode_oid(raw):
    if not raw:
        return ""
    first = raw[0]
    parts = [first // 40, first % 40]
    number = 0
    for byte in raw[1:]:
        number = (number << 7) | (byte & 0x7F)
        if not byte & 0x80:
            parts.append(number)
            number = 0
    return ".".join(str(part) for part in parts)


def _decode_value(tag, raw):
    if tag == 0x02:
        return _ber_decode_int(raw)
    if tag == 0x04:
        return raw.decode("utf-8", "replace")
    if tag == 0x05:
        return None
    if tag == 0x06:
        return _ber_decode_oid(raw)
    if tag == 0x40:
        return ".".join(str(byte) for byte in raw)
    if tag in (0x41, 0x42, 0x43, 0x46):
        return int.from_bytes(raw, "big") if raw else 0
    if tag in (0x80, 0x81, 0x82):
        return None
    return raw.hex()


def _snmp_build(community, pdu_tag, req_id, oids):
    varbinds = b"".join(
        _ber_tlv(0x30, _ber_oid(oid) + _ber_tlv(0x05, b"")) for oid in oids
    )
    pdu = _ber_tlv(
        pdu_tag,
        _ber_int(req_id) + _ber_int(0) + _ber_int(0) + _ber_tlv(0x30, varbinds),
    )
    return _ber_tlv(0x30, _ber_int(1) + _ber_octets(community) + pdu)


def _parse_snmp_response(data):
    """(pdu_tag, error_status, [(oid, tag, value)])."""
    _tag, body, _pos = _ber_read(data, 0)
    pos = 0
    _t, _version, pos = _ber_read(body, pos)
    _t, _community, pos = _ber_read(body, pos)
    pdu_tag, pdu, pos = _ber_read(body, pos)
    inner = 0
    _t, _req, inner = _ber_read(pdu, inner)
    _t, err_status, inner = _ber_read(pdu, inner)
    _t, _err_index, inner = _ber_read(pdu, inner)
    _t, varbinds_raw, inner = _ber_read(pdu, inner)
    cursor = 0
    result = []
    while cursor < len(varbinds_raw):
        _t, varbind, cursor = _ber_read(varbinds_raw, cursor)
        inner2 = 0
        _t, oid_raw, inner2 = _ber_read(varbind, inner2)
        val_tag, val_raw, inner2 = _ber_read(varbind, inner2)
        result.append((_ber_decode_oid(oid_raw), val_tag, _decode_value(val_tag, val_raw)))
    return pdu_tag, _ber_decode_int(err_status), result


def snmp_request(host, community, oids, pdu_tag=0xA0, port=161, timeout=SNMP_TIMEOUT):
    """بيرجع (varbinds, error)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.settimeout(timeout)
        req_id = secrets.randbelow(2 ** 31)
        sock.sendto(_snmp_build(community, pdu_tag, req_id, oids), (host, port))
        data, _addr = sock.recvfrom(65535)
    except socket.timeout:
        return None, t("مفيش رد من الجهاز على SNMP (timeout) — اتأكد من العنوان والـ community")
    except OSError as exc:
        return None, t("مش قادر أوصل بالـSNMP: %s") % exc
    finally:
        try:
            sock.close()
        except OSError:
            pass
    try:
        _pdu, err_status, varbinds = _parse_snmp_response(data)
    except Exception as exc:  # رد مش مفهوم مايكسرش الأداة
        return None, t("رد SNMP مش مفهوم: %s") % exc
    if err_status:
        return None, t("الجهاز رفض طلب SNMP (error-status %d)") % err_status
    return varbinds, None


def snmp_walk(host, community, base, port=161, timeout=SNMP_TIMEOUT, max_rows=SNMP_WALK_MAX):
    """GETNEXT لحد آخر الجدول. بيرجع ([(oid, tag, value)], error)."""
    rows = []
    current = base
    while len(rows) < max_rows:
        varbinds, error = snmp_request(host, community, [current], 0xA1, port, timeout)
        if error:
            return rows, error
        if not varbinds:
            break
        oid, tag, value = varbinds[0]
        if not (oid == base or oid.startswith(base + ".")):
            break
        if value is None:
            break
        rows.append((oid, tag, value))
        current = oid
    return rows, None


def snmp_number(value):
    """بيرجع رقم صحيح من قيمة SNMP، أو None لو القيمة مش رقم (No Such Instance ...)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, bytes):
        return int.from_bytes(value, "big") if value else None
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


IP_ADENT_ADDR = "1.3.6.1.2.1.4.20.1.1"
IP_ADENT_IFINDEX = "1.3.6.1.2.1.4.20.1.2"
IP_ADENT_NETMASK = "1.3.6.1.2.1.4.20.1.3"
IP_ADDRESS_IFINDEX = "1.3.6.1.2.1.4.34.1.3"

# جدول التوجيه: منه بنعرف جيت واي كل واجهة بدل ما نخمّن .1
IP_CIDR_ROUTE_DEST = "1.3.6.1.2.1.4.24.4.1.1"
IP_CIDR_ROUTE_NEXTHOP = "1.3.6.1.2.1.4.24.4.1.4"
IP_CIDR_ROUTE_IFINDEX = "1.3.6.1.2.1.4.24.4.1.6"
IP_ROUTE_DEST = "1.3.6.1.2.1.4.21.1.1"
IP_ROUTE_IFINDEX = "1.3.6.1.2.1.4.21.1.2"
IP_ROUTE_NEXTHOP = "1.3.6.1.2.1.4.21.1.7"

# أسماء البورتات الفيزيائية على السوفوس: Port1, PortA1, Port4.4 ...
PHYSICAL_IFACE_RE = re.compile(r"^port[a-z]?\d+", re.I)

# الواجهات الداخلية اللي مالهاش لازمة في القائمة (loopback وأنفاق وdummy).
INTERNAL_IFACE_RE = re.compile(
    r"^(lo|lo0|dummy\d*|ipsec\d*|sit\d*|ip6tnl\d*|ip6gre\d*|gre\d*|gretap\d*|"
    r"erspan\d*|tunl\d*|vti\d*|xfrm\d*|ifb\d*|nlmon\d*|ip6_vti\d*)$", re.I)


def _mask_prefix(mask):
    """عدد بتات الشبكة من الـnetmask (255.255.255.248 → 29)."""
    try:
        parts = [int(part) for part in str(mask).split(".")]
    except (TypeError, ValueError):
        return None
    if len(parts) != 4:
        return None
    bits = 0
    for part in parts:
        bits += bin(part & 0xFF).count("1")
    return bits


def _addr_from_suffix(suffix):
    """ipAddressTable بتحط نوع العنوان قبل العنوان (1.192.0.2.10 → 192.0.2.10)."""
    parts = str(suffix or "").split(".")
    if len(parts) == 5 and parts[0] in ("1", "2"):
        parts = parts[1:]
    return ".".join(parts)


def snmp_interface_ips(host, community, port=161):
    """عناوين الـIP لكل واجهة.

    بيرجع (dict {ifindex: [{"ip", "prefix"}]}, source). المصدر واحد من
    "ipAddrTable" أو "ipAddressTable" أو "none" — الواجهة بتعرض المصدر ده عشان
    المستخدم يتأكد إن الجدول متاح على جهازه.
    """
    out = {}
    rows, error = snmp_walk(host, community, IP_ADENT_ADDR, port)
    if not error and rows:
        for oid, _tag, value in rows:
            suffix = oid[len(IP_ADENT_ADDR) + 1:] if oid.startswith(IP_ADENT_ADDR + ".") else ""
            addr = str(value or "").strip() or suffix
            if not suffix or not addr:
                continue
            binds, bind_error = snmp_request(
                host, community,
                [IP_ADENT_IFINDEX + "." + suffix, IP_ADENT_NETMASK + "." + suffix], 0xA0, port)
            if bind_error:
                continue
            values = {oid_: val for oid_, _t, val in binds}
            try:
                index = int(values.get(IP_ADENT_IFINDEX + "." + suffix) or 0)
            except (TypeError, ValueError):
                index = 0
            if not index:
                continue
            out.setdefault(index, []).append(
                {"ip": addr, "prefix": _mask_prefix(values.get(IP_ADENT_NETMASK + "." + suffix))})
        if out:
            return out, "ipAddrTable"
    rows, error = snmp_walk(host, community, IP_ADDRESS_IFINDEX, port)
    if not error and rows:
        for oid, _tag, value in rows:
            suffix = oid[len(IP_ADDRESS_IFINDEX) + 1:] if oid.startswith(IP_ADDRESS_IFINDEX + ".") else ""
            try:
                index = int(value or 0)
            except (TypeError, ValueError):
                continue
            addr = _addr_from_suffix(suffix)
            if not index or not addr:
                continue
            out.setdefault(index, []).append({"ip": addr, "prefix": None})
        if out:
            return out, "ipAddressTable"
    return {}, "none"


# v1.9.4: جيت وي كل خط من جدول الـARP (ipNetToMediaTable). جداول التوجيه على
# السوفوس بترجّع الشبكات المتصلة بس بـnext hop 0.0.0.0، فمفيش مسار افتراضي
# يتقرا منها. الـARP هو اللي بيقول مين الجيران على كل بورت.
IP_NET_TO_MEDIA_ADDR = "1.3.6.1.2.1.4.22.1.3"
ARP_WALK_MAX = 600


def ip_to_int(value):
    """رقم IPv4 كعدد صحيح، أو None لو النص مش عنوان."""
    parts = str(value or "").strip().split(".")
    if len(parts) != 4:
        return None
    try:
        numbers = [int(part) for part in parts]
    except (TypeError, ValueError):
        return None
    if any(number < 0 or number > 255 for number in numbers):
        return None
    return (numbers[0] << 24) | (numbers[1] << 16) | (numbers[2] << 8) | numbers[3]


# v1.9.16: الآي بي العام للخط — من العناوين اللي SNMP قراها للواجهة أصلاً.
PRIVATE_IPV4_NETS = (
    ("10.0.0.0", 8),
    ("172.16.0.0", 12),
    ("192.168.0.0", 16),
    ("100.64.0.0", 10),      # CGNAT — مش عنوان عام
    ("169.254.0.0", 16),     # link-local
    ("127.0.0.0", 8),        # loopback
    ("0.0.0.0", 8),
    ("224.0.0.0", 3),        # multicast + محجوز
)


# v1.9.20: الآي بي العام بيتأكد من خدمة خارجية. عنوان واجهة الخط مش دليل:
# عنوان المزود الداخلي (زي 192.172.x) بيعدّي من is_public_ipv4، وكان بيتعرض
# على إنه «الآي بي العام» وهو مش عنوان الإنترنت.
PUBLIC_IP_URL = "https://api.ipify.org"
PUBLIC_IP_REFRESH = 300          # كل 5 دقايق نحاول نتأكد
PUBLIC_IP_TTL = 24 * 3600        # العنوان المتأكد منه بيتعرض لحد 24 ساعة


def confirm_public_ip(url=None, timeout=5.0):
    """بيرجع (ip, error). الآي بي العام اللي الإنترنت نفسه بيشوفه.

    مصدر واحد بس: رد الخدمة الخارجية. أي رد مش IPv4 عام بيترفض، وأي فشل
    بيرجع عنوان فاضي — البرنامج مبيخمّنش ومبياخدش عنوان من جدول الواجهات.
    """
    target = str(url or PUBLIC_IP_URL)
    try:
        request = urllib.request.Request(
            target, headers={"User-Agent": "LanMonitoring/%s" % APP_VERSION})
        with urllib.request.urlopen(request, timeout=timeout, context=ssl_context()) as response:
            text = response.read(200).decode("utf-8", "replace").strip()
    except Exception as exc:
        return "", "%s" % exc
    if not is_public_ipv4(text):
        return "", "not a public IPv4: %s" % text[:40]
    return text, ""


def is_public_ipv4(value):
    """عنوان IPv4 عام (مش داخلي ولا link-local ولا CGNAT)؟"""
    number = ip_to_int(value)
    if number is None:
        return False
    for base, bits in PRIVATE_IPV4_NETS:
        start = ip_to_int(base)
        mask = ((0xFFFFFFFF << (32 - bits)) & 0xFFFFFFFF) if bits else 0
        if (number & mask) == (start & mask):
            return False
    return True


def local_ipv4_all():
    """كل عناوين الجهاز اللي البرنامج شغال عليه — بنستثنيها من جيران الـARP.

    الجهاز ممكن يكون عليه أكتر من عنوان (كارت تاني، أو عنوان على نفس الكارت)،
    والـARP على الفايروول بيشوف كل واحد منهم على الواجهة اللي هو عليها. عشان
    كده بنجمع من أكتر من مصدر: اسم الجهاز (بيرجّع كل العناوين على ويندوز)،
    والـFQDN، وعنوان المصدر اللي بيتحسب لكل وجهة.
    """
    found = set()
    for name in (socket.gethostname(), socket.getfqdn()):
        try:
            for info in socket.getaddrinfo(name, None, socket.AF_INET):
                ip = info[4][0]
                if ip and not ip.startswith("127."):
                    found.add(ip)
        except OSError:
            pass
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if ip and not ip.startswith("127."):
                found.add(ip)
    except OSError:
        pass
    for probe in ("8.8.8.8", "1.1.1.1", "192.168.1.1", "192.168.60.10", "10.0.0.1"):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.settimeout(0.4)
            sock.connect((probe, 53))
            ip = sock.getsockname()[0]
        except OSError:
            ip = ""
        finally:
            try:
                sock.close()
            except OSError:
                pass
        if ip and not ip.startswith("127."):
            found.add(ip)
    return found


def snmp_arp_neighbours(host, community, port=161):
    """جيران كل واجهة من ipNetToMediaTable: (dict {ifindex: [ip, ...]}, error).

    الفهرس في الجدول ده هو رقم الواجهة وبعده عنوان IP، فبنقراه من الـOID نفسه.
    """
    rows, error = snmp_walk(host, community, IP_NET_TO_MEDIA_ADDR, port, max_rows=ARP_WALK_MAX)
    if error:
        return {}, error
    found = {}
    for oid, _tag, value in rows:
        suffix = oid[len(IP_NET_TO_MEDIA_ADDR) + 1:] if oid.startswith(IP_NET_TO_MEDIA_ADDR + ".") else ""
        parts = suffix.split(".")
        if len(parts) < 5:
            continue
        try:
            index = int(parts[0])
        except (TypeError, ValueError):
            continue
        ip = ".".join(parts[1:5])
        if ip_to_int(ip) is None:
            ip = str(value or "").strip()
        if not index or ip_to_int(ip) is None:
            continue
        found.setdefault(index, [])
        if ip not in found[index]:
            found[index].append(ip)
    return found, None


def pick_wan_gateway(candidates, own_ips, own_nets, exclude_ips):
    """يختار جيت وي البورت من جيران الـARP: {"ip", "rule", "candidates"}.

    القاعدة بالترتيب:
    1. بنشيل عنوان الفايروول نفسه (من ipAddrTable) وعناوين جهاز المراقبة.
    2. لو فيه جار جوه شبكة البورت نفسه (من عنوان البورت والـnetmask) بناخده.
    3. لو لسه أكتر من واحد، بناخد الأصغر رقميًا وقاعدة الاختيار بتبقى "lowest"
       عشان الكارت يقول إن ده اختيار من أكتر من جار.
    4. لو مفيش ولا واحد، بيرجع فاضي — مفيش تخمين.
    """
    excluded = set()
    for ip in list(own_ips or []) + list(exclude_ips or []):
        text = str(ip or "").strip()
        if text:
            excluded.add(text)
    rest = []
    for ip in candidates or []:
        text = str(ip or "").strip()
        if not text or text in excluded or text in rest:
            continue
        rest.append(text)
    picked = {"ip": "", "rule": "none", "candidates": rest}
    if not rest:
        return picked
    if len(rest) == 1:
        picked["ip"] = rest[0]
        picked["rule"] = "only"
        return picked
    inside = []
    for ip in rest:
        number = ip_to_int(ip)
        if number is None:
            continue
        for net, mask in (own_nets or []):
            if (number & mask) == (net & mask):
                inside.append(ip)
                break
    if len(inside) == 1:
        picked["ip"] = inside[0]
        picked["rule"] = "subnet"
        return picked
    pool = inside or rest
    picked["ip"] = sorted(pool, key=lambda ip: ip_to_int(ip) or 0)[0]
    picked["rule"] = "lowest"
    return picked


def snmp_default_gateways(host, community, port=161):
    """جيت واي كل واجهة من المسار الافتراضي في جدول التوجيه.

    بيدوّر على المسار 0.0.0.0/0 في ipCidrRouteTable الأول (الجدول الحديث)،
    وبعدين ipRouteTable (القديم). بيرجع (dict {ifindex: next_hop}, source)
    وsource واحد من "ipCidrRouteTable" أو "ipRouteTable" أو "none".

    لو الفايروول مرجّعش أي مسار افتراضي، بيرجع فاضي — والواجهة بتستخدم
    حساب .1 من عنوان البورت في الحالة دي.
    """
    def _collect(dest_base, hop_base, if_base):
        found = {}
        rows, error = snmp_walk(host, community, dest_base, port)
        if error or not rows:
            return found
        for oid, _tag, value in rows:
            if str(value or "").strip() != "0.0.0.0":
                continue
            suffix = oid[len(dest_base) + 1:] if oid.startswith(dest_base + ".") else ""
            if not suffix:
                continue
            binds, bind_error = snmp_request(
                host, community, [hop_base + "." + suffix, if_base + "." + suffix], 0xA0, port)
            if bind_error:
                continue
            values = {oid_: val for oid_, _t, val in binds}
            try:
                index = int(values.get(if_base + "." + suffix) or 0)
            except (TypeError, ValueError):
                index = 0
            hop = str(values.get(hop_base + "." + suffix) or "").strip()
            if index and hop and hop not in ("0.0.0.0", ""):
                found.setdefault(index, hop)
        return found

    for source, bases in (("ipCidrRouteTable", (IP_CIDR_ROUTE_DEST, IP_CIDR_ROUTE_NEXTHOP, IP_CIDR_ROUTE_IFINDEX)),
                          ("ipRouteTable", (IP_ROUTE_DEST, IP_ROUTE_NEXTHOP, IP_ROUTE_IFINDEX))):
        found = _collect(*bases)
        if found:
            return found, source
    return {}, "none"


def is_physical_iface(item):
    """بورت فيزيائي على السوفوس: اسمه Port1..PortN أو PortA1 أو Port4.4.

    v1.7.7: القاعدة بقت قائمة مسموحة، مش قائمة مستبعدة. السوفوس عنده واجهات
    داخلية كتير بأسماء مختلفة (host0, host1, dfq, crypto_0, vfp_xfrmveth0, spq)
    وأي قائمة استبعاد هتفضل ناقصة. اللي بيتعرض هو البورتات بس.
    """
    for key in ("descr", "name"):
        value = str(item.get(key) or "").strip()
        if PHYSICAL_IFACE_RE.match(value):
            return True
    return False


def is_internal_iface(item):
    """واجهة داخلية معروفة (loopback أو نفق أو dummy) — للاستخدام كخطة بديلة."""
    names = " ".join(str(item.get(key) or "") for key in ("descr", "name", "alias")).strip()
    if not names:
        return False
    for token in names.replace(":", " ").split():
        if INTERNAL_IFACE_RE.match(token):
            return True
    return False


def snmp_interfaces(cfg, with_addresses=True):
    """بيرجع (list of interfaces, error) من جدول ifTable.

    v1.9.3: with_addresses=False بيتخطى جدولي العناوين والمسارات — القراءة
    السريعة للعدادات مش محتاجة لهم، وبيوفروا وقت وشغل على الفايروول.
    """
    host = cfg.get("host") or ""
    community = cfg.get("community") or ""
    port = int(cfg.get("port") or 161)
    rows, error = snmp_walk(host, community, IF_DESCR, port)
    if error:
        return None, error
    if not rows:
        return None, t("الجهاز رجع جدول واجهات فاضي — اتأكد من الـ community")
    descr = {}
    order = []
    for oid, _tag, value in rows:
        index = oid.rsplit(".", 1)[-1]
        descr[index] = value
        order.append(index)

    result = []
    for index in order:
        wanted = [
            IF_OPER + "." + index,
            IF_ADMIN + "." + index,
            IF_NAME + "." + index,
            IF_ALIAS + "." + index,
            IF_HIGH_SPEED + "." + index,
            IF_SPEED + "." + index,
        ]
        varbinds, gerror = snmp_request(host, community, wanted, 0xA0, port)
        if gerror:
            return None, gerror
        values = {oid: value for oid, _tag, value in varbinds}
        # العدادات في طلب منفصل: لو الفايروول مش بيرجعها، الحالة والسرعة تفضل شغالة
        in_octets = out_octets = None
        hc_wanted = [IF_HC_IN + "." + index, IF_HC_OUT + "." + index]
        hc_binds, hc_error = snmp_request(host, community, hc_wanted, 0xA0, port)
        if not hc_error:
            hc_values = {oid: value for oid, _tag, value in hc_binds}
            in_octets = snmp_number(hc_values.get(IF_HC_IN + "." + index))
            out_octets = snmp_number(hc_values.get(IF_HC_OUT + "." + index))
        if in_octets is None or out_octets is None:
            low_wanted = [IF_IN_OCTETS + "." + index, IF_OUT_OCTETS + "." + index]
            low_binds, low_error = snmp_request(host, community, low_wanted, 0xA0, port)
            if not low_error:
                low_values = {oid: value for oid, _tag, value in low_binds}
                if in_octets is None:
                    in_octets = snmp_number(low_values.get(IF_IN_OCTETS + "." + index))
                if out_octets is None:
                    out_octets = snmp_number(low_values.get(IF_OUT_OCTETS + "." + index))
        err_binds, err_error = snmp_request(
            host, community,
            [IF_IN_ERRORS + "." + index, IF_OUT_ERRORS + "." + index], 0xA0, port)
        in_errors = out_errors = None
        if not err_error:
            err_values = {oid: value for oid, _tag, value in err_binds}
            in_errors = snmp_number(err_values.get(IF_IN_ERRORS + "." + index))
            out_errors = snmp_number(err_values.get(IF_OUT_ERRORS + "." + index))
        oper_code = values.get(IF_OPER + "." + index)
        high_speed = values.get(IF_HIGH_SPEED + "." + index) or 0
        speed_mbps = int(high_speed) if high_speed else None
        if not speed_mbps:
            raw_speed = values.get(IF_SPEED + "." + index) or 0
            try:
                speed_mbps = int(int(raw_speed) // 1000000) or None
            except (TypeError, ValueError):
                speed_mbps = None
        if oper_code == 1:
            oper = "up"
        elif oper_code is None:
            oper = "unknown"
        else:
            oper = "down"
        result.append(
            {
                "ifindex": int(index),
                "descr": str(descr.get(index) or ""),
                "name": str(values.get(IF_NAME + "." + index) or ""),
                "alias": str(values.get(IF_ALIAS + "." + index) or ""),
                "oper": oper,
                "oper_code": oper_code,
                "speed_mbps": speed_mbps,
                "in_octets": in_octets,
                "out_octets": out_octets,
                "in_errors": in_errors,
                "out_errors": out_errors,
                "counters": "64" if (in_octets is not None and out_octets is not None
                                     and not hc_error) else ("32" if in_octets is not None else "none"),
            }
        )
    result.sort(key=lambda item: item["ifindex"])
    if with_addresses:
        addresses, ip_source = snmp_interface_ips(host, community, port)
        # v1.9.4: جيت وي البورت من جدول الـARP، مش من جداول التوجيه (اللي
        # بترجّع الشبكات المتصلة بس من غير مسار افتراضي على السوفوس).
        neighbours, arp_error = snmp_arp_neighbours(host, community, port)
        gateway_source = "none" if arp_error else "ipNetToMediaTable"
    else:
        addresses, ip_source = {}, "skipped"
        neighbours, gateway_source = {}, "skipped"
    firewall_ips = {entry.get("ip") for entries in addresses.values()
                    for entry in entries if entry.get("ip")}
    monitor_ips = local_ipv4_all() if with_addresses else set()
    # لو الجهاز مش مسمّي بورتاته Port1..PortN خالص، بنرجع لاستبعاد الداخلي
    # المعروف بدل ما القايمة تطلع فاضية.
    has_ports = any(is_physical_iface(item) for item in result)
    for item in result:
        item["ips"] = addresses.get(item["ifindex"], [])
        item["ip_source"] = ip_source
        own = [entry.get("ip") for entry in item["ips"] if entry.get("ip")]
        nets = []
        for entry in item["ips"]:
            number = ip_to_int(entry.get("ip"))
            prefix = entry.get("prefix")
            if number is None or prefix is None:
                continue
            mask = (0xFFFFFFFF << (32 - int(prefix))) & 0xFFFFFFFF if int(prefix) else 0
            nets.append((number, mask))
        pick = pick_wan_gateway(neighbours.get(item["ifindex"], []), own, nets,
                                set(firewall_ips) | set(monitor_ips))
        item["gateway"] = pick["ip"]
        item["gateway_rule"] = pick["rule"]
        item["gateway_candidates"] = pick["candidates"]
        item["gateway_source"] = gateway_source
        item["physical"] = is_physical_iface(item) if has_ports else not is_internal_iface(item)
    return result, None


# ---- تحليل رسائل syslog بتاعة Sophos ----
SYSLOG_KV_RE = re.compile(r'([A-Za-z_][A-Za-z0-9_]*)=("([^"]*)"|([^\s]+))')
SYSLOG_QUOTED_RE = re.compile(r"'([^']+)'|\"([^\"]+)\"")
WAN_DOWN_RE = re.compile(r"\b(down|failover|failed|disconnected|offline|unavailable|is down)\b", re.I)
WAN_UP_RE = re.compile(r"\b(up|restored|reconnected|online|is up|back|active|failback)\b", re.I)
GATEWAY_RE = re.compile(r"\bgateway\b|failover|failback", re.I)


SNMP_ERROR_HINTS = {
    "timeout": "مفيش رد من الفايروول على SNMP. اتأكد من العنوان، وإن SNMP v2c مفعّل، "
               "وإن الجهاز اللي شغال عليه الأداة مسموح له في الفايروول. "
               "ولو الـ community غلط، السوفوس بيرمي الطلب من غير رد — فده احتمال قوي كمان.",
    "unreachable": "مش قادر أبعت للفايروول أصلاً — العنوان غلط أو الجهاز مش على نفس الشبكة.",
    "refused": "الفايروول رد ورفض الطلب — غالبًا الـ community غلط، أو SNMP متقفل على الواجهة دي.",
    "empty": "الفايروول رد بجدول واجهات فاضي — اتأكد إن SNMP v2c مفعّل والـ community صح.",
    "bad_reply": "الرد مش مفهوم — ممكن الفايروول شغال SNMP v3 مش v2c.",
    "unknown": "القراءة فشلت. جرّب تتأكد من العنوان والـ community وإن SNMP v2c شغال.",
}


# ---- v1.8.3: حالة الخط من ناحية السوفوس ----
# رسالة السوفوس (gateway_log_fmt) فيها gatewayname و message بس — مفيش IP ومفيش
# رقم إنترفيس. الاسم نفسه بيقول البورت لو شايله، زي DHCP_Port2_GW.
SOPHOS_PORT_RE = re.compile(r"(?:^|[^A-Za-z])port[\s_\-]*(\d{1,2})(?:[^0-9]|$)", re.I)

# الحالات الخمس اللي الكارت بيعرضها، بالترتيب اللي المستخدم طلبه.
SOPHOS_LOCAL_FAULT = "local_fault"
SOPHOS_LOCAL_NO_ROUTER = "local_no_router"
SOPHOS_INTERNET_FAULT = "internet_fault"
SOPHOS_UP = "up"
SOPHOS_NO_MESSAGES = "no_messages"
SOPHOS_CANNOT_TELL = "cannot_tell"
SOPHOS_STATES = (SOPHOS_LOCAL_FAULT, SOPHOS_LOCAL_NO_ROUTER, SOPHOS_INTERNET_FAULT,
                 SOPHOS_UP, SOPHOS_NO_MESSAGES, SOPHOS_CANNOT_TELL)


def sophos_port_from_name(name):
    """رقم البورت من اسم الجيت وي (DHCP_Port2_GW → 2)، أو None لو مش باين."""
    text = str(name or "")
    match = SOPHOS_PORT_RE.search(text)
    if not match:
        return None
    try:
        port = int(match.group(1))
    except (TypeError, ValueError):
        return None
    return port if 1 <= port <= 64 else None


# ---- v1.9.14: مطابقة تلقائية بين رسالة السوفوس والخط ----
# مفيش خانة كلمات مفتاحية خلاص. الرسالة بتتربط بالخط من اللي البرنامج عارفه
# أصلاً: اسم الجيت وي اللي في الرسالة، والعنوان اللي في الرسالة، ورقم البورت.
FAILOVER_MARKERS = ("failover to", "failed over to", "switched to",
                    "switch to", "failback to", "fail back to")
IPV4_TEXT_RE = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
PORT_TEXT_RE = re.compile(r"(?:^|[^A-Za-z])(?:port|ifindex|if_index)[\s_\-=:#]*(\d{1,3})(?![0-9])",
                          re.I)

SOPHOS_MATCH_NAME = "name"
SOPHOS_MATCH_IP = "ip"
SOPHOS_MATCH_PORT = "port"
SOPHOS_MATCH_NONE = "none"
SOPHOS_MATCH_AMBIGUOUS = "ambiguous"


def after_failover(lowered, pos):
    """الكلمة اللي بعد «failover to» هي الخط اللي اتحوّل عليه، مش اللي وقع."""
    head = (lowered or "")[max(0, pos - 20):pos]
    return any(tag in head for tag in FAILOVER_MARKERS)


SOPHOS_NAME_MAX = 40


def sophos_name_clean(value):
    """v1.9.21: اسم جيت وي نظيف، أو "" لو القيمة مش اسم.

    قايمة اقتراحات اسم الخط كانت بتطلع بقايا نص خام زي
    «timestamp=1797364122 con_name=» لأن التقاط الاسم بيقرا أي حاجة بين
    علامتي تنصيص. أي قيمة فيها «=» أو قويس أو طويلة أو مفيهاش حرف بتترفض.
    """
    text = str(value or "").strip()
    while len(text) >= 2 and text[0] in "\"' " and text[-1] in "\"' ":
        text = text[1:-1].strip()
    if not text or len(text) > SOPHOS_NAME_MAX:
        return ""
    if any(ch in text for ch in "=\"'\n\r\t<>"):
        return ""
    if not re.search(r"[A-Za-z\u0600-\u06FF]", text):
        return ""
    if re.search(r"\b(timestamp|con_name|log_id|log_type|log_component|log_subtype|"
                 r"src_ip|dst_ip|src_port|dst_port|user_name)\b", text, re.I):
        return ""
    return " ".join(text.split())


def sophos_message_names(parsed, text):
    """أسماء الجيت واي اللي في الرسالة بترتيب ظهورها، واللي بعد failover to بيتشال."""
    parsed = parsed or {}
    lowered = (text or "").lower()
    raw = []
    primary = str((parsed.get("fields") or {}).get("gatewayname") or "").strip()
    if primary:
        raw.append(primary)
    for item in (parsed.get("names") or []):
        value = str(item or "").strip()
        if value:
            raw.append(value)
    picked = []
    seen = set()
    for raw_name in raw:
        name = sophos_name_clean(raw_name)
        if not name:
            continue
        key = name.lower()
        if not key or key in seen:
            continue
        seen.add(key)
        pos = lowered.find(key)
        if pos >= 0 and after_failover(lowered, pos):
            continue
        picked.append(name)
    return picked


def sophos_message_ips(text):
    """عناوين IPv4 اللي في الرسالة، واللي بعد failover to بيتشال."""
    lowered = (text or "").lower()
    out = []
    for match in IPV4_TEXT_RE.finditer(text or ""):
        if after_failover(lowered, match.start()):
            continue
        value = match.group(0)
        if value not in out:
            out.append(value)
    return out


def sophos_message_ports(parsed, text):
    """أرقام البورت/الواجهة اللي في الرسالة: من الاسم (DHCP_Port2_GW) أو من نصها."""
    out = []
    for name in sophos_message_names(parsed, text):
        port = sophos_port_from_name(name)
        if port and port not in out:
            out.append(port)
    lowered = (text or "").lower()
    for match in PORT_TEXT_RE.finditer(text or ""):
        if after_failover(lowered, match.start()):
            continue
        try:
            port = int(match.group(1))
        except (TypeError, ValueError):
            continue
        if 1 <= port <= 64 and port not in out:
            out.append(port)
    return out


def sophos_default_line_name(alias, gateway_name, ifindex, descr="", ifname=""):
    """v1.8.4: الاسم المؤقت للخط — PortN لحد ما السوفوس يقول اسم الجيت وي.

    المستخدم بيختار البورت بس، والبرنامج بيكتب الاسم لوحده: مؤقتًا PortN،
    وأول ما رسالة Gateway توصل للبورت ده الاسم بيتغيّر لاسم الجيت وي مرة
    واحدة. (الـalias واسم الجيت وي المتلقط بيتبعتوا للواجهة كمعلومة بس.)
    """
    # v1.8.6: الاسم المؤقت اسم البورت نفسه (Port4 / Port4.4) زي ما الجهاز بيسميه.
    # «Port» + ifIndex كان بيطلع اسم غلط (Port9 لبورت اسمه Port4).
    port = str(descr or "").strip() or str(ifname or "").strip()
    if not port:
        port = "Port%d" % int(ifindex or 0)
    return port[:60], "auto"


def sophos_port_fields(ip, prefix, gateway, speed, alias, oper, name_hint,
                       ip_source="none", gateway_source="none"):
    """v1.8.4: لكل خانة في إضافة الخط: القيمة، وهل هي مقروءة ولا مستنتجة ولا مفيش.

    المقروء من الجهاز نفسه بيتقال «من SNMP» من غير أي شك. جيت وي البورت جاي من
    جدول التوجيه، فهو مستنتج. وأي خانة ملهاش بيانات بتقول «مفيش» بالاسم.
    """
    ip_text = (ip + ("/" + str(prefix) if prefix is not None else "")) if ip else ""
    return {
        "ip": {"value": ip_text, "state": "read" if ip else "missing",
               "source": "snmp", "table": ip_source},
        "gateway": {"value": gateway or "", "state": "inferred" if gateway else "missing",
                    "source": "snmp", "table": gateway_source},
        "speed_mbps": {"value": ("%s Mbps" % speed) if speed else "",
                       "state": "read" if speed else "missing", "source": "snmp"},
        "alias": {"value": alias or "", "state": "read" if alias else "missing", "source": "snmp"},
        "oper": {"value": oper or "", "state": "read" if oper else "missing", "source": "snmp"},
        "sophos_name": {"value": name_hint or "",
                        "state": "read" if name_hint else "missing", "source": "sophos"},
    }


# ---- v1.9.23: استهلاك الأجهزة من سطور Firewall traffic ----
TRAFFIC_FLUSH_SECONDS = 30          # أقرب وقت بين كتابتين على الديسك
TRAFFIC_MAX_DEVICES_PER_HOUR = 500  # حد أجهزة في الساعة الواحدة
TRAFFIC_DEFAULT_RETENTION = 90      # يوم
TRAFFIC_DEFAULT_MAX_ROWS = 200000   # صف (ساعة × جهاز)
TRAFFIC_LIVE_WINDOW = 60            # recent syslog arrival buckets, one per second


def _traffic_number(fields, names):
    """أول قيمة رقمية من الأسماء دي، أو None."""
    for name in names:
        if name not in fields:
            continue
        raw = str(fields.get(name) or "").strip()
        if not raw:
            continue
        try:
            return max(0, int(float(raw)))
        except (TypeError, ValueError):
            continue
    return None


def parse_sophos_traffic(parsed):
    """(src_ip, src_mac, up_bytes, down_bytes, out_interface) من سطر Firewall traffic.

    السوفوس بيبعت سطر لكل اتصال فيه src_ip و src_mac والبايتات والواجهة الخارجة.
    الاتجاه: sent_bytes = اللي الجهاز بعته (رفع)، recv_bytes = اللي استقبله (تنزيل).
    """
    fields = (parsed or {}).get("fields") or {}
    component = str(fields.get("log_component") or "").strip().lower()
    subtype = str(fields.get("log_subtype") or "").strip().lower()
    if "firewall" not in component and "firewall" not in subtype:
        return None
    src_ip = str(fields.get("src_ip") or fields.get("srcip") or "").strip()
    if not src_ip or ip_to_int(src_ip) is None:
        return None
    up = _traffic_number(fields, ("sent_bytes", "bytes_sent", "sentbyte"))
    down = _traffic_number(fields, ("recv_bytes", "bytes_recv", "recvbyte"))
    if up is None and down is None:
        return None
    mac = str(fields.get("src_mac") or fields.get("srcmac") or "").strip().lower()
    iface = str(fields.get("out_interface") or fields.get("out_interface_name") or "").strip()
    return src_ip, mac, int(up or 0), int(down or 0), iface


def sophos_traffic_gateway(parsed):
    """(out_interface, gateway name) من سطر لوج ترافيك، أو None.

    v1.9.3: سطور Firewall rules في السوفوس بتحمل اسم الجيت وي اللي الترافيك
    خرج منه، ومعاها اسم البورت الخارجي. دي بنستخدمها نتعلم اسم الجيت وي لكل
    خط من غير ما المستخدم يكتبه.
    """
    fields = (parsed or {}).get("fields") or {}
    out_iface = str(fields.get("out_interface") or "").strip()
    if not out_iface:
        return None
    name = ""
    for key in ("gw_name", "gatewayname", "gateway_name", "gateway"):
        value = str(fields.get(key) or "").strip()
        if value:
            name = value
            break
    if not name:
        for key, value in fields.items():
            if "gw" in key and "name" in key:
                name = str(value or "").strip()
                if name:
                    break
    if not name:
        return None
    return out_iface, name


def wan_display_name(line):
    """v1.9.3: الاسم اللي بيتعرض — الاسم الشخصي اللي المستخدم كتبه، وإلا اسم البورت.

    خانة الاسم اختيارية وبتبدأ فاضية. لو فاضية، الكارت والسجل وتليجرام
    بيعرضوا اسم البورت (Port3) بدالها.
    """
    line = line or {}
    name = str(line.get("name") or "").strip()
    if name:
        return name
    label = str(line.get("port_label") or "").strip()
    if label:
        return label
    try:
        return "Port%d" % int(line.get("ifindex") or 0)
    except (TypeError, ValueError):
        return "—"


# v1.9.12: رسالة جيت وي أقدم من كده مابقتش دليل على حالة دلوقتي — بنقول
# «مش قادر أتأكد» بدل ما نأكد انقطاع ممكن يكون خلص ورسالة الرجوع ضاعت.
SOPHOS_STATE_STALE_S = 900


def sophos_state_is_stale(gateway, now=None):
    """آخر رسالة جيت وي للخط دي أقدم من 15 دقيقة؟"""
    at = (gateway or {}).get("at")
    try:
        at = float(at or 0)
    except (TypeError, ValueError):
        return False
    if at <= 0:
        return False
    return ((now if now is not None else now_ts()) - at) > SOPHOS_STATE_STALE_S


def sophos_line_state(line, gateway=None, now=None):
    """حالة الخط: فاصل محلي / فاصل إنترنت / شغال / مفيش رسايل / مش قادر أتأكد.

    الترتيب زي ما المستخدم طلبه: الحالة المحلية الأول (ifOperStatus وبعدها بينج
    الراوتر)، وبعدين كلام السوفوس. المصدر المحلي والسوفوس منفصلين، ومفيش أي
    استنتاج من اسم مش مؤكد.
    """
    line = line or {}
    gateway = gateway or {}
    local = str(line.get("status") or "unknown")
    ping_ok = line.get("ping_ok")
    sophos = str(gateway.get("state") or "")
    if local == "down":
        return SOPHOS_LOCAL_FAULT
    if local != "up":
        # مفيش قراءة محلية حديثة: مش «فاصل»، إحنا مش عارفين
        if sophos in ("up", "down") and ping_ok is True:
            return SOPHOS_INTERNET_FAULT if sophos == "down" else SOPHOS_UP
        return SOPHOS_CANNOT_TELL
    if ping_ok is False:
        return SOPHOS_LOCAL_NO_ROUTER
    if sophos not in ("up", "down"):
        return SOPHOS_NO_MESSAGES
    # v1.9.12: الحالة القديمة مش حكم على دلوقتي
    if sophos_state_is_stale(gateway, now):
        return SOPHOS_CANNOT_TELL
    return SOPHOS_INTERNET_FAULT if sophos == "down" else SOPHOS_UP


def classify_snmp_error(text):
    """بيرجع نوع الخطأ عشان الواجهة تشرح السبب المحتمل."""
    raw = text or ""
    low = raw.lower()
    if "timeout" in low:
        return "timeout"
    if "error-status" in low:
        return "refused"
    if "فاضي" in raw:
        return "empty"
    if "مش مفهوم" in raw:
        return "bad_reply"
    if "مش قادر أوصل" in raw:
        return "unreachable"
    return "unknown"


def parse_sophos_syslog(text):
    """بيطلع dict: component / subtype / status / names / direction / raw."""
    text = html_mod.unescape(text or "")
    fields = {}
    for match in SYSLOG_KV_RE.finditer(text):
        key = match.group(1).lower()
        value = match.group(3) if match.group(3) is not None else match.group(4)
        fields[key] = value
    # في صيغة السوفوس القديمة بيبقى فيه status="Failed/Successful" ومعاها
    # message="نص الرسالة". النص هو اللي بيقولنا الاتجاه، مش كلمة Failed.
    state = fields.get("status") or ""
    message = fields.get("message") or fields.get("msg") or ""
    # نص الرسالة ممكن يحتوي علامات تنصيص جواه (Gateway "X" is Down)، فبناخد
    # كل اللي بين أول message=" وآخر " في السطر بدل ما نقف عند أول قوس.
    whole = re.search(r'message="(.*)"', text, re.S)
    if whole and whole.group(1).strip():
        message = whole.group(1).strip()
    status = message or state
    component = fields.get("log_component") or ""
    subtype = fields.get("log_subtype") or ""
    haystack = " ".join([status, state, component, subtype, text])
    direction = None
    if WAN_DOWN_RE.search(status):
        direction = "down"
    elif WAN_UP_RE.search(status):
        direction = "up"
    if direction is None:
        # لو نص الرسالة مش واضح، شوف نوع الحدث
        if re.search(r"failback|restored|is up", haystack, re.I):
            direction = "up"
        elif re.search(r"failover|switch", haystack, re.I):
            direction = "failover"
    names = []
    for match in SYSLOG_QUOTED_RE.finditer(status or text):
        value = match.group(1) or match.group(2) or ""
        if value:
            names.append(value)
    if not names:
        gw_name = re.search(r'gateway\s+"?([^"\n]{2,60}?)"?\s+is\s+(?:up|down)', status or text, re.I)
        if gw_name:
            names.append(gw_name.group(1).strip())
    # التصنيف من نوع الرسالة نفسها (component/subtype) أو من نص الرسالة (message)،
    # مش من أي كلمة "interface" بتيجي في لوجات الفايروول العادية.
    comp_sub = "%s %s" % (component, subtype)
    if GATEWAY_RE.search(comp_sub) or re.search(r"\bgateway\b", message, re.I):
        scope = "gateway"
    elif re.search(r"\b(interface|link)\b", comp_sub, re.I) or re.search(
            r"link is (?:up|down)|interface .{0,40}(?:is )?(?:up|down)|"
            r"port .{0,20}(?:is )?(?:up|down)", message, re.I):
        scope = "interface"
    else:
        scope = "other"
    is_event = bool(direction) and scope in ("gateway", "interface")
    return {
        "component": component,
        "subtype": subtype,
        "status": status,
        "state": state,
        "direction": direction,
        "names": names,
        "fields": fields,
        "scope": scope,
        "is_event": is_event,
    }


# --------------------------------------------------------------------------
# التخزين
# --------------------------------------------------------------------------
def clean_target(raw):
    """بنشيل البروتوكول والمسار من العنوان لو المستخدم لزق URL في خانة ping/TCP."""
    value = (raw or "").strip()
    if "://" in value:
        parsed = urlparse(value)
        value = parsed.hostname or ""
    value = value.strip().strip("/")
    return value


def validate_host(payload, partial=False):
    """بيرجع (data, error). رسائل الخطأ بالعربي عشان تتعرض في الواجهة."""
    if not isinstance(payload, dict):
        return None, t("البيانات اللي وصلت مش صحيحة")

    data = {}

    name = payload.get("name")
    if name is not None or not partial:
        name = (name or "").strip()
        if not name:
            return None, t("اكتب اسم للجهاز الأول")
        if len(name) > 60:
            return None, t("الاسم طويل جدًا (60 حرف بحد أقصى)")
        data["name"] = name

    kind = payload.get("kind")
    if kind is not None or not partial:
        kind = (kind or "ping").strip().lower()
        if kind not in ("ping", "tcp", "http"):
            return None, t("نوع الفحص لازم يكون ping أو TCP أو HTTP")
        data["kind"] = kind

    target = payload.get("target")
    if target is not None or not partial:
        target = (target or "").strip()
        if not target:
            return None, t("اكتب عنوان الجهاز (IP أو دومين)")
        if len(target) > 200:
            return None, t("العنوان طويل جدًا")
        kind_now = data.get("kind") or "ping"
        if kind_now in ("ping", "tcp"):
            target = clean_target(target)
            if not target:
                return None, t("العنوان مش مفهوم، اكتب IP زي 192.168.1.1 أو دومين")
            if target.startswith("-"):
                return None, t("العنوان مش صحيح")
            if not re.match(r"^[A-Za-z0-9._\-:\[\]]+$", target):
                return None, t("العنوان فيه حروف مش مسموحة (خليه IP أو دومين بس)")
        else:
            if target.startswith("-"):
                return None, t("العنوان مش صحيح")
            if not re.match(r"^[A-Za-z0-9._\-:\[\]/%~?&=+#@]+$", target):
                return None, t("العنوان فيه حروف مش مسموحة")
        data["target"] = target

    if "port" in payload:
        port = payload.get("port")
        if port in (None, "", 0):
            data["port"] = None
        else:
            try:
                port = int(port)
            except (TypeError, ValueError):
                return None, t("البورت لازم يكون رقم")
            if not (1 <= port <= 65535):
                return None, t("البورت لازم يكون بين 1 و 65535")
            data["port"] = port
    elif not partial:
        data["port"] = None

    if not partial:
        if data.get("kind") == "tcp" and not data.get("port"):
            return None, t("فحص TCP محتاج رقم بورت (زي 443 أو 3389)")
    return data, None


def _history_hour(value):
    """مفتاح الساعة من نص أو رقم؛ بيرجع None لو مش رقم."""
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _history_row(row):
    """سطر ساعة واحد: [نجح، فشل، مجموع المللي، عدد القراءات، ثواني الوقوع، أعلى تأخير]."""
    if not isinstance(row, list) or len(row) < 4:
        return None
    try:
        top = float(row[5]) if len(row) > 5 and row[5] is not None else None
        return [int(row[0]), int(row[1]), float(row[2]), int(row[3]),
                float(row[4]) if len(row) > 4 else 0.0, top]
    except (TypeError, ValueError):
        return None


# v1.8.2: بندي السجل القديمين (net / app) بيتحولوا لأربع بنود عند التحميل،
# عشان الحسابات اللي اتظبطت على 1.8.1 ما تفقدش وصولها للسجلات.
LEGACY_LOG_ITEMS = {"net": ("incidents", "wan", "hist"), "app": ("app",)}


def _clean_perms(perms):
    """بياخد الصلاحيات ويرجّع نسخة نضيفة: أقسام وبنود معروفة بمستويات معروفة."""
    perms = dict(perms or {})
    for old, items in LEGACY_LOG_ITEMS.items():
        value = str(perms.pop("log." + old, "") or "")
        if value in PERM_LEVELS and value != PERM_NONE:
            for item in items:
                key = "log." + item
                if str(perms.get(key) or PERM_NONE) == PERM_NONE:
                    perms[key] = value
    # v1.9.0: اللي كان معاه صلاحية النسخ القديمة (settings.backup) بياخد الأربعة،
    # عشان محدش يفقد وصوله بعد الترقية.
    legacy_backup = str(perms.get("settings.backup") or "")
    if legacy_backup in PERM_LEVELS and legacy_backup != PERM_NONE:
        for item in ("backup.manual", "backup.auto", "backup.restore", "backup.factory"):
            key = "settings." + item
            if str(perms.get(key) or PERM_NONE) == PERM_NONE:
                perms[key] = legacy_backup
    perms.pop("settings.backup", None)
    clean = {}
    for section, items in SECTION_ITEMS.items():
        value = str((perms or {}).get(section) or PERM_NONE)
        clean[section] = value if value in PERM_LEVELS else PERM_NONE
        for item in items:
            key = "%s.%s" % (section, item)
            raw = (perms or {}).get(key)
            if raw is None or str(raw) == "":
                # v1.9.2: بند من غير قيمة صريحة بيورّث مستوى القسم، مش «ممنوع»
                clean[key] = clean[section]
            else:
                value = str(raw)
                clean[key] = value if value in PERM_LEVELS else PERM_NONE
    return clean


class Store:
    """كل حاجة بتتخزن في hosts.json و settings.json."""

    def __init__(self, base_dir=BASE_DIR, data_dir=None):
        self.lock = threading.RLock()
        self.base_dir = base_dir
        data_dir = data_dir or base_dir
        self.hosts_path = os.path.join(data_dir, "hosts.json")
        self.settings_path = os.path.join(data_dir, "settings.json")
        self.seed_path = os.path.join(base_dir, "seed.json")
        self.incidents_path = os.path.join(data_dir, "incidents.json")
        self.sessions_path = os.path.join(data_dir, "sessions.json")
        self.users_path = os.path.join(data_dir, "users.json")
        self.wan_path = os.path.join(data_dir, "wan.json")
        # v1.9.23: تجميع استهلاك الأجهزة في بكتات ساعة، ملف لوحده
        self.traffic_legacy_path = os.path.join(data_dir, "traffic.json")
        self.traffic_path = os.path.join(data_dir, "traffic-wan.json")
        self.traffic = {"hours": {}, "live": {}, "rows": 0, "seen": 0, "last_flush": 0.0}
        # v1.6.4: حالة الملخص اليومي والنسخة الأسبوعية على الديسك، عشان تفضل بعد إعادة التشغيل
        self.digest_path = os.path.join(data_dir, "digest.json")
        self.autobackup_path = os.path.join(data_dir, "autobackup.json")
        # v1.6.5: سجل القراءات بالساعة (ملف لوحده، مش جوه hosts.json)
        self.history_path = os.path.join(data_dir, "history.json")
        # v1.7.11: تلخيص الساعات الأقدم من 24 ساعة، سطر لكل ساعة، في ملف تاني
        # عشان الملف السخن يفضل صغير وميتكتبش 90 يوم مع كل دورة.
        self.rollup_path = os.path.join(data_dir, "history-rollup.json")
        self.history = {}
        self.rollup = {}
        self._history_dirty = False
        self._rollup_dirty = False
        self._folded_hour = None
        self.digest = {"last_sent": None, "attempts": 0, "attempt_date": None,
                       "last_attempt_at": None, "last_error": None}
        self.autobackup = {"last_run": None, "attempts": 0, "attempt_date": None,
                           "last_attempt_at": None, "last_error": None,
                           "dir": "", "created": [], "last_name": None}
        self.settings = dict(DEFAULT_SETTINGS)
        self.hosts = []
        self.incidents = []
        self.sessions = {}
        self.users = []
        self.wan = {"lines": [], "events": [], "poll": {"at": None, "ok": None, "error": None},
                    "net": {}, "syslog_seen": [], "syslog_raw": [], "syslog_stats": {},
                    "active_share": {},
                    "shift_alert_at": None,
                    # v1.8.3: الجيت وي اللي اتشافوا في رسايل السوفوس
                    "sophos": {}}
        self.tg_last = None
        # حالة استرجاع الباسورد (في الذاكرة بس — مفيش كود بيتحفظ على الديسك)
        self.reset = {}
        # حالة حلقة فحص الأجهزة — عشان الواجهة تقدر تقول «الفحص واقف من قد إيه»
        self.monitor_state = {"cycles": 0, "last_at": None, "last_ok_at": None,
                              "last_cycle_s": None, "errors": 0,
                              "last_error": None, "last_error_at": None}
        # صحة خيوط الخلفية (شغال/وقف/اتعاد تشغيله كام مرة)
        self.thread_health = {}
        # آخر وقت اتقري فيه settings.json (عشان تغيير الشكل/اللغة من الأيقونة يظهر)
        self._settings_mtime = None
        self._load_traffic()
        self._load()

    # ---- تحميل وحفظ ----
    def _load(self):
        # v1.7.2: الافتراضي الجديد (إنجليزي + ثيم فاتح) للتثبيت الجديد بس.
        # ملف إعدادات موجود من قبل ما المفتاحين دول يتولدوا كان شغال بالعربي
        # والثيم الغامق، فمفتاح ناقص مش معناه «إنجليزي» — معناه «سيب اللي كان».
        had_settings = os.path.exists(self.settings_path)
        missing_lang = had_settings
        missing_theme = had_settings
        if had_settings:
            try:
                with open(self.settings_path, encoding="utf-8") as f:
                    saved = json.load(f)
                if isinstance(saved, dict):
                    for key in DEFAULT_SETTINGS:
                        if key in saved:
                            self.settings[key] = saved[key]
                    if isinstance(saved.get("auth"), dict):
                        self.settings["auth"] = saved["auth"]
                    missing_lang = "lang" not in saved
                    missing_theme = "theme" not in saved
                    # v1.9.21: مفتاح واحد (tg_wan) بقى مفتاحين. اللي جاي من
                    # 1.9.20 أو أقدم مالهوش قيمة ليهم، فبياخدوا قيمة tg_wan
                    # القديمة مرة واحدة: قافل يفضل قافل، ومفتوح يفضل مفتوح.
                    if "tg_wan_shift" not in saved and "tg_wan_down" not in saved:
                        base = saved.get("tg_wan", True)
                        base = True if base is None else bool(base)
                        self.settings["tg_wan_shift"] = base
                        self.settings["tg_wan_down"] = base
            except Exception as exc:
                safe_print(t("[تنبيه] settings.json فيه مشكلة، هنستخدم الإعدادات الافتراضية: %s") % exc)
        if missing_lang:
            self.settings["lang"] = LEGACY_LANG
        if missing_theme:
            self.settings["theme"] = LEGACY_THEME
        self._sanitize_settings()

        if os.path.exists(self.hosts_path):
            try:
                with open(self.hosts_path, encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, list):
                    self.hosts = [self._normalize(h) for h in raw if isinstance(h, dict)]
            except Exception as exc:
                backup = self.hosts_path + ".broken"
                try:
                    os.replace(self.hosts_path, backup)
                except Exception:
                    pass
                safe_print(t("[تنبيه] hosts.json كان فيه مشكلة، اتحفظ نسخة باسم hosts.json.broken"))
                self.hosts = []
        elif os.path.exists(self.seed_path):
            try:
                with open(self.seed_path, encoding="utf-8") as f:
                    seed = json.load(f)
                if isinstance(seed, list):
                    self.hosts = [self._normalize(h) for h in seed if isinstance(h, dict)]
                safe_print(t("[Lan Monitoring] أول تشغيل: حطيت أمثلة من seed.json في hosts.json"))
            except Exception as exc:
                safe_print(t("[تنبيه] مقدرتش أقرا seed.json: %s") % exc)
                self.hosts = []
            self.save_hosts()
        else:
            self.hosts = []
            self.save_hosts()

        self._ensure_order()
        self._load_incidents()
        self._load_sessions()
        self._load_users()
        self._load_wan()
        self._load_schedules()
        self._load_history()

    # ---- v1.6.4: حالة الملخص اليومي والنسخة الأسبوعية ----
    def _load_schedules(self):
        for attr, path in (("digest", self.digest_path), ("autobackup", self.autobackup_path)):
            data = dict(getattr(self, attr))
            try:
                if os.path.exists(path):
                    with open(path, encoding="utf-8") as handle:
                        raw = json.load(handle)
                    if isinstance(raw, dict):
                        data.update(raw)
            except Exception as exc:
                safe_print("[warn] %s has a problem, starting fresh: %s" % (os.path.basename(path), exc))
            if not isinstance(data.get("created"), list):
                data["created"] = []
            setattr(self, attr, data)

    def save_digest(self):
        with self.lock:
            atomic_write_json(self.digest_path, self.digest)

    def save_autobackup(self):
        with self.lock:
            atomic_write_json(self.autobackup_path, self.autobackup)

    # ---- v1.6.5: سجل القراءات بالساعة ----
    def _read_hour_map(self, path, label):
        """بيقرا ملف سطور الساعات ويرجع {host_id: {hour: row}} نضيف."""
        if not os.path.exists(path):
            return {}
        try:
            with open(path, encoding="utf-8") as handle:
                raw = json.load(handle)
        except Exception as exc:
            safe_print("[warn] %s has a problem, starting a new one: %s" % (label, exc))
            return {}
        items = raw.get("hosts") if isinstance(raw, dict) else None
        if not isinstance(items, dict):
            return {}
        clean = {}
        for host_id, rows in items.items():
            if not isinstance(rows, dict):
                continue
            per_host = {}
            for hour, row in rows.items():
                key = _history_hour(hour)
                clean_row = _history_row(row)
                if key is None or clean_row is None:
                    continue
                per_host[key] = clean_row
            if per_host:
                clean[str(host_id)] = per_host
        return clean

    def _load_history(self):
        """history.json: لكل جهاز قاموس {بداية الساعة: [نجح، فشل، مجموع المللي، عدد القراءات، ثواني الوقوع، أعلى تأخير]}.

        v1.7.11: الملف ده بقى للـ24 ساعة الأخيرة بس، وتلخيص كل ساعة أقدم في
        history-rollup.json. أي ملف قديم فيه أكتر من 24 ساعة بيتنقل منه اللي
        عدّى على التلخيص أول ما يتحمّل، فالتسطيبة اللي بتحدّث مابتخسرش سجلها.
        """
        self.history = self._read_hour_map(self.history_path, "history.json")
        self.rollup = self._read_hour_map(self.rollup_path, "history-rollup.json")
        with self.lock:
            moved = self._fold_hot()
            if moved:
                # بنكتب التلخيص فورًا، عشان لو العملية وقعت قبل أول دورة
                # السطور القديمة تبقى محفوظة في مكانها الجديد
                self.save_rollup()
                self.save_history()
        if moved:
            safe_print("[history] %d hourly rows older than %d h moved into the rollup"
                       % (moved, HISTORY_RAW_HOURS))

    def save_history(self):
        with self.lock:
            self._history_dirty = False
            atomic_write_json(self.history_path, {"version": 2, "hosts": self.history})

    def save_rollup(self):
        with self.lock:
            self._rollup_dirty = False
            atomic_write_json(self.rollup_path, {"version": 2, "hosts": self.rollup})

    def _fold_hot(self, now=None):
        """بينقل اللي عدّى 24 ساعة من التفاصيل للتلخيص، وبيرمي اللي عدّى 90 يوم.

        لازم يتنادى والـlock متمسك.
        """
        now = now_ts() if now is None else now
        hot_edge = int((now - HISTORY_RAW_HOURS * 3600) // 3600) * 3600
        keep_edge = int((now - HISTORY_KEEP_HOURS * 3600) // 3600) * 3600
        moved = 0
        for host_id, per_host in list(self.history.items()):
            for hour in [key for key in per_host if key < hot_edge]:
                row = per_host.pop(hour)
                if hour >= keep_edge:
                    self.rollup.setdefault(str(host_id), {})[hour] = row
                    moved += 1
        for host_id in list(self.rollup):
            per_host = self.rollup[host_id]
            for hour in [key for key in per_host if key < keep_edge]:
                per_host.pop(hour, None)
            if not per_host:
                self.rollup.pop(host_id, None)
        if moved:
            self._rollup_dirty = True
        self._folded_hour = int(now // 3600) * 3600
        return moved

    def _rollup_put(self, host_id, hour, row, now=None):
        """بيحط سطر ساعة في التلخيص لو لسه جوه الـ90 يوم."""
        now = now_ts() if now is None else now
        keep_edge = int((now - HISTORY_KEEP_HOURS * 3600) // 3600) * 3600
        if hour < keep_edge:
            return False
        self.rollup.setdefault(str(host_id), {})[hour] = row
        self._rollup_dirty = True
        return True

    def _rollup_bump(self, host_id, hour, ok, ms, down_s, now=None):
        """بيضيف فحص على سطر ساعة في التلخيص، وبيرمي السطر لو عدّى 90 يوم."""
        now = now_ts() if now is None else now
        keep_edge = int((now - HISTORY_KEEP_HOURS * 3600) // 3600) * 3600
        if hour < keep_edge:
            return False
        per_host = self.rollup.setdefault(str(host_id), {})
        row = per_host.get(hour)
        if row is None:
            row = [0, 0, 0.0, 0, 0.0, None]
            per_host[hour] = row
        self._bump_row(row, ok, ms, down_s)
        self._rollup_dirty = True
        return True

    @staticmethod
    def _bump_row(row, ok, ms, down_s):
        """بيضيف فحص واحد على سطر ساعة: نجاح أو فشل، وأعلى تأخير في الساعة."""
        while len(row) < 6:
            row.append(None)
        if ok:
            row[0] += 1
            if ms is not None:
                row[2] += float(ms)
                row[3] += 1
                # v1.7.5: أعلى تأخير في الساعة — عمود «أقصى تأخير» في التقرير
                top = row[5]
                row[5] = float(ms) if top is None else max(float(top), float(ms))
        else:
            row[1] += 1
            row[4] += float(down_s or 0)
        return row

    def _history_add(self, host_id, ts, ok, ms, down_s=0.0):
        hour = int(float(ts) // 3600) * 3600
        now = now_ts()
        hot_edge = int((now - HISTORY_RAW_HOURS * 3600) // 3600) * 3600
        with self.lock:
            if hour < hot_edge:
                # v1.7.11: سطر أقدم من 24 ساعة مكانه التلخيص على طول، والفحص
                # بيتضاف على سطر الساعة اللي هناك — مش سطر جديد في التفاصيل.
                self._rollup_bump(host_id, hour, ok, ms, down_s, now)
                return
            per_host = self.history.setdefault(str(host_id), {})
            row = per_host.get(hour)
            if row is None:
                row = [0, 0, 0.0, 0, 0.0, None]
                per_host[hour] = row
            self._bump_row(row, ok, ms, down_s)
            # اللي أقدم من 24 ساعة بيتنقل للتلخيص لما الساعة تقلب
            if int(now // 3600) * 3600 != self._folded_hour:
                self._fold_hot(now)
            self._history_dirty = True

    def flush_history(self):
        """بيكتب السجل مرة واحدة في الدورة، مش مع كل فحص.

        v1.7.11: التلخيص بيتكتب لما يتغير بس (مرة كل ساعة)، عشان الملف الكبير
        ميتكتبش مع كل دورة.
        """
        with self.lock:
            dirty = self._history_dirty
            rollup_dirty = self._rollup_dirty
        if rollup_dirty:
            self.save_rollup()
        if dirty:
            self.save_history()
        return dirty or rollup_dirty

    def _window_stats(self, rows, start, end, now=None):
        """إحصاء نافذة زمنية من سطور الساعات: (نجح، فشل، مجموع المللي، عدد، ثواني الوقوع).

        السطر بيتوزّع على النافذة بنسبة الجزء اللي جواها، عشان الحدود ما تتحسبش مرتين.
        """
        ok = fail = 0.0
        ms_sum = 0.0
        ms_n = 0.0
        down = 0.0
        now = float(end if now is None else now)
        cur_hour = int(now // 3600) * 3600
        first = int(start // 3600) * 3600
        hour = first
        while hour < end:
            row = rows.get(hour)
            if row:
                # v1.6.6: سطر الساعة الحالية لسه ما كملش 60 دقيقة، فبيتقسم على
                # الجزء اللي عدّ منها بس. من غير كده 2 فحص في أول ربع ساعة كانوا
                # بيتحسبوا 0.43 وبيطلعوا صفر في التقارير.
                row_len = max(1.0, now - float(hour)) if hour == cur_hour else 3600.0
                h_start = max(float(hour), float(start))
                h_end = min(hour + 3600.0, float(end))
                if h_end > h_start:
                    frac = (h_end - h_start) / row_len
                    ok += row[0] * frac
                    fail += row[1] * frac
                    ms_sum += row[2] * frac
                    ms_n += row[3] * frac
                    down += row[4] * frac
            hour += 3600
        return ok, fail, ms_sum, ms_n, down

    def _rows_for(self, host_id, rollup=None, hot=None, start=None):
        """سطور الساعة من التلخيص والتفاصيل مع بعض؛ التفاصيل تكسب لو الساعة في الاتنين.

        start اختياري: بيرمي سطور التلخيص اللي خلصت قبل الوقت ده، عشان نوافذ
        قصيرة زي شريط الـ24 ساعة متمسكش 90 يوم في الذاكرة كل دورة.
        """
        if rollup is None:
            with self.lock:
                rollup = dict(self.rollup.get(str(host_id)) or {})
                hot = dict(self.history.get(str(host_id)) or {})
        else:
            hot = hot or {}
        if start is not None:
            edge = float(start) - 3600.0
            rollup = {key: row for key, row in rollup.items() if float(key) + 3600.0 > edge}
        rows = dict(rollup)
        rows.update(hot)
        return rows

    def history_series(self, host_id, period="day", now=None):
        """سلسلة للتقارير: كل نقطة فيها التأخير والتوفر وثواني الوقوع."""
        now = now_ts() if now is None else now
        period = period if period in HISTORY_PERIODS else "day"
        span, count = HISTORY_PERIODS[period]
        start = now - span
        width = float(span) / count
        rows = self._rows_for(host_id)
        points = []
        for index in range(count):
            b_start = start + index * width
            b_end = b_start + width
            ok, fail, ms_sum, ms_n, down = self._window_stats(rows, b_start, b_end, now)
            total = ok + fail
            points.append({
                "t": int(round(b_start)),
                "ms": round(ms_sum / ms_n, 1) if ms_n > 0 else None,
                "uptime": round(100.0 * ok / total, 1) if total > 0 else None,
                "down_s": int(round(down)),
                "checks": int(round(total)),
            })
        return points

    def wan_history(self, period="day"):
        """انقطاعات الخطوط في الفترة: مدة الوقوع ونسبة التشغيل لكل خط.

        الحساب من أحداث الخطوط نفسها (وقعت/رجعت)، مش من تخمين: كل وقعة بتقفلها
        الرجعة اللي بعدها، ولو الخط لسه واقع لحد دلوقتي بيتحسب لحد دلوقتي.
        """
        period = period if period in HISTORY_PERIODS else "day"
        span, _count = HISTORY_PERIODS[period]
        now = now_ts()
        start = now - span
        rows, _events = self._wan_range_rows(start, now)
        return {"period": period, "span_s": int(span), "server_time": now, "lines": rows}

    def _wan_range_rows(self, start, end):
        """صفوف الخطوط وأحداثها في نافذة زمنية، بنفس حساب wan_history."""
        span = max(1.0, float(end) - float(start))
        with self.lock:
            lines = [self._wan_public_line(line) for line in self.wan["lines"]]
            events = [dict(ev) for ev in (self.wan.get("events") or [])]
        rows = {}
        for line in lines:
            rows[str(line.get("id"))] = {
                "id": line.get("id"),
                "name": str(line.get("name") or ""),
                "ifname": str(line.get("ifname") or line.get("descr") or ""),
                "down_s": 0.0,
                "incidents": 0,
                "last_down_at": None,
                "state": "down" if str(line.get("net_effective") or "") == "down" else "up",
                "rx_mbps": line.get("rx_mbps"),
                "tx_mbps": line.get("tx_mbps"),
                "err_pct": line.get("err_pct"),
                "in_errors": line.get("in_errors"),
                "out_errors": line.get("out_errors"),
            }
        open_at = {}
        duration_by_down = {}
        for ev in sorted(events, key=lambda item: float(item.get("at") or 0)):
            key = str(ev.get("line_id"))
            row = rows.get(key)
            if row is None:
                continue
            at = float(ev.get("at") or 0)
            kind = str(ev.get("kind") or "")
            if kind == "down":
                if at >= start:
                    row["incidents"] = int(row["incidents"]) + 1
                row["last_down_at"] = at
                open_at[key] = at
            elif kind == "up":
                began = open_at.pop(key, None)
                if began is None:
                    began = at - float(ev.get("duration_s") or 0)
                duration_by_down[(key, began)] = max(0.0, at - began)
                if at > start:
                    row["down_s"] = float(row["down_s"]) + max(0.0, at - max(began, start))
        for key, began in open_at.items():
            row = rows.get(key)
            if row is not None:
                row["down_s"] = float(row["down_s"]) + max(0.0, float(end) - max(began, start))
        result = []
        for row in rows.values():
            down_s = int(round(float(row["down_s"])))
            result.append({
                "id": row["id"],
                "name": row["name"],
                "ifname": row["ifname"],
                "down_s": down_s,
                "incidents": int(row["incidents"]),
                "last_down_at": row["last_down_at"],
                "state": row["state"],
                "availability": round(max(0.0, 100.0 - 100.0 * down_s / span), 1),
                "rx_mbps": row["rx_mbps"],
                "tx_mbps": row["tx_mbps"],
                "err_pct": row["err_pct"],
                "in_errors": row["in_errors"],
                "out_errors": row["out_errors"],
            })
        picked = []
        for ev in sorted(events, key=lambda item: float(item.get("at") or 0), reverse=True):
            at = float(ev.get("at") or 0)
            if at < start or at > end:
                continue
            key = str(ev.get("line_id"))
            kind = str(ev.get("kind") or "")
            row = rows.get(key) or {}
            picked.append({
                "at": int(round(at)),
                "line_id": ev.get("line_id"),
                "line": row.get("name") or str(ev.get("line") or ""),
                "kind": kind,
                "duration_s": int(round(duration_by_down.get((key, at)) or 0)) if kind == "down" else None,
                "open": bool(kind == "down" and (key, at) not in duration_by_down),
                "err_pct": ev.get("err_pct"),
            })
            if len(picked) >= 12:
                break
        return result, picked

    def report_window(self, period="day", from_date="", to_date="", now=None):
        """(start, end, period, single_day): نافذة جاهزة، أو من تاريخ لتاريخ بالتوقيت المحلي.

        «مخصص» بياخد تاريخين، ولو التاريخين نفس اليوم يبقى يوم واحد بالظبط.
        """
        now = now_ts() if now is None else now
        period = str(period or "day")
        if period == "custom":
            first = parse_day(from_date)
            last = parse_day(to_date)
            if first is None and last is None:
                period = "day"
            else:
                if first is None:
                    first = last
                if last is None or last < first:
                    last = first
                end = int(last) + 86399
                if end > now:
                    end = int(now)
                start = int(first)
                if start > end:
                    start = max(0, end - 86399)
                return start, int(end), "custom", bool(first == last)
        span, _count = HISTORY_PERIODS.get(period, HISTORY_PERIODS["day"])
        return int(now - span), int(now), (period if period in HISTORY_PERIODS else "day"), False

    def reports_payload(self, host="all", period="day", from_date="", to_date="", now=None):
        """تقرير الفترة: المؤشرات، سلسلة الرسومات، جدول الأجهزة، الخطوط وأحداثها."""
        now = now_ts() if now is None else now
        start, end, period_used, single_day = self.report_window(period, from_date, to_date, now)
        keep = float(HISTORY_KEEP_HOURS) * 3600.0
        if end - start > keep:
            start = int(end - keep)
        span = max(1.0, float(end) - float(start))
        width = 3600.0 if span <= 48 * 3600.0 else 86400.0
        with self.lock:
            hosts = [{"id": h["id"], "name": h.get("name") or ""} for h in self.hosts]
            rollup_rows = dict(self.rollup)
            hot_rows = dict(self.history)
            incidents = [dict(item) for item in self.incidents]
        if host not in ("", "all", None):
            hosts = [h for h in hosts if str(h["id"]) == str(host)]
        count = max(1, int(span // width) + (1 if span % width else 0))
        # buckets end on the current clock hour (or the current day), so the axis reads
        # 14:00 rather than 13:52; the newest partial bucket still runs up to now
        if width >= 86400.0:
            last = parse_day(time.strftime("%Y-%m-%d", time.localtime(end)))
            if last is None:
                last = int(end // 86400) * 86400
        else:
            last = int(end // 3600) * 3600
        first = last - (count - 1) * width
        buckets = []
        for index in range(count):
            b_start = float(first) + index * width
            b_end = min(float(end), b_start + width)
            buckets.append({"t": int(round(b_start)), "end": b_end,
                            "from": max(float(start), b_start), "ok": 0.0, "fail": 0.0,
                            "ms_sum": 0.0, "ms_n": 0.0, "down": 0.0, "incidents": 0})
        hour_counts = [0] * 24
        devices = []
        for item in hosts:
            rows = self._rows_for(item["id"], rollup_rows.get(str(item["id"])) or {},
                                  hot_rows.get(str(item["id"])) or {})
            ok, fail, ms_sum, ms_n, down = self._window_stats(rows, start, end, now)
            total = ok + fail
            mine = []
            for inc in incidents:
                if str(inc.get("host_id")) != str(item["id"]):
                    continue
                at = float(inc.get("started_at") or 0)
                if at < start or at > end:
                    continue
                mine.append(at)
                hour_counts[int(time.localtime(at).tm_hour)] += 1
                for bucket in buckets:
                    if bucket["t"] <= at < bucket["end"]:
                        bucket["incidents"] += 1
                        break
            for bucket in buckets:
                b_ok, b_fail, b_ms, b_n, b_down = self._window_stats(rows, bucket["from"], bucket["end"], now)
                bucket["ok"] += b_ok
                bucket["fail"] += b_fail
                bucket["ms_sum"] += b_ms
                bucket["ms_n"] += b_n
                bucket["down"] += b_down
            devices.append({
                "id": item["id"],
                "name": item["name"],
                "checks": int(round(total)),
                "uptime": round(100.0 * ok / total, 2) if total > 0 else None,
                "incidents": len(mine),
                "down_s": int(round(down)),
                "avg_ms": round(ms_sum / ms_n, 1) if ms_n > 0 else None,
                "max_ms": self._window_max(rows, start, end),
                "last_incident_at": int(round(max(mine))) if mine else None,
            })
        series = []
        for bucket in buckets:
            total = bucket["ok"] + bucket["fail"]
            series.append({
                "t": bucket["t"],
                "uptime": round(100.0 * bucket["ok"] / total, 2) if total > 0 else None,
                "ms": round(bucket["ms_sum"] / bucket["ms_n"], 1) if bucket["ms_n"] > 0 else None,
                "down_s": int(round(bucket["down"])),
                "incidents": int(bucket["incidents"]),
                "checks": int(round(total)),
            })
        tot_ok = sum(b["ok"] for b in buckets)
        tot_fail = sum(b["fail"] for b in buckets)
        tot_ms = sum(b["ms_sum"] for b in buckets)
        tot_n = sum(b["ms_n"] for b in buckets)
        total = tot_ok + tot_fail
        ranked = [d for d in devices if d["checks"] > 0]
        worst = best = None
        if ranked:
            worst = sorted(ranked, key=lambda d: (-d["incidents"],
                                                  d["uptime"] if d["uptime"] is not None else 101.0,
                                                  -d["down_s"]))[0]
            best = sorted(ranked, key=lambda d: (-(d["uptime"] if d["uptime"] is not None else -1.0),
                                                 d["incidents"]))[0]
        lines_rows, line_events = self._wan_range_rows(start, end)
        return {
            "host": host or "all",
            "period": period_used,
            "range": {
                "from": int(start),
                "to": int(end),
                "from_date": time.strftime("%Y-%m-%d", time.localtime(start)),
                "to_date": time.strftime("%Y-%m-%d", time.localtime(end)),
                "single_day": bool(single_day),
                "span_s": int(span),
                "bucket_s": int(width),
            },
            "kpi": {
                "uptime": round(100.0 * tot_ok / total, 2) if total > 0 else None,
                "incidents": sum(d["incidents"] for d in devices),
                "down_s": int(round(sum(b["down"] for b in buckets))),
                "avg_ms": round(tot_ms / tot_n, 1) if tot_n > 0 else None,
                "checks": int(round(total)),
                "worst": ({"id": worst["id"], "name": worst["name"], "incidents": worst["incidents"],
                           "down_s": worst["down_s"]} if worst else None),
                "best": ({"id": best["id"], "name": best["name"], "uptime": best["uptime"],
                          "incidents": best["incidents"]} if best else None),
            },
            "series": series,
            "hours": hour_counts,
            "devices": devices,
            "lines": {"rows": lines_rows, "events": line_events},
            "server_time": int(now),
        }

    def _window_max(self, rows, start, end):
        """أعلى تأخير في النافذة، من عمود الساعة السادس (سطور قديمة من غيره بتتخطى)."""
        best = None
        hour = int(start // 3600) * 3600
        last = int(end // 3600) * 3600
        while hour <= last:
            row = rows.get(hour)
            if row and len(row) > 5 and row[5] is not None:
                try:
                    value = float(row[5])
                except (TypeError, ValueError):
                    value = None
                if value is not None:
                    best = value if best is None else max(best, value)
            hour += 3600
        return round(best, 1) if best is not None else None

    def spark24(self, host_id, now=None):
        """شريط الـ24 ساعة اللي في الكارت: 30 عمود متوسط تأخير + التوفر خلال اليوم."""
        now = now_ts() if now is None else now
        start = now - 86400.0
        width = 86400.0 / HISTORY_CARD_BUCKETS
        rows = self._rows_for(host_id, start=start)
        bars = []
        downs = []
        for index in range(HISTORY_CARD_BUCKETS):
            b_start = start + index * width
            ok, fail, ms_sum, ms_n, down = self._window_stats(rows, b_start, b_start + width, now)
            bars.append(round(ms_sum / ms_n, 1) if ms_n > 0 else None)
            downs.append(int(round(down)))
        ok, fail, _ms, _n, _d = self._window_stats(rows, start, now, now)
        total = ok + fail
        uptime = round(100.0 * ok / total, 1) if total > 0 else None
        return bars, downs, uptime

    def mark_digest(self, today, ok, detail=""):
        """بيسجل نتيجة محاولة إرسال الملخص النهارده (نجحت ولا لأ، وكام محاولة)."""
        with self.lock:
            state = dict(self.digest or {})
            if ok:
                state["last_sent"] = today
                state["attempts"] = 0
                state["last_error"] = None
            else:
                if state.get("attempt_date") != today:
                    state["attempts"] = 0
                state["attempts"] = int(state.get("attempts") or 0) + 1
                state["last_error"] = (detail or "")[:300]
            state["attempt_date"] = today
            state["last_attempt_at"] = now_ts()
            self.digest = state
            self.save_digest()

    def mark_autobackup_error(self, detail):
        with self.lock:
            state = dict(self.autobackup or {})
            today = datetime.date.today().isoformat()
            if state.get("attempt_date") != today:
                state["attempts"] = 0
            state["attempt_date"] = today
            state["attempts"] = int(state.get("attempts") or 0) + 1
            state["last_attempt_at"] = now_ts()
            state["last_error"] = (detail or "")[:300]
            state["last_ok"] = False
            self.autobackup = state
            self.save_autobackup()

    def schedules_public(self):
        """حالة الملخص والنسخة الأسبوعية للواجهة: آخر مرة، والمرة الجاية."""
        now_dt = datetime.datetime.now()
        with self.lock:
            settings = dict(self.settings)
            digest = dict(self.digest or {})
            auto = dict(self.autobackup or {})
        folder = str(settings.get("auto_backup_dir") or "")
        return {
            "digest": {
                "enabled": bool(settings.get("digest_enabled", True)),
                "time": settings.get("digest_time") or "08:00",
                "last_sent": digest.get("last_sent"),
                "last_error": tg_detail_code(digest.get("last_error")),
                "next_at": _next_daily_at(now_dt, settings.get("digest_time") or "08:00").isoformat(timespec="minutes"),
            },
            "autobackup": {
                "enabled": bool(settings.get("auto_backup", False)),
                "dir": folder,
                "dir_ok": bool(folder) and os.path.isdir(folder),
                "keep": settings.get("auto_backup_keep") or 8,
                "count": len(auto.get("created") or []),
                "last_run": auto.get("last_run"),
                "last_name": auto.get("last_name"),
                "last_error": auto.get("last_error"),
                "next_at": (auto_backup_next_at(settings, now_dt).isoformat(timespec="minutes")
                            if settings.get("auto_backup") else None),
            },
        }

    def _sanitize_settings(self):
        lang = str(self.settings.get("lang") or "ar").strip().lower()
        self.settings["lang"] = "en" if lang == "en" else "ar"
        theme = str(self.settings.get("theme") or "dark").strip().lower()
        self.settings["theme"] = "light" if theme == "light" else "dark"
        card_size = str(self.settings.get("card_size") or "md").strip().lower()
        self.settings["card_size"] = card_size if card_size in ("sm", "md", "lg") else "md"
        self.settings["nav_collapsed"] = bool(self.settings.get("nav_collapsed", False))
        self.settings["brand_name"] = _clean_brand_name(self.settings.get("brand_name"))
        self.settings["brand_logo"] = _clean_brand_logo(self.settings.get("brand_logo"))
        set_lang(self.settings["lang"])
        try:
            interval = int(self.settings.get("interval", 30))
        except (TypeError, ValueError):
            interval = 30
        self.settings["interval"] = max(5, min(3600, interval))
        try:
            slow = int(self.settings.get("slow_ms", 300))
        except (TypeError, ValueError):
            slow = 300
        self.settings["slow_ms"] = max(1, min(60000, slow))
        self.settings["alerts"] = bool(self.settings.get("alerts", True))
        self.settings["tg_token"] = str(self.settings.get("tg_token") or "").strip()
        self.settings["tg_chat"] = str(self.settings.get("tg_chat") or "").strip()
        self.settings["tg_enabled"] = bool(self.settings.get("tg_enabled", False))
        # v1.9.2: مفاتيح مجموعات التنبيهات — الافتراضي مفتوح
        for _k in TG_GROUPS:
            self.settings[_k] = bool(self.settings.get(_k, True))
        # ---- خطوط الإنترنت ----
        self.settings["snmp_enabled"] = bool(self.settings.get("snmp_enabled", False))
        self.settings["snmp_host"] = str(self.settings.get("snmp_host") or "").strip()
        self.settings["snmp_community"] = str(self.settings.get("snmp_community") or "").strip()
        try:
            self.settings["snmp_port"] = max(1, min(65535, int(self.settings.get("snmp_port") or 161)))
        except (TypeError, ValueError):
            self.settings["snmp_port"] = 161
        try:
            self.settings["snmp_interval"] = max(5, min(3600, int(self.settings.get("snmp_interval") or 30)))
        except (TypeError, ValueError):
            self.settings["snmp_interval"] = 30
        self.settings["syslog_enabled"] = bool(self.settings.get("syslog_enabled", False))
        try:
            self.settings["syslog_port"] = max(1, min(65535, int(self.settings.get("syslog_port") or 514)))
        except (TypeError, ValueError):
            self.settings["syslog_port"] = 514
        try:
            self.settings["wan_err_pct"] = max(0.0, min(100.0, float(self.settings.get("wan_err_pct") or 0)))
        except (TypeError, ValueError):
            self.settings["wan_err_pct"] = 0.0
        # ---- v1.6.4: التنبيه المتكرر والملخص اليومي ----
        self.settings["alert_repeat"] = bool(self.settings.get("alert_repeat", True))
        try:
            repeat_min = int(self.settings.get("alert_repeat_min") or 30)
        except (TypeError, ValueError):
            repeat_min = 30
        self.settings["alert_repeat_min"] = max(5, min(1440, repeat_min))
        self.settings["digest_enabled"] = bool(self.settings.get("digest_enabled", True))
        self.settings["digest_time"] = _clean_hhmm(self.settings.get("digest_time"), "08:00")
        # ---- v1.6.4: النسخة الأسبوعية ----
        self.settings["auto_backup"] = bool(self.settings.get("auto_backup", False))
        self.settings["auto_backup_dir"] = str(self.settings.get("auto_backup_dir") or "").strip()
        try:
            keep = int(self.settings.get("auto_backup_keep") or 8)
        except (TypeError, ValueError):
            keep = 8
        self.settings["auto_backup_keep"] = max(1, min(60, keep))
        try:
            dow = int(self.settings.get("auto_backup_dow", 6))
        except (TypeError, ValueError):
            dow = 6
        self.settings["auto_backup_dow"] = dow if 0 <= dow <= 6 else 6
        self.settings["auto_backup_time"] = _clean_hhmm(self.settings.get("auto_backup_time"), "09:00")
        self.settings["auto_backup_secrets"] = bool(self.settings.get("auto_backup_secrets", False))
        self.settings["auto_backup_snmp"] = bool(self.settings.get("auto_backup_snmp", False))
        self.settings["auto_backup_freq"] = auto_backup_freq(self.settings)
        self.settings["auto_backup_daily_time"] = _clean_hhmm(self.settings.get("auto_backup_daily_time"), "09:00")

    def _normalize(self, raw):
        host = {
            "id": str(raw.get("id") or ("h-" + uuid.uuid4().hex[:8])),
            "name": str(raw.get("name") or t("جهاز بدون اسم")),
            "target": str(raw.get("target") or ""),
            "port": raw.get("port") if isinstance(raw.get("port"), int) else None,
            "kind": str(raw.get("kind") or "ping").lower(),
            "checks": int(raw.get("checks") or 0),
            "fails": int(raw.get("fails") or 0),
            "fail_streak": int(raw.get("fail_streak") or 0),
            "first_fail_at": raw.get("first_fail_at"),
            "history": [],
            "last": None,
        }
        try:
            host["added"] = int(raw.get("added"))
        except (TypeError, ValueError):
            host["added"] = None
        try:
            host["seq"] = int(raw.get("seq"))
        except (TypeError, ValueError):
            host["seq"] = None
        if host["kind"] not in ("ping", "tcp", "http"):
            host["kind"] = "ping"
        hist = raw.get("history")
        if isinstance(hist, list):
            for item in hist[-HISTORY_LEN:]:
                if isinstance(item, dict) and "t" in item:
                    host["history"].append(
                        {
                            "t": float(item.get("t") or 0),
                            "ok": bool(item.get("ok")),
                            "ms": item.get("ms"),
                            "status": item.get("status") or ("up" if item.get("ok") else "down"),
                        }
                    )
        last = raw.get("last")
        if isinstance(last, dict):
            host["last"] = {
                "t": float(last.get("t") or 0),
                "ok": bool(last.get("ok")),
                "ms": last.get("ms"),
                "status": last.get("status") or ("up" if last.get("ok") else "down"),
                "via": last.get("via") or host["kind"],
                "error": last.get("error"),
            }
        # v1.6.4: وقت نهاية الإيقاف المؤقت (وقت حقيقي، مش مؤقت في الذاكرة) ووقت آخر تنبيه متكرر
        try:
            pause_until = float(raw.get("pause_until") or 0)
        except (TypeError, ValueError):
            pause_until = 0.0
        host["pause_until"] = pause_until if pause_until > 0 else None
        host["pause_manual"] = bool(raw.get("pause_manual"))
        try:
            host["repeat_at"] = float(raw.get("repeat_at") or 0) or None
        except (TypeError, ValueError):
            host["repeat_at"] = None
        return host

    def _ensure_order(self):
        """بيضمن إن لكل جهاز رقم إنشاء ورقم ترتيب، ويرتب القائمة بالترتيب المحفوظ."""
        with self.lock:
            for index, host in enumerate(self.hosts, 1):
                if not host.get("added"):
                    host["added"] = index
                if not host.get("seq"):
                    host["seq"] = host["added"]
            self.hosts.sort(key=lambda h: (int(h.get("seq") or 0), int(h.get("added") or 0)))

    def reorder(self, order):
        """بيحفظ ترتيب الأجهزة اللي جاي من الواجهة (قائمة id بالترتيب الجديد)."""
        if not isinstance(order, list) or not order:
            return None, t("مفيش ترتيب وصل")
        ids = [str(item) for item in order]
        with self.lock:
            known = {host["id"]: host for host in self.hosts}
            if len(ids) != len(known) or set(ids) != set(known):
                return None, t("الترتيب مش مطابق للأجهزة الموجودة، حدّث الصفحة وجرّب تاني")
            for index, host_id in enumerate(ids, 1):
                known[host_id]["seq"] = index
            self.hosts.sort(key=lambda h: int(h.get("seq") or 0))
            self.save_hosts()
            return [host["id"] for host in self.hosts], None

    def reset_order(self):
        """بيرجّع الترتيب لترتيب الإضافة الأصلي."""
        with self.lock:
            self.hosts.sort(key=lambda h: (int(h.get("added") or 0), int(h.get("seq") or 0)))
            for index, host in enumerate(self.hosts, 1):
                host["seq"] = index
            self.save_hosts()
            return [host["id"] for host in self.hosts], None

    def reorder_wan_lines(self, order):
        """بيحفظ ترتيب الخطوط اللي جاي من الواجهة (قائمة id بالترتيب الجديد)."""
        if not isinstance(order, list) or not order:
            return None, t("مفيش ترتيب وصل")
        ids = [str(item) for item in order]
        with self.lock:
            known = {line["id"]: line for line in self.wan["lines"]}
            if len(ids) != len(known) or set(ids) != set(known):
                return None, t("الترتيب مش مطابق للخطوط الموجودة، حدّث الصفحة وجرّب تاني")
            for index, line_id in enumerate(ids, 1):
                known[line_id]["seq"] = index
            self.wan["lines"].sort(key=lambda item: int(item.get("seq") or 0))
            self.save_wan()
            return [line["id"] for line in self.wan["lines"]], None

    def save_hosts(self):
        with self.lock:
            atomic_write_json(self.hosts_path, self.hosts)

    def save_settings(self):
        with self.lock:
            atomic_write_json(self.settings_path, self.settings)

    # ---- خطوط الإنترنت ----
    def _load_wan(self):
        if not os.path.exists(self.wan_path):
            return
        try:
            with open(self.wan_path, encoding="utf-8") as handle:
                saved = json.load(handle)
        except Exception as exc:
            safe_print(t("[تنبيه] wan.json فيه مشكلة، هنبدأ من جديد: %s") % exc)
            return
        if not isinstance(saved, dict):
            return
        lines = saved.get("lines")
        if isinstance(lines, list):
            self.wan["lines"] = [line for line in lines if isinstance(line, dict) and line.get("id")]
            # ترتيب الخطوط اللي المستخدم عمله بإيده بيتحفظ مع البيانات
            for index, line in enumerate(self.wan["lines"], 1):
                if not line.get("seq"):
                    line["seq"] = index
            self.wan["lines"].sort(key=lambda item: int(item.get("seq") or 0))
        events = saved.get("events")
        if isinstance(events, list):
            self.wan["events"] = [ev for ev in events if isinstance(ev, dict)]
        poll = saved.get("poll")
        if isinstance(poll, dict):
            self.wan["poll"] = poll
        net = saved.get("net")
        if isinstance(net, dict):
            self.wan["net"] = net
        seen = saved.get("syslog_seen")
        if isinstance(seen, list):
            self.wan["syslog_seen"] = [item for item in seen if isinstance(item, dict)][-30:]
        raw = saved.get("syslog_raw")
        if isinstance(raw, list):
            self.wan["syslog_raw"] = [item for item in raw if isinstance(item, dict)][-25:]
        stats = saved.get("syslog_stats")
        if isinstance(stats, dict):
            if int(stats.get("v") or 0) != SYSLOG_CLASSIFIER_VERSION:
                # الإحصاء القديم اتحسب بمصنّف قديم — مش مقارن بالحكم الجديد، فبنبدأ من الصفر
                stats = {"v": SYSLOG_CLASSIFIER_VERSION, "reset_at": now_ts()}
            self.wan["syslog_stats"] = stats
        share = saved.get("active_share")
        if isinstance(share, dict):
            self.wan["active_share"] = share
        if saved.get("shift_alert_at"):
            self.wan["shift_alert_at"] = saved.get("shift_alert_at")
        # v1.9.20: طابور الرسايل المتأخرة وسجل المحاولات لازم يعيشوا بعد إعادة
        # التشغيل — الرسالة اللي فشلت وقت انقطاع الإنترنت ميعقّدهاش ريستارت.
        health = saved.get("alert_health")
        if isinstance(health, dict):
            self.wan["alert_health"] = health
        log = saved.get("alert_log")
        if isinstance(log, list):
            self.wan["alert_log"] = [row for row in log if isinstance(row, dict)][-20:]
        confirmed_ip = saved.get("public_ip")
        if isinstance(confirmed_ip, dict):
            self.wan["public_ip"] = confirmed_ip
        box = saved.get("alert_outbox")
        if isinstance(box, list):
            self.wan["alert_outbox"] = [item for item in box
                                        if isinstance(item, dict) and str(item.get("text") or "").strip()
                                        ][-self.OUTBOX_MAX_ITEMS:]

    def save_wan(self):
        with self.lock:
            # الرسائل الخام بتتحفظ في الذاكرة بس (بتتزحم بسرعة ومش محتاجة تتحفظ على الديسك)
            payload = dict(self.wan)
            payload.pop("syslog_raw", None)
            atomic_write_json(self.wan_path, payload)

    # ---- v1.9.23: استهلاك الأجهزة ----
    def _load_traffic(self):
        if not os.path.exists(self.traffic_path):
            return
        try:
            with open(self.traffic_path, encoding="utf-8") as handle:
                saved = json.load(handle)
        except Exception as exc:
            app_log("traffic", "could not load WAN usage history: %s" % exc)
            return
        if not isinstance(saved, dict) or saved.get("version") != 2:
            return
        hours = saved.get("hours")
        if isinstance(hours, dict):
            self.traffic["hours"] = {str(key): dict(value) for key, value in hours.items()
                                     if isinstance(value, dict)}
        try:
            self.traffic["rows"] = int(saved.get("rows") or 0)
        except (TypeError, ValueError):
            self.traffic["rows"] = 0
        try:
            self.traffic["seen"] = int(saved.get("seen") or 0)
        except (TypeError, ValueError):
            self.traffic["seen"] = 0

    def save_traffic(self):
        with self.lock:
            payload = {"version": 2,
                       "hours": self.traffic.get("hours") or {},
                       "rows": int(self.traffic.get("rows") or 0),
                       "seen": int(self.traffic.get("seen") or 0),
                       "saved_at": now_ts()}
            atomic_write_json(self.traffic_path, payload)

    @staticmethod
    def _traffic_iface_key(value):
        key = str(value or "").strip().casefold()
        # Port 3 can be a spelling of Port3; Port3.4 is never Port3.
        return re.sub(r"^port\s+(?=[0-9])", "port", key)

    def _traffic_selected_lines(self):
        return {str(line["id"]): line for line in self.wan.get("lines", [])
                if line.get("id") and line.get("traffic_include") is not False}

    def _traffic_wan_line(self, iface):
        """Resolve only one configured WAN egress, not a nickname, guessed index or LAN mirror."""
        key = self._traffic_iface_key(iface)
        if not key:
            return None
        matches = []
        for line in self.wan.get("lines", []):
            override = self._traffic_iface_key(line.get("traffic_egress"))
            if override:
                names = {override}
            else:
                names = {self._traffic_iface_key(line.get(field)) for field in ("ifname", "descr")}
                label = self._traffic_iface_key(line.get("port_label"))
                # A generated Port+ifIndex is not evidence of the physical port number.
                if label and label != "port" + str(line.get("ifindex") or ""):
                    names.add(label)
            if key in names:
                matches.append(line)
        if len(matches) != 1:
            return None
        line = matches[0]
        return line if line.get("id") and line.get("traffic_include") is not False else None

    def _host_name_for(self, ip, mac=""):
        """اسم الجهاز من قايمة الأجهزة: بالعنوان الأول، وبعدين بالماك."""
        ip = str(ip or "").strip()
        mac = str(mac or "").strip().lower()
        for host in self.hosts or []:
            target = str(host.get("target") or "").strip()
            if target and target == ip:
                return str(host.get("name") or "")
        if mac:
            for host in self.hosts or []:
                if str(host.get("mac") or "").strip().lower() == mac:
                    return str(host.get("name") or "")
        return ""

    def _traffic_line(self, parsed, now):
        """بيحسب سطر traffic واحد. بيتنده وself.lock متقفول."""
        if not self.settings.get("traffic_enabled", True):
            return False
        got = parse_sophos_traffic(parsed)
        if not got:
            return False
        src_ip, mac, up, down, iface = got
        line = self._traffic_wan_line(iface)
        if line is None:
            return False
        key = str(line["id"]) + "|" + src_ip
        hour = int(float(now) // 3600) * 3600
        hours = self.traffic.setdefault("hours", {})
        bucket = hours.setdefault(str(hour), {})
        if key not in bucket and len(bucket) >= TRAFFIC_MAX_DEVICES_PER_HOUR:
            return False
        fresh_row = key not in bucket
        row = list(bucket.get(key) or [0, 0, ""])
        row[0] = int(row[0] or 0) + int(down)
        row[1] = int(row[1] or 0) + int(up)
        if mac:
            row[2] = mac
        bucket[key] = row
        if fresh_row:
            self.traffic["rows"] = int(self.traffic.get("rows") or 0) + 1

        live = self.traffic.setdefault("live", {})
        second = int(now)
        entry = live.setdefault(key, {"seconds": {}})
        samples = entry["seconds"]
        cutoff = second - TRAFFIC_LIVE_WINDOW + 1
        for stamp in list(samples):
            if stamp < cutoff or stamp > second:
                del samples[stamp]
        sample = samples.setdefault(second, [0, 0])
        sample[0] += int(down)
        sample[1] += int(up)
        if mac:
            entry["mac"] = mac
        entry["at"] = now
        self.traffic["seen"] = int(self.traffic.get("seen") or 0) + 1

        if float(now) - float(self.traffic.get("last_flush") or 0) >= TRAFFIC_FLUSH_SECONDS:
            self._traffic_compact(now)
            self.save_traffic()
            self.traffic["last_flush"] = now
        return True

    def _traffic_compact(self, now):
        """بيشيل القديم فوق سياسة الاحتفاظ، وبيحترم حد الصفوف."""
        hours = self.traffic.get("hours") or {}
        try:
            days = int(self.settings.get("traffic_retention_days") or TRAFFIC_DEFAULT_RETENTION)
        except (TypeError, ValueError):
            days = TRAFFIC_DEFAULT_RETENTION
        days = max(1, min(3650, days))
        cutoff = int(float(now) // 86400) * 86400 - days * 86400
        for key in list(hours.keys()):
            try:
                hour = int(key)
            except (TypeError, ValueError):
                hours.pop(key, None)
                continue
            if hour < cutoff:
                hours.pop(key, None)
        try:
            max_rows = int(self.settings.get("traffic_max_rows") or TRAFFIC_DEFAULT_MAX_ROWS)
        except (TypeError, ValueError):
            max_rows = TRAFFIC_DEFAULT_MAX_ROWS
        max_rows = max(1000, min(2000000, max_rows))
        rows = sum(len(bucket) for bucket in hours.values())
        while rows > max_rows and hours:
            oldest = min(hours, key=lambda item: int(item))
            rows -= len(hours.pop(oldest))
        self.traffic["rows"] = rows
        live = self.traffic.get("live") or {}
        for ip in list(live.keys()):
            try:
                if float(now) - float(live[ip].get("at") or 0) >= TRAFFIC_LIVE_WINDOW:
                    live.pop(ip, None)
            except (TypeError, ValueError):
                live.pop(ip, None)

    @staticmethod
    def _traffic_merge(rows, ip, line_id, down, up, mac, at=0):
        item = rows.setdefault(ip, {"ip": ip, "down": 0, "up": 0, "mac": "", "mac_at": 0, "lines": set()})
        item["down"] += down
        item["up"] += up
        if mac and at >= item["mac_at"]:
            item["mac"] = str(mac)
            item["mac_at"] = at
        item["lines"].add(line_id)

    def _traffic_device_rows(self, rows, lines):
        for item in rows.values():
            item["name"] = self._host_name_for(item["ip"], item["mac"])
            line_ids = item.pop("lines")
            item["line"] = " / ".join(wan_display_name(line) for line_id, line in lines.items()
                                      if line_id in line_ids)
            item.pop("mac_at", None)
            yield item

    @staticmethod
    def _traffic_rates(down, up):
        return {"down_bps": round(down / TRAFFIC_LIVE_WINDOW, 1),
                "up_bps": round(up / TRAFFIC_LIVE_WINDOW, 1),
                "rate_bps": round((down + up) / TRAFFIC_LIVE_WINDOW, 1)}

    def traffic_live_view(self, limit=8, now=None):
        """One 60-second estimate from log arrival, with totals before the top-device cap."""
        second = int(now_ts() if now is None else now)
        cutoff = second - TRAFFIC_LIVE_WINDOW + 1
        rows = {}
        with self.lock:
            lines = self._traffic_selected_lines()
            totals = {line_id: [0, 0, 0] for line_id in lines}
            for key, entry in (self.traffic.get("live") or {}).items():
                line_id, _, ip = key.partition("|")
                if line_id not in lines or not ip:
                    continue
                recent = [sample for stamp, sample in entry["seconds"].items() if cutoff <= stamp <= second]
                if not recent:
                    continue
                down = sum(item[0] for item in recent)
                up = sum(item[1] for item in recent)
                self._traffic_merge(rows, ip, line_id, down, up, entry.get("mac"), entry.get("at", 0))
                totals[line_id][0] += down
                totals[line_id][1] += up
                totals[line_id][2] += 1
            out = list(self._traffic_device_rows(rows, lines))
            summary = [{"line": wan_display_name(line), "line_id": line_id,
                        "devices": totals[line_id][2],
                        **self._traffic_rates(totals[line_id][0], totals[line_id][1])}
                       for line_id, line in lines.items()]
        out.sort(key=lambda item: item["down"] + item["up"], reverse=True)
        for item in out:
            item.update(self._traffic_rates(item.pop("down"), item.pop("up")))
        return {"rows": out[:max(1, int(limit or 8))], "lines": summary}

    def traffic_live_top(self, limit=8):
        return self.traffic_live_view(limit)["rows"]

    def traffic_report(self, start_ts, end_ts):
        """Selected WAN traffic by device, excluding legacy totals with unknown split."""
        rows = {}
        with self.lock:
            lines = self._traffic_selected_lines()
            for hour_key, bucket in (self.traffic.get("hours") or {}).items():
                try:
                    hour = int(hour_key)
                except (TypeError, ValueError):
                    continue
                if hour + 3600 <= start_ts or hour >= end_ts:
                    continue
                for key, row in bucket.items():
                    line_id, _, ip = key.partition("|")
                    if line_id not in lines or not ip:
                        continue
                    try:
                        down, up = int(row[0] or 0), int(row[1] or 0)
                    except (TypeError, ValueError, IndexError, KeyError):
                        continue
                    self._traffic_merge(rows, ip, line_id, down, up,
                                        row[2] if len(row) > 2 else "", hour)
            out = list(self._traffic_device_rows(rows, lines))
        for item in out:
            item["total"] = item["down"] + item["up"]
        out.sort(key=lambda item: -item["total"])
        return out

    def traffic_stats(self):
        with self.lock:
            hours = self.traffic.get("hours") or {}
            lines = self._traffic_selected_lines()
            devices = {key.partition("|")[2] for bucket in hours.values() for key in bucket
                       if key.partition("|")[0] in lines}
            try:
                days = int(self.settings.get("traffic_retention_days") or TRAFFIC_DEFAULT_RETENTION)
            except (TypeError, ValueError):
                days = TRAFFIC_DEFAULT_RETENTION
            return {"enabled": bool(self.settings.get("traffic_enabled", True)),
                    "seen": int(self.traffic.get("seen") or 0),
                    "rows": int(self.traffic.get("rows") or 0),
                    "hours": len(hours), "devices": len(devices),
                    "wan_count": len(lines), "legacy_history": os.path.isfile(self.traffic_legacy_path),
                    "retention_days": days,
                    "live": len(self.traffic.get("live") or {})}

    def _wan_public_line(self, line):
        data = dict(line)
        data.pop("err_alert_at", None)
        data.pop("sys_alert_at", None)
        last = data.get("last_event")
        data["last_event"] = dict(last) if isinstance(last, dict) else None
        # حالة الإنترنت المعروضة: رسالة الجيت واي من السوفوس بس.
        # بينج الجيت واي مش دليل على الإنترنت: العنوان لوكال، وردّه بيقول إن
        # الراوتر حي مش إن الخط شايل. البينج بيفضل معلومة عن الراوتر لوحده.
        net = str(data.get("net_status") or "unknown")
        net_at = data.get("net_since")
        source = "syslog" if net in ("up", "down") else ""
        if net not in ("up", "down"):
            net, net_at, source = "unknown", None, ""
        data["net_effective"] = net
        data["net_source"] = source
        data["net_at"] = net_at
        data["net_reason"] = "" if source else "no_syslog"
        try:
            data["net_stale"] = bool(net_at and float(net_at) < PROCESS_STARTED_AT)
        except (TypeError, ValueError):
            data["net_stale"] = False
        # v1.8.3: حالة السوفوس لوحدها (مصدر مستقل عن ifOperStatus وعن بينج الجيت وي)
        gateway = self.sophos_gateway_for(line)
        # v1.9.3: البينج على عنوان الفايروول مش دليل على الراوتر — بنشيله من
        # حساب الحالة، وبنعلّم الواجهة إن الهدف المحفوظ ده عنوان الفايروول.
        host = str((self.settings or {}).get("snmp_host") or "").strip()
        target = str(data.get("ping_target") or "").strip()
        data["ping_is_firewall"] = bool(target and host and target == host)
        ping_ok = data.get("ping_ok")
        if not target:
            ping_ok = None
        line_for_state = dict(line)
        line_for_state["ping_ok"] = ping_ok
        state = sophos_line_state(line_for_state, gateway)
        data["name_source"] = str(data.get("name_source") or "auto")
        data["name_pending"] = (data["name_source"] == "auto" and not data.get("renamed_at"))
        data["name_new"] = str(data.get("sophos_name_new") or "")
        gateway_state = str((gateway or {}).get("state") or "")
        stale = bool(gateway_state in ("up", "down") and sophos_state_is_stale(gateway))
        data["sophos"] = {
            "state": state,
            "stale": stale,
            "last_state": gateway_state if stale else "",
            "last_at": (gateway or {}).get("at") if stale else None,
            "name": (gateway or {}).get("name") or str(data.get("sophos_name") or ""),
            "port": (gateway or {}).get("port"),
            "at": (gateway or {}).get("at"),
            "since": (gateway or {}).get("since"),
            "text": (gateway or {}).get("text") or "",
            "local": str(data.get("status") or "unknown"),
            "ping_ok": data.get("ping_ok"),
        }
        # v1.8.5: الراوتر حاجة والإنترنت حاجة تانية — البينج معلومة عن الراوتر بس
        data["net_msg_at"] = (gateway or {}).get("at") or data.get("net_msg_at")
        data["gw_ip"] = str(data.get("gw_ip") or "").strip()
        data["paused"] = bool(data.get("paused"))
        data["display_name"] = wan_display_name(data)
        data["gw_stale"] = bool(data.get("gw_stale"))
        data["gw_rule"] = str(data.get("gw_rule") or "")
        data["gw_candidates"] = list(data.get("gw_candidates") or [])
        data["gw_ip_at"] = data.get("gw_ip_at")
        data["router_ok"] = ping_ok
        data["router_at"] = data.get("ping_at")
        data["router_target"] = data.get("ping_used")
        data["router_since"] = data.get("router_since")
        pairing = self._wan_pairing(data.get("id"))
        data["last_down_at"] = pairing["last_down_at"]
        data["last_up_at"] = pairing["last_up_at"]
        data["last_outage_s"] = pairing["last_outage_s"]
        data["open_since"] = pairing["open_since"]
        return data

    def wan_public(self):
        with self.lock:
            lines = [self._wan_public_line(line) for line in self.wan["lines"]]
            # v1.8.0: أول صفحة بس في /api/state؛ الباقي بيتحمّل من /api/wan/events
            all_events = self.wan.get("events") or []
            events = [dict(ev) for ev in all_events[-60:]][::-1]
            events_total = len(all_events)
            events_unread = sum(1 for ev in all_events if not ev.get("read"))
            poll = dict(self.wan.get("poll") or {})
            settings = dict(self.settings)
        syslog_error = getattr(SYSLOG, "error", None) if SYSLOG is not None else None
        syslog_kind = getattr(SYSLOG, "error_kind", None) if SYSLOG is not None else None
        syslog_hint = ""
        if syslog_error:
            template = t(SYSLOG_ERROR_HINTS.get(syslog_kind or "unknown", SYSLOG_ERROR_HINTS["unknown"]))
            try:
                syslog_hint = template % (settings.get("syslog_port") or 514)
            except TypeError:
                syslog_hint = template
        if poll.get("error"):
            poll["kind"] = classify_snmp_error(poll.get("error"))
            poll["hint"] = t(SNMP_ERROR_HINTS.get(poll["kind"], ""))
        reference = now_ts()
        if poll.get("at"):
            poll["age_s"] = round(max(0.0, reference - float(poll["at"])), 1)
        if poll.get("last_ok_at"):
            poll["last_ok_age_s"] = round(max(0.0, reference - float(poll["last_ok_at"])), 1)
        gateways = []
        for key, entry in (self.wan.get("sophos") or {}).items():
            if not isinstance(entry, dict):
                continue
            # v1.9.21: اللي اتخزن قبل التنضيف مش هيظهر في القايمة ولا في الاقتراحات.
            clean_name = sophos_name_clean(key)
            if not clean_name:
                continue
            linked = ""
            for line in self.wan["lines"]:
                if str(line.get("sophos_name") or "") == key:
                    linked = line.get("name") or ""
                    break
            gateways.append({"name": clean_name, "port": entry.get("port"),
                             "state": entry.get("state") or "", "at": entry.get("at"),
                             "text": entry.get("text") or "", "line": linked})
        gateways.sort(key=lambda item: -(float(item.get("at") or 0)))
        # v1.9.14: الرسايل اللي ماعرفناش نربطها بخط بتظهر على صفحة الخطوط زي ما هي
        unmatched = [dict(item) for item in (self.wan.get("sophos_unmatched") or [])
                     if isinstance(item, dict)][-20:][::-1]
        usage = self.traffic_live_view(8)
        return {
            "lines": lines,
            "sophos_gateways": gateways,
            "traffic_live": usage["rows"],
            "traffic_live_totals": usage["lines"],
            "traffic": self.traffic_stats(),
            "sophos_unmatched": unmatched,
            "events": events,
            "events_total": events_total,
            "events_unread": events_unread,
            "poll": poll,
            "net": self.net_public(),
            "snmp": {
                "enabled": bool(settings.get("snmp_enabled")),
                "host": settings.get("snmp_host") or "",
                "port": settings.get("snmp_port") or 161,
                "interval": settings.get("snmp_interval") or 30,
                "has_community": bool(settings.get("snmp_community")),
            },
            "syslog": {
                "enabled": bool(settings.get("syslog_enabled")),
                "port": settings.get("syslog_port") or 514,
                "error": syslog_error,
                "kind": syslog_kind,
                "hint": syslog_hint,
                "stats": dict(self.wan.get("syslog_stats") or {}),
                "recent": [dict(item) for item in (self.wan.get("syslog_seen") or [])][::-1],
                "raw": [dict(item) for item in (self.wan.get("syslog_raw") or [])][::-1],
            },
            "active_share": dict(self.wan.get("active_share") or {}),
            "shift": {
                "debug": dict(self.wan.get("shift_debug") or {}),
                "live": self._shift_rows(),
                "alert_health": dict(self.wan.get("alert_health") or {}),
                "alert_outbox": len(self.wan.get("alert_outbox") or []),
                "alert_log": [dict(row) for row in (self.wan.get("alert_log") or [])],
                "settle": WAN_SHIFT_SETTLE,
                "gap": WAN_SHIFT_GAP,
            },
            "err_pct": settings.get("wan_err_pct") or 0,
            "server_time": now_ts(),
        }

    def wan_ports(self):
        """v1.8.3: بورتات السوفوس لإضافة خط — كل قيمة معاها مصدرها.

        البورتات الفيزيائية بس، ومعاها من SNMP: العنوان والصبنت، جيت وي البورت،
        السرعة، الـalias، وحالة البورت. واسم الجيت وي من رسايل السوفوس لو الاسم
        فيه رقم البورت. أي خانة ملهاش قيمة مؤكدة بترجع فاضية ومعلّمة، مش مخترعة.
        """
        with self.lock:
            settings = dict(self.settings)
            lines = [dict(line) for line in self.wan["lines"]]
            known = dict(self.wan.get("sophos") or {})
        host = settings.get("snmp_host") or ""
        community = settings.get("snmp_community") or ""
        port = settings.get("snmp_port") or 161
        if not (host and community):
            return None, t("ظبط عنوان جهاز الـSNMP والـ community الأول")
        interfaces, error = snmp_interfaces({"host": host, "community": community, "port": port})
        if error:
            return None, error
        # v1.9.4: العناوين والجيت وي جايين مع قايمة الواجهات نفسها (ARP)، مش
        # قراءة تانية لجداول التوجيه.
        ip_source = (interfaces[0].get("ip_source") if interfaces else "none") or "none"
        gateway_source = (interfaces[0].get("gateway_source") if interfaces else "none") or "none"
        used = {int(line.get("ifindex") or 0) for line in lines}
        rows = []
        for item in interfaces or []:
            index = int(item.get("ifindex") or 0)
            if not item.get("physical"):
                continue
            addrs = item.get("ips") or []
            ip = str((addrs[0] or {}).get("ip") or "") if addrs else ""
            prefix = (addrs[0] or {}).get("prefix") if addrs else None
            gateway = str(item.get("gateway") or "")
            names = sorted([key for key, entry in known.items()
                            if sophos_port_from_name(key) == index and isinstance(entry, dict)])
            name_hint = names[0] if len(names) == 1 else ""
            default_name, name_source = sophos_default_line_name(
                item.get("alias"), name_hint, index, item.get("descr"), item.get("name"))
            rows.append({
                "ifindex": index,
                "descr": item.get("descr") or "",
                "name": item.get("name") or "",
                "alias": item.get("alias") or "",
                "oper": item.get("oper") or "unknown",
                "speed_mbps": item.get("speed_mbps"),
                "ip": ip,
                "prefix": prefix,
                "gateway": gateway,
                "gateway_rule": str(item.get("gateway_rule") or ""),
                "gateway_candidates": item.get("gateway_candidates") or [],
                "sophos_name": name_hint,
                "sophos_names": names,
                "default_name": default_name,
                "name_source": name_source,
                "used": index in used,
                # v1.8.4: لكل خانة: مقروءة من الجهاز، ولا مستنتجة، ولا مفيش بيانات
                "fields": sophos_port_fields(ip, prefix, gateway, item.get("speed_mbps"),
                                             item.get("alias"), item.get("oper"), name_hint,
                                             ip_source, gateway_source),
            })
        return {"ports": rows, "at": now_ts(), "host": host,
                "ip_source": ip_source, "gateway_source": gateway_source}, None

    def wan_add(self, payload):
        if not isinstance(payload, dict):
            return None, t("البيانات اللي وصلت مش صحيحة")
        try:
            ifindex = int(payload.get("ifindex"))
        except (TypeError, ValueError):
            return None, t("اختار واجهة من القائمة الأول")
        if ifindex <= 0:
            return None, t("رقم الواجهة مش صحيح")
        # v1.9.3: الاسم الشخصي اختياري — بيفضل فاضي لو المستخدم مكتبوش
        name = str(payload.get("name") or "").strip()
        if len(name) > 60:
            return None, t("اسم الخط طويل أوي (60 حرف بحد أقصى)")
        # v1.9.14: خانة الكلمات اتشالت والمطابقة بقت تلقائية
        payload.pop("keywords", None)
        ping_target = str(payload.get("ping_target") or "").strip()
        if ping_target and not re.match(r"^[A-Za-z0-9][A-Za-z0-9\.\-:]{0,118}$", ping_target):
            return None, t("هدف الـping مش صحيح (IP أو اسم جهاز)")
        ping_auto = str(payload.get("ping_auto") or "").strip()
        if ping_auto not in ("gateway", "firewall", "user", "auto"):
            ping_auto = "user"
        with self.lock:
            # v1.8.4: الاسم المؤقت PortN بيتغيّر لوحده لاسم الجيت وي أول ما
            # رسالة توصل للبورت ده — إلا لو المستخدم كتب الاسم بإيده.
            port_label = str(payload.get("port_label") or "").strip() or ("Port%d" % ifindex)
            name_source = str(payload.get("name_source") or "").strip()
            if name_source not in ("auto", "user"):
                name_source = "user" if name else "auto"
            # v1.8.3: اسم الخط لو مطابق لاسم جيت وي اتشاف في رسايل السوفوس،
            # بيتربط بيه تلقائي واسمه بيدخل كلمات المطابقة من غير كتابة.
            sophos_name = str(payload.get("sophos_name") or "").strip()
            known = self.wan.get("sophos") or {}
            if not sophos_name:
                for key in known:
                    if key.strip().lower() == name.strip().lower():
                        sophos_name = key
                        break
            # v1.9.3: مفيش إضافة تلقائية لكلمات المطابقة عند الإضافة كمان
            for line in self.wan["lines"]:
                if int(line.get("ifindex") or 0) == ifindex:
                    return None, t("الواجهة دي متضافة بالفعل")
            line = {
                "id": "w-" + uuid.uuid4().hex[:8],
                "seq": len(self.wan["lines"]) + 1,
                "ifindex": ifindex,
                # v1.9.3: اسم البورت (Port4.4) بيتخزن عشان يبقى اسم العرض لما مفيش اسم شخصي
                "port_label": port_label,
                "name": name,
                "sophos_name": sophos_name,
                "name_source": name_source,
                "renamed_at": None,
                "descr": str(payload.get("descr") or ""),
                "ifname": str(payload.get("ifname") or ""),
                "traffic_include": True,
                "status": "unknown",
                "since": now_ts(),
                "last_change": None,
                "in_octets": None,
                "out_octets": None,
                "rx_mbps": None,
                "tx_mbps": None,
                "in_errors": None,
                "out_errors": None,
                "err_pct": None,
                "speed_mbps": payload.get("speed_mbps"),
                "last_poll": None,
                "poll_error": None,
                "last_event": None,
                "source": None,
                "ping_target": ping_target,
                # v1.8.6: هل الهدف ده جيت وي البورت ولا عنوان الفايروول ولا كتابة المستخدم
                "ping_auto": ping_auto,
                "ping_used": None,
                "ping_ok": None,
                "ping_ms": None,
                "ping_at": None,
                "ping_error": None,
                "net_status": "unknown",
                "net_since": None,
                "net_reason": None,
                "net_text": None,
            }
            self.wan["lines"].append(line)
            self.save_wan()
            return self._wan_public_line(line), None

    def wan_add_port(self, ifindex):
        """v1.8.6: إضافة خط بدوسة واحدة — كل البيانات من السوفوس، مفيش كتابة.

        الاسم من اسم الجيت وي لو معروف، وإلا اسم البورت مؤقتًا. هدف البينج من
        جيت وي البورت، وإلا عنوان الفايروول. الكلمات من اسم البورت.
        """
        try:
            index = int(ifindex)
        except (TypeError, ValueError):
            return None, t("اختار بورت من القائمة الأول")
        with self.lock:
            settings = dict(self.settings)
        host = str(settings.get("snmp_host") or "").strip()
        if not host:
            return None, t("مفيش عنوان فايروول في الإعدادات")
        interfaces, error = snmp_interfaces({
            "host": host,
            "community": settings.get("snmp_community") or "",
            "port": settings.get("snmp_port") or 161,
        })
        if error:
            return None, error
        item = None
        for entry in interfaces or []:
            if int(entry.get("ifindex") or 0) == index:
                item = entry
                break
        if item is None:
            return None, t("البورت مش موجود على الجهاز دلوقتي")
        descr = str(item.get("descr") or "").strip()
        ifname = str(item.get("name") or "").strip()
        gateway = str(item.get("gateway") or "").strip()
        port_name = descr or ifname or ("Port%d" % index)
        with self.lock:
            known = dict(self.wan.get("sophos") or {})
        names = [key for key, entry in known.items()
                 if isinstance(entry, dict) and sophos_port_from_name(key) == index]
        names.sort(key=lambda key: -(float((known.get(key) or {}).get("at") or 0)))
        sophos_name = names[0] if names else ""
        payload = {
            "ifindex": index,
            "name": sophos_name or port_name,
            "name_source": "sophos" if sophos_name else "auto",
            "sophos_name": sophos_name,
            # v1.9.4: هدف البينج هو جيت وي البورت اللي اتقرا من جدول الـARP.
            # عنوان الفايروول نفسه مش هدف صالح: الفايروول بيرد دايمًا، فالبينج
            # عليه مش دليل على إن الراوتر شغال. لو الجيت وي مش معروف، الهدف
            # بيفضل فاضي لحد ما يتقرا.
            "ping_target": gateway or "",
            "ping_auto": "arp" if gateway else "auto",
            "descr": descr,
            "ifname": ifname,
            "speed_mbps": item.get("speed_mbps"),
        }
        return self.wan_add(payload)

    def wan_accept_name(self, line_id):
        """v1.8.4: المستخدم قبل الاسم الجديد اللي جه من السوفوس لخط سماّه بإيده."""
        with self.lock:
            target = None
            for line in self.wan.get("lines") or []:
                if str(line.get("id")) == str(line_id):
                    target = line
                    break
            if target is None:
                return None, t("الخط مش موجود")
            new_name = str(target.get("sophos_name_new") or "").strip()
            if not new_name:
                return None, t("مفيش اسم جديد من السوفوس للخط ده")
            old_name = str(target.get("name") or "")
            target["name"] = new_name[:60]
            # اختار الاسم بنفسه، فالاسم بقى محمي من التغيير التلقائي بعد كده
            target["name_source"] = "user"
            target["sophos_name"] = new_name
            target["renamed_at"] = now_ts()
            target.pop("sophos_name_new", None)
            target.pop("sophos_name_new_at", None)
            self.save_wan()
            try:
                activity_append("act.line_rename", "", "ok",
                                t("اسم الخط اتغيّر من %s لاسم الجيت وي: %s") % (old_name, new_name),
                                user="", target=new_name)
            except Exception:
                pass
            return self._wan_public_line(target), None

    def wan_update(self, line_id, payload):
        if not isinstance(payload, dict):
            return None, t("البيانات اللي وصلت مش صحيحة")
        if "traffic_include" in payload and not isinstance(payload["traffic_include"], bool):
            return None, t("اختيار جمع الاستهلاك مش صحيح")
        egress = str(payload.get("traffic_egress") or "").strip()
        if "traffic_egress" in payload and (len(egress) > 64 or any(ord(c) < 32 for c in egress)):
            return None, t("اسم واجهة الخروج في رسائل السوفوس مش صحيح")
        with self.lock:
            line = None
            for item in self.wan["lines"]:
                if item.get("id") == line_id:
                    line = item
                    break
            if line is None:
                return None, t("الخط مش موجود")
            if "name" in payload:
                name = str(payload.get("name") or "").strip()
                if len(name) > 60:
                    return None, t("اسم الخط طويل أوي (60 حرف بحد أقصى)")
                line["name"] = name
                line["name_source"] = "user" if name else "auto"
            # v1.9.14: مفيش خانة كلمات — أي keywords جاية من عميل قديم بتتجاهل
            payload.pop("keywords", None)
            # v1.9.3: هدف الـping بيتكتب بإيد المستخدم (Gateway IP من صفحة
            # البورت في السوفوس). فاضي = مفيش بينج والسطر «لسه».
            if "ping_target" in payload:
                ping_target = str(payload.get("ping_target") or "").strip()
                if ping_target and not re.match(r"^[A-Za-z0-9][A-Za-z0-9\.\-:]{0,118}$", ping_target):
                    return None, t("هدف الـping مش صحيح (IP أو اسم جهاز)")
                old_target = str(line.get("ping_target") or "").strip()
                line["ping_target"] = ping_target
                line["ping_auto"] = "user"
                if ping_target != old_target:
                    try:
                        self._wan_log_event({"line_id": line.get("id"), "line": line.get("name"),
                                             "at": now_ts(), "kind": "note", "cause": None,
                                             "source": "user",
                                             "text": t("هدف الـping اتغيّر لـ%s") % (ping_target or "—")})
                    except Exception:
                        pass
            if "traffic_include" in payload:
                line["traffic_include"] = payload["traffic_include"]
            if "traffic_egress" in payload:
                line["traffic_egress"] = egress
            self.save_wan()
            return self._wan_public_line(line), None

    def wan_rebind(self, line_id, ifindex):
        """بيربط الخط بواجهة تانية على الجهاز (بعد ما الـifIndex يتغير)."""
        try:
            ifindex = int(ifindex)
        except (TypeError, ValueError):
            return None, t("رقم الواجهة لازم يكون رقم")
        with self.lock:
            line = None
            for item in self.wan["lines"]:
                if item.get("id") == line_id:
                    line = item
                    break
            if line is None:
                return None, t("الخط مش موجود")
            for other in self.wan["lines"]:
                if other is not line and int(other.get("ifindex") or 0) == ifindex:
                    return None, t("الواجهة دي مربوطة بالفعل بالخط «%s»") % other.get("name")
            settings = dict(self.settings)
        host = settings.get("snmp_host") or ""
        community = settings.get("snmp_community") or ""
        if not (host and community):
            return None, t("ظبط عنوان جهاز الـSNMP والـ community الأول")
        interfaces, error = snmp_interfaces({
            "host": host, "community": community, "port": settings.get("snmp_port") or 161,
        })
        if error:
            return None, error
        found = None
        for item in interfaces or []:
            if int(item.get("ifindex") or 0) == ifindex:
                found = item
                break
        if found is None:
            return None, t("الواجهة رقم %d مش موجودة على الجهاز") % ifindex
        now = now_ts()
        with self.lock:
            old_index = line.get("ifindex")
            line["ifindex"] = ifindex
            line["descr"] = found.get("descr") or ""
            line["ifname"] = found.get("name") or ""
            line["speed_mbps"] = found.get("speed_mbps")
            line["status"] = "unknown"
            line["since"] = now
            line["last_change"] = now
            line["last_poll"] = None
            line["in_octets"] = None
            line["out_octets"] = None
            line["in_errors"] = None
            line["out_errors"] = None
            line["rx_mbps"] = None
            line["tx_mbps"] = None
            line["err_pct"] = None
            line["share"] = None
            line["poll_error"] = None
            line["ifindex_missing"] = False
            line["source"] = "snmp"
            label = found.get("descr") or found.get("name") or ("ifIndex %d" % ifindex)
            text = t("اتربط بواجهة تانية: ifIndex %d (%s) بدل %s") % (ifindex, label, old_index)
            self._wan_log_event({
                "line_id": line["id"], "line": line.get("name"), "at": now,
                "kind": "note", "cause": None, "source": "snmp", "text": text,
            })
            line["last_event"] = {"at": now, "kind": "note", "text": text, "source": "snmp"}
            self.save_wan()
            return self._wan_public_line(line), None

    def wan_interfaces(self):
        """كل الواجهات اللي الجهاز بيوريها + ربطها بالخطوط، للتشخيص."""
        with self.lock:
            settings = dict(self.settings)
            lines = [dict(line) for line in self.wan["lines"]]
        host = settings.get("snmp_host") or ""
        community = settings.get("snmp_community") or ""
        if not (host and community):
            return None, t("ظبط عنوان جهاز الـSNMP والـ community الأول")
        interfaces, error = snmp_interfaces({
            "host": host, "community": community, "port": settings.get("snmp_port") or 161,
        })
        if error:
            return None, error
        by_index = {}
        for line in lines:
            by_index.setdefault(int(line.get("ifindex") or 0), line)
        seen = set()
        rows = []
        for item in interfaces or []:
            index = int(item.get("ifindex") or 0)
            seen.add(index)
            mapped = by_index.get(index)
            # v1.7.7: نفس قاعدة القايمة في نافذة إضافة الخط: البورتات بس.
            # أي واجهة متربطة بخط قديم بيفضل ظاهر عشان يبان ربطها.
            if not (item.get("physical") or mapped):
                continue
            rows.append({
                "ifindex": index,
                "physical": bool(item.get("physical")),
                "descr": item.get("descr") or "",
                "name": item.get("name") or "",
                "alias": item.get("alias") or "",
                "oper": item.get("oper") or "unknown",
                "speed_mbps": item.get("speed_mbps"),
                "in_octets": item.get("in_octets"),
                "out_octets": item.get("out_octets"),
                "in_errors": item.get("in_errors"),
                "out_errors": item.get("out_errors"),
                "mapped_line": ({"id": mapped.get("id"), "name": mapped.get("name")} if mapped else None),
            })
        missing = []
        for line in lines:
            index = int(line.get("ifindex") or 0)
            if index in seen:
                continue
            haystack = (" ".join([row["descr"] + " " + row["name"] + " " + row["alias"] for row in rows])).lower()
            names = [value.lower() for value in self._wan_line_names(line) if value]
            guesses = [row["ifindex"] for row in rows
                       if not row["mapped_line"] and any(word and word in
                                                          (row["descr"] + " " + row["name"] + " " + row["alias"]).lower()
                                                          for word in names)]
            missing.append({
                "id": line.get("id"),
                "name": line.get("name"),
                "ifindex": index,
                "guesses": guesses,
                "guesses": guesses,
            })
        return {"interfaces": rows, "missing": missing, "host": host,
                "at": now_ts()}, None

    def wan_delete(self, line_id):
        with self.lock:
            for index, line in enumerate(self.wan["lines"]):
                if line.get("id") == line_id:
                    self.wan["lines"].pop(index)
                    self.save_wan()
                    return line, None
            return None, t("الخط مش موجود")

    def _wan_back_at(self, events, down_event):
        """وقت الرجوع اللي قفل حدث الوقوع ده (أول «رجع» بعده لنفس الخط)، أو None."""
        if (down_event.get("kind") or "") != "down":
            return None
        at = float(down_event.get("at") or 0)
        line_id = str(down_event.get("line_id") or "")
        best = None
        for ev in events:
            if (ev.get("kind") or "") != "up":
                continue
            if str(ev.get("line_id") or "") != line_id:
                continue
            when = float(ev.get("at") or 0)
            if when > at and (best is None or when < best):
                best = when
        return best

    def wan_events_page(self, offset=0, limit=100, line=None):
        """أحداث الخطوط، الأحدث الأول، مع ترقيم للتحميل التدريجي في الصفحة."""
        with self.lock:
            events = [dict(ev) for ev in (self.wan.get("events") or [])]
        events.reverse()
        if line:
            events = [ev for ev in events if str(ev.get("line") or "") == str(line)]
        total = len(events)
        unread = sum(1 for ev in events if not ev.get("read"))
        start = max(0, int(offset or 0))
        rows = []
        pairs = {}
        for line in self.wan["lines"]:
            pairs[str(line.get("id") or "")] = self._wan_pairing(line.get("id"))
        for ev in events[start:start + max(1, int(limit or 100))]:
            rows.append({
                "id": ev.get("id") or "",
                "line": ev.get("line") or "",
                "kind": ev.get("kind") or "note",
                "cause": ev.get("cause") or "",
                "at": ev.get("at"),
                "source": ev.get("source") or "",
                "text": ev.get("text") or "",
                "duration_s": ev.get("duration_s"),
                "err_pct": ev.get("err_pct"),
                "read": bool(ev.get("read")),
                # v1.8.3: وقت الرجوع والمدة لكل حدث وقوع، زي جدول الانقطاعات
                "back_at": self._wan_back_at(events, ev),
            })
        lines = []
        for item in self.wan.get("lines") or []:
            name = str(item.get("name") or "")
            if name and name not in lines:
                lines.append(name)
        return {"events": rows, "total": total, "unread_count": unread, "lines": lines}

    def wan_events_mark_read(self, ids=None, everything=False):
        """بيعلم أحداث الخطوط كمقروءة. everything=True معناها الكل."""
        wanted = set(str(item) for item in (ids or []))
        with self.lock:
            changed = 0
            for ev in self.wan.get("events") or []:
                if everything or str(ev.get("id") or "") in wanted:
                    if not ev.get("read"):
                        ev["read"] = True
                        changed += 1
            if changed:
                self.save_wan()
            return {"ok": True, "changed": changed,
                    "unread_count": sum(1 for ev in self.wan.get("events") or [] if not ev.get("read"))}

    def wan_events_delete(self, ids):
        wanted = set(str(item) for item in (ids or []))
        if not wanted:
            return {"ok": False, "error": "ids required", "removed": 0}
        with self.lock:
            before = len(self.wan.get("events") or [])
            self.wan["events"] = [ev for ev in self.wan.get("events") or []
                                  if str(ev.get("id") or "") not in wanted]
            removed = before - len(self.wan["events"])
            if removed:
                self.save_wan()
            return {"ok": True, "removed": removed,
                    "total": len(self.wan.get("events") or []),
                    "unread_count": sum(1 for ev in self.wan.get("events") or [] if not ev.get("read"))}

    def history_page(self, host_id=None, offset=0, limit=200):
        """سجل القراءات بالساعة (تفاصيل + تلخيص)، الأحدث الأول، مع ترقيم."""
        names = {str(h["id"]): (h.get("name") or "") for h in self.hosts}
        with self.lock:
            hot = {str(k): dict(v) for k, v in self.history.items()}
            roll = {str(k): dict(v) for k, v in self.rollup.items()}
        rows = []
        for host in set(list(hot.keys()) + list(roll.keys())):
            if host_id and host != str(host_id):
                continue
            merged = dict(roll.get(host) or {})
            merged.update(hot.get(host) or {})
            for hour, row in merged.items():
                rows.append((int(hour), host, row))
        rows.sort(key=lambda item: (item[0], item[1]), reverse=True)
        total = len(rows)
        start = max(0, int(offset or 0))
        out = []
        for hour, host, row in rows[start:start + max(1, int(limit or 200))]:
            ms_n = float(row[3]) if len(row) > 3 else 0.0
            out.append({
                "t": hour,
                "host_id": host,
                "host_name": names.get(host, ""),
                "checks": int(row[0]) + int(row[1]),
                "fails": int(row[1]),
                "ms": round(float(row[2]) / ms_n, 1) if ms_n > 0 else None,
                "max_ms": row[5] if len(row) > 5 else None,
                "down_s": int(round(float(row[4]) or 0.0)) if len(row) > 4 else 0,
            })
        return {"rows": out, "total": total,
                "hosts": [{"id": key, "name": value} for key, value in names.items()]}

    def _wan_log_event(self, event):
        event = dict(event)
        # v1.9.3: السجل بيعرض الاسم الشخصي، وإلا اسم البورت
        if event.get("line_id"):
            for item in self.wan.get("lines") or []:
                if str(item.get("id")) == str(event.get("line_id")):
                    event["line"] = wan_display_name(item)
                    break
        event["id"] = "we-" + uuid.uuid4().hex[:8]
        # v1.8.0: بنسيب كل أحداث الخطوط. المستخدم هو اللي بيمسحها.
        self.wan["events"] = self.wan["events"] + [event]
        return event

    def _wan_apply_sample(self, line, item, now, err_limit, with_addresses=True):
        """بيحدّث خط من قراءة SNMP ويرجع الأحداث اللي لازم تتبعت."""
        events = []
        # v1.9.3: هدف الـping بيتكتب بإيد المستخدم دلوقتي. جيت وي البورت
        # لسه بيتقرا من SNMP وبيتخزن (gw_ip) عشان أي مصدر تلقائي في المستقبل،
        # بس مش بيغيّر الهدف اللي المستخدم كتبه.
        gateway = str(item.get("gateway") or "").strip()
        if with_addresses:
            # v1.9.14: عناوين الواجهة نفسها بتتحفظ على الخط، عشان مطابقة
            # رسايل السوفوس بالعنوان تبقى ممكنة من غير أي كتابة من المستخدم.
            own_ips = [str(entry.get("ip") or "").strip() for entry in (item.get("ips") or [])
                       if str(entry.get("ip") or "").strip()]
            if own_ips:
                line["ips"] = own_ips
                line["ips_at"] = now
            if gateway:
                line["gw_ip"] = gateway
                line["gw_ip_at"] = now
                line["gw_stale"] = False
                # v1.9.4: البينج على الجيت وي اللي اتقرا من الـARP — مفيش خانة
                # بيكتبها المستخدم، فالهدف بيتحدّث لوحده كل ما القراءة تتغير.
                line["ping_target"] = gateway
                line["ping_auto"] = "arp"
                line["gw_rule"] = str(item.get("gateway_rule") or "")
                line["gw_candidates"] = list(item.get("gateway_candidates") or [])
            elif str(line.get("gw_ip") or "").strip():
                line["gw_stale"] = True
        line["descr"] = item.get("descr") or line.get("descr") or ""
        line["ifname"] = item.get("name") or line.get("ifname") or ""
        if item.get("speed_mbps"):
            line["speed_mbps"] = item.get("speed_mbps")
        line["poll_error"] = None

        prev_ts = line.get("last_poll")
        prev_in = line.get("in_octets")
        prev_out = line.get("out_octets")
        prev_in_err = line.get("in_errors")
        prev_out_err = line.get("out_errors")
        in_octets = item.get("in_octets")
        out_octets = item.get("out_octets")
        in_err = item.get("in_errors")
        out_err = item.get("out_errors")

        src = str(item.get("counters") or "none")
        prev_src = line.get("counter_src")
        if src != "none" and prev_ts and now > prev_ts and prev_in is not None and in_octets is not None:
            delta_t = float(now - prev_ts)
            d_in = in_octets - prev_in
            d_out = (out_octets if out_octets is not None else 0) - (prev_out or 0)
            if prev_src and prev_src != src:
                # مصدر العدادات اتغير (64-bit مقابل 32-bit) → الفرق بينهم مش رقم حقيقي
                line["rate_note"] = (t("مصدر العدادات اتغير (%s → %s) — بدأنا قياس جديد بدل ما نحسب فرق غلط")
                                     % (prev_src, src))
            elif d_in < 0 or d_out < 0:
                line["rate_note"] = t("عدادات رجعت لورا (reset) — بدأنا قياس جديد")
            elif delta_t >= 1.0:
                rx = (d_in * 8.0) / delta_t / 1e6
                tx = (d_out * 8.0) / delta_t / 1e6
                speed = float(line.get("speed_mbps") or 0)
                ceiling = (speed * 1.05) if speed else 100000.0
                if rx > ceiling or tx > ceiling:
                    line["rate_note"] = (t("قفزة غير منطقية في العدادات (%s Mbps على وصلة %s) — اتخطت "
                                         "وبدأنا قياس جديد") % (round(max(rx, tx), 1),
                                                              ("%d Mbps" % int(speed)) if speed else t("غير معروفة")))
                else:
                    line["rx_mbps"] = round(rx, 2)
                    line["tx_mbps"] = round(tx, 2)
                    line["rate_note"] = None
                    if prev_in_err is not None and in_err is not None:
                        d_err = max(0, in_err - prev_in_err) + max(0, (out_err or 0) - (prev_out_err or 0))
                        packets = (d_in + d_out) / AVG_PACKET_BYTES
                        line["err_pct"] = round(100.0 * d_err / max(1.0, packets + d_err), 3)
            else:
                line["rate_note"] = t("المدة بين القراءتين قصيرة أوي — استنينا القراءة اللي بعدها")
        line["counter_src"] = src

        if in_octets is not None:
            line["in_octets"] = in_octets
        if out_octets is not None:
            line["out_octets"] = out_octets
        if in_err is not None:
            line["in_errors"] = in_err
        if out_err is not None:
            line["out_errors"] = out_err
        line["last_poll"] = now
        if in_octets is None or out_octets is None:
            line["poll_error"] = (t("الفايروول بيرجع الواجهة بس مش بيرجع عدادات (ifTable/ifXTable) — "
                                  "الأرقام مش هتتحسب"))

        status = item.get("oper") or "unknown"
        previous = line.get("status") or "unknown"
        if status in ("up", "down"):
            if previous in ("unknown", "", None):
                line["status"] = status
                line["since"] = now
                line["last_change"] = now
            elif status != previous:
                gap = max(0.0, now - float(line.get("since") or now))
                line["status"] = status
                line["since"] = now
                line["last_change"] = now
                line["source"] = "snmp"
                iface = line.get("ifname") or line.get("descr") or ("ifIndex %s" % line.get("ifindex"))
                # v1.9.15: الزوج متماثل. العلم بيتحكم في التنبيه بدل نافذة
                # الـ180 ثانية اللي كانت بتكتم الوقوع وبتسيب الرجوع يتكلم.
                announced = self._wan_link_alert(line, status, now)
                event = {
                    "type": "wan_up" if status == "up" else "wan_down",
                    "line_id": line["id"],
                    "line": line["name"],
                    "iface": iface,
                    "ifindex": line.get("ifindex"),
                    "at": now,
                    "duration_s": round(gap, 1) if status == "up" else None,
                    "uptime_s": round(gap, 1) if status == "down" else None,
                    "source": "snmp",
                    "cause": "link",
                }
                if status == "down":
                    # v1.9.16: نفس التصنيف زي رسالة السوفوس
                    cause_kind, cause_note = self._wan_down_cause(line, now, "link")
                    event["cause_kind"] = cause_kind
                    event["cause_note"] = cause_note
                    event["public_ip"] = self._wan_public_ip(line)
                if announced:
                    events.append(event)
                line["last_event"] = {
                    "at": now,
                    "kind": "up" if status == "up" else "down",
                    "text": t("الواجهة %s %s (SNMP)") % (iface, t("رجعت") if status == "up" else t("وقعت")),
                    "source": "snmp",
                    "cause": "link",
                }
                self._wan_log_event({
                    "line_id": line["id"],
                    "line": line["name"],
                    "at": now,
                    "kind": "up" if status == "up" else "down",
                    "source": "snmp",
                    "text": t("الواجهة %s %s") % (iface, t("رجعت تشتغل") if status == "up" else t("وقعت")),
                    "duration_s": round(gap, 1) if status == "up" else None,
                    "cause": "link",
                })

        err_pct = line.get("err_pct")
        if err_limit and err_pct is not None and err_pct >= err_limit:
            last_alert = float(line.get("err_alert_at") or 0)
            if now - last_alert >= WAN_ERR_ALERT_GAP:
                line["err_alert_at"] = now
                events.append({
                    "type": "wan_error",
                    "line_id": line["id"],
                    "line": line["name"],
                    "iface": line.get("ifname") or line.get("descr") or "",
                    "at": now,
                    "err_pct": err_pct,
                    "limit": err_limit,
                    "source": "snmp",
                })
                self._wan_log_event({
                    "line_id": line["id"],
                    "line": line["name"],
                    "at": now,
                    "kind": "error_rate",
                    "source": "snmp",
                    "text": t("نسبة أخطاء %.2f%% (الحد %.2f%%)") % (err_pct, err_limit),
                })
        return events

    def wan_poll_now(self, only_line_id=None, with_ping=True, with_addresses=True):
        """بيقرا الخطوط من الجهاز. بيرجع (events, error).

        v1.9.3: only_line_id بيقرا خط واحد بس (زرار «تحديث» في الكارت)،
        والخطوط الموقوفة بتتخطى — مفيش قراءة ولا تنبيهات لحد ما ترجع.
        """
        with self.lock:
            settings = dict(self.settings)
            line_count = len(self.wan["lines"])
        if not line_count:
            return [], t("مفيش خطوط مضافة")
        host = settings.get("snmp_host") or ""
        community = settings.get("snmp_community") or ""
        if not (host and community):
            return [], t("ظبط عنوان جهاز الـSNMP والـ community الأول")
        interfaces, error = snmp_interfaces({
            "host": host,
            "community": community,
            "port": settings.get("snmp_port") or 161,
        }, with_addresses=with_addresses)
        now = now_ts()
        if error:
            with self.lock:
                previous = dict(self.wan.get("poll") or {})
                self.wan["poll"] = {
                    "at": now, "ok": False, "error": error,
                    "fails": int(previous.get("fails") or 0) + 1,
                    "last_ok_at": previous.get("last_ok_at"),
                }
                # v1.9.3: القراءة فشلت — بنسيب آخر جيت وي معروف ونعلّمه
                for line in self.wan["lines"]:
                    if str(line.get("gw_ip") or "").strip():
                        line["gw_stale"] = True
                self.save_wan()
            return (self.wan_ping_all(settings, only_line_id) or []) if with_ping else [], error
        by_index = {item["ifindex"]: item for item in interfaces}
        err_limit = float(settings.get("wan_err_pct") or 0)
        events = []
        with self.lock:
            missing = []
            for line in self.wan["lines"]:
                if line.get("paused"):
                    continue
                if only_line_id and str(line.get("id")) != str(only_line_id):
                    continue
                item = by_index.get(int(line.get("ifindex") or 0))
                if item is None:
                    line["poll_error"] = t("الواجهة رقم %s مش موجودة على الجهاز") % line.get("ifindex")
                    line["ifindex_missing"] = True
                    missing.append({"line_id": line.get("id"), "line": line.get("name"),
                                    "ifindex": line.get("ifindex")})
                    continue
                line["ifindex_missing"] = False
                events.extend(self._wan_apply_sample(line, item, now, err_limit,
                                                     with_addresses=with_addresses))
            events.extend(self._wan_detect_shift(now))
            self.wan["poll"] = {"at": now, "ok": True, "error": None, "missing": missing,
                                "iface_count": len(interfaces), "fails": 0, "last_ok_at": now}
            self.save_wan()
        if with_ping:
            events.extend(self.wan_ping_all(settings, only_line_id) or [])
        return events, None

    def wan_ping_all(self, settings, only_line_id=None):
        """بيعمل ping لهدف كل خط (الراوتر/الجيت واي) في نفس الدورة."""
        with self.lock:
            jobs = []
            for line in self.wan["lines"]:
                if line.get("paused"):
                    continue
                if only_line_id and str(line.get("id")) != str(only_line_id):
                    continue
                # v1.9.3: مفيش fallback لعنوان الفايروول — من غير جيت وي
                # معروف مفيش بينج خالص، والسطر بيفضل «لسه».
                target = str(line.get("ping_target") or "").strip()
                host = str(settings.get("snmp_host") or "").strip()
                # v1.9.3: البينج على الهدف اللي المستخدم كتبه — مفيش هدف مفيش بينج
                if not target:
                    continue
                jobs.append((line.get("id"), target))
        if not jobs:
            return
        results = {}
        for line_id, target in jobs:
            if not target:
                continue
            ok, ms, err = check_ping(target, 1.5)
            results[line_id] = {"ok": bool(ok), "ms": ms, "error": err, "target": target, "at": now_ts()}
        if not results:
            return []
        events = []
        with self.lock:
            for line in self.wan["lines"]:
                res = results.get(line.get("id"))
                if not res:
                    continue
                previous = line.get("ping_ok")
                line["ping_ok"] = res["ok"]
                line["ping_ms"] = res["ms"]
                line["ping_error"] = res["error"]
                line["ping_at"] = res["at"]
                line["ping_used"] = res["target"]
                # v1.8.5: تنبيه أول ما الراوتر يقع أو يرجع. أول قراءة بعد
                # التشغيل مش تغيير، فمش بتنبه.
                if previous is None or bool(previous) == bool(res["ok"]):
                    continue
                line["router_since"] = res["at"]
                # v1.9.13: وقت وقوع الراوتر بيتحفظ عشان تنبيه الرجوع يقول
                # الخط كان واقف قد إيه، بدل ما الرقم يضيع مع آخر قراءة.
                # v1.9.15: الزوج متماثل — الرجوع بيتقال بس لو كان فيه وقوع
                # معلن، ولو البرنامج قام والراوتر واقع من الأول مفيش تنبيه
                # رجوع لوحده (الحالة بتبان على الكارت).
                down_at = line.get("router_down_at")
                down_for = None
                if res["ok"]:
                    if not line.get("router_alert"):
                        continue
                    if down_at:
                        down_for = round(max(0.0, float(res["at"]) - float(down_at)), 1)
                    line["router_alert"] = False
                    line["router_down_at"] = None
                else:
                    if line.get("router_alert"):
                        continue
                    line["router_alert"] = True
                    line["router_down_at"] = res["at"]
                events.append({
                    "type": "wan_router_up" if res["ok"] else "wan_router_down",
                    "line_id": line.get("id"),
                    "line": line.get("name"),
                    "iface": line.get("ifname") or "",
                    "ifindex": line.get("ifindex"),
                    "at": res["at"],
                    "duration_s": down_for,
                    "cause": "router",
                    "target": res["target"],
                    "public_ip": self._wan_public_ip(line),
                    "source": "ping",
                })
            self.save_wan()
        return events

    def wan_set_paused(self, line_id, paused):
        """v1.9.3: إيقاف أو تشغيل مراقبة خط واحد.

        الموقوف مش بيتقرا ومش بيتعمله ping ومش بيبعت تنبيهات، وحالته في
        الكارت بتبقى «موقوف». الرجوع بيرجّعه زي ما كان.
        """
        with self.lock:
            for line in self.wan["lines"]:
                if str(line.get("id")) != str(line_id):
                    continue
                line["paused"] = bool(paused)
                line["paused_at"] = now_ts() if paused else None
                self.save_wan()
                return self._wan_public_line(line), None
        return None, t("الخط مش موجود")

    def wan_poll_line(self, line_id):
        """v1.9.3: قراءة فورية لخط واحد بس."""
        return self.wan_poll_now(only_line_id=line_id)

    def _active_wan_line(self):
        """بيرجع (اسم الخط, سبب الترشيح) للخط اللي شايل الترافيك دلوقتي.

        مش بنقدر نفحص خط معيّن لوحده من الجهاز، فبنعرف الخط النشط من:
        آخر رسالة جيت واي من السوفوس، وبعدها أعلى حركة رفع في آخر قراءة.
        """
        lines = [line for line in self.wan["lines"] if isinstance(line, dict)]
        if not lines:
            return "", ""
        best = None
        for line in lines:
            since = line.get("net_since")
            if line.get("net_status") == "up" and since and line.get("status") != "down":
                if best is None or float(since) > float(best.get("net_since") or 0):
                    best = line
        if best is not None:
            return str(best.get("name") or ""), t("آخر رسالة جيت واي من السوفوس")
        up_lines = [line for line in lines if line.get("status") == "up"]
        moving = [line for line in up_lines if line.get("tx_mbps") is not None]
        if moving:
            top = max(moving, key=lambda item: float(item.get("tx_mbps") or 0))
            return str(top.get("name") or ""), t("أعلى حركة رفع في آخر قراءة")
        if len(up_lines) == 1:
            return str(up_lines[0].get("name") or ""), t("الخط الوحيد الشغال")
        if up_lines:
            return str(up_lines[0].get("name") or ""), t("أول خط شغال")
        return "", ""

    def _shift_rows(self, now=None):
        """لقطة نصيب كل خط من الترافيك (بتتستخدم في الكشف الحقيقي والفحص الذاتي)."""
        now = now or now_ts()
        try:
            interval = float(self.settings.get("snmp_interval") or 30)
        except (TypeError, ValueError):
            interval = 30.0
        max_age = max(WAN_COUNTER_MAX_AGE, interval * 4.0)
        rows = []
        for line in self.wan["lines"]:
            last = line.get("last_poll")
            age = round(now - float(last), 1) if last else None
            has_numbers = line.get("rx_mbps") is not None and line.get("tx_mbps") is not None
            fresh = bool(has_numbers and not line.get("ifindex_missing")
                         and age is not None and age <= max_age)
            used = (float(line.get("rx_mbps") or 0) + float(line.get("tx_mbps") or 0)) if fresh else 0.0
            reason = ""
            if line.get("ifindex_missing"):
                reason = t("الواجهة مش موجودة على الجهاز")
            elif not has_numbers:
                reason = t("مفيش قراءة عدادات")
            elif age is None:
                reason = t("مفيش وقت قراءة")
            elif age > max_age:
                reason = t("العدادات واقفة من %s ثانية") % int(age)
            # v1.9.19: البورت واسم الجيت وي مع كل صف، عشان تنبيه التحويل
            # يقول «Port4 - Fiber Line A» بدل اسم الخط لوحده.
            port = str(line.get("port_label") or "").strip()
            if not port:
                try:
                    _idx = int(line.get("ifindex") or 0)
                except Exception:
                    _idx = 0
                port = ("Port%d" % _idx) if _idx > 0 else ""
            gw_name = str(line.get("sophos_name") or "").strip()
            if not gw_name:
                entry = self.sophos_gateway_for(line) or {}
                gw_name = str(entry.get("name") or "").strip()
            rows.append({
                "id": line.get("id"),
                "name": line.get("name"),
                "port": port,
                "gw": gw_name,
                "ifindex": line.get("ifindex"),
                "used": round(used, 3),
                "fresh": fresh,
                "missing": bool(line.get("ifindex_missing")),
                "age": age,
                "max_age": round(max_age, 1),
                "reason": reason,
                "rate_note": line.get("rate_note") or "",
                "status": line.get("status") or "unknown",
            })
        return rows

    def evaluate_shift(self, rows, state, pending, shift_alert_at, now, settle, gap):
        """منطق كشف التحويل كدالة نقية: نفس الكود للكشف الحقيقي والفحص الذاتي.

        state: الخط المؤكد إنه شايل الترافيك {line_id, line, since}
        pending: تحويل مرشح لسه بيتأكد {line_id, line, since, from_id, from_line}
        """
        checks = []

        def add(name, actual, required, ok):
            checks.append({"name": name, "actual": actual, "required": required, "ok": bool(ok)})

        state = dict(state or {})
        pending = dict(pending or {})
        # v1.9.22: الهوية مش الاسم. نفس الواجهة ممكن تكون متسجلة على أكتر من
        # خط (خط قديم اتضاف من جديد)، فبنحتفظ بصف واحد لكل ifIndex قبل أي مقارنة.
        by_iface = {}
        deduped = []
        for row in rows:
            key = row.get("ifindex") or ("id:" + str(row.get("id")))
            prev = by_iface.get(key)
            if prev is None:
                by_iface[key] = row
                deduped.append(row)
            elif row.get("fresh") and not prev.get("fresh"):
                deduped[deduped.index(prev)] = row
                by_iface[key] = row
        rows = deduped
        fresh = [row for row in rows if row["fresh"]]
        add(t("خطوط عندها عدادات حديثة"), len(fresh), "≥ 2", len(fresh) >= 2)
        total = round(sum(row["used"] for row in fresh), 3)
        add(t("إجمالي الترافيك (Mbps)"), total, "≥ 0.05", total >= 0.05)
        shares = {}
        if total > 0:
            for row in rows:
                shares[row["id"]] = round(100.0 * row["used"] / total, 1) if row["fresh"] else 0.0
        top = None
        if shares:
            top = max(rows, key=lambda row: shares.get(row["id"], 0.0))
        top_id = (top or {}).get("id")
        top_name = (top or {}).get("name") or "—"
        state_id = state.get("line_id")
        known_ids = {row["id"] for row in rows}
        if state_id and state_id not in known_ids:
            # v1.9.22: الخط اللي في الحالة مش موجود في القراءات الحالية (اتشال
            # أو اتضاف من جديد بـid تاني). ده مش تحويل ترافيك — بنتبنى الحالة
            # الجديدة من غير تنبيه، عشان مايطلعش «تحول» بين خط قديم ونسخته.
            state = ({"line_id": top_id, "line": top_name, "since": now,
                      "ifindex": (top or {}).get("ifindex"),
                      "gw": (top or {}).get("gw") or ""} if top_id else {})
            state_id = state.get("line_id")
            pending = {}

        if state_id and top_id and top_id != state_id:
            if pending.get("line_id") != top_id:
                pending = {"line_id": top_id, "line": top_name, "since": now,
                           "from_id": state_id, "from_line": state.get("line")}
        elif pending:
            pending = {}
        if not state_id and top_id:
            state = {"line_id": top_id, "line": top_name, "since": now,
                     "ifindex": (top or {}).get("ifindex"),
                     "gw": (top or {}).get("gw") or ""}
            state_id = top_id
            pending = {}

        add(t("الخط النشط دلوقتي"), top_name,
            t("غير اللي قبلها (%s)") % (state.get("line") or t("لسه مفيش")),
            bool(state_id and top_id and top_id != state_id))
        top_share = shares.get(top_id, 0.0)
        add(t("نصيب الخط الجديد"), "%s%%" % top_share, "≥ 50%", top_share >= 50)
        old_row = next((row for row in rows if row["id"] == (pending.get("from_id") or state_id)), None)
        old_share = shares.get(pending.get("from_id") or state_id, 0.0)
        add(t("نصيب الخط القديم"), "%s%%" % old_share, "≤ 15%", old_share <= 15)
        held = round(now - float(pending.get("since") or now), 1) if pending else 0.0
        add(t("مدة استقرار الوضع الجديد (ثانية)"), held if pending else "—",
            "≥ %s" % int(settle), bool(pending) and held >= settle)
        if shift_alert_at:
            quiet_for = round(now - float(shift_alert_at), 1)
            add(t("من آخر تنبيه تحويل (ثانية)"), quiet_for, "≥ %s" % int(gap), quiet_for >= gap)
        else:
            add(t("من آخر تنبيه تحويل (ثانية)"), t("لسه مفيش تنبيه"), "≥ %s" % int(gap), True)

        event = None
        # v1.9.22: التحويل لازم يكون بين خطين مختلفين فعلًا: مش نفس الواجهة،
        # ومش نفس الجيت وي، والخط القديم لسه بيقرا عدادات (خط وقف القراءة مش
        # تحويل — ده وقوع وليه تنبيهه).
        old_if = (old_row or {}).get("ifindex") or state.get("ifindex")
        top_if = (top or {}).get("ifindex")
        try:
            same_interface = bool(top_if and old_if and int(top_if) == int(old_if))
        except (TypeError, ValueError):
            same_interface = False
        old_gw = str((old_row or {}).get("gw") or state.get("gw") or "").strip().lower()
        top_gw = str((top or {}).get("gw") or "").strip().lower()
        same_gateway = bool(old_gw and top_gw and old_gw == top_gw)
        old_fresh = bool(old_row and old_row.get("fresh"))
        add(t("الخط القديم لسه بيقرا عدادات"), old_fresh, t("آه"), old_fresh)
        add(t("خطين مختلفين"), not (same_interface or same_gateway),
            t("مش نفس الواجهة ولا نفس الجيت وي"), not (same_interface or same_gateway))
        if pending and all(check["ok"] for check in checks):
            from_name = (old_row or {}).get("name") or pending.get("from_line") or t("خط مش معروف")
            text = t("الترافيك اتحول من %s لـ %s (من عدادات الواجهات)") % (from_name, top_name)
            event = {
                "type": "wan_failover", "line_id": top_id, "line": top_name,
                "at": now, "cause": "traffic", "source": "snmp", "text": text,
                "from_line": from_name, "from_share": old_share, "to_share": top_share,
                "line_port": (top or {}).get("port") or "",
                "line_gw": (top or {}).get("gw") or "",
                "from_port": (old_row or {}).get("port") or "",
                "from_gw": (old_row or {}).get("gw") or "",
            }
            state = {"line_id": top_id, "line": top_name, "since": now,
                     "ifindex": (top or {}).get("ifindex"),
                     "gw": (top or {}).get("gw") or ""}
            pending = {}
        diag = {"at": now, "rows": rows, "shares": shares, "checks": checks,
                "event": bool(event), "top": top_name,
                "state": state.get("line"), "pending": pending.get("line"),
                "settle": settle, "gap": gap}
        return event, diag, state, pending

    def _wan_detect_shift(self, now):
        """بيكشف تحويل الترافيك بين الخطوط من غير syslog (نصيب كل خط من الترافيك)."""
        rows = self._shift_rows(now)
        state = dict(self.wan.get("active_share") or {})
        pending = dict(self.wan.get("shift_pending") or {})
        event, diag, new_state, new_pending = self.evaluate_shift(
            rows, state, pending, self.wan.get("shift_alert_at"), now,
            WAN_SHIFT_SETTLE, WAN_SHIFT_GAP)
        for line in self.wan["lines"]:
            if line.get("id") in diag["shares"]:
                line["share"] = diag["shares"][line.get("id")]
        self.wan["shift_debug"] = diag
        self.wan["active_share"] = new_state
        self.wan["shift_pending"] = new_pending
        events = []
        if event:
            self.wan["shift_alert_at"] = now
            self._wan_log_event({
                "line_id": event["line_id"], "line": event["line"], "at": now,
                "kind": "failover", "cause": "traffic", "source": "snmp", "text": event["text"],
            })
            for line in self.wan["lines"]:
                if line.get("id") == event["line_id"]:
                    line["last_event"] = {"at": now, "kind": "failover", "text": event["text"],
                                          "source": "snmp", "cause": "traffic"}
            health = dict(self.wan.get("alert_health") or {})
            health["last_event_at"] = now
            health["last_event_type"] = "wan_failover"
            health["last_event_text"] = event["text"]
            self.wan["alert_health"] = health
            events.append(event)
        return events

    def wan_selftest(self):
        """فحص ذاتي لكشف التحويل بمُدخل مصطنع — بيوري كل شرط وقيمته الفعلية."""
        now = now_ts()
        with self.lock:
            names = [line.get("name") or (t("خط %d") % (index + 1))
                     for index, line in enumerate(self.wan["lines"])]
        first = names[0] if names else t("الخط أ")
        second = names[1] if len(names) > 1 else t("الخط ب")
        rows_before = [
            {"id": "test-a", "name": first, "used": 0.75, "fresh": True, "missing": False, "status": "up"},
            {"id": "test-b", "name": second, "used": 0.0, "fresh": True, "missing": False, "status": "up"},
        ]
        rows_after = [
            {"id": "test-a", "name": first, "used": 0.0, "fresh": True, "missing": False, "status": "down"},
            {"id": "test-b", "name": second, "used": 0.75, "fresh": True, "missing": False, "status": "up"},
        ]
        rows_stale = [
            {"id": "test-a", "name": first, "used": 0.0, "fresh": False, "missing": False,
             "age": 900.0, "max_age": WAN_COUNTER_MAX_AGE, "reason": t("العدادات واقفة"), "status": "up"},
            {"id": "test-b", "name": second, "used": 0.0, "fresh": False, "missing": False,
             "age": 900.0, "max_age": WAN_COUNTER_MAX_AGE, "reason": t("العدادات واقفة"), "status": "up"},
        ]
        settle = WAN_SHIFT_SETTLE
        gap = WAN_SHIFT_GAP
        state = {"line_id": "test-a", "line": first, "since": now - 600}
        shift_at = now - (gap + 60)
        event_before, diag_before, _, _ = self.evaluate_shift(
            rows_before, state, {}, shift_at, now, settle, gap)
        held_pending = {"line_id": "test-b", "line": second, "since": now - (settle + 10),
                        "from_id": "test-a", "from_line": first}
        event_after, diag_after, _, _ = self.evaluate_shift(
            rows_after, state, held_pending, shift_at, now, settle, gap)
        short_pending = {"line_id": "test-b", "line": second, "since": now - 5,
                         "from_id": "test-a", "from_line": first}
        event_short, diag_short, _, _ = self.evaluate_shift(
            rows_after, state, short_pending, shift_at, now, settle, gap)
        event_stale, diag_stale, _, _ = self.evaluate_shift(
            rows_stale, state, held_pending, shift_at, now, settle, gap)
        event_gap, diag_gap, _, _ = self.evaluate_shift(
            rows_after, state, held_pending, now - 10, now, settle, gap)
        preview = build_wan_text([event_after]) if event_after else ""
        ok = (not event_before and event_after and not event_short
              and not event_stale and not event_gap)
        return {
            "at": now,
            "thresholds": {"settle": settle, "gap": gap},
            "scenarios": [
                {"id": "before", "title": t("الوضع الطبيعي (نفس الخط شايل الترافيك)"),
                 "diag": diag_before, "event": bool(event_before)},
                {"id": "after", "title": t("تحويل حقيقي مستقر %d ثانية") % int(settle + 10),
                 "diag": diag_after, "event": bool(event_after)},
                {"id": "too_fast", "title": t("تحويل سريع من غير استقرار %d ثانية") % int(settle),
                 "diag": diag_short, "event": bool(event_short)},
                {"id": "stale", "title": t("عدادات واقفة/قديمة (زي الحالة اللي شوفتها)"),
                 "diag": diag_stale, "event": bool(event_stale)},
                {"id": "gap", "title": t("تحويل تاني بعد 10 ثواني من تنبيه (لازم يتمنع)"),
                 "diag": diag_gap, "event": bool(event_gap)},
            ],
            "live": self._shift_rows(now),
            "verdict": (t("كشف التحويل شغال: الحالة الطبيعية مطلعتش تنبيه، والتحويل الحقيقي طلّع تنبيه، "
                        "والتحويل السريع والعدادات الواقفة والتنبيه المكرر اتمنعوا") if ok
                        else t("في شرط مش متوقع — بص على الجدول تحت")),
            "preview": preview,
        }

    def _net_signal_bad(self, state, fails_needed, min_down, now):
        """إشارة واحدة بقت «واقعة»: فشل متكرر + استمرار المدة."""
        if not state or state.get("ok") is None:
            return False
        if state.get("ok"):
            return False
        if int(state.get("fails") or 0) < fails_needed:
            return False
        return (now - float(state.get("first_fail_at") or now)) >= min_down

    def net_check_now(self):
        """فحص HTTP للإنترنت من الجهاز ده (بوابة المشغّل بتفشّله)."""
        with self.lock:
            settings = dict(self.settings)
            if not settings.get("net_check_enabled"):
                return []
            targets = [item.strip() for item in str(settings.get("net_check_targets") or "").split(",") if item.strip()]
        if not targets:
            return []

        results = []
        any_ok = False
        for url in targets:
            if not url.lower().startswith(("http://", "https://")):
                url = "http://" + url
            ok, ms, detail, portal = check_net_target(url)
            results.append({"url": url, "ok": bool(ok), "ms": ms, "detail": detail or "", "portal": bool(portal)})
            if ok:
                any_ok = True
                break

        now = now_ts()
        with self.lock:
            net = self.wan.setdefault("net", {})
            net["at"] = now
            net["checks"] = int(net.get("checks") or 0) + 1
            net["results"] = results
            net["ok"] = bool(any_ok)
            if any_ok:
                good = [item for item in results if item["ok"]][0]
                net["ms"] = good.get("ms")
                net["target"] = good.get("url")
                net["detail"] = ""
                net["portal"] = False
                net["fails"] = 0
                net["first_fail_at"] = None
                net["ok_at"] = now
            else:
                fails = int(net.get("fails") or 0) + 1
                net["fails"] = fails
                if fails == 1:
                    net["first_fail_at"] = now
                first = [item for item in results if item]
                net["detail"] = first[0].get("detail") if first else ""
                net["portal"] = any(item.get("portal") for item in results)
                net["target"] = first[0].get("url") if first else ""
                net["ms"] = None
            events = self._net_alert_tick(now)
            self.save_wan()
        return events

    def net_ping_now(self):
        """ping على الإنترنت نفسه — إشارة مستقلة عن الـHTTP وعن ping الراوتر."""
        with self.lock:
            settings = dict(self.settings)
            if not settings.get("net_ping_enabled"):
                return []
            target = str(settings.get("net_ping_target") or "8.8.8.8").strip() or "8.8.8.8"
        ok, ms, error = check_ping(target, 2.0)
        now = now_ts()
        with self.lock:
            net = self.wan.setdefault("net", {})
            ping = net.setdefault("ping", {})
            ping["at"] = now
            ping["target"] = target
            ping["ok"] = bool(ok)
            if ok:
                ping["ms"] = ms
                ping["error"] = None
                ping["fails"] = 0
                ping["first_fail_at"] = None
                ping["ok_at"] = now
            else:
                ping["ms"] = None
                ping["error"] = error or t("مفيش رد")
                fails = int(ping.get("fails") or 0) + 1
                ping["fails"] = fails
                if fails == 1:
                    ping["first_fail_at"] = now
            events = self._net_alert_tick(now)
            self.save_wan()
        return events

    def _active_line_ping(self):
        """ping الراوتر بتاع الخط اللي شايل الترافيك."""
        line_name, why = self._active_wan_line()
        if not line_name:
            return {"line": "", "ok": None, "ms": None, "at": None, "target": ""}
        for line in self.wan["lines"]:
            if line.get("name") == line_name:
                return {"line": line_name, "ok": line.get("ping_ok"), "ms": line.get("ping_ms"),
                        "at": line.get("ping_at"), "target": line.get("ping_used") or line.get("ping_target") or ""}
        return {"line": line_name, "ok": None, "ms": None, "at": None, "target": ""}

    def _net_alert_tick(self, now):
        """قرار الإنترنت من الإشارتين مع بعض: HTTP و ping 8.8.8.8."""
        net = self.wan.setdefault("net", {})
        settings = dict(self.settings)
        fails_needed = max(1, int(settings.get("net_check_fails") or 3))
        min_down = max(0.0, float(settings.get("net_check_min_down") or 0))
        http_on = bool(settings.get("net_check_enabled"))
        ping_on = bool(settings.get("net_ping_enabled"))
        ping = net.get("ping") or {}
        http_bad = http_on and self._net_signal_bad(net, fails_needed, min_down, now)
        ping_bad = ping_on and self._net_signal_bad(ping, fails_needed, min_down, now)
        # الـHTTP هو الحكم لما يكون شغال: ممكن الـping يعدي وبوابة المشغّل ترد
        down = http_bad or (ping_bad and not http_on)
        line_name, why = self._active_wan_line()
        net["active_line"] = line_name
        net["active_why"] = why
        router = self._active_line_ping()
        events = []
        if down and not net.get("alert"):
            net["alert"] = True
            net["down_at"] = now
            net["up_at"] = None
            detail = net.get("detail") or t("مفيش رد")
            event = {
                "type": "net_down", "line_id": None, "line": t("كل الشبكة"), "at": now,
                "cause": "global", "source": "http" if http_bad else "ping",
                "fails": int(net.get("fails") or 0),
                "elapsed_s": round(now - float(net.get("first_fail_at") or now), 1),
                "last_ok_at": net.get("ok_at"),
                "portal": bool(net.get("portal")),
                "text": detail,
                "active_line": line_name, "active_why": why,
                "http_ok": net.get("ok"), "http_detail": detail,
                "ping_ok": ping.get("ok"), "ping_ms": ping.get("ms"),
                "ping_target": ping.get("target") or "",
                "ping_error": ping.get("error") or "",
                "router_ok": router.get("ok"), "router_ms": router.get("ms"),
                "router_target": router.get("target") or "",
            }
            self._wan_log_event({
                "line_id": None, "line": t("كل الشبكة"), "at": now, "kind": "down",
                "cause": "global", "source": event["source"],
                "text": t("الإنترنت واقع من جهاز الأداة — %s") % detail,
            })
            events.append(event)
        elif net.get("alert") and not down:
            down_at = float(net.get("down_at") or now)
            duration = round(max(0.0, now - down_at), 1)
            net["alert"] = False
            net["up_at"] = now
            net["down_at"] = None
            event = {
                "type": "net_up", "line_id": None, "line": t("كل الشبكة"), "at": now,
                "duration_s": duration, "cause": "global", "source": "http",
                "text": t("الفحص من جهاز الأداة نجح تاني"),
                "active_line": line_name, "active_why": why,
                "http_ok": net.get("ok"), "ping_ok": ping.get("ok"), "ping_ms": ping.get("ms"),
                "ping_target": ping.get("target") or "",
                "router_ok": router.get("ok"), "router_ms": router.get("ms"),
                "router_target": router.get("target") or "",
            }
            self._wan_log_event({
                "line_id": None, "line": t("كل الشبكة"), "at": now, "kind": "up",
                "cause": "global", "source": "http", "duration_s": duration,
                "text": t("الإنترنت رجع — الفحص من جهاز الأداة نجح"),
            })
            events.append(event)
        return events

    def net_public(self):
        with self.lock:
            net = dict(self.wan.get("net") or {})
            settings = dict(self.settings)
            line_name, why = self._active_wan_line()
        results = net.get("results") or []
        ping_state = dict(net.get("ping") or {})
        router = self._active_line_ping()
        http_on = bool(settings.get("net_check_enabled"))
        ping_on = bool(settings.get("net_ping_enabled"))

        def signal(sid, label, ok, ms, at, detail="", extra=None):
            item = {"id": sid, "label": label, "ok": ok, "ms": ms, "at": at, "detail": detail}
            if extra:
                item.update(extra)
            return item

        signals = []
        if http_on:
            signals.append(signal("http", t("فحص HTTP"), net.get("ok"), net.get("ms"), net.get("at"),
                                  net.get("detail") or ""))
        if ping_on:
            signals.append(signal("ping", "ping %s" % (ping_state.get("target") or settings.get("net_ping_target") or "8.8.8.8"),
                                  ping_state.get("ok"), ping_state.get("ms"), ping_state.get("at"),
                                  ping_state.get("error") or ""))
        if router.get("line"):
            signals.append(signal("router", t("راوتر الخط النشط (%s)") % router.get("line"),
                                  router.get("ok"), router.get("ms"), router.get("at"),
                                  "", {"line": router.get("line"), "target": router.get("target")}))

        failing = [item["label"] for item in signals if item["ok"] is False]
        unknown = [item["label"] for item in signals if item["ok"] is None]
        alert = bool(net.get("alert"))
        if alert:
            state = "down"
            text = t("الإنترنت واقع — ") + t("، ").join(failing) + t(" فشل")
            if not failing:
                text = t("الإنترنت واقع")
        elif failing:
            state = "mixed"
            text = t("الإشارات مش متفقين — فاشل: ") + t("، ").join(failing)
            working = [item["label"] for item in signals if item["ok"] is True]
            if working:
                text += t(" · شغال: ") + t("، ").join(working)
        elif unknown and len(unknown) == len(signals):
            state = "unknown"
            text = t("لسه مفيش فحص")
        elif unknown:
            state = "partial"
            text = t("مستني نتيجة: ") + t("، ").join(unknown)
        else:
            state = "up"
            text = t("التلات إشارات متفقين: الإنترنت شغال") if len(signals) >= 3 else t("الإشارات شغالة")
        verdict = {"state": state, "text": text, "failing": failing, "unknown": unknown}

        return {
            "enabled": bool(settings.get("net_check_enabled")) or ping_on,
            "at": net.get("at"),
            "ok": net.get("ok"),
            "alert": bool(net.get("alert")),
            "ms": net.get("ms"),
            "detail": net.get("detail") or "",
            "portal": bool(net.get("portal")),
            "fails": int(net.get("fails") or 0),
            "fails_needed": int(settings.get("net_check_fails") or 3),
            "min_down": int(settings.get("net_check_min_down") or 0),
            "interval": int(settings.get("net_check_interval") or 20),
            "down_at": net.get("down_at"),
            "up_at": net.get("up_at"),
            "ok_at": net.get("ok_at"),
            "targets": [item.strip() for item in str(settings.get("net_check_targets") or "").split(",") if item.strip()],
            "results": results,
            "active_line": line_name,
            "active_why": why,
            "ping": {
                "enabled": bool(settings.get("net_ping_enabled")),
                "target": ping_state.get("target") or settings.get("net_ping_target") or "8.8.8.8",
                "interval": int(settings.get("net_ping_interval") or 15),
                "ok": ping_state.get("ok"),
                "ms": ping_state.get("ms"),
                "fails": int(ping_state.get("fails") or 0),
                "at": ping_state.get("at"),
                "error": ping_state.get("error") or "",
                "ok_at": ping_state.get("ok_at"),
            },
            "router": router,
            "signals": signals,
            "verdict": verdict,
        }

    def _sophos_capture(self, parsed, text, now):
        """v1.8.3: بيسجل اسم الجيت وي اللي جه في رسالة السوفوس وحالته.

        الاسم هو اللي بيربط الرسالة بالخط بعد كده، والبورت بيتاخد من الاسم لو
        شايله (DHCP_Port2_GW). الرسالة نفسها مفيهاش IP ولا رقم إنترفيس.
        """
        if (parsed.get("scope") or "") != "gateway":
            return None
        fields = parsed.get("fields") or {}
        # v1.9.21: الاسم بيتنضّف قبل ما يتخزن، فقايمة الاقتراحات متشيلش بقايا
        # نص السوفوس الخام (timestamp=، con_name=).
        name = sophos_name_clean(fields.get("gatewayname"))
        if not name:
            for item in (parsed.get("names") or []):
                name = sophos_name_clean(item)
                if name:
                    break
        if not name:
            return None
        direction = parsed.get("direction")
        state = ("down" if direction in ("down", "failover")
                 else ("up" if direction == "up" else ""))
        store = self.wan.setdefault("sophos", {})
        entry = dict(store.get(name) or {})
        entry["name"] = name
        entry["port"] = sophos_port_from_name(name)
        if state and entry.get("state") != state:
            entry["since"] = now
            entry["state"] = state
        entry["at"] = now
        entry["text"] = (parsed.get("status") or text or "").strip()[:220]
        store[name] = entry
        self._sophos_rename_line(name, entry.get("port"), now)
        return entry

    def _wan_learn_gateway(self, parsed, now):
        """v1.9.3: اسم الجيت وي بيتعلم من سطر ترافيك، بالبورت الخارجي.

        الاسم بيتحفظ في كلمات الخط وفي sophos_name. لو الاسم اتغيّر في
        السوفوس، السطر الجاي بيمسح القديم ويحل محلّه — فالاسم القديم بيبطّل
        يطابق على طول.
        """
        got = sophos_traffic_gateway(parsed)
        if not got:
            return None
        out_iface, name = got
        name = sophos_name_clean(name)
        if not name:
            return None
        target = None
        for line in self.wan.get("lines") or []:
            keys = {str(line.get(k) or "").strip() for k in ("name", "port_label", "ifname", "descr")}
            if out_iface in keys:
                target = line
                break
        if target is None:
            return None
        old_name = str(target.get("sophos_name") or "").strip()
        if old_name == name:
            target["gw_name_at"] = now
            return target
        # v1.9.14: مفيش كلمات مفتاحية — اسم الجيت وي بيتسجل كربط على الخط بس
        target["gw_words"] = name
        target["gw_name_at"] = now
        target["gw_words"] = name
        target["gw_name_at"] = now
        target["sophos_name"] = name
        try:
            self._wan_log_event({"line_id": target.get("id"), "line": wan_display_name(target),
                                 "at": now, "kind": "note", "cause": None, "source": "syslog",
                                 "text": t("اسم الجيت وي من سطر الترافيك: %s") % name})
        except Exception:
            pass
        self.save_wan()
        return target

    def _sophos_rename_line(self, gateway_name, gateway_port, now):
        """v1.8.4: اسم الخط بيتاخد من اسم الجيت وي اللي في رسايل السوفوس.

        لو الاسم لسه متولّد تلقائي (PortN) أو جاي من السوفوس، أي اسم جيت وي
        جديد على نفس البورت بيحدّث الاسم لوحده. لو المستخدم كتب الاسم بإيده،
        الاسم مبيتغيّرش: بنسجّل الاسم الجديد في sophos_name_new والكارت بيعرضه
        بسطر وزرار «استخدم الاسم الجديد».
        """
        name = str(gateway_name or "").strip()
        if not name:
            return None
        target = None
        for line in self.wan.get("lines") or []:
            if str(line.get("sophos_name") or "") == name:
                target = line
                break
            if gateway_port and int(line.get("ifindex") or 0) == int(gateway_port):
                target = line
                break
        if target is None:
            return None
        old_name = str(target.get("name") or "")
        # v1.8.4: الاسم اللي المستخدم كتبه بإيده مبيتغيّرش أبدًا. بنسجّل الاسم
        # الجديد من السوفوس ونعرضه في الكارت كسطر، وهو اللي يقرر.
        if str(target.get("name_source") or "auto") == "user":
            if old_name == name:
                # v1.9.3: الاسم الشخصي مطابق لاسم الجيت وي — بنسجّل الربط
                # عشان سطر «السوفوس شايفه»، ومش بنلمس الاسم.
                if not str(target.get("sophos_name") or ""):
                    target["sophos_name"] = name
                target.pop("sophos_name_new", None)
                target.pop("sophos_name_new_at", None)
                return None
            if str(target.get("sophos_name_new") or "") != name:
                target["sophos_name_new"] = name
                target["sophos_name_new_at"] = now
                try:
                    self._wan_log_event({"line_id": target.get("id"), "line": old_name, "at": now,
                                         "kind": "note", "cause": None, "source": "syslog",
                                         "text": t("اسم الجيت وي على السوفوس بقى %s — اسم الخط في البرنامج لسه %s")
                                                 % (name, old_name)})
                except Exception:
                    pass
            return None
        # اسم متولّد تلقائي أو جاي من السوفوس قبل كده: أي اسم جيت وي جديد بيدخل
        if old_name == name:
            if not str(target.get("sophos_name") or ""):
                target["sophos_name"] = name
            return None
        # v1.9.3: اسم الجيت وي بيربط الخط بالسوفوس بس — اسم الخط بيفضل
        # اللي المستخدم كتبه، أو اسم البورت لو الخانة فاضية.
        # v1.9.3: اسم الجيت وي بيتسجل على الخط عشان سطر «السوفوس شايفه» بس.
        # مفيش إضافة تلقائية لكلمات المطابقة — اللي المستخدم كتبه هو اللي يطابق.
        target["sophos_name"] = name
        try:
            self._wan_log_event({"line_id": target.get("id"), "line": name, "at": now,
                                 "kind": "note", "cause": None, "source": "syslog",
                                 "text": t("اسم الخط اتغيّر من %s لاسم الجيت وي: %s") % (old_name, name)})
        except Exception:
            pass
        try:
            activity_append("act.line_rename", "", "ok",
                            t("اسم الخط اتغيّر من %s لاسم الجيت وي: %s") % (old_name, name),
                            user="", target=name, detail_en=t("اسم الخط اتغيّر من %s لاسم الجيت وي: %s") % (old_name, name))
        except Exception:
            pass
        return target

    def sophos_gateway_for(self, line):
        """الجيت وي المتسجل اللي بيخص الخط ده (بالاسم اللي اتربط وقت الإضافة)."""
        name = str((line or {}).get("sophos_name") or "").strip()
        store = self.wan.get("sophos") or {}
        if name and isinstance(store.get(name), dict):
            return dict(store[name])
        # v1.9.14: مفيش كلمات مفتاحية — الربط بيتحسب من أسماء الخط اللي البرنامج عارفها
        names = [value.lower() for value in self._wan_line_names(line)]
        for key, entry in store.items():
            if not isinstance(entry, dict):
                continue
            if str(key).strip().lower() in names:
                return dict(entry)
            port = entry.get("port")
            try:
                if port and int(line.get("ifindex") or 0) == int(port):
                    return dict(entry)
            except (TypeError, ValueError):
                pass
        return None

    def _wan_pairing(self, line_id):
        """v1.8.3: وقوع/رجوع متسلسلين لنفس الخط: آخر وقوع، آخر رجوع، ومدة آخر انقطاع.

        كل «وقوع» بيتقفل بأول «رجوع» بعده على نفس الخط. وقوع من غير رجوع لحد
        دلوقتي معناه الخط لسه واقع من الوقت ده.
        """
        events = [ev for ev in (self.wan.get("events") or [])
                  if str(ev.get("line_id") or "") == str(line_id)]
        events.sort(key=lambda item: float(item.get("at") or 0))
        last_down = last_up = None
        last_outage = None
        open_since = None
        pending = None
        for ev in events:
            kind = ev.get("kind")
            at = ev.get("at")
            if kind == "down":
                pending = at
                last_down = at
                open_since = at
            elif kind == "up":
                last_up = at
                if pending is not None:
                    try:
                        last_outage = round(max(0.0, float(at) - float(pending)), 1)
                    except (TypeError, ValueError):
                        last_outage = None
                    pending = None
                    open_since = None
        return {"last_down_at": last_down, "last_up_at": last_up,
                "last_outage_s": last_outage, "open_since": open_since,
                "open": open_since is not None}

    def _wan_line_names(self, line):
        """كل الأسماء اللي ممكن رسالة السوفوس تنادي بيها الخط ده."""
        out = []
        for key in ("name", "port_label", "ifname", "descr", "sophos_name"):
            value = str((line or {}).get(key) or "").strip()
            if value and value.lower() not in [item.lower() for item in out]:
                out.append(value)
        return out

    def _wan_line_addresses(self, line):
        """كل العناوين اللي البرنامج يعرفها عن الخط: عناوين الواجهة وجيت وي البورت."""
        line = line or {}
        out = []
        values = []
        for key in ("ips", "gw_ip", "ping_target"):
            value = line.get(key)
            values.extend(value if isinstance(value, list) else [value])
        values.extend(line.get("gw_candidates") or [])
        for item in values:
            text = str(item or "").strip().split("/")[0]
            if text and text not in out:
                out.append(text)
        return out

    def _wan_line_port_match(self, line, port):
        """هل الخط ده على البورت/رقم الواجهة ده؟"""
        line = line or {}
        try:
            if int(line.get("ifindex") or 0) == int(port):
                return True
        except (TypeError, ValueError):
            pass
        wanted = "port%d" % int(port)
        for key in ("port_label", "descr", "ifname"):
            text = str(line.get(key) or "").strip().lower().replace(" ", "")
            if text and text == wanted:
                return True
        return False

    def _wan_resolve_line(self, parsed, text):
        """v1.9.14: بتربط رسالة السوفوس بخطها من غير أي كتابة من المستخدم.

        الترتيب: اسم الجيت وي = اسم/وصف الواجهة أو اسم الخط، وبعده العنوان
        اللي في الرسالة = عنوان الواجهة أو جيت وي البورت، وبعده رقم البورت لو
        خلّى خط واحد بس. لو أكتر من خط طابق نفس الدليل بنكمّل للدليل اللي
        بعده، ولو مفيش دليل حاسم الرسالة بتفضل غير مربوطة — مفيش تخمين.
        """
        lines = [item for item in (self.wan.get("lines") or []) if isinstance(item, dict)]
        if not lines:
            return None, SOPHOS_MATCH_NONE
        ambiguous = False
        for name in sophos_message_names(parsed, text):
            key = name.strip().lower()
            if not key:
                continue
            hits = [item for item in lines
                    if key in [value.lower() for value in self._wan_line_names(item)]]
            if len(hits) == 1:
                return hits[0], SOPHOS_MATCH_NAME
            if len(hits) > 1:
                ambiguous = True
        for ip in sophos_message_ips(text):
            hits = [item for item in lines if ip in self._wan_line_addresses(item)]
            if len(hits) == 1:
                return hits[0], SOPHOS_MATCH_IP
            if len(hits) > 1:
                ambiguous = True
        for port in sophos_message_ports(parsed, text):
            hits = [item for item in lines if self._wan_line_port_match(item, port)]
            if len(hits) == 1:
                return hits[0], SOPHOS_MATCH_PORT
            if len(hits) > 1:
                ambiguous = True
        return None, (SOPHOS_MATCH_AMBIGUOUS if ambiguous else SOPHOS_MATCH_NONE)

    def _sophos_record_unmatched(self, parsed, text, now, reason):
        """v1.9.14: رسالة ماعرفناش نربطها بتتسجل زي ما هي وبتظهر على صفحة الخطوط."""
        names = sophos_message_names(parsed, text)
        entry = {
            "at": now,
            "name": names[0] if names else "",
            "names": names,
            "ips": sophos_message_ips(text),
            "ports": sophos_message_ports(parsed, text),
            "scope": parsed.get("scope") or "",
            "direction": parsed.get("direction") or "",
            "reason": reason or SOPHOS_MATCH_NONE,
            "text": (parsed.get("status") or text or "").strip()[:400],
            "raw": (text or "").strip()[:1200],
        }
        items = list(self.wan.get("sophos_unmatched") or [])
        items.append(entry)
        self.wan["sophos_unmatched"] = items[-20:]
        try:
            self.save_wan()
        except Exception:
            pass
        # السطر الخام بيتكتب في سجل البرنامج عشان نقدر نوسّع القواعد من مثال حقيقي
        try:
            app_log("syslog", "%s | %s" % (entry["raw"], t("مش قادر أحدد الخط من الرسالة")))
        except Exception:
            pass
        return entry

    def _wan_link_alert(self, line, status, now):
        """v1.9.15: هل الحالة دي تتقال للمستخدم؟

        الوقوع بيتقال مرة واحدة لو مفيش وقوع معلن، والرجوع بيتقال بس لو كان
        فيه وقوع معلن. كده مفيش رجوع من غير وقوع ولا وقوع من غير رجوع، وأي
        مصدر (SNMP أو رسالة السوفوس) بيقفل الوقوع اللي فتحه التاني.
        """
        line = line or {}
        if status == "down":
            if line.get("link_alert"):
                return False
            line["link_alert"] = True
            line["link_down_at"] = now
            line["sys_alert_at"] = now
            return True
        if not line.get("link_alert"):
            return False
        line["link_alert"] = False
        line["link_down_at"] = None
        return True

    def public_ip_state(self):
        with self.lock:
            return dict(self.wan.get("public_ip") or {})

    def refresh_public_ip(self, force=False):
        """بيتأكد من الآي بي العام كل PUBLIC_IP_REFRESH ثانية، وبيرجع اللي معاه."""
        now = now_ts()
        with self.lock:
            state = dict(self.wan.get("public_ip") or {})
        if not force and now - float(state.get("tried_at") or 0) < PUBLIC_IP_REFRESH:
            return str(state.get("ip") or "")
        ip, error = confirm_public_ip()
        with self.lock:
            state = dict(self.wan.get("public_ip") or {})
            state["tried_at"] = now
            state["error"] = (error or "")[:200]
            if ip:
                state["ip"] = ip
                state["at"] = now
            self.wan["public_ip"] = state
            self.save_wan()
        if error:
            app_log("public_ip", "could not confirm the public IP: %s" % error[:160])
        return ip

    def public_ip_confirmed(self):
        """العنوان اللي اتأكد من برة وقرب كفاية، أو فاضي — من غير أي تخمين."""
        state = self.public_ip_state()
        ip = str(state.get("ip") or "").strip()
        at = float(state.get("at") or 0)
        if not ip or not is_public_ipv4(ip):
            return ""
        if (now_ts() - at) > PUBLIC_IP_TTL:
            return ""
        return ip

    def _wan_public_ip(self, line):
        """v1.9.20: الآي بي العام المؤكد من خدمة خارجية بس.

        v1.9.16 كان بياخد أول عنوان عام من عناوين الواجهة اللي SNMP قراها،
        وده طلع عنوان المزود الداخلي (198.51.100.250) فيتنشر على إنه «الآي بي
        العام». العنوان دلوقتي مصدره التأكيد الخارجي، ولو مفيش تأكيد السطر بيغيب.
        """
        return self.public_ip_confirmed()

    def _wan_down_cause(self, line, now, cause):
        """v1.9.16: تصنيف الوقوع: محلي ولا من مزود الإنترنت ولا مش معروف.

        بيرجع (kind, note): kind واحد من local_router / local_link /
        upstream / unknown، وnote كود سبب «مش قادر أحدد». الإشارات كلها
        موجودة أصلاً: بينج الراوتر و لينك الواجهة من SNMP. مفيش تخمين: لو
        الإشارة قديمة أو مش موجودة أو متناقضة، النتيجة unknown.
        """
        line = line or {}
        if cause == "link":
            return "local_link", ""
        status = str(line.get("status") or "unknown")
        poll_at = line.get("last_poll")
        fresh_link = False
        if poll_at:
            interval = float(self.settings.get("snmp_interval") or 30)
            fresh_link = (now - float(poll_at)) <= max(60.0, interval * 2.0)
        ping_ok = line.get("ping_ok")
        ping_at = line.get("ping_at")
        fresh_ping = bool(ping_at) and (now - float(ping_at)) <= 60.0
        if fresh_link and status == "down":
            # لينك واقع وبينج بيرد في نفس الوقت: مش بنختار واحدة
            if fresh_ping and ping_ok:
                return "unknown", "signals"
            return "local_link", ""
        if not str(line.get("ping_target") or "").strip():
            return "unknown", "no_ping_target"
        if not fresh_ping:
            return "unknown", ("stale_ping" if ping_at else "no_ping")
        if ping_ok:
            return "upstream", ""
        return "local_router", ""

    def _wan_snmp_fresh(self, line, now):
        """هل SNMP شغال وقرا الخط ده قريب؟ (يعني الحالة بتاعته هي المصدر)"""
        if not self.settings.get("snmp_enabled"):
            return False
        last = line.get("last_poll")
        if not last:
            return False
        interval = float(self.settings.get("snmp_interval") or 30)
        return (now - float(last)) <= max(30.0, interval * 3.0)

    def _record_syslog(self, text, parsed, target, now, how=None):
        """بيسجل كل رسالة syslog (خام + الحكم عليها) عشان التشخيص يبان من الواجهة."""
        stats = dict(self.wan.get("syslog_stats") or {})
        stats["v"] = SYSLOG_CLASSIFIER_VERSION
        stats["total"] = int(stats.get("total") or 0) + 1
        stats["last_at"] = now
        wanish = bool(parsed.get("is_event"))
        if wanish:
            stats["events"] = int(stats.get("events") or 0) + 1
            stats["wanish"] = int(stats.get("wanish") or 0) + 1
            if target is not None:
                stats["matched"] = int(stats.get("matched") or 0) + 1
                by = dict(stats.get("matched_by") or {})
                if how:
                    by[how] = int(by.get(how) or 0) + 1
                    stats["matched_by"] = by
        if wanish and target is not None:
            verdict = t("حدث %s على خط: %s") % (parsed.get("direction") or "", target.get("name") or "")
            if how == SOPHOS_MATCH_NAME:
                verdict += t(" (اتربطت باسم الواجهة)")
            elif how == SOPHOS_MATCH_IP:
                verdict += t(" (اتربطت بالعنوان)")
            elif how == SOPHOS_MATCH_PORT:
                verdict += t(" (اتربطت برقم البورت)")
        elif wanish:
            # v1.9.14: مفيش مطابقة تلقائية ولا خانة كلمات — بنقول الحقيقة بس
            verdict = t("مش قادر أحدد الخط من الرسالة")
            if how == SOPHOS_MATCH_AMBIGUOUS:
                verdict += t(" (الرسالة تنطبق على أكتر من خط)")
        else:
            verdict = t("مش رسالة تحويل ولا لينك (لوج عادي، مش بيتحسب)")
        # v1.8.6: صفحة التشخيص اتشالت، فالحكم على كل رسالة بيتكتب في سجل البرنامج
        # عشان لو رسالة ما اتسجلتش على خط يبقى فيه مكان نشوف فيه السبب.
        if wanish:
            try:
                app_log("syslog", "%s | %s" % ((text or "").strip()[:200], verdict))
            except Exception:
                pass
        raw_entry = {
            "at": now,
            "raw": (text or "").strip()[:260],
            "component": parsed.get("component") or "",
            "subtype": parsed.get("subtype") or "",
            "scope": parsed.get("scope") or "",
            "direction": parsed.get("direction") or "",
            "line": target.get("name") if target is not None else "",
            "verdict": verdict,
            "event": bool(wanish),
            "linked": bool(target is not None),
        }
        self.wan["syslog_raw"] = (list(self.wan.get("syslog_raw") or []) + [raw_entry])[-SYSLOG_RAW_KEEP:]
        if not wanish:
            self.wan["syslog_stats"] = stats
            return
        if target is not None:
            stats["wanish_matched"] = int(stats.get("wanish_matched") or 0) + 1
        entry = {
            "at": now,
            "text": (parsed.get("status") or text or "").strip()[:300],
            "component": parsed.get("component") or "",
            "subtype": parsed.get("subtype") or "",
            "scope": parsed.get("scope") or "",
            "direction": parsed.get("direction") or "",
            "line": target.get("name") if target is not None else "",
        }
        self.wan["syslog_seen"] = (list(self.wan.get("syslog_seen") or []) + [entry])[-30:]
        self.wan["syslog_stats"] = stats
        self.save_wan()

    def wan_syslog_view(self, limit=50):
        """آخر رسائل syslog الخام بعدد السطور اللي المستخدم اختاره."""
        with self.lock:
            raw = [dict(item) for item in (self.wan.get("syslog_raw") or [])]
            stats = dict(self.wan.get("syslog_stats") or {})
        raw.reverse()
        return {"stats": stats, "count": len(raw), "limit": limit,
                "raw": raw[:limit]}

    def _wan_unmatched_event(self, parsed, text, now):
        """v1.9.3: اتشال. رسالة جيت وي مش مربوطة بخط مبقاش ليها تنبيه ولا سطر
        في السجل — الاسم بيتعلم لوحده من سطور الترافيك."""
        return []

    def wan_syslog(self, text):
        """بياخد رسالة syslog من Sophos ويحوّلها لحدث على الخط المناسب."""
        parsed = parse_sophos_syslog(text)
        now = now_ts()
        with self.lock:
            self._sophos_capture(parsed, text, now)
            # v1.9.23: سطور Firewall traffic بتحمل بايتات كل جهاز
            try:
                self._traffic_line(parsed, now)
            except Exception as exc:
                app_log("traffic", "could not read a traffic line: %s" % exc)
            self._wan_learn_gateway(parsed, now)
            target, how = (self._wan_resolve_line(parsed, text)
                           if parsed.get("is_event") else (None, None))
            self._record_syslog(text, parsed, target, now, how)
            if not parsed.get("is_event"):
                return []
            if target is None:
                self._sophos_record_unmatched(parsed, text, now, how)
                return self._wan_unmatched_event(parsed, text, now)
            # v1.9.14: الربط التلقائي بيسجل اسم الجيت وي على الخط، فسطر
            # «السوفوس شايفه» بيعرف مصدره من غير أي خانة يكتبها المستخدم.
            if (parsed.get("scope") or "") == "gateway" and not str(target.get("sophos_name") or "").strip():
                names = sophos_message_names(parsed, text)
                if names:
                    target["sophos_name"] = names[0]
            direction = parsed.get("direction")
            scope = parsed.get("scope") or "interface"
            previous = target.get("status") or "unknown"
            text_short = (parsed.get("status") or text).strip()[:220]
            snmp_owns = self._wan_snmp_fresh(target, now)
            iface = target.get("ifname") or target.get("descr") or ("ifIndex %s" % target.get("ifindex"))
            kind = "note"
            logged_duration = None
            cause = "internet" if scope == "gateway" else "link"
            events = []

            # رسالة جيت واي = حالة الإنترنت الحقيقية على الخط
            if scope == "gateway" and direction in ("up", "down", "failover"):
                net = "down" if direction in ("down", "failover") else "up"
                announced = bool(target.get("net_alert"))
                prev_net_since = target.get("net_since")
                target["net_status"] = net
                target["net_since"] = now
                target["net_reason"] = "gateway"
                target["net_text"] = text_short
                # v1.9.15: الزوج متماثل. الوقوع بيتقال لو مفيش وقوع معلن —
                # حتى لو الحالة المتخزنة كانت «واقعة» من غير ما حد يعرف —
                # والرجوع بيتقال بس لو كان فيه وقوع معلن. ساعة الانقطاع
                # بتتحرك وقت الإعلان بس، فمدة رسالة الرجوع هي مدة الانقطاع
                # اللي المستخدم اتبلّغ بيه، مش مدة آخر رسالة وصلت.
                if net == "down":
                    if not announced:
                        target["net_alert"] = True
                        target["net_down_at"] = now
                        target["sys_alert_at"] = now
                        kind = "down"
                        # v1.9.16: التصنيف بيتحسب لحظة الإعلان من نفس
                        # الإشارات اللي في الخط، ومفيش تخمين.
                        cause_kind, cause_note = self._wan_down_cause(target, now, "internet")
                        events.append({
                            "type": "wan_down",
                            "line_id": target["id"],
                            "line": target["name"],
                            "iface": iface,
                            "ifindex": target.get("ifindex"),
                            "at": now,
                            "cause": "internet",
                            "cause_kind": cause_kind,
                            "cause_note": cause_note,
                            "public_ip": self._wan_public_ip(target),
                            "duration_s": None,
                            "source": "syslog",
                            "text": text_short,
                        })
                elif announced:
                    start = target.get("net_down_at") or prev_net_since
                    outage = round(max(0.0, now - float(start)), 1) if start else None
                    target["net_alert"] = False
                    target["net_down_at"] = None
                    kind = "up"
                    events.append({
                        "type": "wan_up",
                        "line_id": target["id"],
                        "line": target["name"],
                        "iface": iface,
                        "ifindex": target.get("ifindex"),
                        "at": now,
                        "cause": "internet",
                        "duration_s": outage,
                        "public_ip": self._wan_public_ip(target),
                        "source": "syslog",
                        "text": text_short,
                    })
                target["last_event"] = {"at": now, "kind": kind, "text": text_short,
                                        "source": "syslog", "cause": cause}
                self._wan_log_event({
                    "line_id": target["id"],
                    "line": target["name"],
                    "at": now,
                    "kind": kind,
                    "cause": cause,
                    "source": "syslog",
                    "text": text_short,
                })
                self.save_wan()
                return events

            if direction == "up":
                # v1.9.15: الرجوع بيتقال بس لو كان فيه وقوع معلن، أيا كان
                # المصدر اللي أعلن الوقوع.
                announced = self._wan_link_alert(target, "up", now)
                if previous == "down" and not snmp_owns:
                    outage = max(0.0, now - float(target.get("since") or now))
                    logged_duration = round(outage, 1)
                    target["status"] = "up"
                    target["since"] = now
                    target["last_change"] = now
                    target["source"] = "syslog"
                if announced:
                    kind = "up"
                    events.append({
                        "type": "wan_up",
                        "line_id": target["id"],
                        "line": target["name"],
                        "iface": iface,
                        "ifindex": target.get("ifindex"),
                        "at": now,
                        "duration_s": logged_duration,
                        "source": "syslog",
                        "text": text_short,
                    })
            elif direction in ("down", "failover"):
                # v1.9.15: الوقوع بيتقال مرة واحدة، وأي مصدر بيقفله التاني.
                announced = self._wan_link_alert(target, "down", now)
                uptime = max(0.0, now - float(target.get("since") or now))
                if previous != "down" and not snmp_owns:
                    target["status"] = "down"
                    target["since"] = now
                    target["last_change"] = now
                    target["source"] = "syslog"
                if announced:
                    kind = "down"
                    cause_kind, cause_note = self._wan_down_cause(target, now, "link")
                    events.append({
                        "type": "wan_down",
                        "line_id": target["id"],
                        "line": target["name"],
                        "iface": iface,
                        "ifindex": target.get("ifindex"),
                        "at": now,
                        "uptime_s": round(uptime, 1),
                        "cause": "link",
                        "cause_kind": cause_kind,
                        "cause_note": cause_note,
                        "public_ip": self._wan_public_ip(target),
                        "source": "syslog",
                        "text": text_short,
                    })
            target["last_event"] = {"at": now, "kind": kind, "text": text_short,
                                    "source": "syslog", "cause": cause}
            self._wan_log_event({
                "line_id": target["id"],
                "line": target["name"],
                "at": now,
                "kind": kind,
                "cause": cause,
                "source": "syslog",
                "text": text_short,
                "duration_s": logged_duration,
            })
            self.save_wan()
            return events

    def public_settings(self):
        """الإعدادات اللي بتروح للمتصفح، من غير الـ bot token ولا الـ hash بتاع الباسورد."""
        with self.lock:
            settings = dict(self.settings)
            token = settings.pop("tg_token", "") or ""
            community = settings.pop("snmp_community", "") or ""
            settings.pop("auth", None)
            settings["auto_backup_has_password"] = bool(settings.pop("auto_backup_password", ""))
            settings["tg_has_token"] = bool(token)
            settings["snmp_has_community"] = bool(community)
            settings["auth_set"] = bool(self.settings.get("auth"))
            settings["tg_last"] = (dict(self.tg_last, detail=tg_detail_code(self.tg_last.get("detail")))
                                    if self.tg_last else None)
            settings["brand_name"] = _clean_brand_name(settings.get("brand_name")) or TOOL_TAGLINE
            settings["brand_has_logo"] = bool(_brand_logo_parts(settings.get("brand_logo"))[1])
            settings.pop("brand_logo", None)
            return settings

    def record_alert_result(self, ok, detail=""):
        """بيسجل آخر محاولة تنبيه ونتيجتها، عشان تليجرام يبان من الواجهة."""
        with self.lock:
            health = dict(self.wan.get("alert_health") or {})
            health["last_attempt_at"] = now_ts()
            health["last_ok"] = bool(ok)
            health["last_detail"] = (detail or "")[:300]
            self.wan["alert_health"] = health
            self.save_wan()

    # v1.9.20: التنبيه اللي إرساله يفشل مبيضيعش. وقت انقطاع الإنترنت مستحيل
    # نوصل لتليجرام، وكانت المحاولة الوحيدة بتضيع معاها رسالة الوقوع. دلوقتي
    # الرسالة بتتحفظ وبتتعاد بالترتيب أول ما الاتصال يرجع.
    OUTBOX_MAX_AGE = 12 * 3600
    OUTBOX_MAX_TRIES = 40
    OUTBOX_MAX_ITEMS = 50

    def alert_log_add(self, ok, detail="", kind=""):
        """آخر 20 محاولة إرسال — عشان يبان في الواجهة إيه اللي اتبعت وإيه اللي فشل."""
        with self.lock:
            rows = list(self.wan.get("alert_log") or [])
            rows.append({"at": now_ts(), "ok": bool(ok),
                         "detail": (detail or "")[:200], "kind": str(kind or "")[:20]})
            self.wan["alert_log"] = rows[-20:]
            self.save_wan()

    def outbox_pending(self):
        with self.lock:
            return [dict(item) for item in (self.wan.get("alert_outbox") or [])]

    def outbox_add(self, text, error=""):
        """بيحفظ رسالة فشل إرسالها. بيرجع True لو اتضافت فعلًا."""
        text = str(text or "")
        if not text.strip():
            return False
        with self.lock:
            box = [dict(item) for item in (self.wan.get("alert_outbox") or [])]
            for item in box:
                if item.get("text") == text:
                    return False
            box.append({"text": text, "at": now_ts(), "tries": 0,
                        "last_error": (error or "")[:200]})
            self.wan["alert_outbox"] = box[-self.OUTBOX_MAX_ITEMS:]
            self.save_wan()
        app_log("telegram", "alert queued after a failed send: %s" % (error or "")[:120])
        return True

    def outbox_result(self, text, ok, error=""):
        """نتيجة محاولة إعادة. النجاح بيشيلها، والفشل بيزوّد عدّادها."""
        text = str(text or "")
        dropped = ""
        with self.lock:
            box = [dict(item) for item in (self.wan.get("alert_outbox") or [])]
            keep = []
            now = now_ts()
            for item in box:
                if item.get("text") != text:
                    keep.append(item)
                    continue
                if ok:
                    continue
                item["tries"] = int(item.get("tries") or 0) + 1
                item["last_error"] = (error or "")[:200]
                item["last_try_at"] = now
                age = now - float(item.get("at") or now)
                if item["tries"] >= self.OUTBOX_MAX_TRIES or age > self.OUTBOX_MAX_AGE:
                    dropped = item.get("last_error") or ""
                    continue
                keep.append(item)
            self.wan["alert_outbox"] = keep
            self.save_wan()
        if dropped:
            app_log("telegram", "a queued alert was dropped after too many tries: %s" % dropped[:120])

    def set_tg_last(self, ok, detail=None):
        with self.lock:
            self.tg_last = {"ok": bool(ok), "detail": (detail or "")[:300], "at": now_ts()}

    def test_telegram(self):
        """بيبعت رسالة تجربة بالبيانات المحفوظة."""
        with self.lock:
            token = (self.settings.get("tg_token") or "").strip()
            chat = (self.settings.get("tg_chat") or "").strip()
        if not token:
            return False, t("مفيش bot token محفوظ")
        if not chat:
            return False, t("مفيش chat id محفوظ")
        text = t("✅ تجربة من Lan Monitoring\nالتنبيهات على تليجرام شغالة تمام.\nالوقت: %s") % local_str(now_ts())
        ok, detail = send_telegram(token, chat, text)
        self.set_tg_last(ok, detail)
        return ok, (t("الرسالة اتبعتت") if ok else detail)

    def telegram_chats(self, token=None):
        """المحادثات اللي البوت شايفها — بالتوكن اللي في الخانة، أو المحفوظ."""
        with self.lock:
            saved = (self.settings.get("tg_token") or "").strip()
        use = (token or "").strip() or saved
        if not use:
            return False, t("مفيش bot token — اكتبه في الخانة الأول، أو احفظه"), []
        return telegram_list_chats(use)

    # ---- المستخدمون والجلسات ----
    def _load_users(self):
        """users.json: حسابات المستخدمين. الترقية من نسخة قديمة بتعمل admin بالباسورد القديم."""
        self.users = []
        if os.path.exists(self.users_path):
            try:
                with open(self.users_path, encoding="utf-8") as fh:
                    raw = json.load(fh)
            except Exception as exc:
                safe_print("[warn] users.json has a problem: %s" % exc)
                raw = None
            items = raw.get("users") if isinstance(raw, dict) else None
            if isinstance(items, list):
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    username = str(item.get("username") or "").strip()
                    record = item.get("hash")
                    if not username or not isinstance(record, dict):
                        continue
                    perms = item.get("perms")
                    if not isinstance(perms, dict):
                        # حساب من 1.8.0 أو أقدم: سبع صفحات + يعدّل + إعدادات حساسة
                        perms = upgrade_perms([p for p in (item.get("pages") or []) if p in USER_PAGES],
                                              bool(item.get("edit")), bool(item.get("sensitive")))
                    else:
                        perms = _clean_perms(perms)
                    self.users.append({
                        "id": str(item.get("id") or ("u-" + uuid.uuid4().hex[:8])),
                        "username": username[:60],
                        "name": str(item.get("name") or username)[:60],
                        "hash": record,
                        "perms": perms,
                        "disabled": bool(item.get("disabled")),
                        "last_login": item.get("last_login") if isinstance(item.get("last_login"), dict) else None,
                        "created": float(item.get("created") or now_ts()),
                        "updated": float(item.get("updated") or now_ts()),
                    })
        if not self.users:
            legacy = self.settings.get("auth")
            if isinstance(legacy, dict) and legacy.get("hash"):
                # v1.8.0: الباسورد اللي كان موجود بقى حساب admin بكل الصلاحيات
                self.users = [self._new_user("admin", record=legacy,
                                             perms=default_perms(PERM_WRITE, PERM_WRITE))]
                self.settings.pop("auth", None)
                self.save_settings()
                self.save_users()
                safe_print("[users] the existing password became the admin account")

    def _new_user(self, username, password=None, record=None, perms=None, name=None,
                  disabled=False):
        now = now_ts()
        return {
            "id": "u-" + uuid.uuid4().hex[:8],
            "username": str(username or "").strip()[:60],
            "name": str(name or username or "").strip()[:60],
            "hash": record if isinstance(record, dict) else hash_password(password or ""),
            "perms": _clean_perms(perms) if isinstance(perms, dict) else default_perms(PERM_NONE),
            "disabled": bool(disabled),
            "last_login": None,
            "created": now,
            "updated": now,
        }

    def save_users(self):
        with self.lock:
            atomic_write_json(self.users_path, {"version": 1, "users": self.users})

    def users_public(self):
        with self.lock:
            return [{"id": u["id"], "username": u["username"], "name": u["name"],
                     "perms": dict(u.get("perms") or {}), "disabled": bool(u.get("disabled")),
                     "last_login": dict(u.get("last_login") or {}) or None,
                     "created": u["created"]}
                    for u in self.users]

    def user_by_id(self, user_id):
        with self.lock:
            for user in self.users:
                if user["id"] == str(user_id):
                    return dict(user)
        return None

    def user_by_username(self, username):
        wanted = str(username or "").strip().lower()
        if not wanted:
            return None
        with self.lock:
            for user in self.users:
                if user["username"].strip().lower() == wanted:
                    return dict(user)
        return None

    def verify_login(self, username, password):
        """(الحساب، سبب الرفض). الحساب الموقوف بيرجع سبب واضح مش باسورد غلط."""
        user = self.user_by_username(username)
        if not user:
            return None, "unknown"
        if not verify_password(password, user.get("hash")):
            return None, "password"
        if user.get("disabled"):
            return None, "disabled"
        return user, None

    def touch_login(self, user_id, ip=""):
        """آخر دخول ناجح: الوقت والعنوان."""
        with self.lock:
            for user in self.users:
                if user["id"] == str(user_id):
                    user["last_login"] = {"ts": int(now_ts()), "ip": str(ip or "")[:60]}
                    self.save_users()
                    return

    def drop_user_sessions(self, user_id):
        """بيقفل كل جلسات الحساب — «اطلع من كل الأجهزة»."""
        with self.lock:
            gone = [sid for sid, item in self.sessions.items() if item.get("user") == str(user_id)]
            for sid in gone:
                self.sessions.pop(sid, None)
            if gone:
                self.save_sessions()
            return len(gone)

    def add_user(self, username, password, perms, name="", disabled=False):
        username = str(username or "").strip()
        if not username:
            return None, t("اكتب اسم المستخدم")
        if len(str(password or "")) < 8:
            return None, t("الباسورد لازم 8 حروف على الأقل")
        if self.user_by_username(username):
            return None, t("الاسم ده مستخدم بالفعل")
        user = self._new_user(username, password=password, perms=perms,
                              name=name or username, disabled=disabled)
        with self.lock:
            self.users.append(user)
            self.save_users()
        return user, None

    def update_user(self, user_id, username=None, password=None, perms=None,
                    name=None, disabled=None):
        with self.lock:
            for user in self.users:
                if user["id"] != str(user_id):
                    continue
                # v1.9.2: حساب admin الأساسي محمي من التعديل والوقف وتغيير الصلاحيات
                if is_builtin_admin(user) and (perms is not None or disabled is not None
                                               or (username is not None and str(username).strip()
                                                   and str(username).strip().lower() != "admin")):
                    return None, t("حساب admin محمي: مينفعش يتعدل أو يتوقف أو تتغير صلاحياته")
                # v1.8.0: أي رفض بيرجّع الحساب زي ما كان.
                before = dict(user)
                before["perms"] = dict(user.get("perms") or {})

                def rollback():
                    user.clear()
                    user.update(before)

                if username is not None:
                    new_name = str(username).strip()
                    if not new_name:
                        return None, t("اكتب اسم المستخدم")
                    other = [u for u in self.users
                             if u["id"] != user["id"] and u["username"].strip().lower() == new_name.lower()]
                    if other:
                        return None, t("الاسم ده مستخدم بالفعل")
                    user["username"] = new_name[:60]
                if name is not None:
                    user["name"] = str(name or user["username"])[:60]
                if perms is not None:
                    user["perms"] = _clean_perms(perms)
                if disabled is not None:
                    user["disabled"] = bool(disabled)
                if password:
                    if len(str(password)) < 8:
                        rollback()
                        return None, t("الباسورد لازم 8 حروف على الأقل")
                    user["hash"] = hash_password(str(password))
                user["updated"] = now_ts()
                # لازم يفضل حساب واحد شغال عنده كتابة على «المستخدمون»
                if not any((not u.get("disabled")) and perm_allows(u, "settings", "users.manage", True)
                           for u in self.users):
                    rollback()
                    return None, t("لازم يفضل حساب شغال عنده صلاحية إدارة المستخدمين")
                self.save_users()
                return dict(user), None
        return None, t("الحساب مش موجود")

    def delete_user(self, user_id):
        with self.lock:
            user = next((u for u in self.users if u["id"] == str(user_id)), None)
            if not user:
                return None, t("الحساب مش موجود")
            if is_builtin_admin(user):
                # v1.9.2: حساب admin الأساسي محمي — لا يتوقف ولا يتمسح ولا تتغير صلاحياته
                return None, t("حساب admin محمي: مينفعش يتمسح أو يتوقف أو تتغير صلاحياته")
            left = [u for u in self.users if u["id"] != user["id"]]
            if not any((not u.get("disabled")) and perm_allows(u, "settings", "users.manage", True) for u in left):
                return None, t("مينفعش تمسح آخر حساب شغال عنده صلاحية إدارة المستخدمين")
            self.users = left
            self.save_users()
            self.drop_user_sessions(user["id"])
            return user, None

    def has_password(self):
        with self.lock:
            return bool(self.users)

    def reset_users(self, keep=""):
        """v1.9.7: بيمسح كل الحسابات ما عدا الحساب اللي بيعمل التفريغ، ويرجّعه
        أدمن كامل. الباسورد مش بيتلمس."""
        keep = str(keep or "").strip()
        with self.lock:
            target = None
            for user in self.users:
                if keep and user.get("username") == keep:
                    target = user
                    break
            if target is None:
                target = next((u for u in self.users if u.get("sensitive")), None) \
                    or (self.users[0] if self.users else None)
            if target is None:
                return []
            full = {}
            for section, items in SECTION_ITEMS.items():
                full[section] = PERM_WRITE
                for item in items:
                    full["%s.%s" % (section, item)] = PERM_WRITE
            target["perms"] = _clean_perms(full)
            target["sensitive"] = True
            target["edit"] = True
            target["disabled"] = False
            removed = [u.get("username") for u in self.users if u is not target]
            self.users = [target]
            self.save_users()
            return removed

    def drop_tls_cert(self):
        """v1.9.7: بيمسح شهادة HTTPS المولّدة — بتتولد تاني أول تشغيل."""
        directory = os.path.join(DATA_DIR, "tls")
        removed = []
        for name in (tls_cert.CERT_FILE, tls_cert.KEY_FILE, tls_cert.DER_FILE):
            path = os.path.join(directory, name)
            try:
                if os.path.exists(path):
                    os.remove(path)
                    removed.append(name)
            except OSError as exc:
                app_log("reset", "could not remove %s: %s" % (name, exc))
        return removed

    def wipe(self, items, keep_user=""):
        """v1.8.7: بيفرّغ البنود المختارة بالظبط، وكل بند على حاجته هو بس.

        الإعدادات ستة بنود (تنبيهات الأجهزة وتليجرام وSNMP ورسائل السوفوس
        وفحص الإنترنت والوصول من الشبكة)، والشهادة (tls) بره التفريغ،
        والحسابات (users.json) بره التفريغ خالص.
        """
        wanted = set(factory_items_wanted(items))
        with self.lock:
            if "lines" in wanted:
                # الخطوط: الأسماء والكلمات وهدف البينج والعدادات وأسماء الجيت وي
                self.wan["lines"] = []
                self.wan["sophos"] = {}
                self.wan["gw_down_at"] = None
                self.wan["gw_alert_at"] = None
                self.save_wan()
            if "line_events" in wanted:
                # أحداث الخطوط وإحصائيات رسائل السوفوس
                # v1.9.23: وتقرير استهلاك الأجهزة اللي اتجمع من نفس الرسايل
                self.traffic = {"hours": {}, "live": {}, "rows": 0, "seen": 0, "last_flush": 0.0}
                for path in (self.traffic_path, self.traffic_path + ".1",
                             self.traffic_legacy_path, self.traffic_legacy_path + ".1"):
                    try:
                        if os.path.exists(path):
                            os.remove(path)
                    except OSError as exc:
                        app_log("reset", "could not clear the device usage report: %s" % exc)
                self.wan["events"] = []
                self.wan["poll"] = {"at": None, "ok": None, "error": None}
                self.wan["active_share"] = {}
                self.wan["shift_alert_at"] = None
                self.wan["syslog_stats"] = {}
                self.wan["syslog_seen"] = []
                self.wan["syslog_raw"] = []
                self.save_wan()
            if "devices" in wanted:
                self.hosts = []
                self.save_hosts()
            if "incidents" in wanted:
                self.incidents = []
                self.save_incidents()
            if "activity" in wanted:
                for path in (ACTIVITY_PATH, ACTIVITY_PATH + ".1"):
                    try:
                        if os.path.exists(path):
                            os.remove(path)
                    except OSError as exc:
                        app_log("reset", "could not clear the activity log: %s" % exc)
            if "applog" in wanted:
                for path in [LOG_PATH] + ["%s.%d" % (LOG_PATH, i) for i in range(1, 5)]:
                    try:
                        if os.path.exists(path):
                            os.remove(path)
                    except OSError as exc:
                        app_log("reset", "could not clear the program log: %s" % exc)
            if "users" in wanted:
                self.reset_users(keep_user)
            if "tls" in wanted:
                self.drop_tls_cert()
            if "readings" in wanted:
                self.history = {}
                self.rollup = {}
                self._rollup_dirty = True
                self.save_history()
                self.save_rollup()
            # v1.8.7: الإعدادات ستة بنود، كل بند بيرجّع مفاتيحه هو بس للافتراضي.
            # الباسورد والحسابات بره التفريغ.
            if any(name in wanted for name in SETTINGS_SCOPES):
                for name in SETTINGS_SCOPES:
                    if name not in wanted:
                        continue
                    for key in SETTINGS_GROUP_KEYS.get(name, ()):
                        self.settings[key] = DEFAULT_SETTINGS[key]
                if "telegram" in wanted:
                    self.digest = {"last_sent": None, "attempts": 0, "attempt_date": None,
                                   "last_attempt_at": None, "last_error": None}
                    self.tg_last = None
                    self.save_digest()
                self.save_settings()
        # v1.8.7: الشهادة (tls) بره التفريغ خالص — بترجع لوحدها وليست إعداد
        # بيعيد المستخدم ضبطه.
        return [name for name in FACTORY_ITEMS if name in wanted]

    def set_user_name(self, name):
        """v1.8.0: اسم واحد للبرنامج، بيتحفظ في الإعدادات وبيظهر في سجل النشاط."""
        with self.lock:
            self.settings["user_name"] = str(name or "").strip()[:60]
            self.save_settings()
        return self.settings["user_name"]

    def set_password(self, password):
        """v1.8.0: بيغيّر باسورد حساب admin (شاشة الاسترجاع والاستخدام القديم)."""
        with self.lock:
            admin = next((u for u in self.users if u.get("sensitive") and u.get("edit")), None) \
                or (self.users[0] if self.users else None)
            if admin is None:
                return
            admin["hash"] = hash_password(password)
            admin["updated"] = now_ts()
            self.save_users()

    def check_password(self, password):
        with self.lock:
            records = [u.get("hash") for u in self.users]
        return any(verify_password(password, record) for record in records)

    def _load_sessions(self):
        self.sessions = {}
        if not os.path.exists(self.sessions_path):
            return
        try:
            with open(self.sessions_path, encoding="utf-8") as f:
                raw = json.load(f)
        except Exception:
            return
        items = raw.get("sessions") if isinstance(raw, dict) else raw
        if not isinstance(items, list):
            return
        now = now_ts()
        for item in items:
            if not isinstance(item, dict):
                continue
            sid = str(item.get("id") or "")
            try:
                expires = float(item.get("expires") or 0)
                created = float(item.get("created") or now)
            except (TypeError, ValueError):
                continue
            if sid and expires > now:
                self.sessions[sid] = {"created": created, "expires": expires,
                                      "user": str(item.get("user") or "")}

    def save_sessions(self):
        with self.lock:
            payload = {"version": 1, "sessions": [
                {"id": sid, "created": val["created"], "expires": val["expires"],
                 "user": val.get("user") or ""}
                for sid, val in self.sessions.items()
            ]}
            atomic_write_json(self.sessions_path, payload)

    def purge_sessions(self):
        now = now_ts()
        for sid in [s for s, val in self.sessions.items() if val["expires"] <= now]:
            self.sessions.pop(sid, None)
        if len(self.sessions) > SESSION_CAP:
            keep = sorted(self.sessions.items(), key=lambda kv: kv[1]["created"], reverse=True)[:SESSION_CAP]
            self.sessions = dict(keep)

    def create_session(self, user_id=""):
        """بيرجع الـ token الخام (بيتحفظ في الكوكي بس). على الديسك بنحفظ الـ hash بتاعه."""
        token = secrets.token_urlsafe(32)
        now = now_ts()
        with self.lock:
            self.sessions[sha256_hex(token)] = {"created": now, "expires": now + SESSION_TTL,
                                                "user": str(user_id or "")}
            self.purge_sessions()
            self.save_sessions()
        return token

    def session_user(self, token):
        """الحساب اللي الجلسة دي بتاعته، أو None لو الجلسة مش صالحة أو الحساب اتمسح."""
        if not token:
            return None
        sid = sha256_hex(token)
        with self.lock:
            entry = self.sessions.get(sid)
            if not entry:
                return None
            if entry["expires"] <= now_ts():
                self.sessions.pop(sid, None)
                self.save_sessions()
                return None
            user_id = entry.get("user") or ""
            for user in self.users:
                if user["id"] == user_id:
                    return dict(user)
        return None

    def session_valid(self, token):
        if not token:
            return False
        sid = sha256_hex(token)
        with self.lock:
            entry = self.sessions.get(sid)
            if not entry:
                return False
            if entry["expires"] <= now_ts():
                self.sessions.pop(sid, None)
                self.save_sessions()
                return False
            return True

    def drop_session(self, token):
        if not token:
            return
        with self.lock:
            if self.sessions.pop(sha256_hex(token), None) is not None:
                self.save_sessions()

    # ---- استرجاع الباسورد بكود على تليجرام ----
    RESET_TTL = 600              # الكود صالح 10 دقايق
    RESET_MAX_ATTEMPTS = 5       # محاولات الكود الغلط
    RESET_RESEND_SECONDS = 60    # أقرب وقت لإعادة الإرسال
    RESET_START_WINDOW = 900     # نافذة عدّ الأكواد المطلوبة
    RESET_START_MAX = 3          # أقصى عدد أكواد في النافذة
    RESET_TICKET_TTL = 300       # صلاحية تذكرة تغيير الباسورد

    def forgot_available(self):
        """هل ينفع الاسترجاع؟ محتاج تليجرام متظبط (توكن + شات)."""
        with self.lock:
            settings = dict(self.settings)
        return bool((settings.get("tg_token") or "").strip() and (settings.get("tg_chat") or "").strip())

    def forgot_start(self):
        """بيبعت كود 6 أرقام على شات تليجرام المسجل. بيرجع (بيانات, خطأ)."""
        with self.lock:
            settings = dict(self.settings)
            state = dict(self.reset or {})
        now = now_ts()
        token = (settings.get("tg_token") or "").strip()
        chat = (settings.get("tg_chat") or "").strip()
        if not token or not chat:
            return None, {"code": "tg_not_configured",
                          "error": t("تليجرام مش متظبط في الأداة، فمش هينفع نبعت كود.")}
        sends = [float(t) for t in (state.get("sends") or []) if now - float(t) < self.RESET_START_WINDOW]
        if len(sends) >= self.RESET_START_MAX:
            wait = int(self.RESET_START_WINDOW - (now - min(sends))) + 1
            return None, {"code": "too_many", "retry_in": max(1, wait),
                          "error": t("طلبت كود كتير. استنى %d دقيقة وجرب تاني.") % max(1, wait // 60)}
        last = float(state.get("sent_at") or 0)
        if last and now - last < self.RESET_RESEND_SECONDS:
            wait = int(self.RESET_RESEND_SECONDS - (now - last)) + 1
            return None, {"code": "cooldown", "retry_in": max(1, wait),
                          "error": t("استنى %d ثانية قبل ما تطلب كود تاني.") % max(1, wait)}
        code = "%06d" % secrets.randbelow(1000000)
        text = (t("🔐 Lan Monitoring — كود استرجاع الباسورد\n"
                "الكود: %s\n"
                "صالح لمدة 10 دقايق.\n"
                "لو مش انت اللي طلبته، تجاهل الرسالة.") % code)
        ok, detail = send_telegram(token, chat, text)
        if not ok:
            app_log("auth", t("تعذّر إرسال كود الاسترجاع على تليجرام: %s") % detail)
            return None, {"code": "tg_failed",
                          "error": t("مش قادر أبعت على تليجرام: %s") % detail}
        sends.append(now)
        with self.lock:
            self.reset = {"code_hash": sha256_hex(code), "expires": now + self.RESET_TTL,
                          "attempts": 0, "sent_at": now, "sends": sends[-10:],
                          "ticket": None, "ticket_expires": 0}
        app_log("auth", t("اتبعت كود استرجاع على شات تليجرام"))
        return {"ok": True, "expires_in": self.RESET_TTL,
                "resend_in": self.RESET_RESEND_SECONDS}, None

    def forgot_verify(self, code):
        """بيتحقق من الكود. لو صح بيرجع تذكرة لتغيير الباسورد."""
        code = re.sub(r"\D", "", str(code or ""))
        with self.lock:
            state = dict(self.reset or {})
        now = now_ts()
        if not state.get("code_hash"):
            return None, {"code": "no_code", "error": t("مفيش كود شغال. اضغط «ابعت الكود» الأول.")}
        if now > float(state.get("expires") or 0):
            return None, {"code": "expired", "error": t("الكود انتهت مدته (10 دقايق). اضغط «ابعت كود تاني».")}
        attempts = int(state.get("attempts") or 0)
        if attempts >= self.RESET_MAX_ATTEMPTS:
            app_log("auth", t("محاولات كود استرجاع كتير — اترفض الطلب"))
            return None, {"code": "locked", "error": t("محاولات كتير غلط. اطلب كود جديد.")}
        if len(code) != 6 or not hmac.compare_digest(state.get("code_hash") or "", sha256_hex(code)):
            attempts += 1
            with self.lock:
                if self.reset:
                    self.reset["attempts"] = attempts
            left = max(0, self.RESET_MAX_ATTEMPTS - attempts)
            app_log("auth", t("كود استرجاع غلط (محاولة %d من %d)") % (attempts, self.RESET_MAX_ATTEMPTS))
            if not left:
                msg = t("الكود غلط. مفيش محاولات فاضلة — اطلب كود جديد.")
            elif left == 1:
                msg = t("الكود غلط. فاضلة محاولة واحدة.")
            elif left == 2:
                msg = t("الكود غلط. فاضل محاولتين.")
            else:
                msg = t("الكود غلط. فاضل %d محاولات.") % left
            return None, {"code": "bad_code", "attempts_left": left, "error": msg}
        ticket = secrets.token_urlsafe(24)
        with self.lock:
            if self.reset:
                self.reset["ticket"] = sha256_hex(ticket)
                self.reset["ticket_expires"] = now + self.RESET_TICKET_TTL
                self.reset["code_hash"] = None      # الكود بيستخدم مرة واحدة
        app_log("auth", t("كود الاسترجاع اتقبل — مسموح بتغيير الباسورد"))
        return {"ok": True, "ticket": ticket, "expires_in": self.RESET_TICKET_TTL}, None

    def forgot_reset(self, ticket, password, password2):
        """بيغيّر الباسورد بتذكرة صالحة، وبيبطل كل الجلسات القديمة."""
        password = str(password or "")
        if len(password) < MIN_PASSWORD_LEN:
            return None, {"code": "weak", "error": t("الباسورد لازم %d حروف على الأقل") % MIN_PASSWORD_LEN}
        if password != str(password2 or ""):
            return None, {"code": "mismatch", "error": t("الباسوردين مش زي بعض")}
        with self.lock:
            state = dict(self.reset or {})
        now = now_ts()
        if not state.get("ticket") or now > float(state.get("ticket_expires") or 0):
            return None, {"code": "ticket", "error": t("الخطوة دي انتهت صلاحيتها. ابدأ من الأول.")}
        if not hmac.compare_digest(state["ticket"], sha256_hex(str(ticket or ""))):
            app_log("auth", t("محاولة تغيير باسورد بتذكرة غلط — اترفضت"))
            return None, {"code": "ticket", "error": t("حاجة مش مظبوطة. ابدأ من الأول.")}
        self.set_password(password)
        with self.lock:
            self.sessions = {}          # كل الجلسات القديمة بتبطل
            self.save_sessions()
            self.reset = {}
        app_log("auth", t("الباسورد اتغيّر من شاشة الاسترجاع (كود تليجرام) — كل الجلسات القديمة اتقفلت"))
        return {"ok": True}, None

    # ---- سجل الانقطاعات ----
    def _load_incidents(self):
        if not os.path.exists(self.incidents_path):
            self.incidents = []
            return
        try:
            with open(self.incidents_path, encoding="utf-8") as f:
                raw = json.load(f)
        except Exception as exc:
            safe_print(t("[تنبيه] incidents.json فيه مشكلة، هنبدأ بسجل جديد: %s") % exc)
            self.incidents = []
            return

        items = raw.get("incidents") if isinstance(raw, dict) else raw
        if not isinstance(items, list):
            self.incidents = []
            return

        clean = []
        for item in items:
            if not isinstance(item, dict) or "host_id" not in item:
                continue
            try:
                started = float(item.get("started_at") or 0)
            except (TypeError, ValueError):
                continue
            if started <= 0:
                continue
            ended = item.get("ended_at")
            if ended is not None:
                try:
                    ended = float(ended)
                except (TypeError, ValueError):
                    ended = None
            clean.append(
                {
                    "id": str(item.get("id") or ("i-" + uuid.uuid4().hex[:8])),
                    "host_id": str(item.get("host_id")),
                    "host_name": item.get("host_name"),
                    "target": item.get("target"),
                    "started_at": started,
                    "ended_at": ended,
                    "start_iso": item.get("start_iso") or iso_utc(started),
                    "end_iso": item.get("end_iso") or iso_utc(ended),
                    "start_local": item.get("start_local") or local_str(started),
                    "end_local": item.get("end_local") or local_str(ended),
                    "closed_reason": item.get("closed_reason"),
                    "read": bool(item.get("read")),
                }
            )
        clean.sort(key=lambda inc: inc["started_at"])
        self.incidents = clean

    def save_incidents(self):
        with self.lock:
            atomic_write_json(self.incidents_path, {"version": 1, "incidents": self.incidents})

    def _open_incident(self, host_id):
        for inc in self.incidents:
            if inc["host_id"] == host_id and inc.get("ended_at") is None:
                return inc
        return None

    def _open_incident_for(self, host, started=None):
        started = float(started or now_ts())
        incident = {
            "id": "i-" + uuid.uuid4().hex[:8],
            "host_id": host["id"],
            "host_name": host.get("name"),
            "target": host.get("target"),
            "started_at": started,
            "ended_at": None,
            "start_iso": iso_utc(started),
            "end_iso": None,
            "start_local": local_str(started),
            "end_local": None,
            "closed_reason": None,
            "read": False,
        }
        self.incidents.append(incident)
        # v1.8.0: بنسيب كل الحوادث. المستخدم هو اللي بيمسح، مش البرنامج.
        if len(self.incidents) > INCIDENT_CAP:
            self.incidents = self.incidents[-INCIDENT_CAP:]
        return incident

    def _close_incident(self, incident, reason=None):
        ended = now_ts()
        incident["ended_at"] = ended
        incident["end_iso"] = iso_utc(ended)
        incident["end_local"] = local_str(ended)
        if reason:
            incident["closed_reason"] = reason
        return incident

    def _downtime_since(self, host_id, since, now):
        """إجمالي ثواني الوقوع لجهاز من وقت معين لحد دلوقتي."""
        total = 0.0
        for inc in self.incidents:
            if inc["host_id"] != host_id:
                continue
            end = inc.get("ended_at")
            end = now if end is None else end
            overlap_start = max(inc["started_at"], since)
            overlap_end = min(end, now)
            if overlap_end > overlap_start:
                total += overlap_end - overlap_start
        return total

    # ---- قراءة ----
    def _find(self, host_id):
        for host in self.hosts:
            if host["id"] == host_id:
                return host
        return None

    def _status_of(self, host):
        last = host.get("last")
        if not last:
            return "unknown"
        if not last.get("ok"):
            return "down"
        ms = last.get("ms")
        if ms is not None and ms >= self.settings["slow_ms"]:
            return "slow"
        return "up"

    def _public(self, host):
        status = self._status_of(host)
        last = host.get("last") or {}
        checks = int(host.get("checks") or 0)
        fails = int(host.get("fails") or 0)
        uptime = round(((checks - fails) / checks) * 100.0, 1) if checks > 0 else None

        now = now_ts()
        paused = self.is_paused(host, now)
        try:
            spark24, down24, uptime_24h = self.spark24(host["id"], now)
        except Exception:
            spark24, down24, uptime_24h = [], [], None
        open_incident = self._open_incident(host["id"])
        last_inc = None
        for inc in self.incidents:
            if inc["host_id"] == host["id"]:
                last_inc = inc
        last_incident = None
        if last_inc:
            ended = last_inc.get("ended_at")
            last_incident = {
                "id": last_inc["id"],
                "started_at": last_inc["started_at"],
                "ended_at": ended,
                "duration_s": round((ended if ended is not None else now) - last_inc["started_at"], 1),
                "open": ended is None,
            }

        return {
            "id": host["id"],
            "name": host["name"],
            "target": host["target"],
            "port": host.get("port"),
            "kind": host.get("kind", "ping"),
            "status": "paused" if paused else status,
            "real_status": status,
            "paused": paused,
            "pause_until": float(host.get("pause_until") or 0) if (paused and not host.get("pause_manual")) else None,
            "pause_manual": bool(host.get("pause_manual")),
            "ms": last.get("ms"),
            "via": last.get("via") or host.get("kind"),
            "error": last.get("error"),
            "checks": checks,
            "fails": fails,
            "uptime": uptime,
            "last_check": last.get("t"),
            "history": host.get("history") or [],
            "last_incident": last_incident,
            "downtime_24h": round(self._downtime_since(host["id"], now - 86400, now), 1),
            "open_incident": bool(open_incident),
            "spark24": spark24,
            "down24": down24,
            "uptime_24h": uptime_24h,
        }

    # ---- v1.6.4: إيقاف جهاز مؤقتًا (نافذة صيانة) ----
    def is_paused(self, host, now=None):
        """الجهاز موقوف دلوقتي؟ الإيقاف اليدوي مالوش وقت نهاية وبيقعد لحد ما يترجع،
        والتلقائي بنقارن وقته المحفوظ بالساعة، مفيش مؤقت في الذاكرة."""
        host = host or {}
        if host.get("pause_manual"):
            return True
        try:
            until = float(host.get("pause_until") or 0)
        except (TypeError, ValueError):
            until = 0.0
        return until > (now_ts() if now is None else now)

    def clear_expired_pause(self, host, now=None):
        """لو مدة الإيقاف خلصت بنشيلها من الملف، والفحص العادي بيكمل زي ما هو.
        الإيقاف اليدوي مالوش وقت نهاية، فالحتة دي ما بتلمسوش."""
        now = now_ts() if now is None else now
        if (host or {}).get("pause_manual"):
            return False
        try:
            until = float((host or {}).get("pause_until") or 0)
        except (TypeError, ValueError):
            until = 0.0
        if until and until <= now:
            host["pause_until"] = None
            host["repeat_at"] = None
            self.save_hosts()
            return True
        return False

    def pause_host(self, host_id, minutes=None, manual=False):
        """إيقاف جهاز: يدوي بلا وقت نهاية لحد ما يترجع، أو لمدة محددة.
        في الحالتين مفيش تنبيهات ومفيش سطور انقطاع."""
        until = None
        if not manual:
            try:
                minutes = float(minutes)
            except (TypeError, ValueError):
                return None, t("مدة الإيقاف لازم تكون رقم بالدقايق")
            if not (1 <= minutes <= 60 * 24 * 30):
                return None, t("مدة الإيقاف لازم تكون بين دقيقة و30 يوم")
        with self.lock:
            host = self._find(host_id)
            if not host:
                return None, t("مش موجود")
            now = now_ts()
            if not manual:
                until = now + minutes * 60.0
            host["pause_until"] = until
            host["pause_manual"] = bool(manual)
            host["repeat_at"] = None
            # الحادثة المفتوحة بتتقفل بالسبب، عشان ما تفضلش مفتوحة طول مدة الإيقاف
            incident = self._open_incident(host["id"])
            if incident:
                self._close_incident(incident, reason="paused")
                self.save_incidents()
            self.save_hosts()
            if manual:
                app_log("monitor", t("إيقاف يدوي لـ«%s» لحد ما يترجع") % host.get("name"))
            else:
                app_log("monitor", t("إيقاف مؤقت لـ«%s» لحد %s") % (host.get("name"), local_str(host["pause_until"])))
            return self._public(host), None

    def resume_host(self, host_id):
        """إلغاء الإيقاف بدري — الفحص بيرجع في الدورة اللي بعدها."""
        with self.lock:
            host = self._find(host_id)
            if not host:
                return None, t("مش موجود")
            host["pause_until"] = None
            host["pause_manual"] = False
            host["repeat_at"] = None
            self.save_hosts()
            app_log("monitor", t("رجّع الفحص لـ«%s»") % host.get("name"))
            return self._public(host), None

    def repeat_alert_events(self, now=None):
        """الأجهزة اللي لسه واقعة وبقالها فترة من غير تنبيه — تنبيه متكرر كل X دقيقة.

        الحساب من وقت الوقوع أو آخر تنبيه متكرر، وبيتحفظ في hosts.json عشان
        إعادة تشغيل الأداة ما تبعتش تنبيه فورًا.
        """
        now = now_ts() if now is None else now
        if not self.settings.get("alert_repeat", True):
            return []
        try:
            gap = float(self.settings.get("alert_repeat_min") or 30) * 60.0
        except (TypeError, ValueError):
            gap = 1800.0
        if gap < 60:
            gap = 60.0
        events = []
        with self.lock:
            for host in self.hosts:
                if self.is_paused(host, now):
                    continue
                incident = self._open_incident(host["id"])
                if not incident:
                    continue
                last = host.get("repeat_at") or incident["started_at"]
                if now - float(last) < gap:
                    continue
                host["repeat_at"] = now
                events.append({
                    "type": "down_repeat",
                    "host_id": host["id"],
                    "name": host["name"],
                    "target": host["target"],
                    "port": host.get("port"),
                    "kind": host.get("kind"),
                    "at": now,
                    "started_at": incident["started_at"],
                    "duration_s": round(now - incident["started_at"], 1),
                    "gap_min": int(round(gap / 60.0)),
                })
            if events:
                self.save_hosts()
        return events

    def _sync_appearance(self):
        """لو settings.json اتغير من بره (قائمة الأيقونة)، نقرا الشكل واللغة منه."""
        try:
            mtime = os.path.getmtime(self.settings_path)
        except OSError:
            return
        if self._settings_mtime == mtime:
            return
        self._settings_mtime = mtime
        try:
            with open(self.settings_path, encoding="utf-8") as handle:
                saved = json.load(handle)
        except Exception:
            return
        if not isinstance(saved, dict):
            return
        for key, allowed in (("lang", ("ar", "en")), ("theme", ("dark", "light"))):
            value = str(saved.get(key) or "").strip().lower()
            if value in allowed and value != self.settings.get(key):
                self.settings[key] = value
                if key == "lang":
                    set_lang(value)

    def snapshot(self):
        self._sync_appearance()
        with self.lock:
            hosts = [self._public(h) for h in self.hosts]
            now = now_ts()
            mon = dict(self.monitor_state)
            threads = {name: dict(item) for name, item in self.thread_health.items()}
            for name, thread in (("monitor", MONITOR), ("wan", WANMON), ("syslog", SYSLOG),
                                 ("telegram", NOTIFIER), ("watchdog", NETDOG)):
                if thread is None:
                    continue
                item = dict(threads.get(name) or {})
                try:
                    item["alive"] = bool(thread.is_alive())
                except Exception:
                    pass
                # v1.6.9: عدد الإعادات بيظهر في الرئيسية، فلازم يبقى رقم دايمًا
                if not isinstance(item.get("restarts"), int):
                    item["restarts"] = 0
                threads[name] = item
            try:
                interval = float(self.settings.get("interval") or 30)
            except (TypeError, ValueError):
                interval = 30.0
        stall = None
        if mon.get("last_at"):
            stall = round(max(0.0, now - float(mon["last_at"])), 1)
        limit = max(30.0, interval * 3.0)
        return {
            "version": APP_VERSION,
            # v1.7.1: مكان البيانات نفسه، عشان يبان في الإعدادات من غير ما يتخمّن.
            "data_dir": DATA_DIR,
            "backup_dir_label": display_path(os.path.join(DATA_DIR, "backups")),
            "server": {"started_at": PROCESS_START, "now": time.time(),
                       "service": bool(SERVICE_RUNTIME.get("running")),
                       "last_stop": last_service_stop(),
                       "windows": os.name == "nt"},
            "settings": self.public_settings(),
            "schedules": self.schedules_public(),
            # v1.9.7: بنود التفريغ بتيجي من السيرفر، فالواجهة والاختبارات بيعرفوا
            # «كل الداتا» من غير ما يكتبوا الليستة بإيدهم.
            "factory_items": list(FACTORY_ITEMS),
            "hosts": hosts,
            "server_time": now,
            "monitor": {
                "cycles": mon.get("cycles"),
                "last_at": mon.get("last_at"),
                "last_cycle_s": mon.get("last_cycle_s"),
                "stall_s": stall,
                "limit_s": limit,
                "interval": interval,
                "errors": mon.get("errors"),
                "last_error": mon.get("last_error"),
                "last_error_at": mon.get("last_error_at"),
                "degraded": bool(mon.get("last_error") and mon.get("last_error_at")
                                 and (not mon.get("last_ok_at")
                                      or float(mon["last_error_at"]) >= float(mon["last_ok_at"]))),
                "stalled": bool(stall is not None and stall > limit),
            },
            "threads": threads,
        }

    def note_monitor_cycle(self, ok, error=None, cycle_s=None):
        """بتتسجل بعد كل دورة فحص — منها الواجهة تعرف الحلقة شغالة ولا واقفة."""
        with self.lock:
            st = self.monitor_state
            now = now_ts()
            st["cycles"] = int(st.get("cycles") or 0) + 1
            st["last_at"] = now
            st["last_cycle_s"] = cycle_s
            if ok:
                st["last_ok_at"] = now
            else:
                st["errors"] = int(st.get("errors") or 0) + 1
                st["last_error"] = error
                st["last_error_at"] = now

    def note_thread(self, name, alive, restarts=None, note=None):
        """حالة خيوط الخلفية (monitor / wan / syslog / telegram / watchdog)."""
        with self.lock:
            item = dict(self.thread_health.get(name) or {})
            item["alive"] = bool(alive)
            item["at"] = now_ts()
            if restarts is not None:
                item["restarts"] = int(restarts)
            if note is not None:
                item["note"] = note
            self.thread_health[name] = item

    def incidents_public(self, host_id=None, limit=200, offset=0):
        """آخر الحوادث، الأحدث الأول. offset للتحميل التدريجي في الصفحة."""
        now = now_ts()
        with self.lock:
            result = []
            skipped = 0
            for inc in reversed(self.incidents):
                if host_id and inc["host_id"] != host_id:
                    continue
                if skipped < int(offset or 0):
                    skipped += 1
                    continue
                host = self._find(inc["host_id"])
                ended = inc.get("ended_at")
                result.append(
                    {
                        "id": inc["id"],
                        "host_id": inc["host_id"],
                        "host_name": host["name"] if host else (inc.get("host_name") or t("جهاز محذوف")),
                        "target": host["target"] if host else inc.get("target"),
                        "started_at": inc["started_at"],
                        "ended_at": ended,
                        "start_iso": inc.get("start_iso"),
                        "end_iso": inc.get("end_iso"),
                        "start_local": inc.get("start_local"),
                        "end_local": inc.get("end_local"),
                        "duration_s": round((ended if ended is not None else now) - inc["started_at"], 1),
                        "open": ended is None,
                        "read": bool(inc.get("read")),
                        "closed_reason": inc.get("closed_reason"),
                    }
                )
                if len(result) >= limit:
                    break
            return {
                "incidents": result,
                "total": len(self.incidents),
                # v1.8.0: عدد المطابق للفلتر، عشان «عرض المزيد» يعرف فيه كمان ولا خلص
                "matched": sum(1 for i in self.incidents
                               if not host_id or str(i.get("host_id")) == str(host_id)),
                "open_count": sum(1 for i in self.incidents if i.get("ended_at") is None),
                "unread_count": sum(1 for i in self.incidents if not i.get("read")),
                "server_time": now,
            }

    def mark_incidents_read(self, ids=None, everything=False):
        """بيعلّم حوادث كمقروءة. everything=True معناها الكل."""
        with self.lock:
            changed = 0
            want = None if everything else set(ids or [])
            for inc in self.incidents:
                if want is not None and inc["id"] not in want:
                    continue
                if not inc.get("read"):
                    inc["read"] = True
                    changed += 1
        if changed:
            self.save_incidents()
        return {"ok": True, "changed": changed}

    def delete_incidents(self, ids):
        """بيمسح حوادث محددة بالمعرّف. الحوادث المفتوحة مش بتتمسح."""
        want = set(ids or [])
        with self.lock:
            keep, removed, skipped = [], 0, 0
            for inc in self.incidents:
                if inc["id"] in want:
                    if inc.get("ended_at") is None:
                        keep.append(inc)
                        skipped += 1
                    else:
                        removed += 1
                    continue
                keep.append(inc)
            self.incidents = keep
        if removed:
            self.save_incidents()
        return {"ok": True, "removed": removed, "skipped_open": skipped}

    def clear_incidents(self):
        """بيمسح الحوادث المنتهية من السجل بس.

        الحوادث المفتوحة بتفضل، لأنها حالة الجهاز دلوقتي وأي كود بيعتمد عليها
        (زي تنبيه الرجوع ومدة الانقطاع) لازم يلاقيها. الأجهزة وإعداداتها
        (hosts.json) مش بتتلمس خالص.
        """
        with self.lock:
            before = len(self.incidents)
            self.incidents = [inc for inc in self.incidents if inc.get("ended_at") is None]
            removed = before - len(self.incidents)
            if removed:
                self.save_incidents()
            return {"removed": removed, "kept_open": len(self.incidents)}

    def clear_history(self):
        """v1.8.2: مسح سجل القراءات والمجمّع بالساعة اللي التقارير بتقرا منه.

        زي التفريغ اللي بيعمل نفسه مرة واحدة بعد الترقية: القراءات القديمة
        بتروح، والتقارير بتبدأ من دلوقتي. الأجهزة والإعدادات والحوادث مش بتتلمس.
        """
        with self.lock:
            hot = sum(len(rows or {}) for rows in (self.history or {}).values())
            cold = sum(len(rows or {}) for rows in (self.rollup or {}).values())
            self.history = {}
            self.rollup = {}
            self.save_history()
            self.save_rollup()
            return {"removed": hot + cold, "readings": hot, "rollup": cold}

    def clear_wan_events(self):
        """بيمسح جدول أحداث الخطوط بس.

        إعدادات الخطوط (الاسم، الـifIndex، الجيت واي، الكلمات، الأوزان) والعدادات
        وحالة كشف التحويل كلها بتفضل زي ما هي — بنفضّي قائمة الأحداث وبس.
        """
        with self.lock:
            removed = len(self.wan.get("events") or [])
            self.wan["events"] = []
            if removed:
                self.save_wan()
            return {"removed": removed}

    def get_public(self, host_id):
        with self.lock:
            host = self._find(host_id)
            return self._public(host) if host else None

    # ---- تعديل ----
    def add(self, payload):
        data, error = validate_host(payload)
        if error:
            return None, error
        with self.lock:
            host = {
                "id": "h-" + uuid.uuid4().hex[:8],
                "name": data["name"],
                "target": data["target"],
                "port": data.get("port"),
                "kind": data["kind"],
                "checks": 0,
                "fails": 0,
                "history": [],
                "last": None,
            }
            host["added"] = max([int(h.get("added") or 0) for h in self.hosts] or [0]) + 1
            host["seq"] = max([int(h.get("seq") or 0) for h in self.hosts] or [0]) + 1
            self.hosts.append(host)
            self.save_hosts()
            return self._public(host), None

    def update(self, host_id, payload):
        data, error = validate_host(payload, partial=True)
        if error:
            return None, error
        with self.lock:
            host = self._find(host_id)
            if not host:
                return None, t("الجهاز مش موجود")
            target_changed = False
            for key in ("name", "target", "kind", "port"):
                if key in data and data[key] != host.get(key):
                    if key in ("target", "kind", "port"):
                        target_changed = True
                    host[key] = data[key]
            if data.get("kind") == "tcp" and not host.get("port"):
                return None, t("فحص TCP محتاج رقم بورت")
            if target_changed:
                # لو العنوان اتغيّر، الأرقام القديمة مش بتاعة نفس الجهاز
                host["checks"] = 0
                host["fails"] = 0
                host["history"] = []
                host["last"] = None
            self.save_hosts()
            return self._public(host), None

    def delete(self, host_id):
        with self.lock:
            for index, host in enumerate(self.hosts):
                if host["id"] == host_id:
                    open_inc = self._open_incident(host_id)
                    if open_inc:
                        self._close_incident(open_inc, t("الجهاز اتحذف من الأداة"))
                        self.save_incidents()
                    removed = self.hosts.pop(index)
                    self.save_hosts()
                    return self._public(removed), None
            return None, t("الجهاز مش موجود")

    def record(self, host_id, result):
        with self.lock:
            host = self._find(host_id)
            if not host:
                return
            # v1.6.6: جهاز موقوف (يدوي أو مؤقت) ما بيسجلش فحص ولا بيفتح حادثة،
            # حتى لو حد ضغط «فحص الآن» وهو موقوف
            if self.is_paused(host):
                return
            ok = bool(result.get("ok"))
            ms = result.get("ms")
            status = "down" if not ok else ("slow" if (ms is not None and ms >= self.settings["slow_ms"]) else "up")
            host["last"] = {
                "t": now_ts(),
                "ok": ok,
                "ms": ms,
                "status": status,
                "via": result.get("via") or host.get("kind"),
                "error": result.get("error"),
            }
            host["checks"] = int(host.get("checks") or 0) + 1
            if not ok:
                host["fails"] = int(host.get("fails") or 0) + 1
            hist = host.setdefault("history", [])
            hist.append({"t": host["last"]["t"], "ok": ok, "ms": ms, "status": status})
            del hist[:-HISTORY_LEN]

            # سجل الانقطاعات: الحادثة بتفتح مع أول فحص فاشل وبتتقفل مع أول فحص ناجح بعده
            incident_changed = False
            event = None
            if not ok:
                host["fail_streak"] = int(host.get("fail_streak") or 0) + 1
                if host["fail_streak"] == 1:
                    host["first_fail_at"] = host["last"]["t"]
                fails_needed = max(1, int(self.settings.get("incident_fails") or INCIDENT_FAILS))
                if (not self._open_incident(host["id"])
                        and host["fail_streak"] >= fails_needed):
                    # البداية = أول فحص فاشل، مش الفحص اللي إحنا فيه
                    self._open_incident_for(host, host.get("first_fail_at"))
                    incident_changed = True
                    # أول تنبيه متكرر بعد الفترة من وقت الوقوع
                    host["repeat_at"] = host["last"]["t"]
                    event = {
                        "type": "down",
                        "host_id": host["id"],
                        "name": host["name"],
                        "target": host["target"],
                        "port": host.get("port"),
                        "kind": host.get("kind"),
                        "at": host["last"]["t"],
                        "error": result.get("error"),
                    }
            else:
                host["fail_streak"] = 0
                host["first_fail_at"] = None
                open_inc = self._open_incident(host["id"])
                if open_inc:
                    self._close_incident(open_inc)
                    incident_changed = True
                    host["repeat_at"] = None
                    event = {
                        "type": "up",
                        "host_id": host["id"],
                        "name": host["name"],
                        "target": host["target"],
                        "port": host.get("port"),
                        "kind": host.get("kind"),
                        "at": open_inc["ended_at"],
                        "started_at": open_inc["started_at"],
                        "duration_s": round(open_inc["ended_at"] - open_inc["started_at"], 1),
                    }

            self.save_hosts()
            if incident_changed:
                self.save_incidents()
            try:
                # v1.6.5: بنسجل القراءة في السجل بالساعة (والوقوع بالتقريب حسب الفاصل)
                self._history_add(host["id"], host["last"]["t"], ok, ms,
                                  down_s=0.0 if ok else float(self.settings.get("interval") or 30))
            except Exception:
                pass
            return event

    def set_settings(self, payload):
        if not isinstance(payload, dict):
            return None, t("البيانات اللي وصلت مش صحيحة")
        with self.lock:
            if "interval" in payload:
                try:
                    interval = int(payload["interval"])
                except (TypeError, ValueError):
                    return None, t("الفاصل لازم يكون رقم بالثواني")
                if not (5 <= interval <= 3600):
                    return None, t("الفاصل لازم يكون بين 5 و 3600 ثانية")
                self.settings["interval"] = interval
            if "slow_ms" in payload:
                try:
                    slow = int(payload["slow_ms"])
                except (TypeError, ValueError):
                    return None, t("حد البطء لازم يكون رقم بالمللي ثانية")
                if not (1 <= slow <= 60000):
                    return None, t("حد البطء لازم يكون بين 1 و 60000 مللي ثانية")
                self.settings["slow_ms"] = slow
            if "alerts" in payload:
                self.settings["alerts"] = bool(payload["alerts"])
            if "lang" in payload:
                value = str(payload.get("lang") or "").strip().lower()
                if value not in ("ar", "en"):
                    return None, t("اللغة لازم تكون ar أو en")
                self.settings["lang"] = value
                set_lang(value)
            if "theme" in payload:
                value = str(payload.get("theme") or "").strip().lower()
                if value not in ("dark", "light"):
                    return None, t("الثيم لازم يكون dark أو light")
                self.settings["theme"] = value
            if "card_size" in payload:
                value = str(payload.get("card_size") or "").strip().lower()
                if value not in ("sm", "md", "lg"):
                    return None, t("حجم الكروت لازم يكون sm أو md أو lg")
                self.settings["card_size"] = value
            if "nav_collapsed" in payload:
                self.settings["nav_collapsed"] = bool(payload.get("nav_collapsed"))
            if "allow_lan" in payload:
                # v1.7.6: تغيير الخيار بيعيد ربط الاستقبال فورًا، من غير إعادة تشغيل.
                self.settings["allow_lan"] = bool(payload.get("allow_lan"))
            if "brand_name" in payload:
                name = _clean_brand_name(payload.get("brand_name"))
                if not name:
                    return None, t("اسم الشركة مش فاضي")
                self.settings["brand_name"] = name

            # ---- تنبيهات تليجرام ----
            token = str(self.settings.get("tg_token") or "")
            chat = str(self.settings.get("tg_chat") or "")
            enabled = bool(self.settings.get("tg_enabled", False))
            if "tg_token" in payload:
                candidate = str(payload.get("tg_token") or "").strip()
                if candidate:
                    if not re.match(r"^\d{5,}:[A-Za-z0-9_\-]{20,}$", candidate):
                        return None, t("شكل الـ bot token مش صح، المفروض يبقى زي 123456789:AAH...")
                    token = candidate
            if payload.get("clear_token"):
                token = ""
            if "tg_chat" in payload:
                candidate = str(payload.get("tg_chat") or "").strip()
                if candidate and not re.match(r"^(@[A-Za-z0-9_]{3,}|-?\d{4,})$", candidate):
                    return None, t("الـ chat id مش صح، خليه رقم زي 123456789 أو @channel")
                chat = candidate
            if "tg_enabled" in payload:
                enabled = bool(payload["tg_enabled"])
            # v1.9.2: مفاتيح مجموعات التنبيهات
            for _k in TG_GROUPS:
                if _k in payload:
                    self.settings[_k] = bool(payload[_k])
            if enabled and not (token and chat):
                return None, t("اكتب bot token و chat id الأول قبل ما تفعّل تنبيهات تليجرام")
            self.settings["tg_token"] = token
            self.settings["tg_chat"] = chat
            self.settings["tg_enabled"] = enabled

            # ---- خطوط الإنترنت ----
            if "snmp_host" in payload:
                candidate = str(payload.get("snmp_host") or "").strip()
                if candidate and not re.match(r"^[A-Za-z0-9._\-:]+$", candidate):
                    return None, t("عنوان جهاز الـSNMP مش صحيح (IP أو دومين)")
                self.settings["snmp_host"] = candidate
            if "snmp_community" in payload:
                candidate = str(payload.get("snmp_community") or "").strip()
                if len(candidate) > 64:
                    return None, t("الـ community طويل أوي (64 حرف بحد أقصى)")
                if candidate:
                    self.settings["snmp_community"] = candidate
            if payload.get("clear_snmp_community"):
                self.settings["snmp_community"] = ""
            if "snmp_port" in payload:
                try:
                    value = int(payload.get("snmp_port") or 161)
                except (TypeError, ValueError):
                    return None, t("بورت الـSNMP لازم يكون رقم")
                if not (1 <= value <= 65535):
                    return None, t("بورت الـSNMP لازم يكون بين 1 و 65535")
                self.settings["snmp_port"] = value
            if "snmp_interval" in payload:
                try:
                    value = int(payload.get("snmp_interval") or 30)
                except (TypeError, ValueError):
                    return None, t("فاصل قراءة الخطوط لازم يكون رقم بالثواني")
                if not (5 <= value <= 3600):
                    return None, t("فاصل قراءة الخطوط لازم يكون بين 5 و 3600 ثانية")
                self.settings["snmp_interval"] = value
            if "snmp_enabled" in payload:
                self.settings["snmp_enabled"] = bool(payload["snmp_enabled"])
            if "syslog_port" in payload:
                try:
                    value = int(payload.get("syslog_port") or 514)
                except (TypeError, ValueError):
                    return None, t("بورت الـsyslog لازم يكون رقم")
                if not (1 <= value <= 65535):
                    return None, t("بورت الـsyslog لازم يكون بين 1 و 65535")
                self.settings["syslog_port"] = value
            if "syslog_enabled" in payload:
                self.settings["syslog_enabled"] = bool(payload["syslog_enabled"])
            if "traffic_enabled" in payload:
                self.settings["traffic_enabled"] = bool(payload["traffic_enabled"])
            if "traffic_retention_days" in payload:
                try:
                    value = int(payload.get("traffic_retention_days") or TRAFFIC_DEFAULT_RETENTION)
                except (TypeError, ValueError):
                    return None, t("مدة الاحتفاظ بتقرير الاستهلاك لازم تكون رقم بالأيام")
                if not (1 <= value <= 3650):
                    return None, t("مدة الاحتفاظ لازم تكون بين 1 و 3650 يوم")
                self.settings["traffic_retention_days"] = value
            if "traffic_max_rows" in payload:
                try:
                    value = int(payload.get("traffic_max_rows") or TRAFFIC_DEFAULT_MAX_ROWS)
                except (TypeError, ValueError):
                    return None, t("حد صفوف تقرير الاستهلاك لازم يكون رقم")
                if not (1000 <= value <= 2000000):
                    return None, t("حد الصفوف لازم يكون بين 1000 و 2000000")
                self.settings["traffic_max_rows"] = value
            if "wan_err_pct" in payload:
                try:
                    value = float(payload.get("wan_err_pct") or 0)
                except (TypeError, ValueError):
                    return None, t("نسبة الأخطاء لازم تكون رقم")
                if not (0 <= value <= 100):
                    return None, t("نسبة الأخطاء لازم تكون بين 0 و 100")
                self.settings["wan_err_pct"] = value
            # ---- فحص الإنترنت الحقيقي ----
            if "net_check_targets" in payload:
                raw = payload.get("net_check_targets")
                if isinstance(raw, (list, tuple)):
                    items = [str(item).strip() for item in raw]
                else:
                    items = [item.strip() for item in str(raw or "").replace("\n", ",").split(",")]
                items = [item for item in items if item]
                if len(items) > 5:
                    return None, t("أقصى 5 عناوين لفحص الإنترنت")
                for item in items:
                    if not re.match(r"^(https?://)?[A-Za-z0-9._:\-/%?=&+#~]+$", item):
                        return None, t("العنوان مش صحيح: %s") % item
                if not items:
                    return None, t("اكتب عنوان واحد على الأقل لفحص الإنترنت")
                self.settings["net_check_targets"] = ",".join(items)
            if "net_check_interval" in payload:
                try:
                    value = int(payload.get("net_check_interval") or 20)
                except (TypeError, ValueError):
                    return None, t("فاصل فحص الإنترنت لازم يكون رقم بالثواني")
                if not (5 <= value <= 3600):
                    return None, t("فاصل فحص الإنترنت لازم يكون بين 5 و 3600 ثانية")
                self.settings["net_check_interval"] = value
            if "incident_fails" in payload:
                try:
                    value = int(payload.get("incident_fails") or 2)
                except (TypeError, ValueError):
                    return None, t("عدد الفشل المتتالي لازم يكون رقم")
                if not (1 <= value <= 20):
                    return None, t("عدد الفشل المتتالي لازم يكون بين 1 و 20")
                self.settings["incident_fails"] = value
            if "net_check_fails" in payload:
                try:
                    value = int(payload.get("net_check_fails") or 3)
                except (TypeError, ValueError):
                    return None, t("عدد مرات الفشل لازم يكون رقم")
                if not (1 <= value <= 20):
                    return None, t("عدد مرات الفشل لازم يكون بين 1 و 20")
                self.settings["net_check_fails"] = value
            if "net_check_min_down" in payload:
                try:
                    value = int(payload.get("net_check_min_down") or 60)
                except (TypeError, ValueError):
                    return None, t("أقل مدة انقطاع لازم تكون رقم بالثواني")
                if not (0 <= value <= 3600):
                    return None, t("أقل مدة انقطاع لازم تكون بين 0 و 3600 ثانية")
                self.settings["net_check_min_down"] = value
            if "net_check_enabled" in payload:
                self.settings["net_check_enabled"] = bool(payload["net_check_enabled"])
            if "net_ping_target" in payload:
                candidate = str(payload.get("net_ping_target") or "").strip()
                if candidate and not re.match(r"^[A-Za-z0-9][A-Za-z0-9\.\-:]{0,118}$", candidate):
                    return None, t("هدف ping الإنترنت مش صحيح (IP أو اسم زي 8.8.8.8)")
                self.settings["net_ping_target"] = candidate or "8.8.8.8"
            if "net_ping_interval" in payload:
                try:
                    value = int(payload.get("net_ping_interval") or 15)
                except (TypeError, ValueError):
                    return None, t("فاصل ping الإنترنت لازم يكون رقم بالثواني")
                if not (5 <= value <= 3600):
                    return None, t("فاصل ping الإنترنت لازم يكون بين 5 و 3600 ثانية")
                self.settings["net_ping_interval"] = value
            if "net_ping_enabled" in payload:
                self.settings["net_ping_enabled"] = bool(payload["net_ping_enabled"])

            # ---- v1.6.4: التنبيه المتكرر والملخص اليومي ----
            if "alert_repeat" in payload:
                self.settings["alert_repeat"] = bool(payload["alert_repeat"])
            if "alert_repeat_min" in payload:
                try:
                    repeat_min = int(payload["alert_repeat_min"])
                except (TypeError, ValueError):
                    return None, t("التنبيه المتكرر لازم يكون رقم بالدقايق")
                if not (5 <= repeat_min <= 1440):
                    return None, t("التنبيه المتكرر لازم يكون بين 5 و1440 دقيقة")
                self.settings["alert_repeat_min"] = repeat_min
            if "digest_enabled" in payload:
                self.settings["digest_enabled"] = bool(payload["digest_enabled"])
            if "digest_time" in payload:
                text = str(payload.get("digest_time") or "").strip()
                if not re.match(r"^([01]?\d|2[0-3]):[0-5]\d$", text):
                    return None, t("وقت الملخص لازم يكون زي 08:00")
                self.settings["digest_time"] = _clean_hhmm(text, "08:00")
            # ---- v1.6.4: النسخة الأسبوعية ----
            if "auto_backup" in payload:
                self.settings["auto_backup"] = bool(payload["auto_backup"])
            if "auto_backup_dir" in payload:
                folder = str(payload.get("auto_backup_dir") or "").strip()
                if folder:
                    try:
                        os.makedirs(folder, exist_ok=True)
                    except Exception:
                        return None, t("مش قادر أفتح الفولدر ده: %s") % folder
                    if not os.path.isdir(folder):
                        return None, t("مش قادر أفتح الفولدر ده: %s") % folder
                self.settings["auto_backup_dir"] = folder
            if "auto_backup_keep" in payload:
                try:
                    keep = int(payload["auto_backup_keep"])
                except (TypeError, ValueError):
                    return None, t("عدد النسخ المحفوظة لازم يكون رقم")
                if not (1 <= keep <= 60):
                    return None, t("عدد النسخ المحفوظة لازم يكون بين 1 و60")
                self.settings["auto_backup_keep"] = keep
            if "auto_backup_dow" in payload:
                try:
                    dow = int(payload["auto_backup_dow"])
                except (TypeError, ValueError):
                    return None, t("يوم النسخة لازم يكون من 0 لـ6")
                if not (0 <= dow <= 6):
                    return None, t("يوم النسخة لازم يكون من 0 لـ6")
                self.settings["auto_backup_dow"] = dow
            if "auto_backup_time" in payload:
                text = str(payload.get("auto_backup_time") or "").strip()
                if not re.match(r"^([01]?\d|2[0-3]):[0-5]\d$", text):
                    return None, t("وقت النسخة لازم يكون زي 09:00")
                self.settings["auto_backup_time"] = _clean_hhmm(text, "09:00")
            if "auto_backup_freq" in payload:
                freq = str(payload["auto_backup_freq"] or "").strip().lower()
                if freq not in ("day", "week"):
                    return None, t("النسخة بتكون كل يوم أو كل أسبوع")
                self.settings["auto_backup_freq"] = freq
            if "auto_backup_daily_time" in payload:
                text = str(payload["auto_backup_daily_time"] or "").strip()
                if not re.match(r"^([01]?\d|2[0-3]):[0-5]\d$", text):
                    return None, t("وقت النسخة لازم يكون زي 09:00")
                self.settings["auto_backup_daily_time"] = _clean_hhmm(text, "09:00")
            if "auto_backup_secrets" in payload:
                self.settings["auto_backup_secrets"] = bool(payload["auto_backup_secrets"])
            if "auto_backup_password" in payload:
                value = str(payload.get("auto_backup_password") or "")
                if value and len(value) < _backup_min_password():
                    return None, t("باسورد النسخة التلقائية لازم يكون 8 حروف على الأقل")
                self.settings["auto_backup_password"] = value
            if "auto_backup_snmp" in payload:
                self.settings["auto_backup_snmp"] = bool(payload["auto_backup_snmp"])
            if self.settings.get("auto_backup") and not str(self.settings.get("auto_backup_dir") or "").strip():
                return None, t("اختار فولدر النسخة قبل ما تشغّل النسخة الأسبوعية")

            if self.settings.get("snmp_enabled") and not (self.settings.get("snmp_host") and self.settings.get("snmp_community")):
                return None, t("اكتب عنوان جهاز الـSNMP والـ community الأول قبل ما تفعّل قراءة الخطوط")

            self.save_settings()
            return self.public_settings(), None


# --------------------------------------------------------------------------
# حلقة الفحص
# --------------------------------------------------------------------------
class Monitor(threading.Thread):
    def __init__(self, store):
        super().__init__(daemon=True, name="lanmonitoring-monitor")
        self.store = store
        self.stop_event = threading.Event()

    def stop(self):
        self.stop_event.set()

    def run(self):
        """حلقة الفحص: أي استثناء جوّاها بيتسجل ويفضل ماشي — عمرها ما تموت في صمت."""
        while not self.stop_event.is_set():
            started = time.time()
            ok, error = True, None
            try:
                failures = self._cycle()
                if failures:
                    ok = False
                    error = t("تعذّر تسجيل نتيجة %d جهاز في الدورة (الملف مقفول؟)") % failures
            except Exception as exc:
                ok = False
                error = "%s: %s" % (type(exc).__name__, exc)
                app_log("monitor", t("دورة الفحص وقعت: %s\n%s") % (error, traceback.format_exc()))
            try:
                self.store.note_monitor_cycle(ok, error, round(time.time() - started, 2))
            except Exception:
                pass
            try:
                # v1.6.5: السجل بيتكتب مرة واحدة في الدورة
                self.store.flush_history()
            except Exception:
                pass
            try:
                interval = float(self.store.settings.get("interval") or 30)
            except (TypeError, ValueError):
                interval = 30.0
            elapsed = time.time() - started
            self.stop_event.wait(max(1.0, interval - elapsed))

    def _cycle(self):
        with self.store.lock:
            targets = [dict(h) for h in self.store.hosts]
        events = []
        failures = 0
        now = now_ts()
        for host in targets:
            if self.stop_event.is_set():
                break
            # v1.6.4: جهاز موقوف مؤقتًا ما بيتفحصش خالص — مفيش تنبيه ولا سطر انقطاع
            self.store.clear_expired_pause(host, now)
            if self.store.is_paused(host, now):
                continue
            try:
                result = run_check(host)
            except Exception as exc:
                result = {"ok": False, "ms": None, "via": host.get("kind"), "error": str(exc)}
            try:
                event = self.store.record(host["id"], result)
            except Exception as exc:
                # فشل كتابة عابر (الملف مقفول لحظة) مايوقفش الفحص كله
                app_log("monitor", t("تعذّر تسجيل نتيجة «%s» (%s): %s") % (
                    host.get("name"), host.get("target"), exc))
                failures += 1
                continue
            if event:
                events.append(event)
        # التنبيه بيتجمع للدورة كلها عشان لو كتر من جهاز وقع مع بعض يوصلوا في رسالة واحدة
        if events and NOTIFIER is not None:
            try:
                NOTIFIER.notify(events)
            except Exception as exc:
                app_log("monitor", t("تعذّر تجهيز تنبيه تليجرام: %s") % exc)
        # v1.6.4: تنبيه متكرر للأجهزة اللي لسه واقعة (كل alert_repeat_min دقيقة)
        if NOTIFIER is not None:
            try:
                repeats = self.store.repeat_alert_events(now)
                if repeats:
                    NOTIFIER.notify(repeats)
            except Exception as exc:
                app_log("monitor", t("تعذّر تجهيز تنبيه تليجرام: %s") % exc)
        return failures

    def check_now(self, host_id):
        with self.store.lock:
            host = self.store._find(host_id)
            host_copy = dict(host) if host else None
        if not host_copy:
            return None
        if self.store.is_paused(host_copy):
            # موقوف مؤقتًا: الفحص اليدوي مش بيعمل حاجة، والواجهة بتقول السبب
            return self.store.get_public(host_id)
        result = run_check(host_copy)
        event = self.store.record(host_id, result)
        if event and NOTIFIER:
            NOTIFIER.notify([event])
        return self.store.get_public(host_id)


class Notifier(threading.Thread):
    """بياخد أحداث الوقوع والرجوع ويبعتها تليجرام في الخلفية، من غير ما يعطّل الفحص."""

    def __init__(self, store):
        super().__init__(daemon=True, name="lanmonitoring-telegram")
        self.store = store
        self.queue = queue.Queue()

    def notify(self, events):
        if not events:
            return
        self.queue.put(list(events))

    # v1.9.20: كل دقيقة بنجرّب اللي فشل إرساله، بدل ما نستنى حدث جديد.
    RETRY_SECONDS = 60

    def run(self):
        while True:
            try:
                events = self.queue.get(timeout=self.RETRY_SECONDS)
            except queue.Empty:
                try:
                    self._retry_outbox()
                except Exception as exc:  # أي مشكلة في الإرسال متكسرش الأداة
                    safe_print(t("[تنبيه] مشكلة في تنبيه تليجرام: %s") % exc)
                continue
            try:
                self._flush(events)
            except Exception as exc:  # أي مشكلة في الإرسال متكسرش الأداة
                safe_print(t("[تنبيه] مشكلة في تنبيه تليجرام: %s") % exc)

    def _deliver(self, token, chat, text, kind=""):
        """محاولة إرسال واحدة، وكل محاولة بتتسجل بنتيجتها في لوج البرنامج."""
        started = time.time()
        ok, detail = send_telegram(token, chat, text)
        took = round(time.time() - started, 1)
        self.store.set_tg_last(ok, detail)
        self.store.record_alert_result(ok, detail)
        self.store.alert_log_add(ok, detail, kind)
        if ok:
            app_log("telegram", "%s sent in %ss (%d chars)" % (kind or "alert", took, len(text)))
        else:
            app_log("telegram", "%s failed after %ss: %s" % (kind or "alert", took, detail))
        return ok, detail

    def _retry_outbox(self):
        """بيبعت اللي اتأخر بالترتيب. لو أول واحدة فشلت، الباقي بيستنى."""
        with self.store.lock:
            settings = dict(self.store.settings)
        token = (settings.get("tg_token") or "").strip()
        chat = (settings.get("tg_chat") or "").strip()
        if not settings.get("tg_enabled") or not token or not chat:
            return
        for item in self.store.outbox_pending():
            text = str(item.get("text") or "")
            if not text.strip():
                self.store.outbox_result(text, True)
                continue
            ok, detail = self._deliver(token, chat, text, "retry")
            self.store.outbox_result(text, ok, detail)
            if not ok:
                return

    def _flush(self, events):
        with self.store.lock:
            settings = dict(self.store.settings)
        token = (settings.get("tg_token") or "").strip()
        chat = (settings.get("tg_chat") or "").strip()
        if not settings.get("tg_enabled") or not token or not chat:
            # v1.7.10: بيتخزن كود مش نص، عشان الواجهة تعرضه بلغتها هي.
            self.store.record_alert_result(False, "tg_off")
            return

        # v1.9.2: كل نوع تنبيه ليه مفتاح مجموعته. المفتاح المقفول بيتخطى الحدث
        # بتاعه بس، والباقي بيتبعت عادي.
        def on(key):
            return bool(settings.get(key, True))

        # v1.9.21: تحول الترافيك ووقوع الخط بقوا مفتاحين منفصلين.
        wan_events = []
        for item in events:
            wan_kind = str(item.get("type", ""))
            if not wan_kind.startswith("wan_"):
                continue
            if wan_kind == "wan_failover":
                if on("tg_wan_shift"):
                    wan_events.append(item)
            elif on("tg_wan_down"):
                wan_events.append(item)
        if wan_events:
            texts = [build_wan_text(wan_events)]
        else:
            texts = []
        net_events = [e for e in events if e.get("type") in ("net_down", "net_up")] if on("tg_net") else []
        if net_events:
            texts.append(build_net_text(net_events))
        if not on("tg_devices"):
            downs, ups, repeats = [], [], []
        else:
            downs = [e for e in events if e["type"] == "down"]
            ups = [e for e in events if e["type"] == "up"]
            repeats = [e for e in events if e["type"] == "down_repeat"]
        if downs:
            texts.append(build_down_text(downs))
        if ups:
            texts.append(build_up_text(ups))
        if repeats:
            texts.append(build_repeat_text(repeats))

        for text in texts:
            ok, detail = self._deliver(token, chat, text, "alert")
            if not ok:
                self.store.outbox_add(text, detail)
                safe_print(t("[تنبيه] تليجرام: %s") % detail)
        # اللي كان مستني من محاولة فاشلة بيتبعت بالترتيب أول ما الاتصال يبقى موجود.
        self._retry_outbox()


class WanMonitor(threading.Thread):
    """بيقرا خطوط الإنترنت بالـSNMP كل فترة، وبيبعت تنبيهات التغيير."""

    def __init__(self, store):
        super().__init__(daemon=True, name="lanmonitoring-wan")
        self.store = store
        self.stop_event = threading.Event()

    def stop(self):
        self.stop_event.set()

    def run(self):
        last_slow = 0.0
        while not self.stop_event.is_set():
            started = time.time()
            try:
                with self.store.lock:
                    enabled = bool(self.store.settings.get("snmp_enabled"))
                    has_lines = bool(self.store.wan["lines"])
                    slow_every = float(self.store.settings.get("snmp_interval") or 30)
                if enabled and has_lines:
                    # v1.9.3: العدادات كل 5 ثواني. البينج وقراءة العناوين
                    # والمسارات (اللي مش محتاجة سرعة) بيفضلوا على snmp_interval.
                    slow_now = (time.time() - last_slow) >= max(1.0, slow_every)
                    if slow_now:
                        last_slow = time.time()
                    events, error = self.store.wan_poll_now(with_ping=slow_now,
                                                            with_addresses=slow_now)
                    if error:
                        # v1.9.3: الدورة بقت كل 5 ثواني — بنطبع نفس الخطأ مرة
                        # واحدة لحد ما يتغيّر، بدل ما يزحم اللوج كل دورة
                        if error != getattr(self, "_last_error", None):
                            safe_print(t("[تنبيه] قراءة الخطوط: %s") % error)
                        self._last_error = error
                    else:
                        self._last_error = None
                    if not error and events and NOTIFIER is not None:
                        NOTIFIER.notify(events)
            except Exception as exc:  # أي مشكلة مايكسرش الأداة
                safe_print(t("[تنبيه] مشكلة في قراءة الخطوط: %s") % exc)
            self.stop_event.wait(max(1.0, WAN_FAST_POLL_S - (time.time() - started)))


class DigestScheduler(threading.Thread):
    """الملخص اليومي على تليجرام في الساعة اللي في الإعدادات.

    الوقت بيتحسب من الساعة كل مرة، مش من عداد، فلو الأداة اتقفلت وفتحت تاني
    بيفضل مظبوط، وما بيتبعتش مرتين في نفس اليوم (الحالة محفوظة في digest.json).
    """

    def __init__(self, store):
        super().__init__(daemon=True, name="lanmonitoring-digest")
        self.store = store
        self.stop_event = threading.Event()

    def stop(self):
        self.stop_event.set()

    def run(self):
        while not self.stop_event.is_set():
            try:
                self.tick()
            except Exception as exc:
                app_log("digest", "daily digest failed: %s\n%s" % (exc, traceback.format_exc()))
            self.stop_event.wait(30.0)

    def tick(self, now_dt=None):
        now_dt = now_dt or datetime.datetime.now()
        with self.store.lock:
            settings = dict(self.store.settings)
            state = dict(self.store.digest or {})
        if not digest_due(settings, state, now_dt):
            return False
        today = now_dt.date().isoformat()
        token = (settings.get("tg_token") or "").strip()
        chat = (settings.get("tg_chat") or "").strip()
        if not settings.get("tg_enabled") or not token or not chat:
            # مفيش تليجرام مظبوط: بنسجل المحاولة عشان ما نفضلش نحاول كل 30 ثانية
            # v1.7.10: بيتخزن كود مش نص، عشان الواجهة تعرضه بلغتها هي.
            self.store.mark_digest(today, ok=False, detail="tg_off")
            return False
        text = build_digest_text(self.store)
        ok, detail = send_telegram(token, chat, text)
        self.store.record_alert_result(ok, detail)
        self.store.set_tg_last(ok, detail)
        self.store.mark_digest(today, ok=ok, detail=detail)
        app_log("digest", "daily digest sent=%s %s" % (ok, detail))
        return ok


class AutoBackupScheduler(threading.Thread):
    """نسخة أسبوعية لوحدها في الفولدر اللي اختاره، بنفس اسم ملف التصدير اليدوي."""

    def __init__(self, store):
        super().__init__(daemon=True, name="lanmonitoring-autobackup")
        self.store = store
        self.stop_event = threading.Event()

    def stop(self):
        self.stop_event.set()

    def run(self):
        while not self.stop_event.is_set():
            try:
                self.tick()
            except Exception as exc:
                app_log("backup", "weekly backup failed: %s\n%s" % (exc, traceback.format_exc()))
            self.stop_event.wait(60.0)

    def tick(self, now_dt=None):
        now_dt = now_dt or datetime.datetime.now()
        with self.store.lock:
            settings = dict(self.store.settings)
            state = dict(self.store.autobackup or {})
        if not settings.get("auto_backup", False):
            return False
        if not auto_backup_due(settings, state, now_dt):
            return False
        ok, _name, detail = run_auto_backup(self.store, now_dt=now_dt)
        if not ok:
            self.store.mark_autobackup_error(detail)
            app_log("backup", "weekly backup failed: %s" % detail)
        # v1.9.2: نتيجة النسخة التلقائية بتوصل تليجرام
        try:
            alert_backup(ok, "auto", detail)
        except Exception as exc:
            app_log("backup", "auto backup alert failed: %s" % exc)
        return ok


class LanMonitoringDog(threading.Thread):
    """بيفحص الإنترنت الحقيقي من الجهاز ده كل فترة (HTTP)، وبيبعت تنبيه لو وقع."""

    def __init__(self, store):
        super().__init__(daemon=True, name="lanmonitoring-internet")
        self.store = store
        self.stop_event = threading.Event()
        self.last_http = 0.0
        self.last_ping = 0.0

    def stop(self):
        self.stop_event.set()

    def run(self):
        while not self.stop_event.is_set():
            try:
                with self.store.lock:
                    http_on = bool(self.store.settings.get("net_check_enabled"))
                    ping_on = bool(self.store.settings.get("net_ping_enabled"))
                    http_interval = float(self.store.settings.get("net_check_interval") or 20)
                    ping_interval = float(self.store.settings.get("net_ping_interval") or 15)
                # v1.9.20: الآي بي العام بيتأكد من برة كل 5 دقايق (الدالة بتحمي
                # نفسها بالوقت، فالنداء هنا مش قراءة جديدة كل لفة).
                try:
                    self.store.refresh_public_ip()
                except Exception as exc:
                    app_log("public_ip", "public IP check failed: %s" % exc)
                now = time.time()
                events = []
                if http_on and (now - self.last_http) >= http_interval:
                    self.last_http = now
                    events.extend(self.store.net_check_now())
                if ping_on and (now - self.last_ping) >= ping_interval:
                    self.last_ping = now
                    events.extend(self.store.net_ping_now())
                if events and NOTIFIER is not None:
                    NOTIFIER.notify(events)
            except Exception as exc:  # أي مشكلة مايكسرش الأداة
                safe_print(t("[تنبيه] مشكلة في فحص الإنترنت: %s") % exc)
            self.stop_event.wait(5.0)


class _SyslogUDP(socketserver.ThreadingUDPServer):
    allow_reuse_address = True
    daemon_threads = True


class _SyslogHandler(socketserver.BaseRequestHandler):
    def handle(self):
        data = self.request[0]
        try:
            text = data.decode("utf-8", "replace").strip()
        except Exception:
            return
        if not text:
            return
        store = getattr(self.server, "store", None)
        if store is None:
            return
        try:
            events = store.wan_syslog(text)
            if events and NOTIFIER is not None:
                NOTIFIER.notify(events)
        except Exception as exc:
            safe_print(t("[تنبيه] syslog: %s") % exc)


SYSLOG_ERROR_HINTS = {
    "permission": "بورت %d محتاج صلاحية مسؤول. شغّل الأداة كـRun as administrator، "
                  "أو غيّر البورت لبورت عادي زي 5514 وحطه في إعدادات الـsyslog في السوفوس.",
    "in_use": "البورت %d مستخدم من برنامج تاني على الجهاز ده. اختار بورت تاني (مثلاً 5514) "
              "وحطه في إعدادات الـsyslog في السوفوس.",
    "unknown": "مش قادر أفتح بورت %d. جرّب بورت تاني (مثلاً 5514).",
}


def classify_syslog_error(exc):
    """بيرجع نوع مشكلة فتح بورت الـsyslog."""
    text = str(exc).lower()
    if "permission" in text or "denied" in text or "10013" in text or "access" in text:
        return "permission"
    if "address already in use" in text or "in use" in text or "10048" in text or "errno 98" in text:
        return "in_use"
    return "unknown"


class SyslogServer(threading.Thread):
    """مستقبل syslog على UDP. بيشغّل/يوقف نفسه حسب الإعدادات."""

    def __init__(self, store):
        super().__init__(daemon=True, name="lanmonitoring-syslog")
        self.store = store
        self.server = None
        self.port = None
        self.error = None
        self.stop_event = threading.Event()

    def stop(self):
        self.stop_event.set()
        self._close()

    def _close(self):
        if self.server is not None:
            try:
                self.server.shutdown()
                self.server.server_close()
            except Exception:
                pass
            self.server = None
            self.port = None

    def run(self):
        while not self.stop_event.is_set():
            try:
                self._tick()
            except Exception as exc:
                self.error = "%s: %s" % (type(exc).__name__, exc)
                self.error_kind = "unknown"
                app_log("syslog", t("حلقة الـsyslog وقعت: %s\n%s") % (exc, traceback.format_exc()))
                self.stop_event.wait(5.0)

    def _tick(self):
        with self.store.lock:
            enabled = bool(self.store.settings.get("syslog_enabled"))
            port = int(self.store.settings.get("syslog_port") or 514)
        if not enabled:
            self._close()
            self.error = None
            self.error_kind = None
            self.stop_event.wait(2.0)
            return
        if self.server is not None and self.port == port:
            self.stop_event.wait(2.0)
            return
        self._close()
        try:
            server = _SyslogUDP(("0.0.0.0", port), _SyslogHandler)
            server.store = self.store
            self.server = server
            self.port = port
            self.error = None
            self.error_kind = None
            threading.Thread(target=server.serve_forever, daemon=True).start()
            safe_print(t("[Lan Monitoring] مستقبل syslog شغال على UDP %d") % port)
        except OSError as exc:
            self.error = t("مش قادر أفتح بورت %d: %s") % (port, exc)
            self.error_kind = classify_syslog_error(exc)
            safe_print(t("[تنبيه] syslog: %s") % self.error)
        self.stop_event.wait(2.0)


def build_wan_text(events):
    """نص رسالة تليجرام لأحداث خطوط الإنترنت."""
    parts = []
    downs = [ev for ev in events if ev.get("type") == "wan_down"]
    ups = [ev for ev in events if ev.get("type") == "wan_up"]
    errors = [ev for ev in events if ev.get("type") == "wan_error"]
    shifts = [ev for ev in events if ev.get("type") == "wan_failover"]
    routers = [ev for ev in events if ev.get("type") in ("wan_router_down", "wan_router_up")]
    for ev in routers:
        is_up = ev.get("type") == "wan_router_up"
        down_for = ev.get("duration_s")
        if is_up:
            # v1.9.18: رجوع الراوتر بنفس تنسيق الوقوع
            parts.append(
                t("🟢 تنبيه: الراوتر استجاب للبينج الداخلى") + t("\n\n"
                "الخط: %s\n"
                "الواجهة: %s\n"
                "الآي بي الداخلى: %s\n"
                "وقت الرجوع: %s\n"
                "مدة الانقطاع: %s")
                % (
                    ev.get("line"),
                    ev.get("iface") or "—",
                    ev.get("target") or "—",
                    local_str(ev.get("at")),
                    human_duration(down_for) if down_for is not None else t("مش معروف"),
                )
            )
            continue
        # v1.9.17: رسالة وقوع الراوتر بالشكل النهائي — من غير سطر سبب
        parts.append(
            t("🔴 تنبيه: الراوتر لا يستجيب للبينج الداخلى") + t("\n\n"
            "الخط: %s\n"
            "الواجهة: %s\n"
            "الآي بي الداخلى: %s\n"
            "وقت الانقطاع: %s")
            % (
                ev.get("line"),
                ev.get("iface") or "—",
                ev.get("target") or "—",
                local_str(ev.get("at")),
            )
        )
    for ev in downs:
        if ev.get("cause") != "internet":
            title = t("🔴 لينك الواجهة واقع")
            message = (
                title + t("\n\n"
                "الخط: %s\n"
                "الواجهة: %s\n"
                "وقت الوقوع: %s\n"
                "المصدر: %s")
                % (
                    ev.get("line"),
                    ev.get("iface") or "—",
                    local_str(ev.get("at")),
                    t("syslog من Sophos") if ev.get("source") == "syslog" else "SNMP",
                )
            )
            if ev.get("uptime_s"):
                message += t("\nكان شغال قبلها: %s") % human_duration(ev.get("uptime_s"))
            if ev.get("text"):
                message += t("\nرسالة الفايروول: %s") % ev.get("text")
            parts.append(message)
            continue
        # v1.9.17: وقوع الإنترنت — الشكل النهائي، من غير سطر سبب
        body = t("\n\nالخط: %s\nالواجهة: %s") % (ev.get("line"), ev.get("iface") or "—")
        if ev.get("public_ip"):
            body += t("\nالآي بي العام: %s") % ev.get("public_ip")
        body += t("\nوقت الانقطاع: %s") % local_str(ev.get("at"))
        # رسالة الفايروول بترجع زي ما كانت، وبس لما التنبيه جاي من السوفوس
        if ev.get("source") == "syslog" and ev.get("text"):
            body += t("\nرسالة الفايروول: %s") % ev.get("text")
        parts.append(t("🔴 تنبيه: انقطاع الإنترنت") + body)
    for ev in ups:
        if ev.get("cause") != "internet":
            parts.append(
                t("🟢 رجع لينك الواجهة") + t("\n\n"
                "الخط: %s\n"
                "الواجهة: %s\n"
                "وقت الرجوع: %s\n"
                "مدة الانقطاع: %s")
                % (
                    ev.get("line"),
                    ev.get("iface") or "—",
                    local_str(ev.get("at")),
                    human_duration(ev.get("duration_s")) if ev.get("duration_s") is not None
                    else t("مش معروف"),
                )
            )
            continue
        # v1.9.18: رجوع الإنترنت بنفس تنسيق الوقوع
        body = t("\n\nالخط: %s\nالواجهة: %s") % (ev.get("line"), ev.get("iface") or "—")
        if ev.get("public_ip"):
            body += t("\nالآي بي العام: %s") % ev.get("public_ip")
        body += t("\nوقت الرجوع: %s\nمدة الانقطاع: %s") % (
            local_str(ev.get("at")),
            human_duration(ev.get("duration_s")) if ev.get("duration_s") is not None
            else t("مش معروف"),
        )
        parts.append(t("🟢 تنبيه: رجوع الإنترنت") + body)
    for ev in shifts:
        # v1.9.19: اسم الجيت وي الأول، وبعده شرطة عادية، وبعدها البورت.
        # الاسم مش متاح غير لما رسالة جيت وي تكون وصلت للخط، وإلا البورت لوحده.
        def _port_label(port, fallback=""):
            label = str(port or "").strip() or str(fallback or "").strip() or "—"
            if label[:4].lower() == "port" and len(label) > 4 and not label[4].isspace():
                label = "Port " + label[4:].strip()
            return label

        def _gw_port(gw, port, fallback=""):
            label = _port_label(port, fallback)
            name = str(gw or "").strip()
            return "%s - %s" % (name, label) if name else label
        parts.append(
            t("🔁 الترافيك اتحول بين الخطوط\n\n"
            "بقى شايل الترافيك:\n"
            "%s\n"
            "كان قبلها:\n"
            "%s\n"
            "نصيب الخط الجديد من الترافيك: %s%%\n"
            "الوقت: %s\n"
            "المصدر: عدادات الواجهات (SNMP) - مش رسالة من السوفوس")
            % (
                _gw_port(ev.get("line_gw"), ev.get("line_port"), ev.get("line")),
                _gw_port(ev.get("from_gw"), ev.get("from_port"), ev.get("from_line")),
                ev.get("to_share") if ev.get("to_share") is not None else "—",
                local_str(ev.get("at")),
            )
        )
    # v1.9.3: مفيش تنبيه «جيت وي مش مربوط بخط» خلاص
    for ev in errors:
        parts.append(
            t("⚠️ أخطاء عالية على خط الإنترنت\n\n"
            "الخط: %s\n"
            "نسبة الأخطاء: %.2f%% (الحد %.2f%%)\n"
            "الوقت: %s")
            % (
                ev.get("line"),
                float(ev.get("err_pct") or 0),
                float(ev.get("limit") or 0),
                local_str(ev.get("at")),
            )
        )
    return "\n\n".join(parts)


def _times_word(count):
    if count == 1:
        return t("مرة واحدة")
    if count == 2:
        return t("مرتين")
    return t("%d مرات") % count


def _net_signal_line(label, ok, ms=None, detail=""):
    """سطر واحد في رسالة تليجرام لإشارة من إشارات الإنترنت."""
    if ok is True:
        suffix = (" · %d ms" % int(ms)) if ms is not None else ""
        return t("• %s: شغال%s") % (label, suffix)
    if ok is False:
        return t("• %s: فاشل%s") % (label, (" — " + detail) if detail else "")
    return t("• %s: لسه مفيش نتيجة") % label


def build_net_text(events):
    """رسالة تليجرام لفحص الإنترنت (HTTP + ping 8.8.8.8 + راوتر الخط)."""
    parts = []
    for ev in events:
        ping_label = "ping %s" % (ev.get("ping_target") or "8.8.8.8")
        router_label = t("راوتر الخط النشط")
        if ev.get("type") == "net_down":
            message = (
                t("🔴 الإنترنت واقع على الشبكة (اللينك نفسه شغال)\n\n"
                "الخط اللي شايل الترافيك: %s\n"
                "إزاي عرفناه: %s\n"
                "الفحص فشل %s ورا بعض في %s\n")
                % (
                    ev.get("active_line") or t("مش معروف"),
                    ev.get("active_why") or "—",
                    _times_word(int(ev.get("fails") or 0)),
                    human_duration(ev.get("elapsed_s")),
                )
            )
            if ev.get("last_ok_at"):
                message += t("آخر مرة الإنترنت كان شغال: %s\n") % local_str(ev.get("last_ok_at"))
            message += t("\nالإشارات:\n")
            message += _net_signal_line(t("فحص HTTP"), ev.get("http_ok"), None, ev.get("http_detail") or "") + "\n"
            message += _net_signal_line(ping_label, ev.get("ping_ok"), ev.get("ping_ms"),
                                        ev.get("ping_error") or "") + "\n"
            if ev.get("router_target") or ev.get("router_ok") is not None:
                message += _net_signal_line(router_label, ev.get("router_ok"), ev.get("router_ms")) + "\n"
            if ev.get("portal"):
                message += (t("\nالرد جاي من صفحة تانية مش الصفحة الأصلية — ده غالباً يعني "
                            "إن رصيد الباقة خلص أو المشغّل قافل الخدمة.\n"))
            message += (t("\nالتحويل للخط الاحتياطي لسه يدوي — الأداة مش بتحوّل لوحدها. "
                        "حوّل من السوفوس لو محتاج."))
            parts.append(message)
        elif ev.get("type") == "net_up":
            message = (
                t("🟢 الإنترنت رجع على الشبكة\n\n"
                "الخط اللي شايل الترافيك: %s\n"
                "مدة الانقطاع: %s\n")
                % (ev.get("active_line") or t("مش معروف"), human_duration(ev.get("duration_s")))
            )
            signals = [_net_signal_line(t("فحص HTTP"), ev.get("http_ok")),
                       _net_signal_line(ping_label, ev.get("ping_ok"), ev.get("ping_ms"))]
            if ev.get("router_ok") is not None:
                signals.append(_net_signal_line(router_label, ev.get("router_ok"), ev.get("router_ms")))
            message += t("الإشارات دلوقتي:\n") + "\n".join(signals)
            parts.append(message)
    return "\n\n".join(parts)


# --------------------------------------------------------------------------
# سيرفر الويب
# --------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = "Lan Monitoring/1.0"
    protocol_version = "HTTP/1.1"

    # ---- أدوات ----
    def log_message(self, fmt, *args):
        # بنسيب الكونسول هادي، الأخطاء المهمة بس
        if args and str(args[0]).startswith(("4", "5")):
            safe_print("[http] %s" % (fmt % args))

    def _send(self, code, body, ctype="application/json; charset=utf-8", headers=None):
        # v1.7.7: أي عملية (POST على الـAPI) بتتسجل في سجل النشاط بالـIP والنتيجة.
        # تسجيل الدخول ليه سطره الخاص (فيه اسم العملية والنتيجة)، فمش بيتكرر هنا.
        if getattr(self, "command", "") == "POST" and not getattr(self, "_activity_logged", False):
            try:
                api_path = urlparse(self.path).path
                if api_path.startswith("/api/") and api_path not in ("/api/login", "/api/activity"):
                    # v1.8.0: الهوك ده fallback بس. المسارات بتسجل تفاصيلها بنفسها،
                    # وكود الـHTTP مكانه سجل البرنامج مش سجل النشاط.
                    user = getattr(self, "user", None) or {}
                    activity_append(activity_action(api_path), self.client_address[0],
                                    "ok" if code < 400 else "failed", "",
                                    user=user.get("username") or "")
            except Exception:
                pass
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store, max-age=0")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "no-referrer")
        for name, value in (headers or []):
            self.send_header(name, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _actor(self):
        """اسم المستخدم اللي عامل الطلب دلوقتي — للتنبيهات اللي بتقول مين عمل العملية."""
        return ((getattr(self, "user", None) or {}).get("username") or "")

    def _log_activity(self, action, result="ok", detail="", target="", args=(), detail_en=None):
        """v1.8.0: سطر سجل نشاط بتفاصيل حقيقية من العملية نفسها.

        بيتنادى من مسار العملية، وبيعلّم الطلب إنه اتسجل عشان الهوك العام
        ما يكتبش سطر تاني بنفس العملية من غير تفاصيل.
        """
        try:
            self._activity_logged = True
            user = getattr(self, "user", None) or {}
            ar, en = act_pair(detail, args)
            if detail_en is not None:
                en = str(detail_en)[:300]
            activity_append(action, self.client_address[0], result, ar,
                            user=user.get("username") or "", target=target,
                            detail_en=en)
        except Exception:
            pass

    def _json(self, code, obj, headers=None):
        self._send(code, json.dumps(obj, ensure_ascii=False), headers=headers)

    # ---- الجلسة ----
    def _cookie_token(self):
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            if "=" in part:
                name, value = part.split("=", 1)
                if name.strip() == SESSION_COOKIE:
                    return value.strip()
        return None

    def _current_user(self):
        return STORE.session_user(self._cookie_token())

    def _is_authed(self):
        return bool(self._current_user())

    def _require_auth(self):
        """v1.8.0: بيسجل الحساب على الطلب، وبيفرض صلاحياته على المسار نفسه."""
        user = self._current_user()
        if not user:
            self._json(401, {"error": t("محتاج تسجيل دخول"), "login": True})
            return False
        self.user = user
        if user.get("disabled"):
            self._json(403, {"error": t("الحساب ده متوقف، رجع للأدمن"), "denied": "disabled"})
            return False
        need = permission_for(getattr(self, "command", "GET"), urlparse(self.path).path)
        if need:
            section, item, write = need
            if section and not perm_allows(user, section, item, write):
                level = perm_level(user, section, item)
                if level == PERM_NONE:
                    self._json(403, {"error": t("الحساب ده مش مسموح له بالحاجة دي"),
                                     "denied": "none", "section": section, "item": item or ""})
                else:
                    self._json(403, {"error": t("الحساب ده للقراءة بس في الحاجة دي"),
                                     "denied": "read", "section": section, "item": item or ""})
                return False
        return True

    def _account_label(self):
        """v1.9.2: اسم الحساب اللي فاتح البرنامج دلوقتي (الاسم الظاهر، وإلا اسم المستخدم)."""
        try:
            user = self._current_user() or {}
        except Exception:
            return ""
        return str(user.get("name") or user.get("username") or "")

    def _session_cookie_header(self, token):
        return (
            "Set-Cookie",
            "%s=%s; Path=/; HttpOnly; SameSite=Lax; Max-Age=%d" % (SESSION_COOKIE, token, SESSION_TTL),
        )

    def _clear_cookie_header(self):
        return (
            "Set-Cookie",
            "%s=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0" % SESSION_COOKIE,
        )

    def _read_body(self, limit=65536):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            length = 0
        if length <= 0:
            return {}
        if length > limit:
            return None
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return None

    # ---- GET ----
    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html", "/diag"):
            if self._is_authed():
                self._serve_page()
            else:
                self._serve_login()
        elif path == "/login":
            self._serve_login()
        elif path == "/logo":
            self._serve_logo()
        elif path == "/cert":
            # v1.7.6: الشهادة نفسها، عشان تتسطّب مرة واحدة على الموبايل أو أي جهاز.
            self._serve_certificate()
        elif path == "/cert/install.ps1":
            # v1.7.6: مثبّت للويندوز: بينزّل الشهادة من السيرفر نفسه ويسطّبها في
            # trusted root بتاع الجهاز ده لوحده (محتاج صلاحية مسؤول).
            self._serve_cert_installer()
        elif path in ("/api/activity", "/api/activity.csv"):
            # v1.7.7: سجل النشاط — كل عملية بالوقت والـIP، وفلتر بالتاريخ والنوع.
            if not self._require_auth():
                return
            query = parse_qs(urlparse(self.path).query)

            def _arg(name, default=""):
                values = query.get(name) or [default]
                return str(values[0] or default)

            def _day_start(text):
                """تاريخ (YYYY-MM-DD) ببداية اليوم بالتوقيت المحلي."""
                try:
                    year, month, day = [int(part) for part in str(text).split("-")]
                    return int(time.mktime((year, month, day, 0, 0, 0, 0, 0, -1)))
                except (TypeError, ValueError):
                    return None

            since = _day_start(_arg("from"))
            until_start = _day_start(_arg("to"))
            until = (until_start + 86399) if until_start else None
            kind = _arg("kind", "all")
            who = _arg("user", "all")
            needle = _arg("q")
            rows = activity_read(since, until, kind, _arg("limit", "2000"),
                                 user=who, text=needle)
            activity_localize(rows)
            present, accounts = [], []
            for row in activity_read(None, None, "all", 5000):
                key = row.get("action")
                if key and key not in present:
                    present.append(key)
                name = str(row.get("user") or "")
                if name and name not in accounts:
                    accounts.append(name)
            self._json(200, {"rows": rows, "kinds": sorted(present),
                             "users": sorted(accounts),
                             "source": ACTIVITY_PATH, "count": len(rows)})

        elif path == "/api/tls":
            if not self._require_auth():
                return
            self._json(200, tls_status())
        elif path == "/i18n.js":
            # v1.7.6: قاموس النصوص الوحيد. الصفحة واللوجين بيقرأوا منه، وبيتقدم
            # من غير تسجيل دخول زي اللوجو، عشان شاشة الدخول نفسها تحتاجه.
            self._serve_file("i18n.js", "application/javascript; charset=utf-8",
                             headers=[("Cache-Control", "no-store")])
        elif path == "/api/auth-state":
            self._json(200, {
                "needs_setup": not STORE.has_password(),
                # v1.8.0: أكتر من حساب = لازم اسم مستخدم في الدخول
                "multi_user": len(STORE.users_public()) > 1,
                "user_name": str(STORE.settings.get("user_name") or ""),
                "authenticated": self._is_authed(),
                # v1.9.2: اسم الحساب اللي فاتح البرنامج، عشان يبان في الهيدر
                "account": self._account_label(),
                "has_logo": bool(brand_logo_bytes()[1]),
                "tool_name": TOOL_NAME,
                "tagline": brand_name(),
                "forgot_available": STORE.forgot_available(),
                "lang": STORE.settings.get("lang", "ar"),
                "theme": STORE.settings.get("theme", "dark"),
            })
        elif path == "/api/service":
            if not self._require_auth():
                return
            self._json(200, service_public())

        elif path == "/api/state":
            if not self._require_auth():
                return
            snap = STORE.snapshot()
            me = getattr(self, "user", None) or {}
            snap["user"] = {"username": me.get("username") or "",
                            "perms": dict(me.get("perms") or {}),
                            "sections": {sec: perm_level(me, sec) for sec in USER_PAGES},
                            "items": {"%s.%s" % (sec, item): perm_level(me, sec, item)
                                      for sec, items in SECTION_ITEMS.items() for item in items}}
            # v1.8.1: قيم الإعدادات الحساسة بتوصل بس لحساب عنده كتابة على بندها
            settings = snap.get("settings") or {}
            for key in list(settings):
                item = SETTING_ITEM.get(key)
                if key == "data_dir" or (key.startswith(SENSITIVE_SETTING_PREFIXES)
                                         and not perm_allows(me, "settings", item or key.split("_")[0], True)):
                    settings.pop(key, None)
            self._json(200, snap)
        elif path == "/api/update/setup":
            if not self._require_auth():
                return
            self._handle_setup_download()
        elif path == "/api/update/check":
            if not self._require_auth():
                return
            query = parse_qs(urlparse(self.path).query)
            force = str((query.get("force") or ["0"])[0]).strip().lower() in ("1", "true", "yes")
            self._json(200, update_check(force=force))
        elif path == "/api/applog":
            if not self._require_auth():
                return
            query = parse_qs(urlparse(self.path).query)
            # v1.8.2: السجل كله بالصفحات (الملف الحالي + النسخ المدوّرة).
            try:
                want = int((query.get("limit") or query.get("lines") or ["200"])[0])
            except (TypeError, ValueError):
                want = 200
            try:
                start = int((query.get("offset") or ["0"])[0])
            except (TypeError, ValueError):
                start = 0
            self._json(200, log_read(start, want))
        elif path == "/api/fs/list":
            # v1.7.2: تصفح الفولدرات جوّه الداشبورد. GET، ومحتاج جلسة، وبيرجع
            # فولدرات بس — النافذة الأصلية مش بتظهر من الخدمة (جلسة من غير شاشة).
            if not self._require_auth():
                return
            query = parse_qs(urlparse(self.path).query)
            self._json(200, fs_list((query.get("path") or [""])[0]))
        elif path == "/api/users":
            if not self._require_auth():
                return
            me = getattr(self, "user", None) or {}
            listed = STORE.users_public()
            # v1.9.2: القايمة كلها محتاجة «إدارة المستخدمين» بكتابة. غير كده
            # الحساب بيشوف نفسه بس (عشان يغيّر باسوره).
            if not perm_allows(me, "settings", "users.manage", True):
                listed = [u for u in listed if u["id"] == me.get("id")]
            self._json(200, {"users": listed,
                             "me": me.get("id") or "",
                             "pages": list(USER_PAGES),
                             "tree": {sec: list(items) for sec, items in SECTION_ITEMS.items()},
                             "levels": list(PERM_LEVELS)})
        elif path == "/api/incidents":
            if not self._require_auth():
                return
            query = parse_qs(urlparse(self.path).query)
            host_id = (query.get("host_id") or [None])[0]
            try:
                limit = max(1, min(500, int((query.get("limit") or ["200"])[0])))
            except (TypeError, ValueError):
                limit = 200
            try:
                offset = max(0, int((query.get("offset") or ["0"])[0]))
            except (TypeError, ValueError):
                offset = 0
            self._json(200, STORE.incidents_public(host_id=host_id, limit=limit, offset=offset))
        elif path == "/api/wan/events":
            if not self._require_auth():
                return
            query = parse_qs(urlparse(self.path).query)
            try:
                limit = max(1, min(500, int((query.get("limit") or ["100"])[0])))
            except (TypeError, ValueError):
                limit = 100
            try:
                offset = max(0, int((query.get("offset") or ["0"])[0]))
            except (TypeError, ValueError):
                offset = 0
            line = (query.get("line") or [None])[0]
            self._json(200, STORE.wan_events_page(offset=offset, limit=limit, line=line))
        elif path == "/api/history" and not (parse_qs(urlparse(self.path).query).get("host")
                                            or parse_qs(urlparse(self.path).query).get("period")):
            # v1.8.1: ده مسار القراءات بالصفحات. مسار التقارير (host/period) ليه
            # هاندلر تاني تحت، وكان ده بيبلعه ويرجّع شكل تاني — وده اللي وقّع
            # اختبار التقارير على النسخة المبنية.
            if not self._require_auth():
                return
            query = parse_qs(urlparse(self.path).query)
            try:
                limit = max(1, min(1000, int((query.get("limit") or ["200"])[0])))
            except (TypeError, ValueError):
                limit = 200
            try:
                offset = max(0, int((query.get("offset") or ["0"])[0]))
            except (TypeError, ValueError):
                offset = 0
            host_id = (query.get("host_id") or [None])[0] or None
            self._json(200, STORE.history_page(host_id=host_id, offset=offset, limit=limit))
        elif path == "/api/traffic/report":
            # v1.9.23: استهلاك الأجهزة في فترة — من تجميعات الساعة
            if not self._require_auth():
                return
            query = parse_qs(urlparse(self.path).query)
            from_date = (query.get("from") or [""])[0]
            to_date = (query.get("to") or [""])[0]
            start_ts, end_ts, _period, _single = STORE.report_window("custom", from_date, to_date)
            rows = STORE.traffic_report(start_ts, end_ts)
            total_down = sum(item["down"] for item in rows)
            total_up = sum(item["up"] for item in rows)
            self._json(200, {"ok": True, "from": from_date, "to": to_date,
                             "rows": rows, "devices": len(rows),
                             "total_down": total_down, "total_up": total_up,
                             "stats": STORE.traffic_stats()})
        elif path == "/api/reports":
            # v1.7.5: صفحة التقارير — كل الأجهزة أو جهاز واحد، وفترة جاهزة أو من تاريخ لتاريخ
            if not self._require_auth():
                return
            query = parse_qs(urlparse(self.path).query)
            host = (query.get("host") or ["all"])[0] or "all"
            period = (query.get("period") or ["day"])[0]
            from_date = (query.get("from") or [""])[0]
            to_date = (query.get("to") or [""])[0]
            if host not in ("all", "") and not STORE._find(host):
                self._json(404, {"error": t("الجهاز مش موجود")})
                return
            self._json(200, STORE.reports_payload(host=host, period=period,
                                                  from_date=from_date, to_date=to_date))
        elif path == "/api/history":
            # v1.6.5: بيانات صفحة التقارير — سلسلة الجهاز والفترة اللي اختارها
            if not self._require_auth():
                return
            query = parse_qs(urlparse(self.path).query)
            host_id = (query.get("host") or [""])[0]
            period = (query.get("period") or ["day"])[0]
            if not STORE._find(host_id):
                self._json(404, {"error": t("الجهاز مش موجود")})
                return
            points = STORE.history_series(host_id, period)
            values = [p["ms"] for p in points if p["ms"] is not None]
            ups = [p["uptime"] for p in points if p["uptime"] is not None]
            self._json(200, {
                "host": host_id,
                "period": period if period in HISTORY_PERIODS else "day",
                "points": points,
                "summary": {
                    "avg_ms": round(sum(values) / len(values), 1) if values else None,
                    "uptime": round(sum(ups) / len(ups), 1) if ups else None,
                    "down_s": sum(p["down_s"] for p in points),
                    "checks": sum(p["checks"] for p in points),
                },
            })
        elif path == "/api/wan":
            if not self._require_auth():
                return
            self._json(200, STORE.wan_public())
        elif path == "/api/wan/syslog":
            if not self._require_auth():
                return
            query = urlparse(self.path).query
            try:
                limit = int((query.split("limit=")[1].split("&")[0]) if "limit=" in query else 50)
            except (TypeError, ValueError, IndexError):
                limit = 50
            limit = max(1, min(600, limit))
            self._json(200, STORE.wan_syslog_view(limit))
        elif path == "/api/wan/history":
            # v1.7.1: انقطاعات الخطوط في صفحة التقارير، بنفس فترات الأجهزة
            if not self._require_auth():
                return
            query = parse_qs(urlparse(self.path).query)
            period = (query.get("period") or ["day"])[0]
            self._json(200, STORE.wan_history(period))
        elif path == "/api/wan/selftest":
            if not self._require_auth():
                return
            self._json(200, STORE.wan_selftest())
        elif path == "/api/wan/ports":
            # v1.8.3: قايمة بورتات السوفوس لنافذة إضافة الخط
            if not self._require_auth():
                return
            data, error = STORE.wan_ports()
            if error:
                self._json(400, {"error": error})
                return
            self._json(200, data)
        elif path == "/api/wan/interfaces":
            if not self._require_auth():
                return
            data, error = STORE.wan_interfaces()
            if error:
                self._json(400, {"error": error})
                return
            self._json(200, data)
        elif path == "/api/network":
            if not self._require_auth():
                return
            net = default_subnet()
            self._json(200, {
                "local_ip": local_ipv4(),
                "subnet": str(net) if net else None,
            })
        elif path == "/api/ping":
            self._json(200, {"ok": True, "time": now_ts()})
        elif path == "/favicon.ico":
            try:
                with open(os.path.join(BASE_DIR, "lanmonitoring.ico"), "rb") as handle:
                    icon = handle.read()
            except OSError:
                self._send(204, b"", "image/x-icon")
            else:
                self._send(200, icon, "image/x-icon", headers=[("Cache-Control", "no-cache")])
        else:
            self._json(404, {"error": t("مش موجود")})

    def _serve_cert_installer(self):
        """سكربت PowerShell صغير: بينزّل الشهادة من نفس السيرفر ويسطّبها محليًا.

        البصمة (thumbprint) متحوّطة جوه السكربت، فلو حد في النص غيّر الشهادة
        السكربت بيرفضها — مش بيثق في أي شهادة بيشوفها.
        """
        directory = TLS_STATE.get("dir") or os.path.join(DATA_DIR, "tls")
        der_path = os.path.join(directory, tls_cert.DER_FILE)
        try:
            with open(der_path, "rb") as fh:
                der = fh.read()
        except OSError:
            self._json(404, {"error": _lang_pick(
                "لسه مفيش شهادة على السيرفر.",
                "There is no certificate on the server yet.")})
            return
        thumbprint = hashlib.sha1(der).hexdigest().upper()
        host = TLS_STATE.get("host") or (socket.gethostname() or "lanmonitoring").split(".")[0]
        url = "%s://%s:%d/cert" % (SERVER_SCHEME, host, SERVER_PORT)
        script = CERT_INSTALL_PS1.replace("__URL__", url).replace("__THUMB__", thumbprint)
        self._send(200, script.encode("utf-8"), "text/plain; charset=utf-8",
                   headers=[("Content-Disposition",
                             'attachment; filename="install-lanmonitoring-cert.ps1"'),
                            ("Cache-Control", "no-store")])

    def _serve_certificate(self):
        """تنزيل الشهادة: نفس اللي السيرفر بيقدمها، عشان تتعمل trusted على جهاز تاني."""
        directory = TLS_STATE.get("dir") or os.path.join(DATA_DIR, "tls")
        der_path = os.path.join(directory, tls_cert.DER_FILE)
        try:
            with open(der_path, "rb") as fh:
                body = fh.read()
        except OSError:
            self._json(404, {"error": _lang_pick(
                "لسه مفيش شهادة. شغّل HTTPS الأول من الإعدادات.",
                "There is no certificate yet. Turn HTTPS on from the settings first.")})
            return
        host = (TLS_STATE.get("host") or (socket.gethostname() or "lanmonitoring")).split(".")[0]
        name = "lanmonitoring-%s.crt" % host
        self._send(200, body, "application/x-x509-ca-cert",
                   headers=[("Content-Disposition", 'attachment; filename="%s"' % name),
                            ("Cache-Control", "no-store")])

    def _serve_logo(self):
        ctype, body = brand_logo_bytes()
        if not body:
            self._json(404, {"error": t("مفيش لوجو")})
            return
        self._send(200, body, ctype, headers=[("Cache-Control", "no-store")])

    def _handle_setup(self, payload):
        if STORE.has_password():
            self._json(400, {"error": t("الباسورد متظبط بالفعل. سجّل دخول.")})
            return
        password = str((payload or {}).get("password") or "").strip()
        confirm = str((payload or {}).get("password2") or "").strip()
        if len(password) < MIN_PASSWORD_LEN:
            self._json(400, {"error": t("الباسورد لازم %d حروف على الأقل") % MIN_PASSWORD_LEN})
            return
        if password != confirm:
            self._json(400, {"error": t("الباسوردين مش زي بعض")})
            return
        username = str((payload or {}).get("username") or (payload or {}).get("name") or "admin").strip()[:60]
        user, error = STORE.add_user(username, password, default_perms(PERM_WRITE, PERM_WRITE),
                                     name=username)
        if error:
            self._json(400, {"error": error})
            return
        token = STORE.create_session(user["id"])
        safe_print(t("[Lan Monitoring] اتعمل باسورد الأدمن ✓"))
        self._json(200, {"ok": True}, headers=[self._session_cookie_header(token)])

    def _handle_login(self, payload):
        ip = self.client_address[0]
        if not login_allowed(ip):
            activity_append("act.login_blocked", ip, "failed")
            self._json(429, {"error": t("محاولات كتير غلط. استنى دقيقة وجرّب تاني.")})
            return
        if not STORE.has_password():
            self._json(400, {"error": t("لسه مفيش باسورد متظبط"), "needs_setup": True})
            return
        password = str((payload or {}).get("password") or "").strip()
        username = str((payload or {}).get("username") or (payload or {}).get("name") or "").strip()
        if not username:
            known = STORE.users_public()
            if len(known) == 1:
                username = known[0]["username"]
        user, why = STORE.verify_login(username, password) if username else (None, "unknown")
        if not user:
            if why == "disabled":
                # v1.8.1: الحساب الموقوف رسالته واضحة، مش «باسورد غلط»
                d_ar, d_en = act_pair("محاولة دخول على حساب متوقف")
                if username:
                    d_ar, d_en = d_ar + " · " + username, d_en + " · " + username
                activity_append("act.login_disabled", ip, "failed", d_ar,
                                user=username, detail_en=d_en)
                self._json(403, {"error": t("الحساب ده متوقف، رجع للأدمن"), "disabled": True})
                return
            note_login_failure(ip)
            safe_print(t("[Lan Monitoring] محاولة دخول غلط من %s") % ip)
            d_ar, d_en = act_pair("باسورد غلط")
            if username:
                d_ar, d_en = d_ar + " · " + username, d_en + " · " + username
            activity_append("act.login_failed", ip, "failed", d_ar,
                            user=username, detail_en=d_en)
            alert_login(ip, False, username)
            self._json(401, {"error": t("اسم المستخدم أو الباسورد غلط")})
            return
        clear_login_failures(ip)
        token = STORE.create_session(user["id"])
        STORE.touch_login(user["id"], ip)
        d_ar, d_en = act_pair("دخول ناجح")
        activity_append("act.login_ok", ip, "ok", d_ar, user=user["username"], detail_en=d_en)
        alert_login(ip, True, user["username"])
        self._json(200, {"ok": True, "user": {"username": user["username"],
                                              "perms": dict(user.get("perms") or {})}},
                   headers=[self._session_cookie_header(token)])

    def _handle_logout(self):
        user = self._current_user() or {}
        if user:
            d_ar, d_en = act_pair("خروج")
            activity_append("act.logout", self.client_address[0], "ok", d_ar,
                            user=user.get("username") or "", detail_en=d_en)
        STORE.drop_session(self._cookie_token())
        self._json(200, {"ok": True}, headers=[self._clear_cookie_header()])

    def _serve_page(self):
        self._serve_page_state("index.html", with_card=True)

    def _serve_login(self):
        self._serve_page_state("login.html", with_card=False)

    def _serve_page_state(self, filename, with_card=True):
        try:
            body = render_page(filename, with_card=with_card)
        except OSError:
            self._send(500, t("ملف الواجهة web/%s مش موجود") % filename, "text/plain; charset=utf-8")
            return
        self._send(200, body, "text/html; charset=utf-8")

    def _serve_file(self, filename, ctype, headers=None):
        page = os.path.join(WEB_DIR, filename)
        try:
            with open(page, "rb") as f:
                body = f.read()
        except OSError:
            self._send(500, t("ملف الواجهة web/%s مش موجود") % filename, "text/plain; charset=utf-8")
            return
        self._send(200, body, ctype, headers=headers)

    def _handle_setup_download(self):
        """بيقدّم التسطيبة اللي اتأكدنا منها كتنزيل، عشان تروح للتحميلات مباشرة."""
        query = parse_qs(urlparse(self.path).query)
        token = (query.get("token") or [""])[0]
        item = get_setup_offer(token)
        if not item:
            self._json(410, {"error": _lang_pick(
                "لينك التنزيل ده انتهى أو اتستخدم. اضغط تحديث تاني.",
                "This download link has expired. Press update again.")})
            return
        try:
            with open(str(item.get("path") or ""), "rb") as fh:
                blob = fh.read()
        except OSError as exc:
            app_log("update", "the offered setup is unreadable: %s: %s" % (type(exc).__name__, exc))
            self._json(410, {"error": _lang_pick(
                "ملف التسطيبة مش موجود. اضغط تحديث تاني.",
                "The setup file is gone. Press update again.")})
            return
        name = str(item.get("name") or "LanMonitoring-setup.exe")
        app_log("update", "the offered setup was downloaded (%s, %d bytes)" % (name, len(blob)))
        self._send(200, blob, "application/octet-stream", headers=[
            ("Content-Disposition", 'attachment; filename="%s"' % name),
            ("Content-Length", str(len(blob))),
        ])

    # ---- POST ----
    def do_POST(self):
        path = urlparse(self.path).path
        payload = self._read_body(limit=40 * 1024 * 1024 if path == "/api/backup/validate" else 65536)
        if payload is None:
            self._json(400, {"error": t("صيغة البيانات مش صحيحة")})
            return

        if path == "/api/service/restart":
            if not self._require_auth():
                return
            ok, message = request_service_restart()
            self._log_activity("act.service_restart", "ok" if ok else "failed", message or "")
            if not ok:
                self._json(400, {"error": message})
                return
            self._json(200, {"restarting": True})
            return
        if path == "/api/setup":
            self._handle_setup(payload)
            return
        if path == "/api/login":
            self._handle_login(payload)
            return
        if path == "/api/logout":
            self._handle_logout()
            return
        if path == "/api/forgot/start":
            data, error = STORE.forgot_start()
            if error:
                self._json(400, error)
                return
            self._json(200, data)
            return
        if path == "/api/forgot/verify":
            data, error = STORE.forgot_verify((payload or {}).get("code"))
            if error:
                self._json(400, error)
                return
            self._json(200, data)
            return
        if path == "/api/forgot/reset":
            data, error = STORE.forgot_reset(
                (payload or {}).get("ticket"),
                (payload or {}).get("password"),
                (payload or {}).get("password2"),
            )
            if error:
                self._json(400, error)
                return
            token = STORE.create_session()
            self._json(200, {"ok": True}, headers=[self._session_cookie_header(token)])
            return
        if not self._require_auth():
            return

        if path == "/api/branding/logo":
            data = payload or {}
            if data.get("reset"):
                STORE.settings["brand_logo"] = ""
                STORE.save_settings()
                self._json(200, {"ok": True, "has_logo": bool(brand_logo_bytes()[1]), "reset": True})
                return
            mime, blob = _brand_logo_parts(data.get("logo"))
            if not blob:
                self._json(400, {"error": _lang_pick(
                    "اللوجو مش مقبول. استخدم صورة PNG أو JPG أو WEBP أو GIF أقل من 400 كيلوبايت.",
                    "That logo is not accepted. Use a PNG, JPG, WEBP or GIF image under 400 KB.")})
                return
            STORE.settings["brand_logo"] = _clean_brand_logo(data.get("logo"))
            STORE.save_settings()
            app_log("branding", "logo updated (%s, %d bytes)" % (mime, len(blob)))
            self._json(200, {"ok": True, "has_logo": True, "mime": mime, "bytes": len(blob)})
            return
        if path == "/api/users":
            username = str(payload.get("username") or "").strip()
            password = str(payload.get("password") or "")
            perms = payload.get("perms") if isinstance(payload.get("perms"), dict) else {}
            user, error = STORE.add_user(username, password, perms,
                                         name=str(payload.get("name") or ""),
                                         disabled=bool(payload.get("disabled")))
            if error:
                self._log_activity("act.user_add", "failed", error, target=username)
                self._json(400, {"error": error})
                return
            self._log_activity("act.user_add", "ok", "اتضاف حساب: %s",
                               target=username, args=(username,))
            notify_user_change("add", username, ((self.user or {}).get("username") or ""))
            self._json(201, {"user": {"id": user["id"], "username": user["username"]},
                             "users": STORE.users_public()})
            return
        if path.startswith("/api/users/"):
            rest = path[len("/api/users/"):].strip("/")
            user_id = rest.split("/")[0]
            action = rest.split("/")[1] if "/" in rest else ""
            if action == "password":
                me = getattr(self, "user", None) or {}
                own = str(user_id) == str(me.get("id") or "")
                target = STORE.user_by_id(user_id)
                if is_builtin_admin(target) and not own:
                    # v1.9.2: باسورد admin الأساسي مايتغيرش من حد تاني
                    self._json(400, {"error": t("حساب admin محمي: باسورده يتغير من نفسه بس")})
                    return
                if not own and not perm_allows(me, "settings", "users.manage", True):
                    # v1.8.1: باسورد حد تاني محتاج «إدارة المستخدمين»
                    self._json(403, {"error": t("الحساب ده مش مسموح له بتغيير باسورد حساب تاني"),
                                     "denied": "manage"})
                    return
                if own and not perm_allows(me, "settings", "users.change", False):
                    self._json(403, {"error": t("الحساب ده مش مسموح له بتغيير الباسورد"),
                                     "denied": "change"})
                    return
                new_password = str(payload.get("password") or "")
                if len(new_password) < 8:
                    self._json(400, {"error": t("الباسورد لازم 8 حروف على الأقل")})
                    return
                user, error = STORE.update_user(user_id, password=new_password)
                what = "password"
            elif action == "sessions":
                # v1.8.1: «اطلع من كل الأجهزة»
                user = STORE.user_by_id(user_id)
                if not user:
                    self._json(404, {"error": t("الحساب مش موجود")})
                    return
                gone = STORE.drop_user_sessions(user_id)
                self._log_activity("act.user_signout", "ok",
                                   "اتقفلت جلسات %s (%d)",
                                   target=user.get("username") or "",
                                   args=(user.get("username") or "", gone))
                self._json(200, {"ok": True, "closed": gone, "users": STORE.users_public()})
                return
            else:
                me = getattr(self, "user", None) or {}
                target = STORE.user_by_id(user_id)
                if is_builtin_admin(target):
                    # v1.9.2: كارت admin الأساسي بلا أزرار، والسيرفر يرفض أي تعديل عليه
                    self._json(400, {"error": t("حساب admin محمي: مينفعش يتعدل أو يتوقف أو تتغير صلاحياته")})
                    return
                if target and str(user_id) == str(me.get("id") or ""):
                    if payload.get("disabled") is True:
                        self._json(400, {"error": t("مينفعش توقف حسابك انت")})
                        return
                    new_perms = payload.get("perms") if isinstance(payload.get("perms"), dict) else None
                    if new_perms is not None and not perm_allows({"perms": _clean_perms(new_perms)},
                                                                  "settings", "users.manage", True):
                        others = [u for u in STORE.users_public()
                                  if str(u.get("id")) != str(user_id) and not u.get("disabled")]
                        if not any(perm_allows(u, "settings", "users.manage", True) for u in others):
                            self._json(400, {"error": t("مينفعش تشيل صلاحية إدارة المستخدمين من حسابك وانت آخر واحد معاه")})
                            return
                user, error = STORE.update_user(
                    user_id,
                    username=payload.get("username"),
                    perms=payload.get("perms") if isinstance(payload.get("perms"), dict) else None,
                    name=payload.get("name"),
                    disabled=bool(payload["disabled"]) if "disabled" in payload else None)
                what = "disabled" if payload.get("disabled") is True else (
                    "enabled" if payload.get("disabled") is False else "edit")
            if error:
                self._log_activity("act.user_edit", "failed", str(error))
                self._json(400, {"error": error})
                return
            name = user.get("username") or ""
            if what == "disabled":
                STORE.drop_user_sessions(user_id)
                self._log_activity("act.user_disable", "ok", "اتوقف حساب: %s",
                                   target=name, args=(name,))
                notify_user_change("disable", name, ((self.user or {}).get("username") or ""))
            elif what == "enabled":
                self._log_activity("act.user_enable", "ok", "اتفعل حساب: %s",
                                   target=name, args=(name,))
                notify_user_change("enable", name, ((self.user or {}).get("username") or ""))
            elif what == "password":
                self._log_activity("act.user_edit", "ok", "اتغير باسورد: %s",
                                   target=name, args=(name,))
                notify_user_change("password", name, ((self.user or {}).get("username") or ""))
            else:
                self._log_activity("act.user_edit", "ok", "اتعدل حساب: %s",
                                   target=name, args=(name,))
                notify_user_change("edit", name, ((self.user or {}).get("username") or ""))
            self._json(200, {"user": {"id": user["id"], "username": user["username"]},
                             "users": STORE.users_public()})
            return
        if path == "/api/update/apply":
            result = update_apply()
            self._json(200 if result.get("ok") else 400, result)
            return
        if path == "/api/reset/factory":
            # v1.7.2: مسح كامل ورجوع لأول تشغيل. الكلمة المكتوبة بالإيد هي التأكيد،
            # والنسخة الاحتياطية اختيارية (لو المستخدم شال العلامة، المسح بيكمل).
            try:
                result = factory_reset((payload or {}).get("scopes"),
                                       (payload or {}).get("confirm"),
                                       bool((payload or {}).get("backup", True)),
                                       keep_user=self._actor())
            except Exception as exc:
                alert_factory(actor=self._actor(), ok=False, reason=str(exc))
                app_log("reset", "the factory reset failed: %s" % exc)
                self._json(500, {"error": t("المسح فشل: %s") % str(exc)[:200]})
                return
            scopes = (payload or {}).get("scopes")
            scope_txt = ", ".join(str(x) for x in scopes) if isinstance(scopes, list) else ""
            alert_factory(actor=self._actor(), ok=bool(result.get("ok")),
                          reason=str(result.get("error") or ""), scopes=scope_txt)
            self._json(200 if result.get("ok") else 400, result)
            return
        if path == "/api/backup/export":
            try:
                blob, name, info = backup_export(bool((payload or {}).get("include_telegram")),
                                                 bool((payload or {}).get("include_snmp")),
                                                 bool((payload or {}).get("protect")),
                                                 (payload or {}).get("password") or "", (payload or {}).get("password2") or "")
            except ValueError as exc:
                alert_backup(False, "manual", str(exc), actor=self._actor())
                self._json(400, {"error": str(exc)})
                return
            alert_backup(True, "manual", actor=self._actor())
            self._send(200, blob, "application/octet-stream", headers=[
                ("Content-Disposition", 'attachment; filename="%s"' % name),
                ("X-Backup-Info", json.dumps(info)), ("Access-Control-Expose-Headers", "X-Backup-Info, Content-Disposition")])
            return
        if path == "/api/backup/validate":
            try:
                raw = (payload or {}).get("file")
                if not isinstance(raw, str):
                    raise ValueError(_lang_pick("الملف ده مش نسخة احتياطية من Lan Monitoring.", "This file is not a Lan Monitoring backup."))
                token, summary = backup_validate(raw.encode("utf-8"), (payload or {}).get("password") or "")
            except ValueError as exc:
                self._json(400, {"error": str(exc)})
                return
            self._json(200, {"token": token, "summary": summary})
            return
        if path == "/api/backup/import":
            try:
                result = backup_import((payload or {}).get("token"))
            except ValueError as exc:
                alert_restore(actor=self._actor(), ok=False, reason=str(exc))
                self._json(400, {"error": str(exc)})
                return
            alert_restore(actor=self._actor(), ok=True)
            self._json(200, result)
            return
        if path == "/api/monitor/restart":
            if SUPERVISOR is None:
                self._json(400, {"error": t("المشرف لسه ماشتغلش")})
                return
            ok, message = SUPERVISOR.restart("monitor")
            self._json(200 if ok else 409, {"ok": ok, "message": message,
                                           "monitor": STORE.snapshot().get("monitor")})
            return
        if path == "/api/incidents/read":
            ids = payload.get("ids") if isinstance(payload, dict) else None
            everything = bool(payload.get("all")) if isinstance(payload, dict) else False
            if not everything and not isinstance(ids, list):
                self._json(400, {"error": "ids required"})
                return
            res = STORE.mark_incidents_read(ids if isinstance(ids, list) else [], everything)
            self._log_activity("act.incidents_read", "ok", "اتعلم %d حادثة كمقروءة",
                               args=(int((res or {}).get("changed") or 0),))
            self._json(200, res)
            return
        if path == "/api/incidents/delete":
            ids = payload.get("ids") if isinstance(payload, dict) else None
            if not isinstance(ids, list) or not ids:
                self._json(400, {"error": "ids required"})
                return
            res = STORE.delete_incidents(ids)
            self._log_activity("act.incident_delete", "ok", "اتمسح %d حادثة",
                               args=(len(ids),))
            self._json(200, res)
            return
        if path == "/api/history/clear":
            # v1.9.8: الفرع ده كان في do_GET والواجهة بتبعت POST، فالطلب كان
            # بيرجع 404 و«مسح» ما بيمسحش حاجة. بقى POST زي باقي المسحات،
            # وبيرجّع العدد اللي اتمسح ويسجله في سجل النشاط.
            if not self._require_auth():
                return
            res = STORE.clear_history()
            removed = int(res.get("removed") or 0)
            alert_logs("history", actor=self._actor())
            self._log_activity("act.hist_clear", "ok", "اتمسح سجل القراءات (%d قراءة)", args=(removed,))
            self._json(200, dict(res, ok=True))
            return
        if path == "/api/incidents/clear":
            alert_logs("incidents", actor=self._actor())
            self._json(200, STORE.clear_incidents())
            self._log_activity("act.incidents_clear", "ok", "اتمسح سجل الانقطاعات")
            return
        if path == "/api/wan/events/clear":
            alert_logs("lines", actor=self._actor())
            self._json(200, STORE.clear_wan_events())
            self._log_activity("act.wan_events_clear", "ok", "اتمسح سجل أحداث الخطوط")
            return
        if path == "/api/wan/events/read":
            ids = payload.get("ids") if isinstance(payload, dict) else None
            everything = bool(payload.get("all")) if isinstance(payload, dict) else False
            if not everything and not isinstance(ids, list):
                self._json(400, {"error": "ids required"})
                return
            res = STORE.wan_events_mark_read(ids if isinstance(ids, list) else [], everything)
            self._log_activity("act.wan_events_read", "ok", "اتعلم %d حدث خط كمقروء",
                               args=(int((res or {}).get("changed") or 0),))
            self._json(200, res)
            return
        if path == "/api/wan/events/delete":
            ids = payload.get("ids") if isinstance(payload, dict) else None
            if not isinstance(ids, list) or not ids:
                self._json(400, {"error": "ids required"})
                return
            res = STORE.wan_events_delete(ids)
            self._log_activity("act.wan_events_delete", "ok", "اتمسح %d حدث خط",
                               args=(len(ids),))
            self._json(200, res)
            return
        if path == "/api/hosts/reorder":
            order, error = STORE.reorder(payload.get("order") if isinstance(payload, dict) else None)
            if error:
                self._json(400, {"error": error})
                return
            self._json(200, {"order": order})
            return
        if path == "/api/hosts/order/reset":
            order, _ = STORE.reset_order()
            self._json(200, {"order": order})
            return
        if path == "/api/hosts":
            host, error = STORE.add(payload)
            if error:
                alert_host_change("add", str((payload or {}).get("name") or ""),
                                  str((payload or {}).get("target") or ""),
                                  actor=self._actor(), ok=False, reason=str(error))
                self._json(400, {"error": error})
                return
            # فحص فوري عشان الكارت يبان فيه حاجة على طول
            threading.Thread(target=MONITOR.check_now, args=(host["id"],), daemon=True).start()
            alert_host_change("add", host.get("name") or "", host.get("target") or "",
                              actor=self._actor())
            self._log_activity("act.host_add", "ok", "جهاز جديد: %s (%s)",
                               target=host.get("name") or "",
                               args=(host.get("name") or "?", host.get("target") or "?"))
            self._json(201, {"host": host})

        elif path == "/api/hosts/bulk":
            items = payload.get("hosts") if isinstance(payload, dict) else None
            if not isinstance(items, list) or not items:
                self._json(400, {"error": t("مفيش أجهزة محددة")})
                return
            if len(items) > 60:
                self._json(400, {"error": t("أقصى عدد في المرة الواحدة 60 جهاز")})
                return
            added = []
            errors = []
            for item in items:
                host, error = STORE.add(item)
                if error:
                    errors.append({"error": error})
                    continue
                added.append(host)
                threading.Thread(target=MONITOR.check_now, args=(host["id"],), daemon=True).start()
            if not added:
                first = errors[0]["error"] if errors else t("مقدرتش أضيف الأجهزة")
                self._json(400, {"error": first, "errors": errors})
                return
            safe_print(t("[Lan Monitoring] اتضاف %d جهاز من الاكتشاف") % len(added))
            self._log_activity("act.host_bulk", "ok", "اتضاف %d جهاز من الاكتشاف",
                               args=(len(added),))
            self._json(201, {"added": added, "errors": errors})

        elif path == "/api/discover":
            raw = payload.get("subnet") if isinstance(payload, dict) else ""
            if not isinstance(raw, str):
                raw = ""
            net, error = parse_subnet(raw)
            if error:
                self._json(400, {"error": error})
                return
            try:
                rows, elapsed = scan_subnet(net)
            except Exception as exc:
                self._json(500, {"error": t("الاكتشاف وقع: %s") % exc})
                return
            monitored = set()
            for host in STORE.hosts:
                target = (host.get("target") or "").strip().rstrip("/")
                if target:
                    monitored.add(target)
            for row in rows:
                ip = row["ip"]
                row["monitored"] = (
                    ip in monitored
                    or ("http://" + ip) in monitored
                    or ("https://" + ip) in monitored
                )
            safe_print(t("[Lan Monitoring] اكتشاف على %s: %d جهاز في %s ثانية") % (net, len(rows), elapsed))
            self._json(200, {
                "subnet": str(net),
                "auto": not raw.strip(),
                "local_ip": local_ipv4(),
                "elapsed_s": elapsed,
                "hosts": rows,
            })

        elif path == "/api/wan/walk":
            with STORE.lock:
                settings = dict(STORE.settings)
            host = settings.get("snmp_host") or ""
            community = settings.get("snmp_community") or ""
            if not (host and community):
                self._json(400, {"error": t("ظبط عنوان جهاز الـSNMP والـ community الأول")})
                return
            interfaces, error = snmp_interfaces({
                "host": host,
                "community": community,
                "port": settings.get("snmp_port") or 161,
            })
            if error:
                self._json(400, {"error": error})
                return
            existing = {int(line.get("ifindex") or 0) for line in STORE.wan["lines"]}
            # v1.8.6: الاسم اللي هيتحط على الخط وهدف البينج، عشان تبان قبل الإضافة
            with STORE.lock:
                known_gw = dict(STORE.wan.get("sophos") or {})
            visible = []
            for item in interfaces:
                item["added"] = item["ifindex"] in existing
                names = [key for key, entry in known_gw.items()
                         if isinstance(entry, dict) and sophos_port_from_name(key) == item["ifindex"]]
                names.sort(key=lambda key: -(float((known_gw.get(key) or {}).get("at") or 0)))
                item["sophos_name"] = names[0] if names else ""
                item["default_name"] = item["sophos_name"] or item.get("descr") or item.get("name") or ("Port%d" % item["ifindex"])
                # v1.9.3: هدف الـping هو جيت وي البورت بس — مفيش عنوان فايروول
                item["ping_plan"] = item.get("gateway") or ""
                # v1.7.7: القائمة بتعرض البورتات الفيزيائية بس. أي خط قديم متربط
                # بواجهة داخلية بيفضل ظاهر عشان ما يختفيش من تحت إيد المستخدم.
                if item.get("physical") or item.get("added"):
                    visible.append(item)
            self._json(200, {"host": host, "interfaces": visible})

        elif path == "/api/wan/port-add":
            line, error = STORE.wan_add_port((payload or {}).get("ifindex"))
            if error:
                self._log_activity("act.line_add", "failed", str(error))
                self._json(400, {"error": error})
                return
            self._log_activity("act.line_add", "ok", "اسم الخط: %s", args=(line.get("name"),))
            self._json(200, {"line": line})

        elif path == "/api/wan/lines/reorder":
            order, error = STORE.reorder_wan_lines((payload or {}).get("order"))
            if error:
                self._json(400, {"error": error})
                return
            self._json(200, {"order": order})
        elif path == "/api/wan/lines":
            line, error = STORE.wan_add(payload)
            if error:
                alert_line_change("add", str((payload or {}).get("name") or ""),
                                  actor=self._actor(), ok=False, reason=str(error))
                self._log_activity("act.line_add", "failed", str(error))
                self._json(400, {"error": error})
                return
            alert_line_change("add", line.get("name") or "", actor=self._actor())
            self._log_activity("act.line_add", "ok", "خط جديد: %s (%s)",
                               target=line.get("name") or "",
                               args=(line.get("name") or "?", line.get("ifname") or "?"))
            self._json(201, {"line": line})

        elif path == "/api/net/check":
            if not self._require_auth():
                return
            events = STORE.net_check_now()
            events.extend(STORE.net_ping_now())
            if events and NOTIFIER is not None:
                NOTIFIER.notify(events)
            self._json(200, STORE.net_public())
        elif path == "/api/wan/poll":
            if not STORE.wan_public().get("lines"):
                # لسه مفيش خطوط مضافة: مفيش داعي نقرا من الفايروول أصلاً
                data = STORE.wan_public()
                data["needs_lines"] = True
                self._json(200, data)
                return
            events, error = STORE.wan_poll_now()
            if events and NOTIFIER is not None:
                NOTIFIER.notify(events)
            data = STORE.wan_public()
            if error:
                data["error"] = error
                self._json(400, data)
                return
            self._json(200, data)

        elif path == "/api/tls/regenerate":
            # v1.7.6: شهادة جديدة للجهاز (بعد ما الـIP يتغير مثلًا)، والاتصالات الجديدة
            # بتستخدمها على طول من غير إعادة تشغيل.
            directory = TLS_STATE.get("dir") or os.path.join(DATA_DIR, "tls")
            fresh = tls_cert.ensure(directory, force=True)
            if not fresh.get("ok"):
                alert_cert(False, fresh.get("error") or "", actor=self._actor())
                self._json(500, {"error": _lang_pick(
                    "مش قادر أولّد شهادة جديدة: %s" % (fresh.get("error") or "?"),
                    "Could not create a new certificate: %s" % (fresh.get("error") or "?"))})
                return
            try:
                context = tls_context_for(fresh)
            except Exception as exc:
                self._json(500, {"error": str(exc)})
                return
            TLS_STATE.update({"cert": fresh["cert"], "key": fresh["key"], "context": context,
                              "host": fresh.get("host", ""), "ips": fresh.get("ips") or [],
                              "trusted": bool(fresh.get("trusted"))})
            if SERVER_HTTPD is not None and hasattr(SERVER_HTTPD, "tls_context"):
                SERVER_HTTPD.tls_context = context
            app_log("tls", "certificate regenerated for %s (%s)" % (TLS_STATE["host"], ", ".join(TLS_STATE["ips"])))
            alert_cert(True, actor=self._actor())
            self._json(200, tls_status())
            return
        elif path == "/api/settings":
            # v1.8.1: كل مفتاح في الطلب بيتحاكم على بند الإعدادات بتاعه
            me = getattr(self, "user", None) or {}
            if isinstance(payload, dict):
                for key in payload:
                    item = SETTING_ITEM.get(str(key), None)
                    if item and not perm_allows(me, "settings", item, True):
                        self._log_activity("act.settings", "failed", "مش مسموح بتغيير: %s",
                                           args=(key,))
                        self._json(403, {"error": t("الحساب ده مش مسموح له بتغيير الإعداد ده"),
                                         "denied": "write", "setting": key})
                        return
            settings, error = STORE.set_settings(payload)
            if error:
                self._log_activity("act.settings", "failed", str(error))
                self._json(400, {"error": error})
                return
            changed = sorted(str(k) for k in (payload or {}).keys()) if isinstance(payload, dict) else []
            if changed:
                d_ar, d_en = act_pair("اتغيرت إعدادات: %s", (", ".join(changed),))
            else:
                d_ar, d_en = act_pair("اتحفظت الإعدادات")
            self._log_activity("act.settings", "ok", d_ar, detail_en=d_en)
            if isinstance(payload, dict) and "allow_lan" in payload:
                # v1.7.6: الخيار بيسري على طول — بنعيد ربط الاستقبال بعد ما الرد يطلع.
                allow = bool(STORE.settings.get("allow_lan"))
                threading.Timer(0.3, lambda: rebind_listener(allow)).start()
            self._json(200, {"settings": settings})

        elif path == "/api/telegram/test":
            ok, detail = STORE.test_telegram()
            self._json(200 if ok else 400, {"ok": ok, "detail": detail, "settings": STORE.public_settings()})

        elif path == "/api/telegram/chats":
            ok, detail, chats = STORE.telegram_chats((payload or {}).get("token"))
            self._json(200 if ok else 400, {"ok": ok, "detail": detail, "chats": chats})

        elif path.startswith("/api/wan/lines/") and path.rstrip("/").endswith("/accept-name"):
            line_id = path[len("/api/wan/lines/"):].strip("/")[:-len("/accept-name")].strip("/")
            line, error = STORE.wan_accept_name(line_id)
            if error:
                self._json(400, {"error": error})
                return
            self._json(200, {"line": line})

        elif path.startswith("/api/wan/lines/") and path.rstrip("/").endswith("/pause"):
            line_id = path[len("/api/wan/lines/"):].strip("/")[:-len("/pause")].strip("/")
            wanted = bool((payload or {}).get("paused", True))
            line, error = STORE.wan_set_paused(line_id, wanted)
            if error:
                self._json(400, {"error": error})
                return
            self._log_activity("act.line", "ok",
                               "إيقاف مراقبة خط: %s" if wanted else "تشغيل مراقبة خط: %s",
                               target=line.get("name") or "",
                               args=(line.get("name") or "?",))
            self._json(200, {"line": line})

        elif path.startswith("/api/wan/lines/") and path.rstrip("/").endswith("/poll"):
            line_id = path[len("/api/wan/lines/"):].strip("/")[:-len("/poll")].strip("/")
            events, error = STORE.wan_poll_line(line_id)
            if error:
                self._json(400, {"error": error})
                return
            self._json(200, {"ok": True, "events": events or []})

        elif path.startswith("/api/wan/lines/") and path.rstrip("/").endswith("/rebind"):
            line_id = path[len("/api/wan/lines/"):].strip("/")[:-len("/rebind")].strip("/")
            line, error = STORE.wan_rebind(line_id, (payload or {}).get("ifindex"))
            if error:
                self._json(400, {"error": error})
                return
            self._json(200, {"line": line})

        elif path.startswith("/api/hosts/") and path.endswith("/check"):
            host_id = path[len("/api/hosts/"):-len("/check")].strip("/")
            host = MONITOR.check_now(host_id)
            if not host:
                self._json(404, {"error": t("الجهاز مش موجود")})
                return
            self._json(200, {"host": host})

        # ---- v1.6.4: إيقاف مؤقت لجهاز (نافذة صيانة) ----
        elif path.startswith("/api/hosts/") and path.endswith("/pause"):
            host_id = path[len("/api/hosts/"):-len("/pause")].strip("/")
            if (payload or {}).get("manual"):
                host, error = STORE.pause_host(host_id, None, manual=True)
            else:
                host, error = STORE.pause_host(host_id, (payload or {}).get("minutes"))
            if error:
                self._json(400, {"error": error})
                return
            self._json(200, {"host": host})

        elif path.startswith("/api/hosts/") and path.endswith("/resume"):
            host_id = path[len("/api/hosts/"):-len("/resume")].strip("/")
            host, error = STORE.resume_host(host_id)
            if error:
                self._json(400, {"error": error})
                return
            self._json(200, {"host": host})

        # ---- v1.6.4: النسخة الأسبوعية: حالة، تشغيل الآن، واختيار فولدر ----
        elif path == "/api/autobackup/run":
            wanted = str((payload or {}).get("dir") or "").strip() or None
            ok, name, detail = run_auto_backup(STORE, folder=wanted)
            if not ok:
                self._json(400, {"error": detail, "schedules": STORE.schedules_public()})
                return
            self._json(200, {"ok": True, "name": name, "detail": detail,
                             "schedules": STORE.schedules_public()})

        elif path == "/api/pick-folder":
            self._json(200, pick_folder())

        else:
            self._json(404, {"error": t("مش موجود")})

    # ---- PUT ----
    def do_PUT(self):
        path = urlparse(self.path).path
        payload = self._read_body()
        if payload is None:
            self._json(400, {"error": t("صيغة البيانات مش صحيحة")})
            return
        if not self._require_auth():
            return
        if path.startswith("/api/wan/lines/") and path.rstrip("/").endswith("/rebind"):
            line_id = path[len("/api/wan/lines/"):].strip("/")[:-len("/rebind")].strip("/")
            line, error = STORE.wan_rebind(line_id, (payload or {}).get("ifindex"))
            if error:
                self._json(400, {"error": error})
                return
            self._json(200, {"line": line})
        elif path.startswith("/api/wan/lines/"):
            line_id = path[len("/api/wan/lines/"):].strip("/")
            line, error = STORE.wan_update(line_id, payload)
            if error:
                alert_line_change("edit", str((payload or {}).get("name") or line_id),
                                  actor=self._actor(), ok=False, reason=str(error))
                self._json(400, {"error": error})
                return
            alert_line_change("edit", line.get("name") or "", actor=self._actor())
            self._json(200, {"line": line})
        elif path.startswith("/api/hosts/"):
            host_id = path[len("/api/hosts/"):].strip("/")
            host, error = STORE.update(host_id, payload)
            if error:
                alert_host_change("edit", str((payload or {}).get("name") or host_id), "",
                                  actor=self._actor(), ok=False, reason=str(error))
                self._log_activity("act.host_edit", "failed", str(error))
                self._json(400, {"error": error})
                return
            threading.Thread(target=MONITOR.check_now, args=(host_id,), daemon=True).start()
            fields = sorted(str(k) for k in (payload or {}).keys()) if isinstance(payload, dict) else []
            d_ar, d_en = act_pair("اتعدل جهاز: %s", (host.get("name") or "?",))
            if fields:
                f_ar, f_en = act_pair(" · الخانات: %s", (", ".join(fields),))
                d_ar, d_en = d_ar + f_ar, d_en + f_en
            alert_host_change("edit", host.get("name") or "", "", actor=self._actor())
            self._log_activity("act.host_edit", "ok", d_ar,
                               target=host.get("name") or "", detail_en=d_en)
            self._json(200, {"host": host})
        else:
            self._json(404, {"error": t("مش موجود")})

    # ---- DELETE ----
    def do_DELETE(self):
        path = urlparse(self.path).path
        if not self._require_auth():
            return
        if path.startswith("/api/users/"):
            user_id = path[len("/api/users/"):].strip("/")
            user, error = STORE.delete_user(user_id)
            if error:
                self._log_activity("act.user_delete", "failed", str(error))
                self._json(400, {"error": error})
                return
            self._log_activity("act.user_delete", "ok", "اتمسح حساب: %s",
                               target=user.get("username") or "",
                               args=(user.get("username") or "",))
            notify_user_change("delete", user.get("username") or "", ((self.user or {}).get("username") or ""))
            self._json(200, {"deleted": user["id"], "users": STORE.users_public()})
            return
        if path.startswith("/api/wan/lines/"):
            line_id = path[len("/api/wan/lines/"):].strip("/")
            line, error = STORE.wan_delete(line_id)
            if error:
                alert_line_change("delete", line_id, actor=self._actor(),
                                  ok=False, reason=str(error))
                self._json(404, {"error": error})
                return
            alert_line_change("delete", line.get("name") or "", actor=self._actor())
            self._log_activity("act.line_delete", "ok", "اتمسح خط: %s",
                               target=line.get("name") or "",
                               args=(line.get("name") or "?",))
            self._json(200, {"deleted": line["id"]})
        elif path.startswith("/api/hosts/"):
            host_id = path[len("/api/hosts/"):].strip("/")
            host, error = STORE.delete(host_id)
            if error:
                alert_host_change("delete", host_id, "", actor=self._actor(),
                                  ok=False, reason=str(error))
                self._json(404, {"error": error})
                return
            alert_host_change("delete", host.get("name") or "", "", actor=self._actor())
            self._log_activity("act.host_delete", "ok", "اتمسح جهاز: %s",
                               target=host.get("name") or "",
                               args=(host.get("name") or "?",))
            self._json(200, {"deleted": host["id"]})
        else:
            self._json(404, {"error": t("مش موجود")})


STORE = None
MONITOR = None
NOTIFIER = None
WANMON = None
SYSLOG = None
NETDOG = None
SUPERVISOR = None


class Supervisor(threading.Thread):
    """بيراقب خيوط الخلفية ويتأكد إنها عايشة.

    كل حلقة عندها حماية جوّاها (try/except على كل دورة)، وده شبكة أمان تانية
    فوقها: لو خيط مات لأي سبب، بيتسجل في lanmonitoring.log بالاسم والسبب، والخيوط
    اللي ينفع تتعاد بتتعاد لوحدها من غير ما حد يعمل ريستارت للأداة.
    """

    def __init__(self, store, workers, watchers=None):
        super().__init__(daemon=True, name="lanmonitoring-supervisor")
        self.store = store
        self.workers = dict(workers or {})        # الاسم -> دالة بتصنع الخيط
        self.watchers = dict(watchers or {})      # الاسم -> خيط موجود (مراقبة بس)
        self.live = {}
        self.restarts = {}
        self.stop_event = threading.Event()

    def start_all(self):
        for name, factory in self.workers.items():
            self._spawn(name, factory)

    def _publish(self, name, thread):
        """بنحدّث المتغيرات العامة عشان باقي الكود يشوف الخيط الجديد."""
        global MONITOR, WANMON, NETDOG
        if name == "monitor":
            MONITOR = thread
        elif name == "wan":
            WANMON = thread
        elif name == "watchdog":
            NETDOG = thread

    def _spawn(self, name, factory):
        thread = factory()
        thread.start()
        self.live[name] = thread
        self._publish(name, thread)
        self.store.note_thread(name, True, self.restarts.get(name, 0))
        return thread

    def thread(self, name):
        return self.live.get(name)

    def restart(self, name):
        """إعادة تشغيل من الواجهة — بترجع (اتعمل؟، رسالة)."""
        factory = self.workers.get(name)
        if factory is None:
            return False, t("الخيط ده مش قابل لإعادة التشغيل من هنا")
        thread = self.live.get(name)
        if thread is not None and thread.is_alive():
            return False, t("الخيط شغال أصلًا")
        self.restarts[name] = int(self.restarts.get(name, 0)) + 1
        app_log("supervisor", t("إعادة تشغيل يدوية للخيط %s") % name)
        self._spawn(name, factory)
        return True, t("اتعاد التشغيل")

    def run(self):
        while not self.stop_event.is_set():
            for name, factory in self.workers.items():
                thread = self.live.get(name)
                if thread is not None and thread.is_alive():
                    self.store.note_thread(name, True, self.restarts.get(name, 0))
                    continue
                self.restarts[name] = int(self.restarts.get(name, 0)) + 1
                app_log("supervisor", t("الخيط %s كان واقف — اتعاد تشغيله (مرة %d)") % (
                    name, self.restarts[name]))
                try:
                    self._spawn(name, factory)
                except Exception as exc:
                    app_log("supervisor", t("تعذّر إعادة تشغيل %s: %s") % (name, exc))
                    self.store.note_thread(name, False, self.restarts[name], str(exc))
            for name, thread in self.watchers.items():
                alive = bool(thread is not None and thread.is_alive())
                self.store.note_thread(name, alive, self.restarts.get(name, 0),
                                       None if alive else t("محتاج إعادة تشغيل الأداة"))
                if not alive:
                    app_log("supervisor", t("الخيط %s واقف ومش بيتعاد لوحده — اقفل الأداة وافتحها") % name)
            self.stop_event.wait(5.0)


# v1.8.1: البدء مع ويندوز بقى الخدمة بس. الخدمة مسجلة Auto وبتقوم مع ويندوز قبل
# أي تسجيل دخول، فاختصار فولدر Startup اتشال من البرنامج والإعدادات.
# v1.7.2: العملية دي هي الخدمة نفسها؟ الخدمة مسجلة Auto وبتقوم مع ويندوز قبل أي
# تسجيل دخول، فالبدء مع ويندوز مضمون من غير أي اختصار. والاختصار اللي كان بيتكتب
# من هنا كان بيتكتب في بروفايل SYSTEM، اللي [Environment]::GetFolderPath('Startup')
# بيرجّع فيه مسار فاضي — فالطلب كله كان بيفشل ويرجع خطأ في الإعدادات.
SERVICE_RUNTIME = {"running": False}


def _ps_env():
    env = dict(os.environ)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    for _k in ("_PYI_APPLICATION_HOME_DIR", "_PYI_ARCHIVE_FILE", "_PYI_PARENT_PROCESS_LEVEL", "_MEIPASS2"):
        env.pop(_k, None)
    return env


def pick_folder():
    """بيفتح نافذة اختيار فولدر على جهاز المستخدم (الأداة شغالة على نفس الجهاز).

    لو النافذة مش متاحة (جلسة من غير سطح مكتب، أو PowerShell مقفول)، بنرجع
    رسالة والواجهة بتقول يكتب المسار بإيده — الخانة شغالة عادي.
    """
    if os.name != "nt":
        return {"error": _lang_pick("اختيار الفولدر شغال على ويندوز بس.", "Folder picking works on Windows only.")}
    script = ("Add-Type -AssemblyName System.Windows.Forms; "
              "$d=New-Object System.Windows.Forms.FolderBrowserDialog; "
              "$d.Description='Lan Monitoring backup folder'; "
              "if($d.ShowDialog() -eq 'OK'){Write-Output $d.SelectedPath}")
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
             "-Command", script],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=180, env=_ps_env())
    except Exception as exc:
        return {"error": _lang_pick("مش قادر أفتح نافذة اختيار الفولدر: %s", "Cannot open the folder picker: %s") % exc}
    path = (proc.stdout or b"").decode("utf-8", "replace").strip()
    if not path:
        return {"path": "", "cancelled": True}
    return {"path": path}


def fs_roots():
    """جذور التصفح: سواقات الويندوز الموجودة، أو / على غير ويندوز."""
    roots = []
    if os.name == "nt":
        for code in range(ord("A"), ord("Z") + 1):
            drive = "%s:\\" % chr(code)
            try:
                if os.path.exists(drive):
                    roots.append(drive)
            except OSError:
                pass
    else:
        roots = ["/"]
    return roots


def fs_list(path=""):
    """v1.7.2: تصفح الفولدرات من داخل الداشبورد.

    النافذة الأصلية بتتفتح في العملية اللي بترد على الطلب — ولو كانت الخدمة
    (جلسة صفر، LocalSystem) مفيش شاشة تظهر عليها، فالزرار كان بيعمل ولا حاجة.
    اللي بيرجع هنا فولدرات بس، مفيش أي محتوى ملفات.
    """
    path = str(path or "").strip().strip('"')
    if not path:
        return {"path": "", "parent": "", "roots": fs_roots(), "dirs": []}
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.isdir(path):
        return {"error": _lang_pick("المسار ده مش فولدر موجود: %s", "That path is not an existing folder: %s") % path,
                "path": path, "parent": "", "roots": fs_roots(), "dirs": []}
    try:
        names = sorted(os.listdir(path), key=lambda item: item.lower())
    except OSError as exc:
        return {"error": _lang_pick("مش قادر أقرا الفولدر: %s", "Could not read that folder: %s") % exc,
                "path": path, "parent": "", "roots": fs_roots(), "dirs": []}
    dirs = []
    for name in names:
        full = os.path.join(path, name)
        try:
            if os.path.isdir(full):
                dirs.append({"name": name, "path": full})
        except OSError:
            continue
        if len(dirs) >= 400:
            break
    parent = os.path.dirname(path.rstrip("\\/"))
    if os.name == "nt" and len(path.rstrip("\\/")) <= 2:
        parent = ""
    return {"path": path, "parent": parent, "roots": fs_roots(), "dirs": dirs}


# --------------------------------------------------------------------------
# v1.6.7: نسخة واحدة بس — البرنامج ممكن يبدأ من الترايّ، ومن اختصار Startup،
# ومن التاسك بتاع SYSTEM. من غير الحارس ده الاتنين بيقروا ويكتبوا نفس الملفات.
# --------------------------------------------------------------------------
SINGLE_INSTANCE_NAMES = ("Global\\LanMonitoringServer", "Local\\LanMonitoringServer")
SINGLE_INSTANCE = {"handle": None, "name": None}


def acquire_single_instance():
    """بياخد مقفول النظام مرة واحدة. True = إحنا النسخة الشغالة، False = فيه نسخة تانية.

    Global\\ عشان التاسك بتاع SYSTEM في جلسة تانية. لو الويندوز رفض الاسم العام
    (صلاحية Create global objects)، بنجرّب الاسم المحلي؛ ولو الاتنين فشلوا بنكمّل
    عادي — حماية البورت لسه موجودة كخط تاني.
    """
    if os.name != "nt":
        return True
    try:
        import ctypes
        from ctypes import wintypes

        class SECURITY_ATTRIBUTES(ctypes.Structure):
            _fields_ = [("nLength", wintypes.DWORD),
                        ("lpSecurityDescriptor", ctypes.c_void_p),
                        ("bInheritHandle", wintypes.BOOL)]

        kernel32 = ctypes.windll.kernel32
        advapi32 = ctypes.windll.advapi32
        ERROR_ALREADY_EXISTS = 183
        ERROR_ACCESS_DENIED = 5
        # المقفول بيتعمل من SYSTEM (التاسك) وبيتفتح من المستخدم العادي، فمحتاج
        # DACL مفتوح (NULL) وإلا CreateMutex بيرجع Access denied للمستخدم،
        # والحارس بيعدّي، وبتبقى نسختين — اللي حصل فعلًا على الرَنر.
        sd = ctypes.create_string_buffer(64)
        advapi32.InitializeSecurityDescriptor(sd, 1)
        advapi32.SetSecurityDescriptorDacl(sd, True, None, False)
        sa = SECURITY_ATTRIBUTES(ctypes.sizeof(SECURITY_ATTRIBUTES), ctypes.cast(sd, ctypes.c_void_p), False)
        for name in SINGLE_INSTANCE_NAMES:
            kernel32.SetLastError(0)
            handle = kernel32.CreateMutexW(ctypes.byref(sa), False, name)
            err = kernel32.GetLastError()
            if not handle:
                app_log("startup", "single instance: cannot create %s (error %s)" % (name, err))
                continue
            if err == ERROR_ALREADY_EXISTS:
                kernel32.CloseHandle(handle)
                SINGLE_INSTANCE["name"] = name
                return False
            SINGLE_INSTANCE["handle"] = handle
            SINGLE_INSTANCE["name"] = name
            app_log("startup", "single instance: holding %s" % name)
            return True
    except Exception as exc:
        app_log("startup", "single instance guard unavailable: %s" % exc)
    return True


# --------------------------------------------------------------------------
# v1.6.7: تاسك عند بدء الويندوز بصلاحية SYSTEM (من غير ما حد يعمل دخول).
# التسجيل نفسه إجراء أدمن — البرنامج بينده عليه بأمر صريح، مش لوحده.
# الشغل كله في task.ps1، والبرنامج بيقري سطر واحد بس من نتيجته.
# --------------------------------------------------------------------------
TASK_NAME = "LanMonitoring"


def _task_script():
    return os.path.join(BASE_DIR, "task.ps1")


def _run_task_script(action, extra=None):
    """بيشغّل task.ps1 وبيرجّع (كود الخروج، النص اللي طلع)."""
    script = _task_script()
    if not os.path.isfile(script):
        return 127, "task.ps1 is missing next to the app (%s)" % script
    cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
           "-File", script, "-Action", action, "-TaskName", TASK_NAME] + list(extra or [])
    try:
        proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              creationflags=CREATE_NO_WINDOW, timeout=180, env=_ps_env())
    except Exception as exc:
        return 1, "%s: %s" % (type(exc).__name__, exc)
    out = ((proc.stdout or b"") + (proc.stderr or b"")).decode("utf-8", "replace").strip()
    return proc.returncode, out


def scheduled_task_status():
    """هل التاسك مسجل، وشغال دلوقتي، وبأي أوامر (قراءة بس، مش محتاجة أدمن)."""
    if os.name != "nt":
        return {"supported": False, "installed": False}
    rc, out = _run_task_script("status")
    line = ""
    for candidate in out.splitlines():
        if candidate.startswith("state|"):
            line = candidate.strip()
    if not line:
        return {"supported": True, "installed": False, "error": True, "detail": out[-300:]}
    bits = line.split("|")
    if len(bits) > 1 and bits[1] == "absent":
        return {"supported": True, "installed": False}
    return {
        "supported": True,
        "installed": True,
        "state": bits[2] if len(bits) > 2 else "",
        "last_result": bits[3] if len(bits) > 3 else "",
        "arguments": bits[4] if len(bits) > 4 else "",
    }


def install_scheduled_task():
    """بيسجل التاسك (محتاج شل أدمن). بيرجّع (نجح، رسالة)."""
    if os.name != "nt":
        return False, _lang_pick("التاسك شغال على ويندوز بس.", "The scheduled task works on Windows only.")
    if not FROZEN:
        return False, _lang_pick("سجّل التاسك من نسخة الـexe مش من بايثون.",
                                 "Register the task from the exe, not from Python.")
    exe = os.path.abspath(sys.executable)
    rc, out = _run_task_script("install", ["-ExePath", exe, "-DataDir", DATA_DIR])
    if rc == 0 and "ok|install" in out:
        app_log("task", "scheduled task installed: %s -> %s (data %s)" % (TASK_NAME, exe, DATA_DIR))
        return True, _lang_pick("التاسك اتسجل. هيشتغل مع بدء الويندوز بصلاحية SYSTEM.",
                                "The task is registered. It runs at boot as SYSTEM.")
    app_log("task", "scheduled task install failed rc=%s: %s" % (rc, out))
    hint = _lang_pick("محتاج تشغّل الأمر من شل أدمن (Run as administrator).",
                      "Run the command from an administrator shell.")
    return False, _lang_pick("التاسك ما اتسجلش: %s", "The task was not registered: %s") % (out[-400:] or "exit %s" % rc) + "\n" + hint


def remove_scheduled_task():
    """بيشيل التاسك (محتاج شل أدمن)."""
    if os.name != "nt":
        return False, _lang_pick("التاسك شغال على ويندوز بس.", "The scheduled task works on Windows only.")
    rc, out = _run_task_script("remove")
    if rc == 0 and "ok|remove" in out:
        app_log("task", "scheduled task removed: %s" % TASK_NAME)
        return True, _lang_pick("التاسك اتشال.", "The task is removed.")
    app_log("task", "scheduled task remove failed rc=%s: %s" % (rc, out))
    return False, _lang_pick("التاسك ما اتشالش (محتاج شل أدمن).", "The task was not removed (needs an administrator shell).")


# --------------------------------------------------------------------------
# v1.7.0: خدمة ويندوز حقيقية (Windows service) — بديل التاسك اللي بيقوم مع SYSTEM
# --------------------------------------------------------------------------
SERVICE_NAME = "LanMonitoring"
SERVICE_DISPLAY = "Lan Monitoring"
SERVICE_DESCRIPTION = ("Lan Monitoring: monitors devices and internet lines and serves the "
                       "dashboard. Data folder: %s")
SERVER_HTTPD = None
# v1.7.6: HTTPS بشهادة لكل تسطيب. الـHTTP بيفضل شغال بس عشان يردّ على اللينكات القديمة.
SERVER_SCHEME = "http"
SERVER_PORT = 8080
DEFAULT_TLS_PORT = 8443
REDIRECT_SERVER = None
LISTEN_ARGS = None


def listener_host(allow_lan):
    """v1.7.6: مقفول = من الجهاز ده بس. مفتوح = أي جهاز على الشبكة."""
    return "0.0.0.0" if allow_lan else "127.0.0.1"


def lan_url():
    """العنوان اللي الأجهزة التانية تستخدمه، أو "" لو الوصول من الشبكة مقفول."""
    if not (STORE and STORE.settings.get("allow_lan")):
        return ""
    ip = local_ip()
    if not ip or ip == "127.0.0.1":
        return ""
    return "%s://%s:%d/" % (SERVER_SCHEME, ip, SERVER_PORT)
SHUTDOWN = threading.Event()

SC_MANAGER_CONNECT = 0x0001
SC_MANAGER_CREATE_SERVICE = 0x0002
SC_MANAGER_ALL_ACCESS = 0xF003F
SERVICE_QUERY_STATUS = 0x0004
SERVICE_START = 0x0010
SERVICE_STOP = 0x0020
SERVICE_CHANGE_CONFIG = 0x0002
SERVICE_DELETE = 0x00010000
SERVICE_ALL_ACCESS = 0xF01FF
SERVICE_WIN32_OWN_PROCESS = 0x00000010
SERVICE_AUTO_START = 0x00000002
SERVICE_ERROR_NORMAL = 0x00000001
SERVICE_CONTROL_STOP = 0x00000001
SERVICE_CONTROL_INTERROGATE = 0x00000004
SERVICE_CONTROL_SHUTDOWN = 0x00000005
SERVICE_STOPPED = 0x00000001
SERVICE_START_PENDING = 0x00000002
SERVICE_STOP_PENDING = 0x00000003
SERVICE_RUNNING = 0x00000004
SERVICE_ACCEPT_STOP = 0x00000001
SERVICE_ACCEPT_SHUTDOWN = 0x00000004
SERVICE_CONFIG_DESCRIPTION = 1
SERVICE_CONFIG_FAILURE_ACTIONS = 2
SC_ACTION_RESTART = 1
SERVICE_NO_CHANGE = 0xFFFFFFFF
SERVICE_STATE_NAMES = {1: "stopped", 2: "start_pending", 3: "stop_pending", 4: "running",
                       5: "continue_pending", 6: "pause_pending", 7: "paused"}
ERROR_ACCESS_DENIED = 5
ERROR_SERVICE_DOES_NOT_EXIST = 1060
ERROR_SERVICE_ALREADY_RUNNING = 1056
ERROR_SERVICE_NOT_ACTIVE = 1062
ERROR_SERVICE_EXISTS = 1073
ERROR_SERVICE_MARKED_FOR_DELETE = 1072


def request_shutdown():
    """يقفل السيرفر من خيط تاني — الخدمة بتقفل كده لما الـSCM يطلب Stop."""
    SHUTDOWN.set()
    httpd = SERVER_HTTPD
    if httpd is not None:
        try:
            threading.Thread(target=httpd.shutdown, daemon=True).start()
        except Exception:
            pass


def _advapi32():
    """advapi32 + أنواع ويندوز. بتترمي على غير ويندوز، فمفيش أي أثر على لينكس."""
    import ctypes
    from ctypes import wintypes
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

    class SERVICE_STATUS(ctypes.Structure):
        _fields_ = [("dwServiceType", wintypes.DWORD), ("dwCurrentState", wintypes.DWORD),
                    ("dwControlsAccepted", wintypes.DWORD), ("dwWin32ExitCode", wintypes.DWORD),
                    ("dwServiceSpecificExitCode", wintypes.DWORD), ("dwCheckPoint", wintypes.DWORD),
                    ("dwWaitHint", wintypes.DWORD)]

    class SERVICE_STATUS_PROCESS(ctypes.Structure):
        _fields_ = [("dwServiceType", wintypes.DWORD), ("dwCurrentState", wintypes.DWORD),
                    ("dwControlsAccepted", wintypes.DWORD), ("dwWin32ExitCode", wintypes.DWORD),
                    ("dwServiceSpecificExitCode", wintypes.DWORD), ("dwCheckPoint", wintypes.DWORD),
                    ("dwWaitHint", wintypes.DWORD), ("dwProcessId", wintypes.DWORD),
                    ("dwServiceFlags", wintypes.DWORD)]

    class SERVICE_DESCRIPTIONW(ctypes.Structure):
        _fields_ = [("lpDescription", wintypes.LPWSTR)]

    class SC_ACTION(ctypes.Structure):
        _fields_ = [("Type", wintypes.DWORD), ("Delay", wintypes.DWORD)]

    class SERVICE_FAILURE_ACTIONSW(ctypes.Structure):
        _fields_ = [("dwResetPeriod", wintypes.DWORD), ("lpRebootMsg", wintypes.LPWSTR),
                    ("lpCommand", wintypes.LPWSTR), ("cActions", wintypes.DWORD),
                    ("lpsaActions", ctypes.POINTER(SC_ACTION))]

    class SERVICE_TABLE_ENTRYW(ctypes.Structure):
        _fields_ = [("lpServiceName", wintypes.LPWSTR), ("lpServiceProc", ctypes.c_void_p)]

    advapi32.OpenSCManagerW.restype = wintypes.HANDLE
    advapi32.OpenSCManagerW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
    advapi32.CreateServiceW.restype = wintypes.HANDLE
    advapi32.CreateServiceW.argtypes = [wintypes.HANDLE, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                        wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                                        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                        ctypes.POINTER(wintypes.DWORD), wintypes.LPCWSTR,
                                        wintypes.LPCWSTR, wintypes.LPCWSTR]
    advapi32.OpenServiceW.restype = wintypes.HANDLE
    advapi32.OpenServiceW.argtypes = [wintypes.HANDLE, wintypes.LPCWSTR, wintypes.DWORD]
    advapi32.CloseServiceHandle.argtypes = [wintypes.HANDLE]
    advapi32.StartServiceW.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p]
    advapi32.ControlService.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                        ctypes.POINTER(SERVICE_STATUS)]
    advapi32.QueryServiceStatusEx.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                              wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    advapi32.DeleteService.argtypes = [wintypes.HANDLE]
    advapi32.ChangeServiceConfigW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                                              wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                              ctypes.POINTER(wintypes.DWORD), wintypes.LPCWSTR,
                                              wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR]
    advapi32.ChangeServiceConfig2W.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p]
    # الجزء اللي بيتكلم مع مدير الخدمات: الهاندل 64-بت، فلازم restype مضبوط
    advapi32.RegisterServiceCtrlHandlerExW.restype = wintypes.HANDLE
    advapi32.RegisterServiceCtrlHandlerExW.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p,
                                                       ctypes.c_void_p]
    advapi32.SetServiceStatus.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    advapi32.StartServiceCtrlDispatcherW.argtypes = [ctypes.c_void_p]
    return ctypes, wintypes, advapi32, SERVICE_STATUS, SERVICE_STATUS_PROCESS, SERVICE_DESCRIPTIONW, \
        SC_ACTION, SERVICE_FAILURE_ACTIONSW, SERVICE_TABLE_ENTRYW


def service_status():
    """حالة الخدمة من الـSCM (قراءة بس)."""
    if os.name != "nt":
        return {"supported": False, "installed": False}
    try:
        (ctypes, wintypes, advapi32, SERVICE_STATUS, SERVICE_STATUS_PROCESS, _desc, _act,
         _fa, _table) = _advapi32()
    except Exception as exc:
        return {"supported": True, "installed": False, "error": True, "detail": str(exc)}
    scm = advapi32.OpenSCManagerW(None, None, SC_MANAGER_CONNECT)
    if not scm:
        return {"supported": True, "installed": False, "error": True,
                "detail": "OpenSCManager %s" % ctypes.get_last_error()}
    try:
        handle = advapi32.OpenServiceW(scm, SERVICE_NAME, SERVICE_QUERY_STATUS)
        if not handle:
            code = ctypes.get_last_error()
            if code == ERROR_SERVICE_DOES_NOT_EXIST:
                return {"supported": True, "installed": False}
            return {"supported": True, "installed": False, "error": True, "detail": "OpenService %s" % code}
        try:
            info = SERVICE_STATUS_PROCESS()
            needed = wintypes.DWORD(0)
            ok = advapi32.QueryServiceStatusEx(handle, 0, ctypes.byref(info), ctypes.sizeof(info),
                                               ctypes.byref(needed))
            if not ok:
                return {"supported": True, "installed": True, "error": True,
                        "detail": "QueryServiceStatusEx %s" % ctypes.get_last_error()}
            state = int(info.dwCurrentState)
            task = scheduled_task_status()
            return {"supported": True, "installed": True,
                    "state": SERVICE_STATE_NAMES.get(state, str(state)),
                    "state_code": state,
                    "pid": int(info.dwProcessId) or None,
                    "task_present": bool(task.get("installed"))}
        finally:
            advapi32.CloseServiceHandle(handle)
    finally:
        advapi32.CloseServiceHandle(scm)


def _service_reason_from_log():
    """v1.8.5: كود سبب مختصر ليه البرنامج مش شغال كخدمة.

    بنرجّع كود مش سطر اللوج، عشان الواجهة تكتبه بلغتها هي من غير نص لاتيني.
    """
    try:
        with open(LOG_PATH, "r", encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()[-200:]
    except Exception:
        return ""
    for raw in reversed(lines):
        text = raw.strip()
        if "مش قادر أفتح البورت" in text or "cannot bind" in text.lower():
            return "port"
        if "single instance" in text.lower() or "نسخة شغالة بالفعل" in text:
            return "instance"
    return ""


def service_public():
    """v1.8.5: اللي الواجهة بتعرضه — شغال كخدمة ولا لأ، وسبب مختصر لو لأ."""
    info = dict(service_status())
    running = bool(SERVICE_RUNTIME.get("running"))
    info["running"] = running
    info["reason"] = "" if running else _service_reason_from_log()
    return info


SERVICE_STOP_FILE = "last_service_stop.json"


def _record_service_stop(reason="stop"):
    """v1.9.2: بنسجل وقت آخر وقفة للسيرفيس عندنا، عشان يبان في تفاصيل الحالة."""
    # الملف بيتكتب الأول قبل أي شبكة — لو تليجرام اتأخر، الوقفة نفسها ماتتأثرش.
    try:
        path = os.path.join(DATA_DIR, SERVICE_STOP_FILE)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"ts": time.time(), "reason": reason}, fh)
        os.replace(tmp, path)
    except OSError as exc:
        app_log("service", "could not record the stop time: %s: %s" % (type(exc).__name__, exc))
    # v1.9.2: تنبيه الوقفة بيتبعت هنا وبشكل متزامن — العملية بتقفل، فخيط في
    # الخلفية ممكن ما يلحقش يبعت.
    try:
        token, chat = tg_target("tg_service")
        if token:
            send_telegram(token, chat, t("Lan Monitoring — السيرفيس وقف") +
                          t("\nالوقت: %s") % local_str(now_ts()), timeout=6)
    except Exception as exc:
        app_log("service", "stop alert failed: %s" % exc)


SERVICE_START_FILE = "last_service_start.json"
WATCHDOG_TASK = "LanMonitoringWatchdog"


def _record_service_start():
    """v1.9.7: علامة إن الخدمة قامت — المراقب بيقارنها بعلامة الوقفة عشان يفرّق
    بين وقفة متعمدة (SCM طلبها) وعملية ماتت لوحدها."""
    try:
        path = os.path.join(DATA_DIR, SERVICE_START_FILE)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"ts": time.time(), "pid": os.getpid()}, fh)
        os.replace(tmp, path)
    except OSError as exc:
        app_log("service", "could not record the start time: %s" % exc)


def last_service_start():
    try:
        with open(os.path.join(DATA_DIR, SERVICE_START_FILE), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        ts = float((data or {}).get("ts") or 0)
        return ts if ts > 0 else None
    except (OSError, ValueError, TypeError):
        return None


def stopped_on_purpose():
    """آخر انتقال للحالة كان وقفة نظام مش موت مفاجئ.

    الوقفة المتعمدة (services.msc أو sc stop أو إلغاء التثبيت) بتمر على SCM،
    والخدمة بتكتب علامة وقفة قبل ما تقفل. لو آخر علامة هي الوقفة — يبقى مقصودة.
    """
    stop = last_service_stop()
    start = last_service_start()
    if not stop:
        return False
    return start is None or stop >= start


def service_watchdog():
    """v1.9.9: مهمة ويندوز كل 5 دقايق — تقوم الخدمة لو وقعت من غير وقفة نظام.

    v1.9.8 كانت بتسأل على مفتاح "running" مش موجود في service_status، فالشرط
    ما كانش بيوقفها أبدًا: كل 5 دقايق بتحاول sc start والخدمة شغالة، تاخد
    1056، وتكتبها «فشل». دلوقتي الحالة بتتقرا من state_code: شغالة أو في نص
    قيام/وقفة = مفيش محاولة ومفيش سطر. و1056 نفسها نجاح مش فشل، لأنها معناها
    إن حد قام الخدمة بين القراءة والمحاولة.
    """
    if os.name != "nt":
        return 0
    info = service_status()
    if not info.get("installed"):
        return 0
    if int(info.get("state_code") or 0) != SERVICE_STOPPED:
        return 0
    if stopped_on_purpose():
        return 0
    rc, detail = 1, ""
    try:
        proc = subprocess.run(["sc.exe", "start", SERVICE_NAME], capture_output=True, timeout=30)
        rc = proc.returncode
        detail = ((proc.stdout or b"") + (proc.stderr or b"")).decode("utf-8", "replace")[:200]
    except Exception as exc:
        detail = str(exc)
    if rc == ERROR_SERVICE_ALREADY_RUNNING:
        # الخدمة قامت بين ما قرينا حالتها وما حاولنا: مفيش سطر، ومفيش فشل.
        app_log("service", "watchdog: the service was already running (1056), nothing logged")
        return 0
    ok = rc == 0
    ar = (t("الخدمة كانت واقفة من غير وقفة نظام — المراقب شغّلها")
          if ok else t("المراقب حاول يشغّل الخدمة وفشل (كود %s): %s") % (rc, detail))
    en = ("the service was down without a system stop - the watchdog started it"
          if ok else "the watchdog tried to start the service and failed (code %s): %s" % (rc, detail))
    try:
        activity_append("act.service_watchdog", "", "ok" if ok else "failed", ar,
                        user=t("المراقب"), target=SERVICE_NAME, detail_en=en)
    except Exception as exc:
        app_log("service", "watchdog activity line failed: %s" % exc)
    app_log("service", "watchdog: %s" % (ar,))
    return 0 if ok else 1


def _schtasks(args, timeout=60):
    return subprocess.run(["schtasks.exe"] + args, capture_output=True, timeout=timeout)


def install_watchdog(data_dir=None):
    """v1.9.7: مهمة مجدولة كل 5 دقايق بتشغّل --service-watchdog كـSYSTEM.

    /TR بياخد فولدر البيانات بالكامل، لأن SYSTEM له %APPDATA% مختلف، ومن غيره
    المراقب هيقرا ملفات مش بتاعة المستخدم.
    """
    if os.name != "nt":
        return False, _lang_pick("المراقب شغال على ويندوز بس.", "The watchdog works on Windows only.")
    if not FROZEN:
        return False, _lang_pick("سجّل المراقب من نسخة الـexe مش من بايثون.",
                                 "Install the watchdog from the exe, not from Python.")
    exe = os.path.abspath(sys.executable)
    folder = data_dir or DATA_DIR
    action = '"%s" --service-watchdog --data-dir "%s"' % (exe, folder)
    try:
        proc = _schtasks(["/Create", "/F", "/TN", WATCHDOG_TASK, "/SC", "MINUTE", "/MO", "5",
                          "/RU", "SYSTEM", "/RL", "HIGHEST", "/TR", action])
    except Exception as exc:
        return False, str(exc)
    if proc.returncode != 0:
        detail = ((proc.stdout or b"") + (proc.stderr or b"")).decode("utf-8", "replace").strip()
        return False, detail[:300] or ("schtasks exit %s" % proc.returncode)
    app_log("service", "watchdog task installed: every 5 minutes as SYSTEM")
    return True, ""


def remove_watchdog():
    """بيشيل مهمة المراقب. مش موجودة = نجاح (إلغاء تثبيت نظيف)."""
    if os.name != "nt":
        return False, _lang_pick("المراقب شغال على ويندوز بس.", "The watchdog works on Windows only.")
    try:
        proc = _schtasks(["/Delete", "/F", "/TN", WATCHDOG_TASK])
    except Exception as exc:
        return False, str(exc)
    if proc.returncode == 0:
        app_log("service", "watchdog task removed")
        return True, ""
    detail = ((proc.stdout or b"") + (proc.stderr or b"")).decode("utf-8", "replace")
    if "cannot find" in detail.lower() or "not exist" in detail.lower() or proc.returncode == 1:
        return True, ""
    return False, detail.strip()[:300]


def watchdog_status():
    if os.name != "nt":
        return {"supported": False, "installed": False}
    try:
        proc = _schtasks(["/Query", "/TN", WATCHDOG_TASK])
    except Exception as exc:
        return {"supported": True, "installed": False, "detail": str(exc)}
    return {"supported": True, "installed": proc.returncode == 0}


def last_service_stop():
    try:
        with open(os.path.join(DATA_DIR, SERVICE_STOP_FILE), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        ts = float((data or {}).get("ts") or 0)
        return ts if ts > 0 else None
    except (OSError, ValueError, TypeError):
        return None


def restart_service_cli():
    """v1.9.2: عملية مساعدة بتوقف السيرفيس وتشغّله تاني — بيناديها الـexe نفسه
    بـ --restart-service، فمش محتاجة باورشيل ولا UAC (شغالة كـSYSTEM)."""
    if os.name != "nt":
        return 0
    time.sleep(2.0)

    def sc(action):
        try:
            return subprocess.run(["sc.exe", action, SERVICE_NAME], capture_output=True, timeout=30).returncode
        except Exception as exc:
            app_log("service", "sc %s failed: %s" % (action, exc))
            return 1

    def state():
        try:
            out = subprocess.run(["sc.exe", "query", SERVICE_NAME], capture_output=True, timeout=30)
            text = (out.stdout or b"").decode("utf-8", "replace")
            if "STOPPED" in text:
                return "stopped"
            if "RUNNING" in text:
                return "running"
        except Exception:
            pass
        return "unknown"

    sc("stop")
    for _ in range(60):
        if state() == "stopped":
            break
        time.sleep(0.5)
    time.sleep(0.8)
    sc("start")
    for _ in range(40):
        if state() == "running":
            break
        time.sleep(0.5)
    app_log("service", "restart helper finished (state %s)" % state())
    return 0


def request_service_restart():
    """v1.9.2: إعادة تشغيل السيرفيس من البادج.

    العملية اللي بتخدم الصفحة هي السيرفيس نفسه (SYSTEM)، فتقدر تتحكم في السيرفيس
    بتاعها من غير UAC. بنشغّل عملية مساعدة منفصلة تعمل stop ثم start بعد ثانيتين،
    والرد بيرجع فورًا — لأن العملية نفسها هتتوقف.
    """
    if os.name != "nt":
        return False, _lang_pick("إعادة التشغيل شغالة على ويندوز بس.", "Restart works on Windows only.")
    if not SERVICE_RUNTIME.get("running"):
        return False, _lang_pick("البرنامج مش شغال كسيرفيس، فمفيش سيرفيس يتعاد تشغيله من هنا.",
                                 "The app is not running as a service, so there is no service to restart from here.")
    # v1.9.2: العملية المساعدة هي نفس الـexe بـ --restart-service. الباورشيل كان
    # بيفشل جوه الخدمة (PATH مختلف في جلسة SYSTEM)، والـexe موجود ومجرّب.
    try:
        CREATE_NO_WINDOW = 0x08000000
        DETACHED_PROCESS = 0x00000008
        subprocess.Popen([sys.executable, "--restart-service", "--no-browser"],
                         creationflags=CREATE_NO_WINDOW | DETACHED_PROCESS, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as exc:
        app_log("service", "restart request failed: %s: %s" % (type(exc).__name__, exc))
        return False, _lang_pick("مقدرتش أطلب إعادة التشغيل.", "Could not request the restart.")
    app_log("service", "restart requested from the dashboard; a detached helper will stop and start the service")
    return True, ""


def _service_config(advapi32, ctypes, handle, binary_path, description):
    """بيظبط المسار والوصف وأوامر إعادة التشغيل على خدمة موجودة أو جديدة."""
    advapi32.ChangeServiceConfigW(handle, SERVICE_NO_CHANGE, SERVICE_AUTO_START,
                                  SERVICE_NO_CHANGE, binary_path, None, None, None, None, None,
                                  None)
    desc = description
    advapi32.ChangeServiceConfig2W(handle, SERVICE_CONFIG_DESCRIPTION,
                                   ctypes.byref(_ServiceDesc(ctypes, desc)))
    # SCM يعيد تشغيل الخدمة لو العملية ماتت — 3 محاولات كل 5 ثواني
    actions = (_SCAction(ctypes) * 3)()
    for index in range(3):
        actions[index].Type = SC_ACTION_RESTART
        actions[index].Delay = 5000
    failure = _FailureActions(ctypes, actions)
    advapi32.ChangeServiceConfig2W(handle, SERVICE_CONFIG_FAILURE_ACTIONS, ctypes.byref(failure))


def _ServiceDesc(ctypes, text):
    from ctypes import wintypes

    class SERVICE_DESCRIPTIONW(ctypes.Structure):
        _fields_ = [("lpDescription", wintypes.LPWSTR)]
    return SERVICE_DESCRIPTIONW(text)


def _SCAction(ctypes):
    from ctypes import wintypes

    class SC_ACTION(ctypes.Structure):
        _fields_ = [("Type", wintypes.DWORD), ("Delay", wintypes.DWORD)]
    return SC_ACTION


def _FailureActions(ctypes, actions):
    from ctypes import wintypes

    class SERVICE_FAILURE_ACTIONSW(ctypes.Structure):
        _fields_ = [("dwResetPeriod", wintypes.DWORD), ("lpRebootMsg", wintypes.LPWSTR),
                    ("lpCommand", wintypes.LPWSTR), ("cActions", wintypes.DWORD),
                    ("lpsaActions", ctypes.POINTER(type(actions[0])))]
    return SERVICE_FAILURE_ACTIONSW(86400, None, None, len(actions), actions)


def install_service(remove_task=True, port=None, start_now=True):
    """بيسجل خدمة ويندوز حقيقية (محتاج شل أدمن). بيرجّع (نجح، رسالة، تفاصيل)."""
    detail = {"service": SERVICE_NAME, "data_dir": DATA_DIR, "removed_task": False}
    if os.name != "nt":
        return False, _lang_pick("الخدمة شغالة على ويندوز بس.", "The service works on Windows only."), detail
    if not FROZEN:
        return False, _lang_pick("سطّب الخدمة من نسخة الـexe مش من بايثون.",
                                 "Install the service from the exe, not from Python."), detail
    port = int(port or os.environ.get("LANMON_PORT") or 8080)
    exe = os.path.abspath(sys.executable)
    binary = '"%s" --service --no-browser --port %d --data-dir "%s"' % (exe, port, DATA_DIR)
    detail.update({"exe": exe, "port": port, "binary": binary})
    notes = []
    if remove_task:
        try:
            if scheduled_task_status().get("installed"):
                ok_task, _task_msg = remove_scheduled_task()
                detail["removed_task"] = bool(ok_task)
                notes.append(_lang_pick(
                    "التاسك القديم اتشال، فالخدمة والتاسك مش هيشتغلوا مع بعض.",
                    "The old scheduled task was removed, so the service and the task never run side by side.")
                    if ok_task else
                    _lang_pick("التاسك القديم لسه موجود — شيله بـ --remove-task.",
                               "The old scheduled task is still there — remove it with --remove-task."))
        except Exception as exc:
            app_log("service", "removing the scheduled task failed: %s" % exc)
    try:
        (ctypes, wintypes, advapi32, SERVICE_STATUS, SERVICE_STATUS_PROCESS, _desc, _act,
         _fa, _table) = _advapi32()
    except Exception as exc:
        return False, str(exc), detail
    scm = advapi32.OpenSCManagerW(None, None, SC_MANAGER_ALL_ACCESS)
    if not scm:
        code = ctypes.get_last_error()
        hint = _lang_pick("محتاج تشغّل الأمر من شل أدمن (Run as administrator).",
                          "Run the command from an administrator shell.")
        return False, (_lang_pick("مش قادر أفتح مدير الخدمات: %s", "Could not open the service manager: %s")
                       % code) + "\n" + hint, detail
    try:
        handle = advapi32.CreateServiceW(scm, SERVICE_NAME, SERVICE_DISPLAY, SERVICE_ALL_ACCESS,
                                         SERVICE_WIN32_OWN_PROCESS, SERVICE_AUTO_START,
                                         SERVICE_ERROR_NORMAL, binary, None, None, None,
                                         "LocalSystem", None)
        # خدمة اتشالت للتو لسه الـSCM ماسك اسمها (marked for delete): بنستنى شوية
        # ونعيد المحاولة، وده اللي بيحصل في التحديث لما بنوقف الخدمة ونرجع نسجلها.
        tries = 0
        while not handle and ctypes.get_last_error() == ERROR_SERVICE_MARKED_FOR_DELETE and tries < 20:
            time.sleep(0.5)
            tries += 1
            handle = advapi32.CreateServiceW(scm, SERVICE_NAME, SERVICE_DISPLAY, SERVICE_ALL_ACCESS,
                                             SERVICE_WIN32_OWN_PROCESS, SERVICE_AUTO_START,
                                             SERVICE_ERROR_NORMAL, binary, None, None, None,
                                             "LocalSystem", None)
        created = bool(handle)
        if not handle:
            code = ctypes.get_last_error()
            if code == ERROR_ACCESS_DENIED:
                hint = _lang_pick("محتاج تشغّل الأمر من شل أدمن (Run as administrator).",
                                  "Run the command from an administrator shell.")
                return False, (_lang_pick("مش قادر أسجل الخدمة: صلاحيات مرفوضة.",
                                          "Could not create the service: access denied.") + "\n" + hint), detail
            if code not in (ERROR_SERVICE_EXISTS, ERROR_SERVICE_MARKED_FOR_DELETE):
                return False, _lang_pick("مش قادر أسجل الخدمة (كود %s).",
                                         "Could not create the service (code %s).") % code, detail
            handle = advapi32.OpenServiceW(scm, SERVICE_NAME, SERVICE_ALL_ACCESS)
            if not handle:
                return False, _lang_pick("الخدمة موجودة بس مش قادر أفتحها (كود %s).",
                                         "The service exists but could not be opened (code %s).") % \
                    ctypes.get_last_error(), detail
            detail["updated"] = True
        try:
            _service_config(advapi32, ctypes, handle, binary, SERVICE_DESCRIPTION % DATA_DIR)
            started = True
            if start_now:
                if not advapi32.StartServiceW(handle, 0, None):
                    code = ctypes.get_last_error()
                    started = code == ERROR_SERVICE_ALREADY_RUNNING
                    if not started:
                        notes.append(_lang_pick("الخدمة اتسجلت بس ما اشتغلتش (كود %s).",
                                                "The service is registered but did not start (code %s).") % code)
            detail["started"] = started
        finally:
            advapi32.CloseServiceHandle(handle)
    finally:
        advapi32.CloseServiceHandle(scm)
    # v1.9.7: مهمة المراقب بتتسجل من هنا، جوه نفس التصريح — المُثبِّت مش محتاج
    # نداء رفع صلاحيات زيادة، وفشلها مايفشّلش تسجيل الخدمة.
    try:
        wd_ok, wd_msg = install_watchdog(DATA_DIR)
        detail["watchdog"] = bool(wd_ok)
        if not wd_ok:
            notes.append(_lang_pick("مهمة المراقب مااتسجلتش: %s", "The watchdog task was not installed: %s")
                         % (str(wd_msg or "")[:120] or "?"))
    except Exception as exc:
        detail["watchdog"] = False
        app_log("service", "watchdog install failed: %s" % exc)
    app_log("service", "service %s %s -> %s (data %s, port %s)" % (
        "updated" if detail.get("updated") else "installed", SERVICE_NAME, exe, DATA_DIR, port))
    message = _lang_pick(
        "الخدمة اتسجلت وبتقوم مع الويندوز من غير ما حد يعمل دخول.",
        "The service is registered and starts at boot with nobody logged in.")
    if created:
        message += " " + _lang_pick("هتلاقيها في services.msc باسم %s.", "You will see it in services.msc as %s.") % SERVICE_NAME
    return True, " ".join([message] + notes), detail


def remove_service(stop_first=True):
    """بيوقف الخدمة ويشيلها من الـSCM (محتاج شل أدمن). البيانات في فولدرها مش بتتلمس."""
    detail = {"service": SERVICE_NAME, "data_dir": DATA_DIR}
    # v1.9.7: المراقب الأول، وإلا هيلاقي الخدمة واقفة ويقومها في نص الإزالة
    try:
        wd_ok, wd_msg = remove_watchdog()
        detail["watchdog_removed"] = bool(wd_ok)
        if not wd_ok:
            app_log("service", "watchdog removal failed: %s" % wd_msg)
    except Exception as exc:
        app_log("service", "watchdog removal failed: %s" % exc)
    if os.name != "nt":
        return False, _lang_pick("الخدمة شغالة على ويندوز بس.", "The service works on Windows only."), detail
    try:
        (ctypes, wintypes, advapi32, SERVICE_STATUS, SERVICE_STATUS_PROCESS, _desc, _act,
         _fa, _table) = _advapi32()
    except Exception as exc:
        return False, str(exc), detail
    scm = advapi32.OpenSCManagerW(None, None, SC_MANAGER_ALL_ACCESS)
    if not scm:
        hint = _lang_pick("محتاج تشغّل الأمر من شل أدمن (Run as administrator).",
                          "Run the command from an administrator shell.")
        return False, (_lang_pick("مش قادر أفتح مدير الخدمات: %s", "Could not open the service manager: %s")
                       % ctypes.get_last_error()) + "\n" + hint, detail
    try:
        handle = advapi32.OpenServiceW(scm, SERVICE_NAME, SERVICE_STOP | SERVICE_QUERY_STATUS | SERVICE_DELETE)
        if not handle:
            code = ctypes.get_last_error()
            if code == ERROR_SERVICE_DOES_NOT_EXIST:
                return True, _lang_pick("الخدمة مش مسجلة أصلًا.", "The service is not installed."), detail
            return False, _lang_pick("مش قادر أفتح الخدمة (كود %s).",
                                     "Could not open the service (code %s).") % code, detail
        try:
            if stop_first:
                status = SERVICE_STATUS()
                if advapi32.ControlService(handle, SERVICE_CONTROL_STOP, ctypes.byref(status)):
                    for _ in range(60):
                        info = SERVICE_STATUS_PROCESS()
                        needed = wintypes.DWORD(0)
                        if not advapi32.QueryServiceStatusEx(handle, 0, ctypes.byref(info),
                                                             ctypes.sizeof(info), ctypes.byref(needed)):
                            break
                        if int(info.dwCurrentState) == SERVICE_STOPPED:
                            break
                        time.sleep(0.5)
            if not advapi32.DeleteService(handle):
                code = ctypes.get_last_error()
                if code != ERROR_SERVICE_MARKED_FOR_DELETE:
                    return False, _lang_pick("مش قادر أشيل الخدمة (كود %s).",
                                             "Could not delete the service (code %s).") % code, detail
        finally:
            advapi32.CloseServiceHandle(handle)
    finally:
        advapi32.CloseServiceHandle(scm)
    app_log("service", "service removed: %s (data folder left alone: %s)" % (SERVICE_NAME, DATA_DIR))
    return True, _lang_pick("الخدمة اتشالت. فولدر البيانات %s زي ما هو.",
                            "The service is removed. The data folder %s is untouched.") % DATA_DIR, detail


def run_as_service(serve_func, host="0.0.0.0", port=8080, ready_timeout=90.0):
    """الجزء اللي بيتكلم مع SCM: تسجيل الهاندلر، تشغيل السيرفر، والإبلاغ بالحالة."""
    if os.name != "nt":
        safe_print(_lang_pick("الخدمة شغالة على ويندوز بس.", "The service works on Windows only."))
        return 1
    ctypes, wintypes, advapi32, SERVICE_STATUS, SERVICE_STATUS_PROCESS, _desc, _act, _fa, \
        SERVICE_TABLE_ENTRYW = _advapi32()

    state = {"handle": None, "thread": None, "exit": 0}

    def report(current, accepted=SERVICE_ACCEPT_STOP | SERVICE_ACCEPT_SHUTDOWN, hint=0, checkpoint=0):
        status = SERVICE_STATUS(SERVICE_WIN32_OWN_PROCESS, current, accepted, 0, 0, checkpoint, hint)
        if state["handle"]:
            advapi32.SetServiceStatus(state["handle"], ctypes.byref(status))

    def on_control(control, event_type, data, context):
        if control in (SERVICE_CONTROL_STOP, SERVICE_CONTROL_SHUTDOWN):
            report(SERVICE_STOP_PENDING, 0, 20000, 1)
            app_log("service", "SCM asked the service to stop")
            _record_service_stop("shutdown" if control == SERVICE_CONTROL_SHUTDOWN else "stop")
            request_shutdown()
        return 0

    handler = ctypes.WINFUNCTYPE(wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                                 ctypes.c_void_p, ctypes.c_void_p)(on_control)
    main_func = ctypes.WINFUNCTYPE(None, wintypes.DWORD, ctypes.POINTER(wintypes.LPWSTR))

    def service_main(argc, argv):
        state["handle"] = advapi32.RegisterServiceCtrlHandlerExW(
            SERVICE_NAME, ctypes.cast(handler, ctypes.c_void_p), None)
        # v1.9.7: علامة البدء — المراقب بيقارنها بعلامة الوقفة
        _record_service_start()
        if not state["handle"]:
            return
        report(SERVICE_START_PENDING, 0, 20000, 1)
        worker = threading.Thread(target=lambda: state.update({"exit": serve_func()}), daemon=True,
                                  name="lanmonitoring-service")
        state["thread"] = worker
        worker.start()
        # بنقول RUNNING لما الداشبورد يبقى بيرد فعلًا، مش قبل كده
        deadline = time.time() + ready_timeout
        while time.time() < deadline:
            if not worker.is_alive():
                break
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=1.0):
                    break
            except OSError:
                time.sleep(0.4)
        if worker.is_alive():
            report(SERVICE_RUNNING)
            app_log("service", "service running on port %s (data %s)" % (port, DATA_DIR))
        worker.join()
        report(SERVICE_STOPPED)
        app_log("service", "service stopped (exit %s)" % state.get("exit"))

    service_main_cb = main_func(service_main)
    table = (SERVICE_TABLE_ENTRYW * 2)()
    table[0].lpServiceName = SERVICE_NAME
    table[0].lpServiceProc = ctypes.cast(service_main_cb, ctypes.c_void_p)
    table[1].lpServiceName = None
    table[1].lpServiceProc = None
    ok = advapi32.StartServiceCtrlDispatcherW(ctypes.byref(table))
    if not ok:
        code = ctypes.get_last_error()
        if code == 1063:
            safe_print(_lang_pick(
                "الأمر ده بيتشغل من مدير الخدمات (services.msc) مش من الشل. "
                "سجّل الخدمة بـ --install-service.",
                "This command is started by the service manager (services.msc), not from a shell. "
                "Install the service with --install-service."))
            return 0
        safe_print(_lang_pick("مدير الخدمات ما قبلش الاتصال (كود %s).",
                              "The service manager did not accept the connection (code %s).") % code)
        return 1
    return 0


# --------------------------------------------------------------------------
# نسخة احتياطية (تصدير / استيراد)
# --------------------------------------------------------------------------
BACKUP_DATA_FORMAT = "lanmonitoring-backup-data"
BACKUP_TG_KEYS = ("tg_enabled", "tg_token", "tg_chat")
BACKUP_SNMP_KEYS = ("snmp_enabled", "snmp_host", "snmp_community", "snmp_port", "snmp_interval")
# v1.6.6: رسائل syslog وحد الأخطاء بتابع نفس إعداد Sophos، بس مش شرط وجودها في
# ملف قديم، عشان النسخ اللي اتعملت قبل 1.6.6 تفضل تتدخل عادي
BACKUP_SNMP_EXTRA_KEYS = ("syslog_enabled", "syslog_port", "wan_err_pct")
BACKUP_MAX_HOSTS = 5000
_BACKUP_PENDING = {}
IMPORT_PENDING = {"on": False}


def _lang_pick(ar, en):
    return en if get_lang() == "en" else ar


def _import_crypto():
    try:
        import backup_crypto
        return backup_crypto
    except Exception:
        return None


def backup_build(include_telegram, include_snmp):
    """بيجمّع بيانات النسخة من الذاكرة (نفس اللي بيتكتب في الملفات)."""
    with STORE.lock:
        settings = json.loads(json.dumps(STORE.settings))
        wan = json.loads(json.dumps(STORE.wan))
        data = {
            "hosts": json.loads(json.dumps(STORE.hosts)),
            "settings": settings,
            # v1.8.7: أسماء الجيت وي وسجل القراءات كمان، عشان التفريغ ما يضيّعش
            # حاجة مالهاش نسخة (التقارير بتتبني من القراءات).
            "wan": {"lines": wan.get("lines") or [], "events": wan.get("events") or [],
                    "sophos": wan.get("sophos") or {}},
            "history": json.loads(json.dumps(STORE.history or {})),
            "rollup": json.loads(json.dumps(STORE.rollup or {})),
            "incidents": json.loads(json.dumps(STORE.incidents)),
            # v1.8.0: الحسابات بقت في users.json، فمن غيرها النسخة بترجع البرنامج
            # من غير أي حساب. الباسورد نفسه لسه مشفّر جوه الحساب.
            "users": json.loads(json.dumps(STORE.users)),
        }
    # v1.7.3: باسورد النسخة التلقائية مبيتكتبش جوه أي نسخة — ملف مبيشيلش مفتاحه
    settings.pop("auto_backup_password", None)
    if not include_telegram:
        for key in BACKUP_TG_KEYS:
            settings.pop(key, None)
    if not include_snmp:
        for key in BACKUP_SNMP_KEYS + BACKUP_SNMP_EXTRA_KEYS:
            settings.pop(key, None)
    return {"format": BACKUP_DATA_FORMAT, "format_version": 1, "app": "Lan Monitoring",
            "app_version": APP_VERSION,
            "created_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "included": {"telegram": bool(include_telegram), "snmp": bool(include_snmp)},
            "data": data}


def _backup_min_password():
    mod = _import_crypto()
    return int(getattr(mod, "MIN_PASSWORD_LEN", 8)) if mod else 8


def backup_export(include_telegram, include_snmp, protect, password, password2):
    """بيرجّع (bytes, filename, ملخص) أو يرمي ValueError برسالة مفهومة."""
    mod = _import_crypto()
    encrypt = bool(protect)
    if encrypt:
        if mod is None:
            raise ValueError(_lang_pick("التشفير مش متاح في النسخة دي.", "Encryption is not available in this build."))
        if password != password2:
            raise ValueError(_lang_pick("الباسوردين مش زي بعض.", "The two passwords do not match."))
        if len(password) < mod.MIN_PASSWORD_LEN:
            raise ValueError(_lang_pick("باسورد النسخة لازم يكون %d حروف على الأقل." % mod.MIN_PASSWORD_LEN,
                                        "The backup password must be at least %d characters." % mod.MIN_PASSWORD_LEN))
    payload = backup_build(include_telegram, include_snmp)
    if encrypt:
        blob = mod.seal(payload, password, APP_VERSION)
    else:
        blob = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    name = backup_export_name(encrypt)
    return blob, name, {"encrypted": bool(encrypt), "telegram": bool(include_telegram), "snmp": bool(include_snmp),
                        "hosts": len(payload["data"]["hosts"]), "lines": len(payload["data"]["wan"]["lines"]),
                        "incidents": len(payload["data"]["incidents"])}


BACKUP_NAME_BAD_CHARS = '\\/:*?"<>|'


def backup_name_company():
    """اسم الشركة من الإعدادات، جاهز لاسم ملف على ويندوز.

    بنشيل الحروف اللي ويندوز ما بيقبلهاش في اسم ملف والمحارف التحكم، وبنلخّص
    المسافات، وبنشيل النقط والمسافات من آخر الاسم. لو الإعداد فاضي بيرجع ""
    عشان الاسم ما يطلعش بشرطتين ورا بعض.
    """
    try:
        raw = (STORE.settings or {}).get("brand_name") if STORE else ""
    except Exception:
        raw = ""
    text = _clean_brand_name(raw)
    cleaned = "".join(ch for ch in text if ch not in BACKUP_NAME_BAD_CHARS and ord(ch) >= 32)
    return " ".join(cleaned.split()).strip(" .")[:60].strip(" .")


def backup_export_name(encrypt, company=None):
    """LanMonitoring-<الشركة>-backup-<التاريخ>-v<الإصدار>-<PLAIN|ENC>.json

    اسم الشركة بيتشال بالكامل لو الإعداد فاضي، مش بيتساب شرطة زيادة.
    """
    if company is None:
        company = backup_name_company()
    segment = (company + "-") if company else ""
    return "LanMonitoring-%sbackup-%s-v%s-%s.json" % (
        segment, datetime.date.today().isoformat(), APP_VERSION, "ENC" if encrypt else "PLAIN")


def run_auto_backup(store=None, folder=None, keep=None, secrets=None, snmp=None, now_dt=None):
    """نسخة أسبوعية في الفولدر اللي اختاره — نفس اسم ملف التصدير اليدوي.

    بيمسح بس الملفات اللي هو نفسه كتبها في نفس الفولدر (الأسماء محفوظة في
    autobackup.json)، فأي ملف تاني في الفولدر مش بيتلمس.
    """
    store = store if store is not None else STORE
    if store is None:
        return False, None, "no store"
    with store.lock:
        settings = dict(store.settings or {})
    folder = str(folder if folder is not None else (settings.get("auto_backup_dir") or "")).strip()
    try:
        keep = int(keep if keep is not None else (settings.get("auto_backup_keep") or 8))
    except (TypeError, ValueError):
        keep = 8
    keep = max(1, min(60, keep))
    if secrets is None:
        secrets = bool(settings.get("auto_backup_secrets", False))
    if snmp is None:
        snmp = bool(settings.get("auto_backup_snmp", False))
    if not folder:
        return False, None, t("اختار فولدر النسخة الأول")
    try:
        os.makedirs(folder, exist_ok=True)
    except Exception as exc:
        return False, None, t("مش قادر أفتح فولدر النسخة %s: %s") % (folder, exc)
    # v1.7.3: لو فيه باسورد للنسخة التلقائية، الملف بيتشفر بيه. ولو الباسورد
    # موجود ومش صالح، الدورة بتفشل وبتقول السبب — مفيش كتابة نسخة مكشوفة بدلًا منه.
    auto_password = str(settings.get("auto_backup_password") or "")
    if auto_password:
        if len(auto_password) < _backup_min_password():
            return False, None, t("باسورد النسخة التلقائية أقل من 8 حروف، والنسخة ماتكتبتش")
        if _import_crypto() is None:
            return False, None, t("التشفير مش متاح في النسخة دي، والنسخة ماتكتبتش")
    try:
        blob, name, _summary = backup_export(bool(secrets), bool(snmp), bool(auto_password),
                                             auto_password, auto_password)
    except ValueError as exc:
        return False, None, str(exc)
    path = os.path.join(folder, name)
    tmp = path + ".part"
    try:
        with open(tmp, "wb") as handle:
            handle.write(blob)
        os.replace(tmp, path)
    except Exception as exc:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        return False, None, t("مش قادر أكتب النسخة في %s: %s") % (folder, exc)

    with store.lock:
        state = dict(store.autobackup or {})
        if str(state.get("dir") or "") != folder:
            # فولدر جديد: بنبدأ قائمة جديدة، ومش بنمسح أي حاجة في الفولدر الجديد
            state["created"] = []
        created = [item for item in (state.get("created") or []) if isinstance(item, str)]
        if name not in created:
            created.append(name)
        removed = []
        while len(created) > keep:
            old = created.pop(0)
            try:
                old_path = os.path.join(folder, old)
                if os.path.isfile(old_path):
                    os.remove(old_path)
                    removed.append(old)
            except Exception as exc:
                app_log("backup", t("مش قادر أمسح نسخة قديمة %s: %s") % (old, exc))
        state.update({
            "dir": folder,
            "created": created,
            "keep": keep,
            "last_run": (now_dt or datetime.datetime.now()).date().isoformat(),
            "last_name": name,
            "last_path": path,
            "last_ok": True,
            "last_error": None,
            "attempts": 0,
            "attempt_date": (now_dt or datetime.datetime.now()).date().isoformat(),
            "last_attempt_at": now_ts(),
        })
        store.autobackup = state
        store.save_autobackup()
    app_log("backup", "weekly backup: %s (%d kept)" % (name, len(created)))
    return True, name, {"path": path, "kept": len(created), "removed": removed, "bytes": len(blob)}


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def backup_check_payload(obj):
    """تحقق صارم من المحتوى. بيرمي ValueError برسالة، أو بيرجّع (clean, summary)."""
    bad = lambda ar, en: ValueError(_lang_pick(ar, en))
    if not isinstance(obj, dict) or obj.get("format") != BACKUP_DATA_FORMAT:
        raise bad("الملف ده مش نسخة احتياطية من Lan Monitoring.", "This file is not a Lan Monitoring backup.")
    if obj.get("format_version") != 1:
        raise bad("النسخة دي من إصدار أحدث أو مش مدعومة.", "This backup comes from a newer or unsupported version.")
    data = obj.get("data")
    inc = obj.get("included")
    if not isinstance(data, dict) or not isinstance(inc, dict) \
            or not set(data) <= {"hosts", "settings", "wan", "incidents", "users",
                                 "history", "rollup"} \
            or not {"hosts", "settings", "wan", "incidents"} <= set(data) \
            or not all(isinstance(inc.get(k), bool) for k in ("telegram", "snmp")):
        raise bad("بنية الملف غلط أو ناقصة.", "The file structure is wrong or incomplete.")
    # v1.8.0: نسخة من 1.8.0 أو أحدث فيها الحسابات. النسخ الأقدم مفيش فيها users،
    # وساعتها الحسابات الحالية بتفضل زي ما هي.
    users = data.get("users")
    clean_users = None
    if users is not None:
        if not isinstance(users, list) or len(users) > 50:
            raise bad("قائمة الحسابات في الملف مش صحيحة.", "The account list in the file is not valid.")
        # نسخة من تركيب لسه ماتعملش فيه باسورد: مفيش حسابات، والحسابات الحالية بتفضل
        clean_users = [] if users else None
    if clean_users is not None:
        for u in users:
            if not (isinstance(u, dict) and isinstance(u.get("id"), str) and u["id"]
                    and isinstance(u.get("username"), str) and u["username"].strip()
                    and isinstance(u.get("hash"), dict) and u["hash"].get("hash") and u["hash"].get("salt")
                    and isinstance(u.get("perms"), dict)):
                raise bad("فيه حساب في الملف بياناته مش صحيحة.", "An account in the file has invalid data.")
            clean_users.append({
                "id": u["id"][:40], "username": u["username"].strip()[:60],
                "name": str(u.get("name") or u["username"])[:60],
                "hash": {"algo": str(u["hash"].get("algo") or "pbkdf2_sha256"),
                         "salt": str(u["hash"]["salt"]), "hash": str(u["hash"]["hash"]),
                         "rounds": int(u["hash"].get("rounds") or PBKDF2_ROUNDS)},
                "perms": _clean_perms(u["perms"]),
                "disabled": bool(u.get("disabled")),
                "last_login": u.get("last_login") if isinstance(u.get("last_login"), dict) else None,
                "created": u.get("created") or now_ts(), "updated": u.get("updated") or now_ts(),
            })
        if not any((not u["disabled"]) and perm_allows(u, "settings", "users.manage", True) for u in clean_users):
            raise bad("الملف مفيهوش حساب شغال عنده صلاحية إدارة المستخدمين.",
                      "The file has no enabled account with the user management right.")
    for extra in ("history", "rollup"):
        # v1.8.7: سجل القراءات والتلخيص بيسافروا في النسخة (اختياريين للنسخ القديمة).
        if data.get(extra) is not None and not isinstance(data.get(extra), dict):
            raise bad("سجل القراءات في الملف مش صحيح.", "The readings log in the file is not valid.")
    hosts, settings, wan, incidents = data["hosts"], data["settings"], data["wan"], data["incidents"]
    if not isinstance(hosts, list) or len(hosts) > BACKUP_MAX_HOSTS:
        raise bad("قائمة الأجهزة مش صحيحة.", "The device list is not valid.")
    for h in hosts:
        if not (isinstance(h, dict) and isinstance(h.get("name"), str) and isinstance(h.get("target"), str)
                and h["name"].strip() and h["target"].strip() and len(h["name"]) < 300 and len(h["target"]) < 600
                and isinstance(h.get("id", ""), str)):
            raise bad("فيه جهاز في الملف بياناته مش صحيحة.", "A device in the file has invalid data.")
    if not isinstance(settings, dict):
        raise bad("الإعدادات في الملف مش صحيحة.", "The settings in the file are not valid.")
    clean_settings = {}
    for key, value in settings.items():
        if key == "auth":
            if not isinstance(value, dict) or not all(isinstance(k, str) and isinstance(v, (str, int, float)) for k, v in value.items()):
                raise bad("بيانات الباسورد في الملف مش صحيحة.", "The dashboard password data in the file is not valid.")
            clean_settings[key] = value
            continue
        if key == "brand_logo":
            # اللوجو بيسافر جوه الإعدادات كـdata URL، وبحد أقصى معروف
            if not isinstance(value, str) or len(value) > (BRAND_LOGO_MAX_BYTES * 4 // 3) + 200:
                raise bad("اللوجو في الملف كبير أو مش صحيح.", "The logo in the file is too large or not valid.")
            clean_settings[key] = _clean_brand_logo(value)
            continue
        if key not in DEFAULT_SETTINGS:
            continue   # مفتاح مش معروف: بنتجاهله
        default = DEFAULT_SETTINGS[key]
        ok = (isinstance(value, bool) if isinstance(default, bool)
              else _is_num(value) if _is_num(default)
              else isinstance(value, str) if isinstance(default, str) else False)
        if not ok:
            raise bad("قيمة الإعداد «%s» في الملف مش صحيحة." % key, "The value of setting '%s' in the file is not valid." % key)
        clean_settings[key] = value
    for flag, keys in (("telegram", BACKUP_TG_KEYS), ("snmp", BACKUP_SNMP_KEYS)):
        present = [k for k in keys if k in clean_settings]
        if inc[flag] and len(present) != len(keys):
            raise bad("الملف بيقول إنه فيه إعدادات %s بس ناقصة." % flag, "The file says it includes %s settings but they are incomplete." % flag)
        if not inc[flag]:
            for k in present:
                clean_settings.pop(k, None)
            if flag == "snmp":
                for k in BACKUP_SNMP_EXTRA_KEYS:
                    clean_settings.pop(k, None)
    if not isinstance(wan, dict) or not isinstance(wan.get("lines"), list) or not isinstance(wan.get("events"), list) \
            or not all(isinstance(x, dict) and isinstance(x.get("id"), str) and x["id"] for x in wan["lines"]) \
            or not all(isinstance(x, dict) for x in wan["events"]):
        raise bad("خطوط الإنترنت في الملف مش صحيحة.", "The internet lines in the file are not valid.")
    if not isinstance(incidents, list) or len(incidents) > INCIDENT_CAP * 4 \
            or not all(isinstance(x, dict) and "host_id" in x and _is_num(x.get("started_at")) and x["started_at"] > 0 for x in incidents):
        raise bad("سجل الانقطاعات في الملف مش صحيح.", "The incident log in the file is not valid.")
    clean = {"hosts": hosts, "settings": clean_settings, "wan": {"lines": wan["lines"], "events": wan["events"]},
             "incidents": incidents, "users": clean_users,
             "history": data.get("history"), "rollup": data.get("rollup"),
             "included": {"telegram": inc["telegram"], "snmp": inc["snmp"]}}
    with STORE.lock:
        cur = {"hosts": len(STORE.hosts), "lines": len(STORE.wan.get("lines") or []), "incidents": len(STORE.incidents)}
    summary = {
        "created_at": obj.get("created_at"), "app_version": obj.get("app_version"),
        "hosts": len(hosts), "lines": len(wan["lines"]), "incidents": len(incidents),
        "current": cur,
        # v1.8.0: الباسورد بقى حسابات، والنسخة بتشيلها
        "password_included": bool(clean_users),
        "telegram_included": inc["telegram"], "snmp_included": inc["snmp"],
    }
    return clean, summary


def backup_validate(file_bytes, password):
    """بيفك التشفير (لو موجود) ويتحقق، من غير ما يكتب أي حاجة. بيرجّع (token, summary)."""
    mod = _import_crypto()
    obj = None
    try:
        probe = json.loads(file_bytes.decode("utf-8"))
    except Exception:
        probe = None
    if not isinstance(probe, dict):
        raise ValueError(_lang_pick("الملف ده مش نسخة احتياطية من Lan Monitoring.", "This file is not a Lan Monitoring backup."))
    encrypted = probe.get("format") == (mod.FORMAT if mod else "lanmonitoring-backup-encrypted")
    if encrypted:
        if mod is None:
            raise ValueError(_lang_pick("التشفير مش متاح في النسخة دي.", "Encryption is not available in this build."))
        if not password:
            raise ValueError(_lang_pick("الملف محمي بباسورد. اكتب الباسورد.", "This file is password protected. Enter the password."))
        try:
            obj = mod.open_sealed(file_bytes, password)
        except mod.BackupError as exc:
            if str(exc) == "password":
                raise ValueError(_lang_pick("الباسورد غلط أو الملف اتعدّل. محدش اتكتب.", "Wrong password, or the file was modified. Nothing was changed."))
            raise ValueError(_lang_pick("الملف ده مش نسخة احتياطية من Lan Monitoring.", "This file is not a Lan Monitoring backup."))
    else:
        obj = probe
    clean, summary = backup_check_payload(obj)
    summary["encrypted"] = bool(encrypted)
    token = secrets.token_urlsafe(18)
    _BACKUP_PENDING.clear()
    _BACKUP_PENDING[token] = {"clean": clean, "summary": summary, "expires": time.time() + 600}
    return token, summary


def backup_import(token):
    """بيكتب البيانات المتحقق منها بعد ما يعمل نسخة من الحالية. بيرجّع ملخص."""
    item = _BACKUP_PENDING.get(token or "")
    if not item or item["expires"] < time.time():
        raise ValueError(_lang_pick("انتهت صلاحية التأكيد. اختار الملف تاني.", "The confirmation expired. Choose the file again."))
    clean = item["clean"]
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_dir = os.path.join(DATA_DIR, "backups", "before-import-" + stamp)
    with STORE.lock:
        os.makedirs(backup_dir, exist_ok=True)
        for path in (STORE.hosts_path, STORE.settings_path, STORE.wan_path, STORE.incidents_path,
                     STORE.users_path, STORE.history_path, STORE.rollup_path):
            if os.path.exists(path):
                shutil.copy2(path, os.path.join(backup_dir, os.path.basename(path)))
        new_settings = dict(STORE.settings)
        new_settings.update(clean["settings"])
        paths = {"hosts": STORE.hosts_path, "settings": STORE.settings_path, "wan": STORE.wan_path,
                 "incidents": STORE.incidents_path}
        if clean.get("history") is not None:
            paths["history"] = STORE.history_path
        if clean.get("rollup") is not None:
            paths["rollup"] = STORE.rollup_path
        if clean.get("users"):
            paths["users"] = STORE.users_path
            STORE.users = [dict(u) for u in clean["users"]]
        atomic_write_json(paths["hosts"], clean["hosts"])
        atomic_write_json(paths["settings"], new_settings)
        atomic_write_json(paths["wan"], clean["wan"])
        atomic_write_json(paths["incidents"], {"version": 1, "incidents": clean["incidents"]})
        if clean.get("history") is not None:
            atomic_write_json(STORE.history_path, {"version": 2, "hosts": clean["history"]})
        if clean.get("rollup") is not None:
            atomic_write_json(STORE.rollup_path, {"version": 2, "hosts": clean["rollup"]})
        if clean.get("users"):
            atomic_write_json(STORE.users_path, {"version": 1, "users": STORE.users})
        IMPORT_PENDING["on"] = True      # لحد إعادة التشغيل: الأداة متكتبش فوق البيانات المستوردة
        IMPORT_PENDING["paths"] = [os.path.abspath(p) for p in paths.values()]
    _BACKUP_PENDING.clear()
    return {"ok": True, "restart_required": True, "backup_dir": backup_dir, "summary": item["summary"]}



# --------------------------------------------------------------------------
# v1.7.2: استرجاع إعدادات المصنع (مسح كامل) — النسخة الاحتياطية اختيارية
# --------------------------------------------------------------------------
FACTORY_WORD = "RESTORE"


def factory_backup_write():
    """نسخة احتياطية كاملة قبل المسح: البيانات في JSON، والنشاط والسجلات في zip."""
    blob, _name, info = backup_export(True, True, False, "", "")
    folder = os.path.join(DATA_DIR, "backups")
    os.makedirs(folder, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = os.path.join(folder, "LanMonitoring-before-factory-reset-%s.json" % stamp)
    # نسختين في نفس الثانية لازم يكونوا ملفين، مش نسخة واحدة فوق التانية
    spare = 2
    while os.path.exists(path):
        path = os.path.join(folder, "LanMonitoring-before-factory-reset-%s-%d.json" % (stamp, spare))
        spare += 1
    # v1.8.7: سجل القراءات بيكبّر النسخة، فبنضغطها لو عدّت حد معيّن
    if len(blob) > 2 * 1024 * 1024:
        try:
            packed = zlib.compress(blob, 6)
            if len(packed) < len(blob):
                path = path[:-5] + ".json.gz"
                blob = packed
        except Exception:
            pass
    with open(path, "wb") as handle:
        handle.write(blob)
    # v1.8.6: «السجلات» بتمسح سجل النشاط وسجل البرنامج، فلازم يكونوا في النسخة
    files_zip = ""
    try:
        items = _archive_log_sources(STORE) if STORE is not None else []
        for extra in (ACTIVITY_PATH, ACTIVITY_PATH + ".1"):
            if os.path.isfile(extra):
                items.append((extra, os.path.basename(extra)))
        if items:
            files_zip = path.replace(".json", "-files.zip")
            with zipfile.ZipFile(files_zip, "w", zipfile.ZIP_DEFLATED) as zf:
                for item_path, arcname in items:
                    try:
                        zf.write(item_path, arcname)
                    except OSError:
                        continue
    except Exception as exc:
        app_log("reset", "the logs and activity backup failed, nothing was deleted: %s" % exc)
        raise
    app_log("reset", "pre-reset backup written: %s%s (%d hosts, %d lines)" % (
        path, (" + " + files_zip) if files_zip else "", info.get("hosts", 0), info.get("lines", 0)))
    return path


# v1.8.7: خمسة بنود للبيانات، وستة اختيارية للإعدادات، كل واحد لوحده.
# الباسورد والحسابات (users.json) بره التفريغ خالص.
# v1.9.7: كل حاجة البرنامج بيحفظها بقت بند لوحده — بيانات، سجلات، إعدادات،
# حسابات، وشهادة. الباسورد والجلسات وتَسجيل الخدمة بره التفريغ (مش بيانات).
FACTORY_SCOPES = ("devices", "lines", "lan",
                  "incidents", "line_events", "readings", "activity", "applog",
                  "monitoring", "netcheck",
                  "alerts", "telegram", "syslog",
                  "snmp",
                  "appearance", "branding",
                  "autobackup",
                  "users", "tls")
FACTORY_ITEMS = FACTORY_SCOPES
SETTINGS_SCOPES = ("monitoring", "alerts", "telegram", "syslog", "snmp", "netcheck",
                   "appearance", "branding", "autobackup", "lan")


def _settings_group_keys():
    """مفاتيح الإعدادات مقسومة على بنود التفريغ، من DEFAULT_SETTINGS نفسه.

    v1.9.7: كل مفتاح في DEFAULT_SETTINGS لازم يقع في بند واحد بالظبط، وإلا
    التفريغ بيسيب إعداد وراه من غير ما حد ياخد باله.
    """
    groups = {name: [] for name in SETTINGS_SCOPES}
    exact = {
        "interval": "monitoring", "slow_ms": "monitoring", "alerts": "monitoring",
        "incident_fails": "monitoring",
        "alert_repeat": "alerts", "alert_repeat_min": "alerts",
        "digest_enabled": "alerts", "digest_time": "alerts",
        "theme": "appearance", "lang": "appearance", "card_size": "appearance",
        "nav_collapsed": "appearance",
        "brand_name": "branding", "brand_logo": "branding", "user_name": "branding",
        "allow_lan": "lan", "wan_err_pct": "snmp",
    }
    prefixes = (("snmp_", "snmp"), ("syslog_", "syslog"), ("traffic_", "syslog"),
                ("tg_", "telegram"),
                ("net_check_", "netcheck"), ("net_ping_", "netcheck"),
                ("auto_backup", "autobackup"))
    for key in DEFAULT_SETTINGS:
        name = exact.get(key)
        if not name:
            for prefix, group in prefixes:
                if key.startswith(prefix):
                    name = group
                    break
        if not name:
            continue          # مفتاح جديد مالوش بند: ما بيتفرغش، وبيبان في اختبار الإصدار
        groups[name].append(key)
    return groups


SETTINGS_GROUP_KEYS = _settings_group_keys()


def factory_items_wanted(items):
    """بيقبل أسماء البنود أو أسماء الأقسام القديمة ويرجّع بنود صحيحة وبس."""
    seen = []
    for name in items or []:
        if name in FACTORY_ITEMS and name not in seen:
            seen.append(name)
    return seen


def factory_reset(scopes, confirm="", take_backup=True, keep_user=""):
    """v1.7.2: بيمسح الاختيارات اللي المستخدم علّمها بس.

    الكلمة المكتوبة بالإيد (RESTORE) مطلوبة لما تكون كل الاختيارات متعلّمة —
    يعني «مسح كل الداتا». المسح الجزئي بيتأكد عادي من غير كتابة.
    النسخة الاحتياطية بتتعرض مش بتتفرض: لو رفضها المستخدم العملية بتكمل، ولو
    طلبها وفشلت مفيش حاجة بتتمسح.
    """
    # v1.8.6: الواجهة كانت بتبعت {devices:false, lines:true, ...}، وset() على قاموس
    # بتاخد المفاتيح كلها، فالمسح الجزئي كان بيتحسب «كل الداتا». بناخد المعلّم عليه بس.
    if isinstance(scopes, dict):
        scopes = [name for name, on in scopes.items() if on]
    wanted = factory_items_wanted(scopes)
    if not wanted:
        return {"ok": False, "error": _lang_pick(
            "مفيش حاجة مختارة. علّم على الأقل بند واحد.",
            "Nothing is selected. Tick at least one item.")}
    everything = len(wanted) == len(FACTORY_ITEMS)
    if everything and str(confirm or "").strip().upper() != FACTORY_WORD:
        return {"ok": False, "needs_typed_confirm": True, "error": _lang_pick(
            "مسح كل الداتا محتاج تأكيد مكتوب بالإيد: اكتب %s." % FACTORY_WORD,
            "Wiping all the data needs the typed confirmation: type %s." % FACTORY_WORD)}
    backup_path = ""
    if take_backup:
        try:
            backup_path = factory_backup_write()
        except Exception as exc:
            app_log("reset", "the pre-reset backup failed, nothing was deleted: %s" % exc)
            return {"ok": False, "error": _lang_pick(
                "مقدرتش آخد النسخة الاحتياطية قبل المسح، فمفيش حاجة اتمسحت. جرّب تاني، أو شيل علامة النسخة الاحتياطية لو مش عايزها.",
                "Could not take the backup before the wipe, so nothing was deleted. Try again, or untick the backup if you do not want one.")}
    done = STORE.wipe(wanted, keep_user)
    app_log("reset", "wiped %s (backup: %s)" % (", ".join(done) or "nothing", backup_path or "skipped by the user"))
    return {"ok": True, "wiped": done, "all": everything, "backup": backup_path,
            "backup_label": display_path(backup_path),
            "backup_files": os.path.dirname(backup_path) if backup_path else "",
            "took_backup": bool(backup_path), "data_dir": DATA_DIR}


def show_fatal(message):
    """رسالة خطأ تبان للمستخدم لما الأداة بتشتغل مخفية (مفيش كونسول)."""
    if getattr(sys, "__stdout__", None) is not None:
        return
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, "Lan Monitoring", 0x10)
    except Exception:
        pass


def _launcher_log(text):
    try:
        folder = os.path.join(DATA_DIR, "logs")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "launcher.log"), "a", encoding="utf-8") as fh:
            fh.write("%s %s\n" % (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), text))
    except Exception:
        pass


def _app_is_up(port=8080):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.8):
            return True
    except OSError:
        return False


def _frozen_launcher_command(argv):
    """نسخة الـexe: أوامر الإدارة (تشغيل الترايّ، بدء مع ويندوز، إيقاف). بترجع كود الخروج أو None."""
    if not FROZEN or os.name != "nt":
        return None
    exe = os.path.abspath(sys.executable)
    flags = 0x08000000  # CREATE_NO_WINDOW
    # PyInstaller: أي نسخة جديدة من الـexe بنشغلها من جوه الـexe لازم تبدأ بيئة نضيفة،
    # وإلا بترث مجلد الفك المؤقت (_MEI...) من النسخة الأم وبيتمسح لما الأم تقفل
    # فتطلع "Failed to load Python DLL".
    env = dict(os.environ)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    for _k in ("_PYI_APPLICATION_HOME_DIR", "_PYI_ARCHIVE_FILE", "_PYI_PARENT_PROCESS_LEVEL", "_MEIPASS2"):
        env.pop(_k, None)

    def ps(cmd):
        return subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-Command", cmd],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=flags, timeout=60, env=env)

    arg = argv[0].lower() if argv else ""
    if arg == "--launch-setup":
        # v1.7.1: نفس دالة التسليم اللي الخدمة بتستخدمها، من غير سيرفر ولا واجهة.
        # الاختبار بينده عليها من تاسك SYSTEM في الجلسة صفر وبيقرا النتيجة JSON.
        report_path = ""
        if "--report" in argv:
            _i = argv.index("--report")
            if _i + 1 < len(argv):
                report_path = argv[_i + 1]
        target = ""
        _i = argv.index(arg)
        if _i + 1 < len(argv):
            target = argv[_i + 1]
        payload = launch_setup_cli(target, argv, report_path)
        safe_print(json.dumps(payload, ensure_ascii=False))
        return 0 if payload.get("ok") else 7
    if arg in ("--update-check", "--update-apply"):
        # أوامر التحديث للترايّ: مفيش سيرفر ولا واجهة، والنتيجة بتتكتب في ملف JSON
        # لأن الـexe بيتشغل من غير كونسول (CREATE_NO_WINDOW).
        report_path = ""
        if "--report" in argv:
            _i = argv.index("--report")
            if _i + 1 < len(argv):
                report_path = argv[_i + 1]
        payload = update_cli_run(arg == "--update-apply", report_path)
        safe_print(json.dumps(payload))
        return 0 if payload.get("ok") else 4
    if arg in ("--install-task", "--remove-task", "--task-status"):
        # v1.6.7: تاسك SYSTEM. الـexe بلا كونسول، فالنتيجة بتتكتب في ملف JSON
        # (زي أوامر التحديث) وبتتطبع كمان لو فيه كونسول.
        report_path = ""
        if "--report" in argv:
            _i = argv.index("--report")
            if _i + 1 < len(argv):
                report_path = argv[_i + 1]
        if arg == "--task-status":
            payload = dict(scheduled_task_status())
            payload["ok"] = True
        else:
            ok, message = install_scheduled_task() if arg == "--install-task" else remove_scheduled_task()
            payload = {"ok": bool(ok), "action": arg, "message": message,
                       "task": TASK_NAME, "data_dir": DATA_DIR}
        payload["current"] = APP_VERSION
        safe_print(json.dumps(payload, ensure_ascii=False))
        if report_path:
            try:
                with open(report_path, "w", encoding="utf-8") as fh:
                    json.dump(payload, fh, ensure_ascii=False)
            except Exception as exc:
                _launcher_log("task: cannot write the report %r: %s" % (report_path, exc))
        return 0 if payload.get("ok") else 6
    if arg == "--stop":
        ps("Get-CimInstance Win32_Process -Filter \"Name='powershell.exe'\" | Where-Object { $_.CommandLine -like '*tray.ps1*' } "
           "| ForEach-Object { Stop-Process -Id $_.ProcessId -Force }; "
           "Get-Process -Name LanMonitoring -ErrorAction SilentlyContinue | Where-Object { $_.Id -ne %d } "
           "| ForEach-Object { taskkill /T /F /PID $_.Id | Out-Null }" % os.getpid())
        return 0
    if arg in ("", "--autostart"):
        manual = (arg == "")   # بدء مع ويندوز (--autostart) مبيفتحش المتصفح
        if _app_is_up():
            # نسخة شغالة بالفعل: مفيش نسخة تانية، بس نفتح الصفحة لو البدء يدوي
            if manual:
                try:
                    webbrowser.open("%s://127.0.0.1:%d/" % (SERVER_SCHEME, SERVER_PORT))
                    _launcher_log("already running: opened the page of the running app")
                except Exception as exc:
                    _launcher_log("already running: could not open browser: %s" % exc)
            else:
                _launcher_log("autostart: app already running, nothing to do")
            return 0
        _launcher_log("%s start: launching tray + server" % ("manual" if manual else "autostart"))
        # دوبل كليك: نفك tray.ps1 والأيقونة في فولدر البيانات ونشغّل الترايّ مخفي، والترايّ بيشغّل السيرفر.
        rt = os.path.join(DATA_DIR, "runtime")
        os.makedirs(rt, exist_ok=True)
        for name in ("tray.ps1", "lanmonitoring.ico"):
            src = os.path.join(BASE_DIR, name)
            if os.path.exists(src):
                shutil.copy2(src, os.path.join(rt, name))
        subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
             "-File", os.path.join(rt, "tray.ps1"), "-ExePath", exe] + (["-OpenBrowser"] if manual else []),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=flags, env=env)
        return 0
    return None


# --------------------------------------------------------------------------
# التحديث من GitHub Releases — الريبو عام، فمفيش أي توكن أو صلاحية هنا خالص
# --------------------------------------------------------------------------
UPDATE_API_BASE = (os.environ.get("LANMON_UPDATE_API_BASE") or "https://api.github.com").rstrip("/")
UPDATE_REPO = (os.environ.get("LANMON_UPDATE_REPO") or "HFarid1992/lan-monitoring").strip().strip("/")
UPDATE_STATE_FILE = os.path.join(DATA_DIR, "update.json")
UPDATE_DAY_S = 24 * 3600
UPDATE_TIMEOUT = 10
UPDATE_TRIES = 2
UPDATE_WEB_BASE = (os.environ.get("LANMON_UPDATE_WEB_BASE") or "https://github.com").rstrip("/")
UPDATE_PAGE = "%s/%s/releases" % (UPDATE_WEB_BASE, UPDATE_REPO)
UPDATE_STARTUP_CHECK = str(os.environ.get("LANMON_UPDATE_NO_STARTUP") or "").strip().lower() not in (
    "1", "true", "yes", "on")


def _ver_tuple(text):
    return tuple(int(part) for part in re.findall(r"\d+", str(text or ""))[:4])


def version_is_newer(latest, current):
    """مقارنة أرقام بس (v1.5.6 أحدث من 1.5.5) — أي نص تاني بيرجع False."""
    new, cur = _ver_tuple(latest), _ver_tuple(current)
    if not new or not cur:
        return False
    size = max(len(new), len(cur))
    new = new + (0,) * (size - len(new))
    cur = cur + (0,) * (size - len(cur))
    return new > cur


def _update_state():
    try:
        with open(UPDATE_STATE_FILE, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _update_save_state(state):
    try:
        atomic_write_json(UPDATE_STATE_FILE, state)
    except Exception as exc:
        app_log("update", "could not save the update state: %s" % exc)


_SSL_CTX = None


def ca_bundle_path():
    """مكان ملف الـCA bundle اللي بنستخدمه. في نسخة الـexe مفيش مخزن شهادات
    نعتمد عليه، فبنجيب certifi مع البناء ونستخدم ملفه بمساره."""
    try:
        import certifi
        path = certifi.where()
        if path and os.path.isfile(path):
            return path
    except Exception as exc:
        app_log("tls", "certifi not usable: %s: %s" % (type(exc).__name__, exc))
    return ""


def ssl_context():
    """سياق SSL واحد بيتستخدم في كل طلب خارجي (الفحص، البدائل، التنزيل)."""
    global _SSL_CTX
    if _SSL_CTX is not None:
        return _SSL_CTX
    cafile = ca_bundle_path()
    try:
        if cafile:
            _SSL_CTX = ssl.create_default_context(cafile=cafile)
            app_log("tls", "using CA bundle %s (%d bytes)" % (cafile, os.path.getsize(cafile)))
        else:
            _SSL_CTX = ssl.create_default_context()
            app_log("tls", "no certifi bundle found, using the system default store")
    except Exception as exc:
        app_log("tls", "could not build the SSL context: %s: %s" % (type(exc).__name__, exc))
        _SSL_CTX = ssl.create_default_context()
    return _SSL_CTX


def tls_selftest(url=None):
    """فحص TLS حقيقي من داخل البرنامج نفسه — بيستخدمه البناء عشان يتأكد إن
    نسخة الـexe بتقدر تعمل handshake فعلاً مش بس الكود شغال من المصدر."""
    target = url or ("%s/repos/%s/releases/latest" % (UPDATE_API_BASE, UPDATE_REPO))
    try:
        raw = _http_read(target, timeout=UPDATE_TIMEOUT, limit=4096)
        return {"ok": True, "url": target, "bytes": len(raw), "ca": ca_bundle_path()}
    except HTTPError as exc:
        # السيرفر رد فعلاً (403 مثلاً من حد الـAPI) — يعني الـTLS نفسه نجح
        # والشهادة اتقبلت. الفشل الحقيقي بيطلع SSL error مش HTTP error.
        return {"ok": True, "url": target, "bytes": 0, "status": getattr(exc, "code", None),
                "note": "server answered over TLS", "ca": ca_bundle_path()}
    except Exception as exc:
        return {"ok": False, "url": target, "reason": update_fail_reason(exc),
                "error": "%s: %s" % (type(exc).__name__, exc), "ca": ca_bundle_path()}


def _http_read(url, timeout=UPDATE_TIMEOUT, limit=None, no_proxy=False):
    req = urllib.request.Request(url, headers={
        "User-Agent": "LanMonitoring/%s" % APP_VERSION,
        "Accept": "application/vnd.github+json",
    })
    if no_proxy:
        # على ويندوز urllib بياخد البروكسي من الريجستري لوحده. لو البروكسي ده مش
        # شغال أو محتاج تسجيل دخول، الطلب بيفشل من جوه البرنامج بينما المتصفح
        # شغال عادي، فبنجرّب تاني من غير أي بروكسي.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                            urllib.request.HTTPSHandler(context=ssl_context()))
        with opener.open(req, timeout=timeout) as resp:
            return resp.read(limit) if limit else resp.read()
    with urllib.request.urlopen(req, timeout=timeout, context=ssl_context()) as resp:
        return resp.read(limit) if limit else resp.read()


def _http_read_retry(url, timeout=UPDATE_TIMEOUT, limit=None, tries=UPDATE_TRIES):
    """قراءة بمحاولة تانية، ومن غير بروكسي لو الأول فشل ومعانا بروكسي متظبط."""
    last = None
    for i in range(max(1, tries)):
        try:
            return _http_read(url, timeout=timeout, limit=limit)
        except HTTPError:
            raise
        except Exception as exc:
            last = exc
            try:
                proxied = bool(urllib.request.getproxies())
            except Exception:
                proxied = False
            if proxied:
                try:
                    return _http_read(url, timeout=timeout, limit=limit, no_proxy=True)
                except HTTPError:
                    raise
                except Exception as exc2:
                    last = exc2
            if i + 1 < tries:
                time.sleep(0.8)
    raise last


def update_fail_reason(exc):
    """سبب قصير ومفهوم بدل رسالة عامة، عشان يبان للمستخدم ليه الفحص فشل."""
    text = str(exc) or ""
    low = text.lower()
    if isinstance(exc, HTTPError):
        try:
            remaining = exc.headers.get("x-ratelimit-remaining")
        except Exception:
            remaining = None
        if exc.code == 403 and (remaining == "0" or "rate limit" in low):
            return "GitHub rate limit (60/hour)"
        if exc.code == 404:
            return "GitHub returned 404"
        return "GitHub returned HTTP %d" % exc.code
    if isinstance(exc, ssl.SSLError) or "certificate" in low or "ssl" in low:
        return "TLS/certificate error"
    if isinstance(exc, (socket.timeout, TimeoutError)) or "timed out" in low:
        return "timed out after %ds" % UPDATE_TIMEOUT
    if "getaddrinfo" in low or "name or service not known" in low or "nodename nor servname" in low:
        return "DNS lookup failed"
    if "connection refused" in low:
        return "connection refused"
    if "network is unreachable" in low or "no route to host" in low:
        return "network unreachable"
    if isinstance(exc, URLError):
        return str(getattr(exc, "reason", exc))[:120] or "network error"
    return (type(exc).__name__ + (": " + text[:120] if text else "")).strip()


def _update_from_api():
    """المصدر الأساسي: GitHub API. بيرجع بيانات كاملة (رابط الزيب والـchecksums كمان)."""
    raw = _http_read_retry("%s/repos/%s/releases/latest" % (UPDATE_API_BASE, UPDATE_REPO), limit=512 * 1024)
    data = json.loads(raw.decode("utf-8", "replace"))
    if not isinstance(data, dict):
        raise ValueError("unexpected payload")
    tag = str(data.get("tag_name") or "").strip()
    latest = tag[1:] if tag[:1] in ("v", "V") else tag
    if not _ver_tuple(latest):
        raise ValueError("no version in tag: %r" % tag)
    zip_asset, sums_asset, setup_asset = None, None, None
    for asset in (data.get("assets") or []):
        name = str((asset or {}).get("name") or "")
        low = name.lower()
        if low == "checksums.txt":
            sums_asset = asset
        elif low.endswith("-windows.zip"):
            zip_asset = asset
        elif low.endswith("-setup.exe"):
            setup_asset = asset
    return {
        "latest": latest,
        "page_url": str(data.get("html_url") or ""),
        "zip_url": str((zip_asset or {}).get("browser_download_url") or ""),
        "zip_name": str((zip_asset or {}).get("name") or ""),
        "zip_size": int((zip_asset or {}).get("size") or 0),
        # v1.7.0: التحديث بقى زي VLC — بينزّل ملف التسطيبة وبيشغّله
        "setup_url": str((setup_asset or {}).get("browser_download_url") or ""),
        "setup_name": str((setup_asset or {}).get("name") or ""),
        "setup_size": int((setup_asset or {}).get("size") or 0),
        "sums_url": str((sums_asset or {}).get("browser_download_url") or ""),
        "source": "api",
    }


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """بيمنع اتباع التحويل، عشان نقرا هيدر Location زي ما هو."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _latest_tag_from_redirect():
    """التاج من هيدر Location بتاع releases/latest، من غير API ومن غير rate limit."""
    url = "%s/%s/releases/latest" % (UPDATE_WEB_BASE, UPDATE_REPO)
    opener = urllib.request.build_opener(_NoRedirect(),
                                         urllib.request.HTTPSHandler(context=ssl_context()))
    req = urllib.request.Request(url, headers={"User-Agent": "LanMonitoring/%s" % APP_VERSION})
    try:
        with opener.open(req, timeout=UPDATE_TIMEOUT) as resp:
            final = resp.headers.get("Location") or resp.geturl() or ""
    except urllib.error.HTTPError as exc:
        if exc.code not in (301, 302, 303, 307, 308):
            raise
        final = exc.headers.get("Location") or ""
    if not final:
        raise ValueError("no Location header on the releases/latest redirect")
    return urllib.parse.urljoin(url, final)


def _update_from_redirect():
    """مصدر الفحص الأساسي: صفحة releases/latest بتحوّل على آخر إصدار، والتاج في آخر الرابط."""
    final = _latest_tag_from_redirect()
    tail = final.rstrip("/").rsplit("/", 1)[-1]
    latest = tail[1:] if tail[:1] in ("v", "V") else tail
    if not _ver_tuple(latest):
        raise ValueError("no version in the releases redirect: %r" % final)
    return {"latest": latest, "page_url": final or UPDATE_PAGE, "zip_url": "", "zip_name": "",
            "zip_size": 0, "sums_url": "", "source": "redirect"}


def _update_from_atom():
    """آخر حل: خلاصة الإصدارات (atom) من غير API خالص."""
    raw = _http_read_retry("%s/%s/releases.atom" % (UPDATE_WEB_BASE, UPDATE_REPO), limit=256 * 1024)
    text = raw.decode("utf-8", "replace")
    # أعلى رقم إصدار في الخلاصة، مش أول تاج فيها: الترتيب مش مضمون، والأول
    # ممكن يكون أقدم إصدار.
    latest, latest_tag = "", ""
    for raw_tag in re.findall(r"/releases/tag/([^\"<>\s]+)", text):
        tag = urllib.parse.unquote(raw_tag).strip()
        candidate = tag[1:] if tag[:1] in ("v", "V") else tag
        if not _ver_tuple(candidate):
            continue
        if not latest or version_is_newer(candidate, latest):
            latest, latest_tag = candidate, tag
    if not latest:
        raise ValueError("no release tag in the atom feed")
    return {"latest": latest, "page_url": "%s/%s/releases/tag/%s" % (UPDATE_WEB_BASE, UPDATE_REPO, latest_tag),
            "zip_url": "", "zip_name": "", "zip_size": 0, "sums_url": "", "source": "atom"}


def _http_download(url, dest, timeout=240):
    req = urllib.request.Request(url, headers={"User-Agent": "LanMonitoring/%s" % APP_VERSION})
    with urllib.request.urlopen(req, timeout=timeout, context=ssl_context()) as resp, open(dest, "wb") as out:
        shutil.copyfileobj(resp, out, 256 * 1024)
    return os.path.getsize(dest)


def parse_checksums(text):
    """بيفهم صيغة الـworkflow (name  size  md5=hash) وأي صيغة قياسية (hash  name)."""
    found = {}
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = re.search(r"\b(md5|sha256)=([0-9a-fA-F]{32,64})\b", line)
        if match:
            name = line.split()[0].strip().lstrip("*")
            found[name] = (match.group(1).lower(), match.group(2).lower())
            continue
        parts = line.split()
        if len(parts) >= 2 and re.fullmatch(r"[0-9a-fA-F]{32}|[0-9a-fA-F]{64}", parts[0]):
            alg = "md5" if len(parts[0]) == 32 else "sha256"
            found[" ".join(parts[1:]).lstrip("*")] = (alg, parts[0].lower())
    return found


def file_digest(path, alg):
    hasher = hashlib.sha256() if alg == "sha256" else hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def update_check(force=False):
    """حالة التحديث. أي فشل شبكة بيرجع نتيجة صامتة من غير رسالة، ومش بيوقف الأداة.

    الفحص التلقائي بيحصل مرة كل 24 ساعة كتير (attempted_at)، والفحص اليدوي
    (force) بيتخطى الشرط ده.
    """
    state = _update_state()
    now = time.time()
    try:
        attempted = float(state.get("attempted_at") or 0)
    except (TypeError, ValueError):
        attempted = 0.0
    # الإصدار اللي الفحص ده اتكتب على أساسه. لو النسخة اللي شغالة اتغيّرت بعده،
    # الفحص القديم مالوش لازمة: بيبقى بيقول "فيه جديد" لنسخة انت أصلاً عديتها.
    saved_for = str(state.get("current") or "")
    cached_latest = str(state.get("latest") or "")
    cached_is_newer = version_is_newer(cached_latest, APP_VERSION)
    cached = {
        "ok": bool(state.get("ok")),
        "current": APP_VERSION,
        # رقم أقدم من اللي شغال مش "نسخة جديدة": مبيتعرضش خالص
        "latest": cached_latest if cached_is_newer else "",
        "has_update": cached_is_newer,
        "checked_at": float(state.get("checked_at") or 0),
        "page_url": str(state.get("page_url") or UPDATE_PAGE),
        "zip_size": int(state.get("zip_size") or 0),
        "error": str(state.get("error") or ""),
    }
    if not force and saved_for == APP_VERSION and attempted and (now - attempted) < UPDATE_DAY_S:
        return cached
    found, reasons = None, []
    # v1.8.0: الفحص مبقى على التحويل بس، من غير GitHub API — الـAPI بيرجع
    # 403 rate limit من غير توكن، وكان بيقول رقم إصدار قديم.
    for source in (_update_from_redirect, _update_from_atom):
        try:
            found = source()
            break
        except Exception as exc:
            reasons.append(update_fail_reason(exc))
            app_log("update", "source %s failed: %s: %s" % (source.__name__, type(exc).__name__, exc))
    try:
        if found is None:
            raise RuntimeError("; ".join(list(dict.fromkeys(reasons))) or "all sources failed")
        latest = found["latest"]
        if not found.get("setup_url") and not found.get("zip_url"):
            try:
                rich = _update_from_api()
                if str(rich.get("latest") or "") == str(latest):
                    found.update({k: v for k, v in rich.items()
                                  if k in ("setup_url", "setup_name", "setup_size", "zip_url",
                                           "zip_name", "zip_size", "sums_url") and v})
            except Exception as exc:
                app_log("update", "asset urls unavailable: %s: %s" % (type(exc).__name__, exc))
        result = {
            "ok": True,
            "current": APP_VERSION,
            "latest": latest,
            "has_update": version_is_newer(latest, APP_VERSION),
            "checked_at": now,
            "page_url": found.get("page_url") or UPDATE_PAGE,
            "zip_url": found.get("zip_url") or "",
            "zip_name": found.get("zip_name") or "",
            "zip_size": int(found.get("zip_size") or 0),
            "setup_url": found.get("setup_url") or "",
            "setup_name": found.get("setup_name") or "",
            "setup_size": int(found.get("setup_size") or 0),
            "sums_url": found.get("sums_url") or "",
            "source": found.get("source") or "",
        }
        state.update({
            "attempted_at": now, "checked_at": now, "ok": True,
            "current": APP_VERSION,
            "latest": latest, "has_update": result["has_update"],
            "page_url": result["page_url"], "zip_url": result["zip_url"],
            "zip_name": result["zip_name"], "zip_size": result["zip_size"],
            "setup_url": result["setup_url"], "setup_name": result["setup_name"],
            "setup_size": result["setup_size"], "sums_url": result["sums_url"],
        })
        _update_save_state(state)
        app_log("update", "check: current %s / latest %s / has_update=%s / source=%s"
                % (APP_VERSION, latest, result["has_update"], result["source"]))
        return result
    except Exception as exc:
        reason = str(exc) if isinstance(exc, RuntimeError) else update_fail_reason(exc)
        state["attempted_at"] = now
        state["ok"] = False
        state["error"] = reason
        _update_save_state(state)
        app_log("update", "check failed: %s" % reason)
        cached["ok"] = False
        cached["error"] = reason
        cached["page_url"] = cached.get("page_url") or UPDATE_PAGE
        return cached


def _setup_updates_supported():
    """التسطيب من التسطيبة محتاج نسخة الـexe على ويندوز. باقي الحالات بتتحقق بس."""
    return bool(FROZEN and os.name == "nt")


def update_install_dir():
    override = str(os.environ.get("LANMON_UPDATE_INSTALL_DIR") or "").strip()
    if override:
        return os.path.abspath(override)
    if not FROZEN or os.name != "nt":
        return ""
    return os.path.dirname(os.path.abspath(sys.executable))


def _zip_extract_safe(zip_path, dest):
    with zipfile.ZipFile(zip_path) as zf:
        bad = zf.testzip()
        if bad:
            raise ValueError("damaged member: %s" % bad)
        for item in zf.infolist():
            name = item.filename.replace("\\", "/")
            if name.startswith("/") or ".." in name.split("/"):
                raise ValueError("unsafe path in zip: %s" % item.filename)
        zf.extractall(dest)


def _update_root(folder):
    """الفولدر اللي فيه LanMonitoring.exe + _internal جوه الـZIP."""
    found = []
    for root, dirs, files in os.walk(folder):
        names = [f.lower() for f in files]
        dirs_low = [d.lower() for d in dirs]
        if "lanmonitoring.exe" in names and "_internal" in dirs_low:
            found.append(root)
    if not found:
        return ""
    found.sort(key=len)
    return found[0]


def _update_exit():
    """بيقفل البرنامج بعد ما الهيلبر يبقى شغال (الهيلبر بيستنى العملية تقفل)."""
    try:
        if SUPERVISOR is not None:
            SUPERVISOR.stop_event.set()
    except Exception:
        pass
    try:
        if MONITOR is not None:
            MONITOR.stop()
    except Exception:
        pass
    try:
        app_log("update", "exiting so the helper can swap the files")
    except Exception:
        pass
    os._exit(0)


# ---------- v1.7.1: التسطيبة لازم تظهر على شاشة المستخدم ----------
# الخدمة بتشتغل في الجلسة صفر: مفيش سطح مكتب، فأي عملية تبدأها الخدمة مش هتظهر
# لحد. بنسلّم التسطيبة لجلسة المستخدم اللي على الشاشة، ولو مفيش جلسة بنقدّمها
# كتنزيل من اللوحة. مفيش حالة بنقول فيها "اتفتحت" وهي ما اتفتحتش.
SETUP_OFFER_TTL = 1800.0
SETUP_OFFERS = {}
SETUP_OFFERS_LOCK = threading.Lock()


def current_session_id():
    """رقم جلسة ويندوز اللي العملية دي شغالة فيها (صفر = جلسة الخدمات)."""
    if os.name != "nt":
        return -1
    try:
        import ctypes
        sid = ctypes.c_ulong()
        if ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(sid)):
            return int(sid.value)
    except Exception:
        pass
    return -1


# أسماء حالات الجلسات في ويندوز، للوج بس
WTS_STATE_NAMES = {0: "active", 1: "connected", 2: "connect-query", 3: "shadow",
                   4: "disconnected", 5: "idle", 6: "listen", 7: "reset",
                   8: "down", 9: "init"}


def _pick_session(console, sessions, has_user):
    """بيختار جلسة عليها مستخدم فعلًا من قايمة جلسات ويندوز.

    الترتيب: جلسة الكونسول لو لسه نشطة، وبعدها أي جلسة نشطة عليها مستخدم،
    وبعدها الكونسول لو مش نشط، وبعدها أي جلسة تانية. اللي بيفصل هو
    WTSQueryUserToken: الجلسة اللي عليها مستخدم داخل بترجّع توكن.

    v1.7.12: قبل كده كنا بناخد رقم الكونسول على طول من غير ما نتأكد إن فيه
    مستخدم، فجهاز واقف على شاشة الدخول واللي داخل داخل بالريموت كان بيقول
    «مفيش مستخدم داخل» وهو فيه جلسة شغالة. وكمان جلسة كونسول مقطوعة (تبديل
    مستخدمين) كانت بتاخد الويزارد بدل الجلسة الشغالة.

    console: رقم جلسة الكونسول أو None.
    sessions: [(رقم الجلسة, الحالة)] لكل الجلسات اللي ويندوز رجّعها.
    has_user: دالة بترجع True لو الجلسة دي عليها مستخدم (WTSQueryUserToken نجح).

    بيرجع (رقم الجلسة أو None, [ملاحظات للوج]).
    """
    active = [int(sid) for sid, state in sessions if int(state) == 0 and int(sid) > 0]
    order = []
    if console and console in active:
        order.append(int(console))
    for sid in active:
        if sid not in order:
            order.append(sid)
    if console and int(console) not in order:
        order.append(int(console))
    for sid, _state in sessions:
        if int(sid) > 0 and int(sid) not in order:
            order.append(int(sid))

    states = {}
    for sid, state in sessions:
        states[int(sid)] = int(state)

    notes = []
    for sid in order:
        state = WTS_STATE_NAMES.get(states.get(sid, -1), "unknown")
        if has_user(sid):
            notes.append("session %d (%s): user token ok" % (sid, state))
            return sid, notes
        notes.append("session %d (%s): no user token" % (sid, state))
    # مفيش جلسة عليها مستخدم: بنرجّع أول جلسة نشطة عشان المحاولة تبان بخطأها
    # الحقيقي في اللوج بدل ما نقول مفيش جلسة خالص.
    fallback = order[0] if order else None
    if fallback is not None:
        notes.append("no session had a user token, trying %d anyway" % fallback)
    return fallback, notes


def _windows_sessions():
    """بيرجع (رقم جلسة الكونسول أو None, [(رقم الجلسة, الحالة)]) من ويندوز."""
    if os.name != "nt":
        return None, []
    try:
        import ctypes
        from ctypes import wintypes
    except Exception:
        return None, []
    console = None
    try:
        sid = int(ctypes.windll.kernel32.WTSGetActiveConsoleSessionId())
        if 0 < sid != 0xFFFFFFFF:
            console = sid
    except Exception:
        console = None
    sessions = []
    try:
        wtsapi = ctypes.WinDLL("wtsapi32", use_last_error=True)

        class WTS_SESSION_INFO(ctypes.Structure):
            _fields_ = [("SessionId", wintypes.DWORD),
                        ("pWinStationName", wintypes.LPWSTR),
                        ("State", wintypes.DWORD)]

        buffer = ctypes.POINTER(WTS_SESSION_INFO)()
        count = wintypes.DWORD(0)
        if wtsapi.WTSEnumerateSessionsW(wintypes.HANDLE(0), 0, 1,
                                        ctypes.byref(buffer), ctypes.byref(count)):
            try:
                for index in range(count.value):
                    info = buffer[index]
                    sessions.append((int(info.SessionId), int(info.State)))
            finally:
                try:
                    wtsapi.WTSFreeMemory(ctypes.cast(buffer, ctypes.c_void_p))
                except Exception:
                    pass
    except Exception as exc:
        app_log("update", "session lookup failed: %s: %s" % (type(exc).__name__, exc))
    return console, sessions


def _session_has_user(session):
    """هل الجلسة دي عليها مستخدم داخل فعلًا؟ (WTSQueryUserToken بينجح عليها)."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        wtsapi = ctypes.WinDLL("wtsapi32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        token = wintypes.HANDLE()
        if not wtsapi.WTSQueryUserToken(wintypes.ULONG(int(session)), ctypes.byref(token)):
            return False
        kernel32.CloseHandle(token)
        return True
    except Exception:
        return False


def active_console_session_detail():
    """(رقم جلسة المستخدم أو None, [ملاحظات]) — بيدور على جلسة عليها مستخدم فعلًا."""
    console, sessions = _windows_sessions()
    return _pick_session(console, sessions, _session_has_user)


def active_console_session():
    """جلسة المستخدم اللي على الشاشة دلوقتي، أو None لو مفيش حد داخل."""
    return active_console_session_detail()[0]


def _token_user_sid():
    """SID المستخدم اللي العملية دي شغالة بيه كنص ("S-1-5-18" = SYSTEM)، أو "" لو معرفناهوش."""
    if os.name != "nt":
        return ""
    try:
        import ctypes
        from ctypes import wintypes
        advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        advapi.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                            ctypes.POINTER(wintypes.HANDLE)]
        advapi.OpenProcessToken.restype = wintypes.BOOL
        advapi.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                               wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
        advapi.GetTokenInformation.restype = wintypes.BOOL
        advapi.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
        advapi.ConvertSidToStringSidW.restype = wintypes.BOOL
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        token = wintypes.HANDLE()
        if not advapi.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
            return ""
        try:
            size = wintypes.DWORD(0)
            advapi.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))
            if not size.value:
                return ""
            buf = ctypes.create_string_buffer(size.value)
            if not advapi.GetTokenInformation(token, 1, buf, size.value, ctypes.byref(size)):
                return ""
            sid = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
            text = wintypes.LPWSTR()
            if not advapi.ConvertSidToStringSidW(ctypes.c_void_p(sid), ctypes.byref(text)):
                return ""
            try:
                return str(text.value or "").strip()
            finally:
                kernel32.LocalFree(ctypes.cast(text, ctypes.c_void_p))
        finally:
            kernel32.CloseHandle(token)
    except Exception:
        return ""


def _running_as_system():
    """هل العملية دي شغالة بحساب SYSTEM؟ (الخدمة والتاسك بيشتغلوا كده).

    لو معرفناش نقرا الـSID، الجلسة صفر لوحدها كفاية: مفيش مستخدم ولا سطح مكتب،
    فمينفعش العملية دي تختار مستخدم بنفسها.
    """
    sid = _token_user_sid()
    if sid:
        return sid == "S-1-5-18"
    return current_session_id() == 0


def _setup_args(install, include_current_user):
    """أوامر التسطيبة: نفس الفولدر، ومن غير /CURRENTUSER لو اللي بيبعت العملية SYSTEM."""
    args = []
    if install:
        args.append("/DIR=%s" % install)
    if include_current_user and not _running_as_system():
        args.append("/CURRENTUSER")
    args.append("/NORESTART")
    # للاختبار على الرَنر بس: تشغيل التسطيبة صامت بدل الويزارد
    extra = str(os.environ.get("LANMON_UPDATE_SETUP_ARGS") or "").strip()
    if extra:
        args.extend(extra.split())
    return args


def _setup_cmdline(args):
    return " ".join(('"%s"' % a) if (" " in a or not a) else a for a in args)


def launch_setup_in_session(path, args, workdir, session_id):
    """بتشغّل التسطيبة في جلسة المستخدم اللي على الشاشة. بترجع (ok, detail).

    توكن المستخدم بيتاخد من الجلسة، بيتعمل منه توكن أساسي، والعملية بتبدأ بسطح
    مكتب winsta0\default وببيئة المستخدم نفسه (TEMP بتاعه، مش TEMP بتاع SYSTEM).
    """
    if os.name != "nt":
        return False, "windows only"
    try:
        import ctypes
        from ctypes import wintypes
    except Exception as exc:
        return False, "ctypes unavailable: %s: %s" % (type(exc).__name__, exc)

    class STARTUPINFOW(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR),
            ("lpDesktop", wintypes.LPWSTR), ("lpTitle", wintypes.LPWSTR),
            ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
            ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD),
            ("dwXCountChars", wintypes.DWORD), ("dwYCountChars", wintypes.DWORD),
            ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
            ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD),
            ("lpReserved2", ctypes.POINTER(ctypes.c_byte)),
            ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE),
            ("hStdError", wintypes.HANDLE),
        ]

    class PROCESS_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
            ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    wtsapi = ctypes.WinDLL("wtsapi32", use_last_error=True)
    userenv = ctypes.WinDLL("userenv", use_last_error=True)
    try:
        session_id = int(session_id)
    except (TypeError, ValueError):
        return False, "bad session id"

    token = wintypes.HANDLE()
    if not wtsapi.WTSQueryUserToken(wintypes.ULONG(session_id), ctypes.byref(token)):
        return False, "WTSQueryUserToken(session %d) failed: %d" % (session_id, ctypes.get_last_error())
    primary = wintypes.HANDLE()
    env_block = ctypes.c_void_p()
    try:
        if not advapi.DuplicateTokenEx(token, 0x02000000, None, 2, 1, ctypes.byref(primary)):
            return False, "DuplicateTokenEx failed: %d" % ctypes.get_last_error()
        if not userenv.CreateEnvironmentBlock(ctypes.byref(env_block), primary, False):
            env_block = ctypes.c_void_p()
        si = STARTUPINFOW()
        si.cb = ctypes.sizeof(si)
        si.lpDesktop = "winsta0\\default"
        pi = PROCESS_INFORMATION()
        cmdline = _setup_cmdline([path] + list(args))
        created = advapi.CreateProcessAsUserW(
            primary, None, ctypes.c_wchar_p(cmdline), None, None, False,
            0x00000400 if env_block else 0,
            env_block,
            ctypes.c_wchar_p(workdir) if workdir else None,
            ctypes.byref(si), ctypes.byref(pi))
        if not created:
            return False, "CreateProcessAsUserW failed: %d" % ctypes.get_last_error()
        kernel32.CloseHandle(pi.hThread)
        kernel32.CloseHandle(pi.hProcess)
        return True, "session %d, pid %d" % (session_id, int(pi.dwProcessId))
    finally:
        if env_block:
            userenv.DestroyEnvironmentBlock(env_block)
        if primary:
            kernel32.CloseHandle(primary)
        if token:
            kernel32.CloseHandle(token)


def _drop_offer_file(item):
    if not isinstance(item, dict):
        return
    path = str(item.get("path") or "")
    if not path:
        return
    try:
        os.remove(path)
    except OSError:
        pass
    folder = os.path.dirname(path)
    if os.path.basename(folder).startswith("lanmon-update-"):
        try:
            os.rmdir(folder)
        except OSError:
            pass


def register_setup_offer(path, name, version):
    """بيسجّل التسطيبة اللي اتأكدنا منها للتنزيل من اللوحة، وبيرجّع التوكن."""
    now = time.time()
    token = uuid.uuid4().hex
    with SETUP_OFFERS_LOCK:
        stale = [k for k, v in SETUP_OFFERS.items()
                 if now - float(v.get("at") or 0) > SETUP_OFFER_TTL]
        for key in stale:
            _drop_offer_file(SETUP_OFFERS.pop(key, None))
        SETUP_OFFERS[token] = {"path": path, "name": name, "version": version,
                               "at": now, "served": 0}
    return token


def get_setup_offer(token):
    """التسطيبة اللي ورا التوكن ده، أو None لو انتهت أو الملف مش موجود."""
    now = time.time()
    with SETUP_OFFERS_LOCK:
        key = str(token or "").strip()
        item = SETUP_OFFERS.get(key)
        if not item:
            return None
        if now - float(item.get("at") or 0) > SETUP_OFFER_TTL or not os.path.exists(str(item.get("path") or "")):
            _drop_offer_file(SETUP_OFFERS.pop(key, None))
            return None
        item["served"] = int(item.get("served") or 0) + 1
        return dict(item)


def launch_setup_cli(target, argv, report_path=""):
    """--launch-setup: نفس دالة التسليم من غير سيرفر، والنتيجة JSON للاختبار."""
    payload = {"ok": False, "current": APP_VERSION, "session": current_session_id(),
               "as_system": _running_as_system(), "sid": _token_user_sid(),
               "handoff": False, "offer": False,
               "download_url": "", "args": "", "run_args": "", "detail": "", "error": ""}
    path = str(target or "").strip()
    install = ""
    if "--dir" in argv:
        index = argv.index("--dir")
        if index + 1 < len(argv):
            install = argv[index + 1]
    # كل اللي بعد --args هو أمر التشغيل كما هو (بيتقرا لآخره، فالاختبار يقدر
    # يبعت أمر كامل من غير لف ودوران مع علامات التنصيص)
    extra = []
    if "--args" in argv:
        index = argv.index("--args")
        extra = [part for part in argv[index + 1:] if part]
    forced = None
    if "--session" in argv:
        index = argv.index("--session")
        if index + 1 < len(argv):
            try:
                forced = int(argv[index + 1])
            except (TypeError, ValueError):
                forced = None
    try:
        if not path:
            payload["error"] = "no setup path given"
            return payload
        if not os.path.exists(path):
            payload["error"] = "missing setup: %s" % path
            return payload
        # args = أمر التسطيبة اللي العملية دي كانت هتستخدمه (وده اللي بيتحقق منه
        # قاعدة /CURRENTUSER)، و run_args = اللي بيتشغّل فعلًا (الاختبار بيبعت أمره بنفسه)
        args = _setup_args(install, include_current_user=True)
        payload["args"] = _setup_cmdline(args)
        payload["sid"] = _token_user_sid()
        run_args = list(extra) if extra else list(args)
        payload["run_args"] = _setup_cmdline([path] + run_args)
        here = current_session_id()
        if here > 0 and forced is None:
            # إحنا أصلًا على سطح مكتب مستخدم: نفتحها هنا مباشرة
            ok = _launch_setup(path, _setup_cmdline(run_args), os.path.dirname(path))
            payload["detail"] = "opened in this session" if ok else "ShellExecuteW refused"
            payload["ok"] = bool(ok)
            payload["handoff"] = bool(ok)
            if not ok:
                payload["error"] = "could not open the setup in this session"
            return payload
        target_session = forced if forced is not None else active_console_session()
        if not target_session or target_session <= 0:
            # مفيش جلسة نقدر نفتح فيها الويزارد: نفس قرار الخدمة، تنزيل مش "اتفتح"
            payload["ok"] = True
            payload["offer"] = True
            payload["detail"] = "no interactive session - offered as a download"
            return payload
        ok, detail = launch_setup_in_session(path, run_args, os.path.dirname(path), target_session)
        payload["detail"] = detail
        payload["session"] = target_session
        payload["handoff"] = bool(ok)
        payload["ok"] = bool(ok)
        if not ok:
            payload["offer"] = True
            payload["error"] = detail
        return payload
    finally:
        app_log("update", "launch-setup: ok=%s offer=%s handoff=%s session=%s detail=%s"
                % (payload.get("ok"), payload.get("offer"), payload.get("handoff"),
                   payload.get("session"), payload.get("detail")))
        if report_path:
            try:
                with open(report_path, "w", encoding="utf-8") as fh:
                    json.dump(payload, fh, ensure_ascii=False)
            except Exception as exc:
                _launcher_log("launch-setup: cannot write the report %r: %s" % (report_path, exc))


def _update_verify_zip(info, latest):
    """لما البرنامج بيشتغل من الكود المصدري: بينزّل الـZIP ويتحقق منه بس، ومش بيبدّل أي ملف."""
    zip_url = str(info.get("zip_url") or "")
    sums_url = str(info.get("sums_url") or "")
    if not zip_url or not sums_url:
        return {"ok": False, "error": _lang_pick(
            "نسخة %s مش فيها ملف التحديث أو checksums.txt." % latest,
            "Release %s does not have the update ZIP or checksums.txt." % latest)}

    work = tempfile.mkdtemp(prefix="lanmon-update-")
    keep_work = False
    try:
        zip_name = os.path.basename(str(info.get("zip_name") or ("LanMonitoring-%s-windows.zip" % latest)))
        zip_path = os.path.join(work, zip_name)
        try:
            size = _http_download(zip_url, zip_path)
        except Exception as exc:
            app_log("update", "download failed: %s: %s" % (type(exc).__name__, exc))
            return {"ok": False, "error": _lang_pick(
                "تنزيل التحديث فشل. مفيش أي حاجة اتغيرت.",
                "The update download failed. Nothing was changed.")}
        try:
            sums_text = _http_read(sums_url, timeout=30).decode("utf-8", "replace")
        except Exception as exc:
            app_log("update", "checksums download failed: %s: %s" % (type(exc).__name__, exc))
            return {"ok": False, "error": _lang_pick(
                "مش قادر أجيب checksums.txt بتاع التحديث. مفيش أي حاجة اتغيرت.",
                "Could not fetch the update checksums.txt. Nothing was changed.")}
        sums = parse_checksums(sums_text)
        entry = sums.get(zip_name)
        if not entry:
            # إصدارات قديمة كانت بتسمّي سطر ملف التحديث باسم تاني — أول سطر .zip هو المقصود
            for _name, _value in sums.items():
                if _name.lower().endswith(".zip"):
                    zip_name, entry = _name, _value
                    app_log("update", "no checksums line for %r, using the zip line %r"
                            % (info.get("zip_name"), _name))
                    break
        if not entry:
            return {"ok": False, "error": _lang_pick(
                "checksums.txt مش فيه سطر لملف التحديث. مفيش أي حاجة اتغيرت.",
                "checksums.txt has no line for the update file. Nothing was changed.")}
        digest = file_digest(zip_path, entry[0])
        if digest != entry[1]:
            app_log("update", "checksum mismatch for %s: %s=%s expected %s"
                    % (zip_name, entry[0], digest, entry[1]))
            return {"ok": False, "error": _lang_pick(
                "بصمة ملف التحديث مش مطابقة. التحديث اتوقف ومفيش أي حاجة اتغيرت.",
                "The update file checksum does not match. The update stopped and nothing was changed.")}
        app_log("update", "downloaded %s (%d bytes), %s=%s ok" % (zip_name, size, entry[0], digest))

        new_root = os.path.join(work, "new")
        os.makedirs(new_root, exist_ok=True)
        try:
            _zip_extract_safe(zip_path, new_root)
        except Exception as exc:
            app_log("update", "unpack failed: %s: %s" % (type(exc).__name__, exc))
            return {"ok": False, "error": _lang_pick(
                "ملف التحديث تالف. مفيش أي حاجة اتغيرت.",
                "The update file is damaged. Nothing was changed.")}
        source = _update_root(new_root)
        if not source:
            return {"ok": False, "error": _lang_pick(
                "ملف التحديث مش فيه LanMonitoring.exe. مفيش أي حاجة اتغيرت.",
                "The update file does not contain LanMonitoring.exe. Nothing was changed.")}
        exe_entry = sums.get("LanMonitoring.exe")
        if exe_entry:
            exe_path = os.path.join(source, "LanMonitoring.exe")
            if (not os.path.exists(exe_path)
                    or file_digest(exe_path, exe_entry[0]) != exe_entry[1]):
                # ده ملف تاني خالص (الـonefile مثلًا) لو السطر مش بيوصف اللي جوه الـZIP
                app_log("update", "the LanMonitoring.exe line in checksums.txt (%s %s) does not match the exe inside the update ZIP"
                        % (exe_entry[0], exe_entry[1]))
                return {"ok": False, "error": _lang_pick(
                    "بصمة LanMonitoring.exe جوه ملف التحديث مش مطابقة. مفيش أي حاجة اتغيرت.",
                    "LanMonitoring.exe inside the update does not match checksums.txt. Nothing was changed.")}
        else:
            app_log("update", "checksums.txt has no LanMonitoring.exe line; the ZIP checksum is what was verified")

        app_log("update", "release %s verified from the source run; installing needs the setup file"
                % latest)
        return {"ok": True, "verified": True, "swapped": False, "latest": latest, "size": size,
                "note": _lang_pick(
                    "التحديث اتنزّل واتأكد منه. التسطيب بيتم من ملف التسطيبة في نسخة الـexe.",
                    "The update downloaded and verified. Installing happens through the setup file in the exe build.")}
    finally:
        if not keep_work:
            shutil.rmtree(work, ignore_errors=True)


def update_apply():
    """بينزّل تسطيبة الإصدار الجديد، بيتأكد منها، وبيوصّلها للمستخدم — زي VLC.

    البرنامج مش بيبدّل ملفاته بنفسه. هو بينزّل LanMonitoring-<version>-setup.exe،
    بيتحقق من بصمته في checksums.txt، وبعد كده:

    * لو الطلب جاي من سطح مكتب المستخدم (الترايّ، أو نسخة بيد المستخدم): بيفتح
      الويزارد هنا على طول.
    * لو الطلب جاي من الخدمة (الجلسة صفر، مفيش سطح مكتب): بيسلّم التسطيبة لجلسة
      المستخدم اللي على الشاشة، فبتظهر على شاشته هو.
    * لو مفيش جلسة مستخدم أصلًا: مبيقولش "اتفتحت" — بيقدّم التسطيبة نفسها كتنزيل
      من اللوحة، والمستخدم بيفتحها بالدبل كليك.

    في كل الحالات، التسطيبة هي اللي بتوقف الخدمة وتبدّل الملفات في نفس الفولدر
    وترجّع الخدمة. لو المستخدم قفل الويزارد، مفيش أي حاجة اتغيرت.
    """
    info = update_check(force=True)
    if not info.get("ok"):
        return {"ok": False, "error": _lang_pick(
            "مش قادر أوصل لسيرفر التحديث. اتأكد من الإنترنت وجرّب تاني.",
            "Cannot reach the update server. Check the internet connection and try again.")}
    latest = str(info.get("latest") or "")
    if not info.get("has_update"):
        return {"ok": False, "error": _lang_pick(
            "انت على آخر إصدار (%s)." % APP_VERSION,
            "You are already on the latest version (%s)." % APP_VERSION)}
    setup_url = str(info.get("setup_url") or "")
    setup_name = str(info.get("setup_name") or ("LanMonitoring-%s-setup.exe" % latest))
    sums_url = str(info.get("sums_url") or "")
    if not (_setup_updates_supported() and setup_url and sums_url):
        # من غير نسخة الـexe مفيش تسطيب: بنتحقق من الملف بس
        return _update_verify_zip(info, latest)
    if not setup_url or not sums_url:
        app_log("update", "release %s has no setup asset or no checksums.txt" % latest)
        return {"ok": False, "error": _lang_pick(
            "الإصدار %s مش فيه ملف التسطيبة أو checksums.txt." % latest,
            "Release %s does not have the setup file or checksums.txt." % latest)}

    work = tempfile.mkdtemp(prefix="lanmon-update-")
    setup_path = os.path.join(work, setup_name)
    try:
        size = _http_download(setup_url, setup_path)
    except Exception as exc:
        app_log("update", "download failed: %s: %s" % (type(exc).__name__, exc))
        return {"ok": False, "error": _lang_pick(
            "تنزيل التحديث فشل. مفيش أي حاجة اتغيرت.",
            "The update download failed. Nothing was changed.")}
    try:
        sums_text = _http_read(sums_url, timeout=30).decode("utf-8", "replace")
    except Exception as exc:
        app_log("update", "checksums download failed: %s: %s" % (type(exc).__name__, exc))
        return {"ok": False, "error": _lang_pick(
            "مش قادر أجيب checksums.txt بتاع التحديث. مفيش أي حاجة اتغيرت.",
            "Could not fetch the update checksums.txt. Nothing was changed.")}
    sums = parse_checksums(sums_text)
    entry = sums.get(setup_name)
    if not entry:
        app_log("update", "checksums.txt has no line for %r" % setup_name)
        return {"ok": False, "error": _lang_pick(
            "checksums.txt مش فيه سطر لملف التسطيبة. مفيش أي حاجة اتغيرت.",
            "checksums.txt has no line for the setup file. Nothing was changed.")}
    digest = file_digest(setup_path, entry[0])
    if digest != entry[1]:
        app_log("update", "checksum mismatch for %s: %s=%s expected %s"
                % (setup_name, entry[0], digest, entry[1]))
        return {"ok": False, "error": _lang_pick(
            "بصمة ملف التسطيبة مش مطابقة. التحديث اتوقف ومفيش أي حاجة اتغيرت.",
            "The setup file checksum does not match. The update stopped and nothing was changed.")}
    app_log("update", "downloaded %s (%d bytes), %s=%s ok" % (setup_name, size, entry[0], digest))

    # التسطيبة بتتسطب على نفس الفولدر اللي البرنامج شغال منه، مش على مكان تاني
    install = update_install_dir()
    here = current_session_id()
    notes = []

    # 1) إحنا على سطح مكتب المستخدم: الويزارد يفتح هنا
    if here > 0:
        args = _setup_args(install, include_current_user=True)
        cmdline = _setup_cmdline(args)
        if _launch_setup(setup_path, cmdline, work):
            app_log("update", "release %s: the setup is open in session %d (%s)" % (latest, here, cmdline))
            return {"ok": True, "verified": True, "swapped": False, "handoff": True,
                    "session": here, "from_session": here,
                    "setup": setup_path, "latest": latest, "size": size,
                    "install": install, "args": cmdline,
                    "note": _lang_pick(
                        "تسطيبة الإصدار %s اتفتحت على شاشتك. كمّل الخطوات، والأداة هترجع تشتغل لوحدها في الآخر." % latest,
                        "The setup for version %s is open on your screen. Follow it through and the tool comes back by itself." % latest)}
        app_log("update", "release %s: could not open the setup in this session" % latest)
    else:
        # 2) الطلب جاي من الخدمة: بنسلّم التسطيبة لجلسة المستخدم اللي على الشاشة.
        #    من غير /CURRENTUSER: اللي بيبدأ العملية هنا SYSTEM، والمستخدم هو اللي
        #    هيشغّل التسطيبة بنفسه، فبتتسطب على حسابه من غير ما حد يحددهاله.
        target, notes = active_console_session_detail()
        if target:
            args = _setup_args(install, include_current_user=False)
            cmdline = _setup_cmdline(args)
            ok, detail = launch_setup_in_session(setup_path, cmdline, work, target)
            app_log("update", "release %s: handoff to session %d -> %s (%s) [%s]"
                    % (latest, target, ok, detail, "; ".join(notes)))
            if ok:
                return {"ok": True, "verified": True, "swapped": False, "handoff": True,
                        "session": target, "from_session": here,
                        "setup": setup_path, "latest": latest, "size": size,
                        "install": install, "args": cmdline, "detail": detail,
                        "note": _lang_pick(
                            "تسطيبة الإصدار %s اتفتحت على شاشة ويندوز اللي عليها حد داخل. كمّل الخطوات من هناك." % latest,
                            "The setup for version %s is open on the signed-in user's screen. Finish it there." % latest)}

    # 3) مفيش شاشة نقدر نفتح عليها الويزارد: التسطيبة نفسها تتقدّم كتنزيل من اللوحة
    token = register_setup_offer(setup_path, setup_name, latest)
    console_id, _sessions_seen = _windows_sessions()
    app_log("update", "release %s: no interactive session found (own session %s, console %s) [%s] - "
                      "the verified setup is offered as a download"
            % (latest, here, console_id, "; ".join(notes) or "no windows session reported"))
    # الأوامر اللي الخدمة كانت هتستخدمها لو كان فيه جلسة: من غير /CURRENTUSER، لأن
    # اللي بيبعت العملية SYSTEM. المستخدم بيفتح التسطيبة بنفسه بعد التنزيل.
    quiet_args = _setup_cmdline(_setup_args(install, include_current_user=False))
    return {"ok": True, "verified": True, "swapped": False, "handoff": False, "offer": True,
            "download_url": "/api/update/setup?token=" + token,
            "name": setup_name, "setup": setup_path, "latest": latest, "size": size,
            "install": install, "args": quiet_args, "session": here, "from_session": here,
            "note": _lang_pick(
                "الأداة شغالة كخدمة، ومفيش مستخدم داخل على ويندوز دلوقتي، فمفيش شاشة يتفتح عليها الويزارد. نزّل التسطيبة من اللينك اللي تحت وافتحها بالدبل كليك.",
                "The tool runs as a service and nobody is signed in to Windows right now, so there is no screen for the wizard. Download the setup below and open it with a double-click.")}


def _launch_setup(path, args, workdir):
    """بيفتح ملف التسطيبة ظاهر للمستخدم. True = اتفتح."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        result = int(ctypes.windll.shell32.ShellExecuteW(None, "open", path, args or None,
                                                         workdir or None, 1))
        return result > 32
    except Exception as exc:
        app_log("update", "ShellExecuteW failed: %s: %s" % (type(exc).__name__, exc))
        return False

APPLIER_PREFIX = "applier-"
OLD_APPLIER_PREFIX = "lanmon-applier-"


def cleanup_applier_dirs():
    """بيمسح نسخ البرنامج المؤقتة اللي فضلت من تحديث سابق."""
    roots = [DATA_DIR, tempfile.gettempdir()]
    for root in roots:
        try:
            names = os.listdir(root)
        except OSError:
            continue
        for name in names:
            if not (name.startswith(APPLIER_PREFIX) or name.startswith(OLD_APPLIER_PREFIX)):
                continue
            full = os.path.join(root, name)
            if not os.path.isdir(full):
                continue
            try:
                if time.time() - os.path.getmtime(full) < 3600:
                    continue
            except OSError:
                continue
            shutil.rmtree(full, ignore_errors=True)


def update_cli_run(apply=False, report_path=""):
    """فحص أو تثبيت التحديث من سطر الأوامر (الترايّ بينده عليه). النتيجة dict."""
    payload = {"ok": False, "current": APP_VERSION, "latest": "", "has_update": False,
               "error": "", "page_url": UPDATE_PAGE}
    try:
        if not apply:
            info = update_check(force=True)
            payload.update({
                "ok": bool(info.get("ok")),
                "latest": str(info.get("latest") or ""),
                "has_update": bool(info.get("has_update")),
                "error": str(info.get("error") or ""),
                "page_url": str(info.get("page_url") or UPDATE_PAGE),
            })
        else:
            # بعد التبديل لازم الأداة ترجع تفتح كسيرفر، مش بنفس أمر التحديث.
            os.environ["LANMON_RESTART_ARGS"] = ("--server --no-browser --port "
                                                + str(os.environ.get("LANMON_PORT") or "8080"))
            res = update_apply()
            payload.update({
                "ok": bool(res.get("ok")),
                "latest": str(res.get("latest") or ""),
                "swapped": bool(res.get("swapped")),
                "restarting": bool(res.get("restarting")),
                "error": str(res.get("error") or ""),
                "note": str(res.get("note") or ""),
                # v1.7.0: الترايّ والاختبار محتاجين يعرفوا إن التسطيبة اتفتحت
                "verified": bool(res.get("verified")),
                "setup": str(res.get("setup") or ""),
                "install": str(res.get("install") or ""),
                "args": str(res.get("args") or ""),
                "size": int(res.get("size") or 0),
                # v1.7.1: وأين ذهبت التسطيبة بالظبط: اتسلّمت لجلسة، ولا اتعرضت كتنزيل،
                # ولا اتفتحت على سطح المكتب اللي الطلب جاي منه.
                "handoff": bool(res.get("handoff")),
                "offer": bool(res.get("offer")),
                "download_url": str(res.get("download_url") or ""),
                "session": res.get("session"),
                "from_session": res.get("from_session"),
            })
    except Exception as exc:
        payload["error"] = "%s: %s" % (type(exc).__name__, exc)
    app_log("update", "cli %s: ok=%s latest=%s error=%s"
            % ("apply" if apply else "check", payload["ok"], payload.get("latest"), payload.get("error")))
    if report_path:
        try:
            with open(report_path, "w", encoding="utf-8") as fh:
                json.dump(payload, fh)
        except Exception as exc:
            app_log("update", "could not write the report file: %s" % exc)
    return payload


def update_start_background_check():
    """فحص صامت عند التشغيل (مرة كل 24 ساعة كتير). مبيوقفش الإقلاع ولا بياخد باله المستخدم لو فشل."""
    if not UPDATE_STARTUP_CHECK:
        return None
    thread = threading.Thread(target=lambda: update_check(force=False),
                              name="lanmonitoring-update-check", daemon=True)
    thread.start()
    return thread


class TlsHTTPServer(ThreadingHTTPServer):
    """v1.7.6: التشفير على كل اتصال داخل، مش على السوكيت اللي بيسمع.

    كده الشهادة تتغير من غير إعادة تشغيل: بنبدّل الـcontext والاتصالات الجديدة
    بتستخدم الشهادة الجديدة على طول.
    """

    tls_context = None

    def get_request(self):
        sock, addr = self.socket.accept()
        context = self.tls_context
        if context is None:
            return sock, addr
        try:
            return context.wrap_socket(sock, server_side=True), addr
        except Exception:
            try:
                sock.close()
            except Exception:
                pass
            raise OSError("TLS handshake failed")


TLS_STATE = {"dir": "", "cert": "", "key": "", "context": None, "host": "", "ips": [], "trusted": False}


def tls_context_for(cert):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(cert["cert"], cert["key"])
    return ctx


def tls_status():
    """حالة HTTPS للواجهة: شغال؟ على أي بورت؟ وإيه اسم الشهادة؟"""
    ready = bool(TLS_STATE.get("context")) and SERVER_SCHEME == "https"
    host = TLS_STATE.get("host") or (socket.gethostname() or "").split(".")[0]
    allow_lan = bool(STORE and STORE.settings.get("allow_lan"))
    return {"on": ready, "port": SERVER_PORT if ready else 0, "host": host,
            "ips": list(TLS_STATE.get("ips") or []),
            "cert": os.path.basename(TLS_STATE.get("cert") or ""),
            "trusted": bool(TLS_STATE.get("trusted")),
            "allow_lan": allow_lan, "local_url": "%s://127.0.0.1:%d/" % (SERVER_SCHEME, SERVER_PORT),
            "lan_url": lan_url()}


CERT_INSTALL_PS1 = r"""# Lan Monitoring - install the dashboard certificate on this Windows machine.
#
# One time, as administrator. It downloads the certificate from the server itself
# (no certificate is shipped with the app) and puts it in this machine's trusted
# root store, so the browser stops warning on this PC only. The thumbprint below
# is pinned: if the certificate on the server is not the same one, nothing is
# installed.
#
#   Right click -> Run with PowerShell
#   or:  powershell -NoProfile -ExecutionPolicy Bypass -File install-lanmonitoring-cert.ps1

$ErrorActionPreference = 'Stop'
$url = '__URL__'
$expected = '__THUMB__'
$out = Join-Path $env:TEMP 'lanmonitoring-cert.crt'

$admin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
    Write-Host 'This needs an administrator PowerShell window (right click -> Run as administrator).' -ForegroundColor Red
    Read-Host 'Press Enter to close'
    exit 1
}

Write-Host "Downloading the certificate from $url ..."
# أول اتصال بشهادة لسه مش موثوقة: بنقبلها مؤقتًا عشان ننزّل الشهادة، وبعدين
# بنقارن البصمة بالبصمة المحفوظة هنا. لو مش هي، مفيش تسطيب.
[System.Net.ServicePointManager]::ServerCertificateValidationCallback = { $true }
try {
    Invoke-WebRequest -Uri $url -OutFile $out -UseBasicParsing
} finally {
    [System.Net.ServicePointManager]::ServerCertificateValidationCallback = $null
}

$cert = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2 $out
if ($cert.Thumbprint -ne $expected) {
    Write-Host 'The certificate on the server is not the one this file expects. Nothing was installed.' -ForegroundColor Red
    Remove-Item $out -Force -ErrorAction SilentlyContinue
    Read-Host 'Press Enter to close'
    exit 1
}

Import-Certificate -FilePath $out -CertStoreLocation Cert:\LocalMachine\Root | Out-Null
Remove-Item $out -Force -ErrorAction SilentlyContinue
Write-Host "Installed: $($cert.Subject)" -ForegroundColor Green
Write-Host 'This machine trusts the dashboard now. Other machines need this file too.' -ForegroundColor Green
Read-Host 'Press Enter to close'
"""


class RedirectToHttps(BaseHTTPRequestHandler):
    """v1.7.6: اللينك القديم على http بيروح لـhttps، والطريقة بتفضل زي ما هي."""

    target_port = DEFAULT_TLS_PORT

    def _go(self):
        host = (self.headers.get("Host") or "").split(":")[0].strip() or "127.0.0.1"
        target = "https://%s:%d%s" % (host, RedirectToHttps.target_port, self.path or "/")
        self.send_response(308)
        self.send_header("Location", target)
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "close")
        self.end_headers()

    do_GET = _go
    do_HEAD = _go
    do_POST = _go
    do_PUT = _go
    do_DELETE = _go

    def log_message(self, *args):
        pass


def start_http_server(args, host=None):
    """v1.7.6: HTTPS بشهادة التسطيب، والـHTTP على البورت القديم بيردّ عليه.

    بيرجع (السيرفر, scheme, البورت, سيرفر الردّ أو None).
    """
    global SERVER_SCHEME, SERVER_PORT
    host = host or getattr(args, "host", "0.0.0.0")
    if getattr(args, "no_tls", False):
        # للاختبارات المحلية بس: من غير HTTPS، عشان الفحوصات القديمة تفضل تشتغل.
        server = ThreadingHTTPServer((host, args.port), Handler)
        SERVER_SCHEME, SERVER_PORT = "http", args.port
        return server, "http", args.port, None
    cert = tls_cert.ensure(os.path.join(DATA_DIR, "tls"))
    if cert.get("ok"):
        wanted = int(getattr(args, "tls_port", 0) or DEFAULT_TLS_PORT)
        for candidate in (wanted, wanted + 1, wanted + 2):
            try:
                server = TlsHTTPServer((host, candidate), Handler)
            except OSError:
                continue
            try:
                ctx = tls_context_for(cert)
                server.tls_context = ctx
                TLS_STATE.update({"dir": os.path.join(DATA_DIR, "tls"), "cert": cert["cert"],
                                  "key": cert["key"], "context": ctx, "host": cert.get("host", ""),
                                  "ips": cert.get("ips") or [], "trusted": bool(cert.get("trusted"))})
            except Exception as exc:
                app_log("startup", "TLS setup failed on port %d: %s" % (candidate, exc))
                try:
                    server.server_close()
                except Exception:
                    pass
                continue
            SERVER_SCHEME, SERVER_PORT = "https", candidate
            redirect = None
            if candidate != args.port:
                try:
                    RedirectToHttps.target_port = candidate
                    redirect = ThreadingHTTPServer((host, args.port), RedirectToHttps)
                    redirect.daemon_threads = True
                    threading.Thread(target=redirect.serve_forever,
                                     name="lanmonitoring-https-redirect", daemon=True).start()
                except OSError as exc:
                    app_log("startup", "HTTP redirect on port %d failed: %s" % (args.port, exc))
            app_log("startup", "HTTPS on port %d, certificate %s" % (candidate, cert["cert"]))
            return server, "https", candidate, redirect
        app_log("startup", "no TLS port free, serving plain HTTP")
    else:
        app_log("startup", "no certificate (%s), serving plain HTTP" % (cert.get("error") or "?"))
    server = ThreadingHTTPServer((host, args.port), Handler)
    SERVER_SCHEME, SERVER_PORT = "http", args.port
    return server, "http", args.port, None


def rebind_listener(allow_lan):
    """v1.7.6: بعد تغيير «الوصول من أجهزة تانية» بنقفل الاستقبال ونفتحه على العنوان الجديد.

    من غير إعادة تشغيل البرنامج، والـHTTPS شغال في الحالتين.
    """
    global SERVER_HTTPD, REDIRECT_SERVER
    args = LISTEN_ARGS
    if args is None:
        return False
    host = listener_host(allow_lan)
    for server in (SERVER_HTTPD, REDIRECT_SERVER):
        if server is not None:
            try:
                server.shutdown()
            except Exception:
                pass
            try:
                server.server_close()
            except Exception:
                pass
    SERVER_HTTPD = None
    REDIRECT_SERVER = None
    # البورت بيفضل هو هو: بنستنى لحظة عشان السوكيت القديم يتقفل خالص قبل إعادة الربط.
    time.sleep(0.25)
    try:
        server, _scheme, _port, redirect = start_http_server(args, host=host)
    except OSError as exc:
        app_log("settings", "could not listen on %s: %s" % (host, exc))
        return False
    SERVER_HTTPD, REDIRECT_SERVER = server, redirect
    threading.Thread(target=server.serve_forever, name="lanmonitoring-http", daemon=True).start()
    app_log("settings", "listening on %s (network access %s)" % (host, "on" if allow_lan else "off"))
    return True


def serve(args):
    """بيشغّل السيرفر والمراقبة على البورت اللي في args (بيستدعيه main والخدمة)."""
    # v1.6.7: نسخة واحدة بس. الترايّ والاختصار والتاسك ممكن يبدأوا نفس البرنامج
    # في نفس اللحظة، والاتنين بيكتبوا نفس الملفات — التاني بيقفل من هنا بهدوء.
    if not acquire_single_instance():
        msg = t("[Lan Monitoring] فيه نسخة شغالة بالفعل (%s) — النسخة دي هتقفل.") % (SINGLE_INSTANCE.get("name") or "")
        app_log("startup", msg)
        safe_print(msg)
        return 0

    # v1.6.7: البورت بيتحجز قبل ما أي خيط يبدأ. لو محجوز، مفيش داعي نشغّل
    # المراقبة على نفس الملفات، ومفيش داعي لصندوق رسالة في جلسة من غير سطح مكتب
    # (كان بيقف مستني للأبد لما نسخة تانية بتحاول تقوم مع SYSTEM).
    global LISTEN_ARGS, REDIRECT_SERVER, SERVER_HTTPD
    LISTEN_ARGS = args
    initial_lan = bool(_peek_setting("allow_lan", False))
    try:
        httpd, scheme, port, redirect_server = start_http_server(
            args, host=listener_host(initial_lan))
    except OSError as exc:
        app_log("startup", t("مش قادر أفتح البورت %d: %s") % (args.port, exc))
        safe_print(t("[خطأ] مش قادر أفتح البورت %d: %s") % (args.port, exc))
        safe_print(t("جرّب بورت تاني:  python monitor.py --port 8081"))
        try:
            interactive = bool(getattr(sys.stdout, "isatty", None) and sys.stdout.isatty())
        except Exception:
            interactive = False
        if interactive:
            show_fatal(t("Lan Monitoring مش قادر يفتح البورت %d.\nممكن تكون نسخة تانية شغالة بالفعل.\nالتفاصيل في logs/lanmonitoring.log") % args.port)
        return 1
    httpd.daemon_threads = True
    SERVER_HTTPD = httpd
    REDIRECT_SERVER = redirect_server
    # v1.8.5: سطر واحد في اللوج كل إقلاع — خدمة ولا لأ
    app_log("startup", "service=%s port=%d data_dir=%s"
            % ("yes" if SERVICE_RUNTIME.get("running") else "no", port, DATA_DIR))

    global STORE, MONITOR, NOTIFIER, WANMON, SYSLOG, NETDOG, SUPERVISOR
    STORE = Store(BASE_DIR, DATA_DIR)
    if MIGRATED_FROM:
        _action, _src, _names = MIGRATED_FROM
        if _action == "copy":
            log_write("data", "نقل بيانات من %s إلى %s: %s" % (_src, DATA_DIR, ", ".join(_names)))
            safe_print(t("[نقل بيانات] البيانات القديمة اتنسخت من %s لـ %s (الفولدر القديم زي ما هو).")
                       % (_src, DATA_DIR))
        else:
            log_write("data", "فولدر البيانات الجديد فيه بيانات بالفعل، فمش هننقل من %s (%s) — الجديد هو اللي شغال."
                      % (_src, ", ".join(_names)))
            safe_print(t("[نقل بيانات] فولدر البيانات الجديد فيه بيانات بالفعل — هنشتغل بيه، والقديم في %s زي ما هو.")
                       % _src)
    # v1.8.2: مرة واحدة بعد الترقية — أرشفة السجلات القديمة وتفريغها قبل ما
    # المراقبة تبدأ تكتب سجلات جديدة.
    try:
        archive_and_clear_logs(STORE)
    except Exception as exc:
        log_write("logs", "v%s: the one-time log clear did not run: %s" % (LOGS_CLEAR_VERSION, exc))
    try:
        archive_and_clear_lines_logs(STORE)
    except Exception as exc:
        log_write("logs", "v%s: the one-time lines clear did not run: %s" % (LINES_CLEAR_VERSION, exc))
    MONITOR = Monitor(STORE)
    NOTIFIER = Notifier(STORE)
    WANMON = WanMonitor(STORE)
    SYSLOG = SyslogServer(STORE)
    NETDOG = LanMonitoringDog(STORE)
    NOTIFIER.start()
    # v1.9.2: تنبيه إن السيرفيس بدأ (لو تليجرام متظبط ومفتاح السيرفيس مفتوح)
    try:
        alert_service("start")
    except Exception as exc:
        app_log("service", "start alert failed: %s" % exc)
    SYSLOG.start()
    SUPERVISOR = Supervisor(
        STORE,
        {"monitor": lambda: Monitor(STORE),
         "wan": lambda: WanMonitor(STORE),
         "watchdog": lambda: LanMonitoringDog(STORE),
         "digest": lambda: DigestScheduler(STORE),
         "autobackup": lambda: AutoBackupScheduler(STORE)},
        {"telegram": NOTIFIER, "syslog": SYSLOG},
    )
    SUPERVISOR.start_all()
    SUPERVISOR.start()
    update_start_background_check()


    ip = local_ip()
    safe_print("")
    safe_print(t("  Lan Monitoring شغال ✓"))
    safe_print("  ------------------------------------------------")
    safe_print(t("  من الكمبيوتر :  ") + "%s://127.0.0.1:%d/" % (scheme, port))
    if initial_lan and ip and ip != "127.0.0.1":
        safe_print(t("  من الموبايل   :  ") + "%s://%s:%d/" % (scheme, ip, port))
    else:
        safe_print(t("  الوصول من الشبكة مقفول — الصفحة بتفتح من الجهاز ده بس. "
                     "تقدر تفتحه من الإعدادات."))
    safe_print(t("  الأجهزة: %d   |   الفحص كل %s ثانية") % (len(STORE.hosts), STORE.settings["interval"]))
    if not STORE.has_password():
        safe_print("")
        safe_print(t("  ⚠ أول تشغيل: افتح اللينك ده واختار باسورد الأدمن"))
        safe_print(t("    قبل ما تسيب الأداة شغالة على شبكة الشركة."))
    else:
        safe_print(t("  الدخول محمي بباسورد أدمن."))
    safe_print("  ------------------------------------------------")
    safe_print(t("  اقفل الشباك ده أو اضغط Ctrl+C عشان توقف الأداة"))
    safe_print("")

    if not args.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open("%s://127.0.0.1:%d/" % (scheme, port))).start()

    threading.Thread(target=httpd.serve_forever, name="lanmonitoring-http", daemon=True).start()
    try:
        # v1.7.6: السيرفر بقى في خيط، فالخيط الرئيسي بيستنى إشارة الإقفال. من غير ده
        # request_shutdown() كانت بتقفل الاستقبال والبرنامج يفضل عايش، فالتسطيبة
        # الجديدة مش بتقدر تبدّل الملفات.
        while not SHUTDOWN.wait(0.5):
            pass
    except KeyboardInterrupt:
        safe_print(t("\n[Lan Monitoring] وقفت."))
    finally:
        if SUPERVISOR is not None:
            SUPERVISOR.stop_event.set()
        MONITOR.stop()
        if WANMON is not None:
            WANMON.stop()
        if SYSLOG is not None:
            SYSLOG.stop()
        httpd.server_close()
    return 0

def main():
    if FROZEN:
        _rc = _frozen_launcher_command(sys.argv[1:])
        if _rc is not None:
            return _rc
        sys.argv = [a for a in sys.argv if a != "--server"]
    # كل مخرجات الكونسول بتتسجل في logs/lanmonitoring.log، ولو مفيش كونسول (pythonw)
    # اللوج يبقى هو الطريق الوحيد — فالترتيب مهم: اللوج الأول، بعدين ترميز الكونسول.
    install_log_streams()
    install_crash_logging()
    # نسخ البرنامج المؤقتة اللي الهيلبر بيسيبها بعد كل تحديث بتتمسح من هنا
    cleanup_applier_dirs()
    for stream in (sys.__stdout__, sys.__stderr__):
        try:
            if stream is not None:
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    parser = argparse.ArgumentParser(description=t("Lan Monitoring — مراقبة الأجهزة والسيرفرات"))
    parser.add_argument("--host", default="0.0.0.0", help=t("العنوان اللي السيرفر يسمع عليه (افتراضي 0.0.0.0)"))
    parser.add_argument("--port", type=int, default=8080, help=t("بورت HTTP اللي بيردّ على https (افتراضي 8080)"))
    parser.add_argument("--tls-port", type=int, default=DEFAULT_TLS_PORT, help=t("بورت HTTPS (افتراضي 8443)"))
    parser.add_argument("--no-tls", action="store_true",
                        help="serve plain HTTP on --port (local tests only; the service never uses it)")
    parser.add_argument("--no-browser", action="store_true", help=t("ميفتحش المتصفح لوحده"))
    parser.add_argument("--check-tls", action="store_true", help="fetch the GitHub API over TLS and report (build check)")
    parser.add_argument("--update-check", action="store_true", help="check for a newer release, print JSON, exit (tray)")
    parser.add_argument("--update-apply", action="store_true", help="download and install the newer release, then exit (tray)")
    parser.add_argument("--launch-setup", default="", help="hand a setup file to the signed-in user's session and print the result (build check)")
    parser.add_argument("--report", default="", help="write the update result as JSON to this path (tray)")
    parser.add_argument("--install-task", action="store_true", help="register the boot task that runs as SYSTEM (administrator shell)")
    parser.add_argument("--remove-task", action="store_true", help="remove the boot task (administrator shell)")
    parser.add_argument("--task-status", action="store_true", help="print the boot task state as JSON and exit")
    parser.add_argument("--data-dir", default="", help="data folder to use (the service passes the user's folder)")
    parser.add_argument("--install-service", action="store_true", help="register the Windows service (administrator shell)")
    parser.add_argument("--install-watchdog", action="store_true", help="install the 5-minute service watchdog task (administrator shell)")
    parser.add_argument("--remove-watchdog", action="store_true", help="remove the service watchdog task")
    parser.add_argument("--watchdog-status", action="store_true", help="print the watchdog task state")
    parser.add_argument("--service-watchdog", action="store_true", help="run the watchdog check once (used by the task)")
    parser.add_argument("--remove-service", action="store_true", help="stop and remove the Windows service (administrator shell)")
    parser.add_argument("--service-status", action="store_true", help="print the Windows service state as JSON and exit")
    parser.add_argument("--keep-task", action="store_true", help="do not remove the scheduled task when installing the service")
    parser.add_argument("--no-start", action="store_true", help="register the service without starting it now")
    parser.add_argument("--service", action="store_true", help="run as the Windows service (started by the service manager)")
    parser.add_argument("--restart-service", action="store_true", help="stop and start the service, then exit (restart helper)")
    args = parser.parse_args()
    # البورت اللي البرنامج شغال عليه فعلًا: الهيلبر بيرجّع النسخة الجديدة عليه
    # وبينتظر عليه، فمينفعش يبقى رقم مفترض من بره.
    os.environ["LANMON_PORT"] = str(args.port)

    if args.restart_service:
        return restart_service_cli()

    if args.update_check or args.update_apply:
        payload = update_cli_run(args.update_apply, args.report)
        safe_print(json.dumps(payload))
        return 0 if payload.get("ok") else 4

    if args.launch_setup:
        payload = launch_setup_cli(args.launch_setup, sys.argv[1:], args.report)
        safe_print(json.dumps(payload, ensure_ascii=False))
        return 0 if payload.get("ok") else 7

    if args.install_task or args.remove_task or args.task_status:
        if args.task_status:
            payload = dict(scheduled_task_status())
            payload["ok"] = True
        else:
            ok, message = install_scheduled_task() if args.install_task else remove_scheduled_task()
            payload = {"ok": bool(ok), "message": message, "task": TASK_NAME, "data_dir": DATA_DIR}
        payload["current"] = APP_VERSION
        safe_print(json.dumps(payload, ensure_ascii=False))
        if args.report:
            try:
                with open(args.report, "w", encoding="utf-8") as fh:
                    json.dump(payload, fh, ensure_ascii=False)
            except Exception:
                pass
        return 0 if payload.get("ok") else 6

    if args.check_tls:
        result = tls_selftest()
        report = os.environ.get("LANMON_TLS_REPORT") or ""
        line = ("TLS OK  url=%s  bytes=%d  status=%s  ca=%s" % (result["url"], result.get("bytes", 0),
                                                              result.get("status") or "-", result.get("ca") or "(none)")
                if result.get("ok") else
                "TLS FAIL  url=%s  reason=%s  error=%s  ca=%s" % (result["url"], result.get("reason"),
                                                                  result.get("error"), result.get("ca") or "(none)"))
        log_write("tls", line)
        if report:
            try:
                with open(report, "w", encoding="utf-8") as fh:
                    fh.write(line + "\n")
            except Exception:
                pass
        safe_print(line)
        return 0 if result.get("ok") else 3

    if args.service_watchdog:
        return service_watchdog()
    if args.install_watchdog or args.remove_watchdog or args.watchdog_status:
        if args.watchdog_status:
            payload = dict(watchdog_status())
            payload["ok"] = True
        elif args.install_watchdog:
            ok, message = install_watchdog(DATA_DIR)
            payload = {"ok": bool(ok), "message": message, "task": WATCHDOG_TASK,
                       "data_dir": DATA_DIR}
        else:
            ok, message = remove_watchdog()
            payload = {"ok": bool(ok), "message": message, "task": WATCHDOG_TASK}
        if args.json:
            print(json.dumps(payload, ensure_ascii=False))
        else:
            print(payload)
        return 0 if payload.get("ok") else 1

    if args.install_service or args.remove_service or args.service_status:
        if args.service_status:
            payload = dict(service_status())
            payload["ok"] = True
        else:
            if args.install_service:
                ok, message, extra = install_service(remove_task=not args.keep_task,
                                                     port=args.port, start_now=not args.no_start)
            else:
                ok, message, extra = remove_service()
            payload = {"ok": bool(ok), "message": message, "service": SERVICE_NAME,
                       "data_dir": DATA_DIR}
            payload.update(extra or {})
        payload["current"] = APP_VERSION
        safe_print(json.dumps(payload, ensure_ascii=False))
        if args.report:
            try:
                with open(args.report, "w", encoding="utf-8") as fh:
                    json.dump(payload, fh, ensure_ascii=False)
            except Exception:
                pass
        return 0 if payload.get("ok") else 6

    # v1.7.0: الخدمة نفسها. الـSCM هو اللي بيبدأ العملية دي بالأمر --service.
    if args.service:
        # v1.7.2: من هنا ورايح البرنامج عارف إنه هو الخدمة، فالبدء مع ويندوز
        # بيتقال عنه «مدار بالخدمة» بدل ما نحاول نكتب اختصار في بروفايل SYSTEM.
        SERVICE_RUNTIME["running"] = True
        return run_as_service(lambda: serve(args), host=args.host, port=args.port)

    return serve(args)


def write_startup_error(text):
    """بيكتب سبب فشل التشغيل في %APPDATA%\\LanMonitoring\\logs\\startup-error.log ويرجّع المسار."""
    try:
        folder = os.path.join(_user_data_root(), APP_SLUG, "logs")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "startup-error.log")
        head = "%s  v%s  frozen=%s  exe=%s  meipass=%s  python=%s  platform=%s\n" % (
            datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), APP_VERSION, FROZEN,
            sys.executable, getattr(sys, "_MEIPASS", ""), sys.version.split()[0], sys.platform)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(head + text + "\n\n")
        return path
    except Exception:
        return ""


if __name__ == "__main__":
    try:
        _rc = main()
    except SystemExit:
        raise
    except BaseException:
        _log_path = write_startup_error(traceback.format_exc())
        show_fatal("Lan Monitoring failed to start.\n\nDetails were saved to:\n%s" % (_log_path or "(could not write the log)"))
        _rc = 1
    sys.exit(_rc)
