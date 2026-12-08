"""Attendance reminder bot with 30-minute escalation for Ilham and Nia.

Runs through GitHub Actions between 16:30 and 21:00 WIB, Monday to Friday.
Indonesian national holidays and joint leave days are skipped. On Nia's
school-holiday dates, only Ilham is expected and reminded.
State (who replied, Telegram update offset, last send time) is stored in
state.json in the same repository.
"""

import base64
import datetime as dt
import json
import os
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

WIB = ZoneInfo("Asia/Jakarta")
BOT_TOKEN = os.environ["BOT_TOKEN"]
CHAT_ID = int(os.environ["CHAT_ID"])
ILHAM_ID = int(os.environ["ILHAM_ID"])
NIA_ID = int(os.environ["NIA_ID"])
NIA_ID_2 = int(os.environ.get("NIA_ID_2", "0") or 0)
GH_TOKEN = os.environ["GH_TOKEN"]
REPO = os.environ["REPO"]

STATE_FILE = "state.json"
HOLIDAY_FILE = "holidays.json"
NIA_OFF_FILE = "nia_off.json"
START_HOUR, START_MINUTE = 16, 30
END_HOUR, END_MINUTE = 21, 30  # final 21:00 slot, with grace for late triggers
SLOT_SECONDS = 30 * 60  # at most one reminder per 30-minute slot

FIRST_REMINDERS = [
    # English
    "⏰ Friendly check-in reminder\n\nHi {who}, hope your day’s going well! Have you had a chance to check in today? Just drop a quick reply here when you can ✅",
    "⏰ A little check-in nudge\n\nHey {who}, just checking in with a smile 😊 Have you done your check-in yet? A quick reply here would be lovely ✅",
    "⏰ Gentle reminder\n\nHi {who}, hope you’re having a nice afternoon! Don’t forget to check in — just send a quick message here when you’re ready ✅",
    "⏰ Warm check-in time\n\nHey {who}, sending a little reminder your way! Have you checked in today? Let us know with a quick reply 💛",
    "⏰ Quick hello & reminder\n\nHi {who}, hope everything’s going smoothly! When you get a moment, please check in with a short reply here ✅",
    "⏰ Friendly ping\n\nHey {who}, just a warm little ping! Have you checked in for today? A quick “done” here would be perfect 😊",
    "⏰ Sweet reminder\n\nHi {who}, hope you’re doing great today! Please remember to check in — we’d love to hear from you here ✅",
    "⏰ Check-in time\n\nHey {who}, hope your afternoon is treating you kindly! Have you checked in yet? Drop a quick reply when you can 🌼",
    "⏰ Little reminder from home\n\nHi {who}, just a cozy reminder to check in today. A small reply here is all we need ✅",
    "⏰ Afternoon check-in\n\nHey {who}, hope you’re having a good one! Please check in when you have a moment — we’re cheering for you 💫",
    # Indonesian
    "⏰ Pengingat check-in hangat\n\nHai {who}, semoga harimu menyenangkan ya! Sudah sempat check-in belum? Balas sebentar di sini kalau sudah ✅",
    "⏰ Ngingetin dengan sayang\n\nHai {who}, semoga soremu enak! Jangan lupa check-in ya, cukup balas singkat di grup ini 😊",
    "⏰ Pengingat kecil buat kamu\n\nHalo {who}, semoga hari ini baik-baik saja! Sudah check-in belum? Yuk, balas di sini sebentar ya ✅",
    "⏰ Check-in yuk\n\nHai {who}, semoga lagi lancar-lancar ya! Kalau sudah check-in, kabari dengan balasan singkat di sini ya 💛",
    "⏰ Pengingat sore yang hangat\n\nHalo {who}, semoga soremu nyaman! Sudah absen/check-in hari ini? Tinggal balas sebentar di sini ya ✅",
    "⏰ Halo dari rumah\n\nHai {who}, ngingetin dengan lembut nih 😊 Sudah check-in belum? Balas cepat di sini ya kalau sudah ✅",
    "⏰ Pengingat manis\n\nHalo {who}, semoga harimu penuh hal baik! Jangan lupa check-in ya, cukup satu balasan singkat di sini 🌼",
    "⏰ Yuk check-in\n\nHai {who}, semoga semuanya berjalan baik! Sudah check-in hari ini? Kasih kabar sebentar di sini ya ✅",
    "⏰ Reminder hangat\n\nHalo {who}, semoga sore ini menyenangkan! Kalau sudah check-in, yuk balas singkat di grup ini ya 💫",
    "⏰ Sapa hangat sore ini\n\nHai {who}, cuma mau ngingetin dengan sayang: sudah check-in belum? Balas di sini ya kalau sudah ✅",
    # Arabic
    "⏰ تذكير لطيف بالحضور\n\nمرحبًا {who}، أتمنى أن يكون يومكم جميلًا! هل سجّلتم الحضور اليوم؟ ردّوا هنا سريعًا عندما تستطيعون ✅",
    "⏰ تذكير دافئ\n\nأهلًا {who}، أتمنى لكم مساءً لطيفًا! لا تنسوا تسجيل الحضور، يكفي رد قصير هنا 😊",
    "⏰ لمسة تذكير محبّة\n\nمرحبًا {who}، نذكّركم بلطف بتسجيل الحضور اليوم. ردّوا علينا هنا عندما يتسنّى لكم ✅",
    "⏰ وقت تسجيل الحضور\n\nأهلًا {who}، أتمنى أن يكون يومكم سلسًا! هل سجّلتم حضوركم؟ ننتظر ردًا قصيرًا منكم هنا 💛",
    "⏰ تذكير صغير وودود\n\nمرحبًا {who}، مجرد تذكير لطيف! إذا سجلتم الحضور، أرسلوا ردًا سريعًا هنا ✅",
    "⏰ تحية وتذكير\n\nأهلًا {who}، أتمنى لكم وقتًا طيبًا! هل تم تسجيل الحضور اليوم؟ ردّوا هنا بكلمة قصيرة 🌼",
    "⏰ تذكير المساء\n\nمرحبًا {who}، نرسل لكم تذكيرًا دافئًا بتسجيل الحضور. بانتظار ردكم اللطيف هنا ✅",
    "⏰ تنبيه لطيف\n\nأهلًا {who}، نتمنى لكم يومًا سعيدًا! لا تنسوا تسجيل الحضور، وردّ بسيط هنا يكفي 😊",
    "⏰ تذكير بحب\n\nمرحبًا {who}، فقط نذكّركم بلطف: هل سجّلتم الحضور؟ يسعدنا ردّكم هنا ✅",
    "⏰ رسالة صغيرة ودافئة\n\nأهلًا {who}، أتمنى أن يكون كل شيء بخير! سجلتم الحضور؟ اتركوا لنا ردًا سريعًا هنا 💫",
]

FOLLOWUP_REMINDERS = [
    # English
    "⏰ Just a friendly nudge\n\nStill waiting to hear from: {who}.\nNo worries — just send a quick reply here when you’re ready ✅",
    "⏰ Gentle follow-up\n\nHaven’t heard from {who} yet.\nWhenever you get a chance, a quick check-in reply here would be great 😊",
    "⏰ Little reminder\n\nStill waiting on: {who}.\nHope everything’s okay! Please drop a quick check-in message when you can 💛",
    "⏰ Warm nudge\n\nWe’re still missing a check-in from: {who}.\nJust a small reply here is all that’s needed ✅",
    "⏰ Friendly check-in ping\n\n{who}, we’re still waiting to hear from you.\nNo rush — just pop in a quick reply when you’re free 🌼",
    "⏰ Soft reminder\n\nStill no check-in from: {who}.\nSending a gentle nudge your way — please reply here when you can ✅",
    "⏰ Quick follow-up\n\nWe haven’t heard from {who} yet.\nA tiny reply here will do the trick! 😊",
    "⏰ Cozy reminder\n\nStill waiting for: {who}.\nHope your day is going well — please check in with a quick message here 💫",
    "⏰ Just checking in again\n\n{who}, we’re still looking out for your check-in.\nSend a quick reply here whenever it’s convenient ✅",
    "⏰ Kind reminder\n\nStill missing: {who}.\nNo pressure, just a little reminder to check in when you can 💛",
    # Indonesian
    "⏰ Ngingetin lagi dengan lembut\n\nYang belum balas: {who}.\nNggak apa-apa, kapan sempat langsung balas singkat di sini ya ✅",
    "⏰ Follow-up hangat\n\nMasih nunggu kabar dari: {who}.\nSemoga semuanya baik — jangan lupa check-in ya 😊",
    "⏰ Reminder kecil lagi\n\nBelum ada balasan dari: {who}.\nKalau sudah sempat, yuk balas sebentar di sini ya 💛",
    "⏰ Nudge sayang\n\nYang belum check-in: {who}.\nSantai aja, tapi jangan lupa kabari di sini ya kalau sudah ✅",
    "⏰ Masih nunggu nih\n\nKami masih menunggu balasan dari: {who}.\nBalas singkat saja di sini kalau sudah check-in ya 🌼",
    "⏰ Pengingat lembut\n\nBelum dengar kabar dari: {who}.\nSemoga harinya lancar! Jangan lupa balas di sini ya ✅",
    "⏰ Cek-in lagi yuk\n\nYang masih belum balas: {who}.\nTinggal satu balasan singkat kok, ditunggu ya 😊",
    "⏰ Reminder hangat sore ini\n\nMasih belum ada check-in dari: {who}.\nKalau sudah siap, balas cepat di sini ya 💫",
    "⏰ Ngingetin pelan-pelan\n\nBelum check-in: {who}.\nNggak buru-buru kok, tapi jangan lupa ya. Balas di sini kalau sudah ✅",
    "⏰ Masih ditunggu\n\nKami masih nunggu {who} untuk check-in.\nKabarin lewat balasan singkat di sini ya, terima kasih 💛",
    # Arabic
    "⏰ تذكير لطيف مرة أخرى\n\nما زلنا ننتظر رد: {who}.\nلا بأس، ردّوا هنا عندما تكونون جاهزين ✅",
    "⏰ متابعة ودودة\n\nلم يصلنا تسجيل حضور من: {who}.\nنتمنى أن يكون كل شيء بخير! ننتظر ردًا قصيرًا منكم 😊",
    "⏰ تذكير بسيط\n\nما زال الانتظار لـ: {who}.\nعندما يتسنّى لكم الوقت، أرسلوا ردًا سريعًا هنا 💛",
    "⏰ دفعة لطيفة\n\nننتظر تسجيل الحضور من: {who}.\nيكفي رد قصير هنا عندما تكونون مستعدين ✅",
    "⏰ تذكير ناعم\n\nلم نسمع بعد من: {who}.\nأرسلوا لنا رسالة قصيرة هنا عند الإمكان 🌼",
    "⏰ متابعة دافئة\n\nما زلنا بانتظار: {who}.\nتذكير لطيف فقط — ردّوا هنا عندما يناسبكم ✅",
    "⏰ تنبيه ودي\n\nلا يزال {who} لم يسجل الحضور.\nرد صغير هنا سيكون كافيًا 😊",
    "⏰ رسالة تذكير لطيفة\n\nننتظر ردًا من: {who}.\nنتمنى لكم وقتًا طيبًا، ولا تنسوا الرد هنا 💫",
    "⏰ نذكّركم بلطف\n\nما زال ناقصنا تسجيل حضور: {who}.\nبانتظار ردكم القصير هنا ✅",
    "⏰ تذكير محبّة\n\nلا يزال {who} على قائمة الانتظار.\nردّوا لنا هنا بكلمة بسيطة عندما تستطيعون 💛",
]

THANK_YOU_MESSAGES = [
    # English
    "✅ All checked in!\n\nThank you, Ilham and Nia — really appreciate you both. Have a lovely rest of your day!",
    "✅ Everyone’s checked in!\n\nThanks so much, Ilham and Nia! So glad to hear from you both. Have a cozy evening 💛",
    "✅ All done!\n\nBig thanks to Ilham and Nia for checking in. Wishing you both a wonderful rest of the day!",
    "✅ Check-in complete!\n\nThank you, Ilham and Nia — you’re the best! Have a warm and relaxing evening 😊",
    "✅ All set!\n\nThanks, Ilham and Nia! Appreciate you both checking in. Enjoy the rest of your day 🌼",
    "✅ We’re all good!\n\nThank you both, Ilham and Nia. So happy to have you checked in — have a lovely evening!",
    "✅ Done and dusted!\n\nThanks a lot, Ilham and Nia! Really appreciate the quick check-in. Have a great rest of your day 💫",
    "✅ All checked in!\n\nWarm thanks to Ilham and Nia. Hope the rest of your evening is peaceful and nice!",
    "✅ Complete!\n\nThank you, Ilham and Nia, for checking in. Sending you both good vibes for the rest of the day 😊",
    "✅ All here!\n\nThanks, Ilham and Nia! Lovely to hear from you both — have a beautiful evening 💛",
    # Indonesian
    "✅ Sudah lengkap!\n\nTerima kasih, Ilham dan Nia — senang banget sudah check-in semua. Semoga malamnya menyenangkan ya!",
    "✅ Semua sudah hadir!\n\nMakasih banyak, Ilham dan Nia! Kalian keren. Selamat lanjut istirahat dan semoga harinya indah 💛",
    "✅ Check-in beres!\n\nTerima kasih ya, Ilham dan Nia. Senang dengar kabarnya — semoga sisa harinya hangat dan nyaman 😊",
    "✅ Lengkap semua!\n\nMakasih Ilham dan Nia sudah check-in. Semoga malam kalian menyenangkan dan penuh ketenangan 🌼",
    "✅ Sudah absen semua!\n\nTerima kasih banyak, Ilham dan Nia! Semoga sisa hari ini berjalan baik dan menyenangkan ya 💫",
    "✅ Sip, lengkap!\n\nMakasih ya Ilham dan Nia sudah kabari. Semoga malamnya enak dan hati tetap hangat 😊",
    "✅ Semua sudah check-in!\n\nTerima kasih, Ilham dan Nia. Senang semuanya sudah lengkap — selamat menikmati sisa hari ini!",
    "✅ Beres semua!\n\nMakasih banyak buat Ilham dan Nia. Semoga malam ini tenang, nyaman, dan menyenangkan 💛",
    "✅ Lengkap!\n\nTerima kasih Ilham dan Nia sudah check-in hari ini. Semoga sisa harinya manis dan menyenangkan ya 🌼",
    "✅ Sudah komplit!\n\nMakasih ya, Ilham dan Nia! Senang banget kalian sudah check-in. Semoga malamnya indah 💫",
    # Arabic
    "✅ تم تسجيل الحضور!\n\nشكرًا لكما، إلهام ونيا — سعدنا جدًا بردّكما. نتمنى لكما بقية يوم لطيفة!",
    "✅ اكتمل الحضور!\n\nشكرًا جزيلًا، إلهام ونيا! سعدنا بسماع أخباركما. نتمنى لكما أمسية جميلة 💛",
    "✅ تمّت المتابعة!\n\nشكرًا لكما، إلهام ونيا، على تسجيل الحضور. نتمنى لكما بقية يوم هادئة وممتعة 😊",
    "✅ الجميع حاضر!\n\nشكرًا إلهام ونيا! نقدّر تجاوبكما. نتمنى لكما أمسية دافئة وجميلة 🌼",
    "✅ اكتمل كل شيء!\n\nشكرًا من القلب، إلهام ونيا. سعدنا بتسجيل حضوركما — أتمنى لكما وقتًا ممتعًا 💫",
    "✅ تم الحضور!\n\nشكرًا لكما، إلهام ونيا. وجودكما يسعدنا دائمًا — نتمنى لكما بقية يوم رائعة!",
    "✅ اكتمل التسجيل!\n\nشكرًا جزيلاً إلهام ونيا! نتمنى لكما مساءً هادئًا وسعيدًا 😊",
    "✅ كل شيء تمام!\n\nشكرًا لكما، إلهام ونيا، على الرد السريع. أتمنى لكما بقية يوم مليئة بالراحة 💛",
    "✅ تم!\n\nشكرًا إلهام ونيا، سعدنا بتسجيل حضوركما اليوم. نتمنى لكما أمسية لطيفة وجميلة 🌼",
    "✅ الحضور مكتمل!\n\nشكرًا لكما، إلهام ونيا. ممتنون لكما — نتمنى لكما بقية يوم سعيدة 💫",
]

# Used only on Nia's school-holiday dates, when Ilham is the only person
# expected. These messages name Ilham alone so Nia is not asked to reply.
THANK_YOU_SOLO_MESSAGES = [
    # English
    "✅ You’re all set!\n\nThank you, Ilham — really appreciate the check-in. Have a lovely rest of your day!",
    "✅ Check-in complete!\n\nThanks so much, Ilham! Glad to hear from you. Enjoy a cozy evening 💛",
    "✅ All done!\n\nBig thanks to Ilham for checking in. Wishing you a wonderful rest of the day!",
    "✅ You’re checked in!\n\nThank you, Ilham — you’re the best! Have a warm and relaxing evening 😊",
    "✅ All set!\n\nThanks, Ilham! Appreciate you checking in. Enjoy the rest of your day 🌼",
    "✅ We’re all good!\n\nThank you, Ilham. So happy to have you checked in — have a lovely evening!",
    "✅ Done and dusted!\n\nThanks a lot, Ilham! Really appreciate the quick check-in. Have a great rest of your day 💫",
    "✅ You’re all checked in!\n\nWarm thanks to Ilham. Hope the rest of your evening is peaceful and nice!",
    "✅ Complete!\n\nThank you, Ilham, for checking in. Sending you good vibes for the rest of the day 😊",
    "✅ All here!\n\nThanks, Ilham! Lovely to hear from you — have a beautiful evening 💛",
    # Indonesian
    "✅ Sudah lengkap!\n\nTerima kasih, Ilham — senang banget sudah check-in. Semoga malamnya menyenangkan ya!",
    "✅ Kamu sudah hadir!\n\nMakasih banyak, Ilham! Kamu keren. Selamat lanjut istirahat dan semoga harinya indah 💛",
    "✅ Check-in beres!\n\nTerima kasih ya, Ilham. Senang dengar kabarnya — semoga sisa harinya hangat dan nyaman 😊",
    "✅ Lengkap sudah!\n\nMakasih Ilham sudah check-in. Semoga malamnya menyenangkan dan penuh ketenangan 🌼",
    "✅ Sudah absen!\n\nTerima kasih banyak, Ilham! Semoga sisa hari ini berjalan baik dan menyenangkan ya 💫",
    "✅ Sip, beres!\n\nMakasih ya Ilham sudah kabari. Semoga malamnya enak dan hati tetap hangat 😊",
    "✅ Kamu sudah check-in!\n\nTerima kasih, Ilham. Senang semuanya sudah lengkap — selamat menikmati sisa hari ini!",
    "✅ Beres semua!\n\nMakasih banyak buat Ilham. Semoga malam ini tenang, nyaman, dan menyenangkan 💛",
    "✅ Lengkap!\n\nTerima kasih Ilham sudah check-in hari ini. Semoga sisa harinya manis dan menyenangkan ya 🌼",
    "✅ Sudah komplit!\n\nMakasih ya, Ilham! Senang banget kamu sudah check-in. Semoga malamnya indah 💫",
    # Arabic
    "✅ تم تسجيل حضورك!\n\nشكرًا لك، إلهام — سعدنا جدًا بردّك. نتمنى لك بقية يوم لطيفة!",
    "✅ اكتمل الحضور!\n\nشكرًا جزيلًا، إلهام! سعدنا بسماع أخبارك. نتمنى لك أمسية جميلة 💛",
    "✅ تمّت المتابعة!\n\nشكرًا لك، إلهام، على تسجيل الحضور. نتمنى لك بقية يوم هادئة وممتعة 😊",
    "✅ أنت حاضر!\n\nشكرًا إلهام! نقدّر تجاوبك. نتمنى لك أمسية دافئة وجميلة 🌼",
    "✅ اكتمل كل شيء!\n\nشكرًا من القلب، إلهام. سعدنا بتسجيل حضورك — أتمنى لك وقتًا ممتعًا 💫",
    "✅ تم الحضور!\n\nشكرًا لك، إلهام. وجودك يسعدنا دائمًا — نتمنى لك بقية يوم رائعة!",
    "✅ اكتمل التسجيل!\n\nشكرًا جزيلاً إلهام! نتمنى لك مساءً هادئًا وسعيدًا 😊",
    "✅ كل شيء تمام!\n\nشكرًا لك، إلهام، على الرد السريع. أتمنى لك بقية يوم مليئة بالراحة 💛",
    "✅ تم!\n\nشكرًا إلهام، سعدنا بتسجيل حضورك اليوم. نتمنى لك أمسية لطيفة وجميلة 🌼",
    "✅ الحضور مكتمل!\n\nشكرًا لك، إلهام. ممتنون لك — نتمنى لك بقية يوم سعيدة 💫",
]


def daily_pick(options, today, purpose):
    """Pick one message variant deterministically for the given day."""
    return random.Random(f"{today}:{purpose}").choice(options)


def env_flag(name):
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes"}


DRY_RUN = env_flag("DRY_RUN")
FORCE = env_flag("FORCE")

# Order matters: Ilham first, then Nia.
# Nia has two accounts; a reply from either one counts as a reply from Nia.
PEOPLE = {ILHAM_ID: "Ilham", NIA_ID: "Nia"}
if NIA_ID_2:
    PEOPLE[NIA_ID_2] = "Nia"

ALL_PEOPLE = list(dict.fromkeys(PEOPLE.values()))


def load_holidays():
    """Load the tracked holiday calendar, failing open with a warning."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), HOLIDAY_FILE)
    try:
        with open(path, encoding="utf-8") as handle:
            holidays = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"WARNING: could not load {HOLIDAY_FILE}: {exc}")
        return {}
    if not isinstance(holidays, dict):
        print(f"WARNING: {HOLIDAY_FILE} must contain a JSON object; ignoring it")
        return {}
    return holidays


HOLIDAYS = load_holidays()


def load_nia_off():
    """Load Nia's school-holiday ranges, failing open with a warning."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), NIA_OFF_FILE)
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"WARNING: could not load {NIA_OFF_FILE}: {exc}")
        return []
    if not isinstance(data, dict) or not isinstance(data.get("ranges"), list):
        print(
            f"WARNING: {NIA_OFF_FILE} must contain an object with a 'ranges' list; "
            "ignoring it"
        )
        return []

    ranges = []
    for item in data["ranges"]:
        try:
            start = dt.date.fromisoformat(item["start"])
            end = dt.date.fromisoformat(item["end"])
            name = str(item.get("name") or "school holiday")
        except (KeyError, TypeError, ValueError) as exc:
            print(
                f"WARNING: skipping invalid range in {NIA_OFF_FILE}: "
                f"{item!r} ({exc})"
            )
            continue
        if start > end:
            print(
                f"WARNING: skipping reversed range in {NIA_OFF_FILE}: {item!r}"
            )
            continue
        ranges.append((start, end, name))
    return ranges


NIA_OFF_RANGES = load_nia_off()


def nia_off_reason(today):
    """Return Nia's school-holiday name for today, or None on a workday."""
    for start, end, name in NIA_OFF_RANGES:
        if start <= today <= end:
            return name
    return None


def telegram(method, params=None):
    """Call the Bot API, retrying briefly when rate limited."""
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/{method}"
    data = urllib.parse.urlencode(params or {}).encode()
    for attempt in range(4):
        request = urllib.request.Request(url, data=data)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode(errors="replace")
            if exc.code == 429 and attempt < 3:
                try:
                    delay = json.loads(body).get("parameters", {}).get("retry_after", 5)
                except ValueError:
                    delay = 5
                time.sleep(min(int(delay) + 1, 30))
                continue
            raise RuntimeError(f"Telegram {method} failed: {exc.code} {body[:200]}") from exc


def github(method, path, payload=None):
    """Read or write a file through the GitHub contents API."""
    url = f"https://api.github.com/repos/{REPO}/{path}"
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {
        "Authorization": f"Bearer {GH_TOKEN}",
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
    }
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code == 404 and method == "GET":
            return None
        body = exc.read().decode(errors="replace")
        raise RuntimeError(f"GitHub {method} {path} failed: {exc.code} {body[:200]}") from exc


def read_state():
    file_info = github("GET", f"contents/{STATE_FILE}")
    if not file_info:
        return {"date": "", "offset": 0, "replied": [], "last_sent": 0, "thanked": False}, None
    state = json.loads(base64.b64decode(file_info["content"]).decode())
    return state, file_info["sha"]


def write_state(state, sha):
    payload = {
        "message": "Update attendance reminder state",
        "content": base64.b64encode(json.dumps(state).encode()).decode(),
        "branch": "main",
    }
    if sha:
        payload["sha"] = sha
    github("PUT", f"contents/{STATE_FILE}", payload)


def main():
    now = dt.datetime.now(WIB)
    today = now.date().isoformat()

    holiday = HOLIDAYS.get(today)
    if holiday:
        if isinstance(holiday, dict):
            kind = holiday.get("type", "holiday").replace("_", " ")
            name = holiday.get("name", "Holiday")
        else:
            kind, name = "holiday", str(holiday)
        print(f"{now:%Y-%m-%d %H:%M WIB} | {kind}: {name} | skipped, no reminders sent")
        return

    # National holidays skip everyone. On Nia's school holidays, Ilham still
    # receives reminders; Nia is simply not expected or named.
    nia_off = nia_off_reason(now.date())
    expected = ["Ilham"] if nia_off else ALL_PEOPLE

    day_start = dt.datetime.combine(
        now.date(), dt.time(START_HOUR, START_MINUTE), tzinfo=WIB
    ).timestamp()

    state, sha = read_state()
    first_run = state.get("date") != today
    if first_run:
        state = {
            "date": today,
            "offset": state.get("offset", 0),
            "replied": [],
            "last_sent": 0,
            "last_slot": -1,
            "thanked": False,
        }

    # In dry-run mode, read updates without an offset so Telegram does not
    # acknowledge them. Otherwise a later real run would never see those replies.
    params = {} if DRY_RUN else {"offset": state.get("offset", 0)}
    updates = telegram("getUpdates", params).get("result", [])
    if updates and not DRY_RUN:
        state["offset"] = max(item["update_id"] for item in updates) + 1

    for item in updates:
        message = item.get("message") or item.get("edited_message") or {}
        if not message:
            continue
        sender = message.get("from", {})
        if sender.get("is_bot"):
            continue
        if message.get("chat", {}).get("id") != CHAT_ID:
            continue
        if message.get("date", 0) < day_start:
            continue
        name = PEOPLE.get(sender.get("id"))
        if name and name not in state["replied"]:
            state["replied"].append(name)

    # Nia's replies are still recorded, but only expected people count toward
    # pending reminders and the thank-you.
    pending = [name for name in expected if name not in state["replied"]]
    slot = int(now.timestamp() // SLOT_SECONDS)
    slot_ready = slot > state.get("last_slot", -1)
    in_window = dt.time(START_HOUR, START_MINUTE) <= now.time() <= dt.time(END_HOUR, END_MINUTE)
    allowed = in_window or FORCE

    sent = False
    if pending and (first_run or slot_ready or FORCE) and allowed:
        who = ", ".join(pending)
        if first_run:
            text = daily_pick(FIRST_REMINDERS, today, "first").format(who=who)
        else:
            text = daily_pick(FOLLOWUP_REMINDERS, today, "followup").format(who=who)
        if not DRY_RUN:
            telegram("sendMessage", {"chat_id": CHAT_ID, "text": text})
            state["last_sent"] = now.timestamp()
            state["last_slot"] = slot
        sent = not DRY_RUN

    just_completed = not pending and not state.get("thanked", False)
    if just_completed and allowed:
        if nia_off:
            text = daily_pick(THANK_YOU_SOLO_MESSAGES, today, "thanks_solo")
        else:
            text = daily_pick(THANK_YOU_MESSAGES, today, "thanks")
        if not DRY_RUN:
            telegram("sendMessage", {"chat_id": CHAT_ID, "text": text})
            state["thanked"] = True
            state["last_sent"] = now.timestamp()
            state["last_slot"] = slot
        sent = not DRY_RUN

    if not DRY_RUN:
        write_state(state, sha)
    print(
        f"{now:%Y-%m-%d %H:%M WIB} | expected: {expected} | "
        f"replied: {state['replied'] or '-'} | pending: {pending or '-'} | "
        f"thanked: {state.get('thanked', False)} | nia_off: {nia_off or '-'} | "
        f"slot: {slot} | sent: {sent} | dry_run: {DRY_RUN}"
    )


if __name__ == "__main__":
    main()
