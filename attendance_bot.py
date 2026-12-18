"""Attendance reminder bot with 30-minute escalation for Ilham and Nia.

Runs through GitHub Actions daily at 08:00 WIB (missed previous workday check)
and Monday to Friday between 16:30 and 21:00 WIB (daily check-in reminders).
Both Ilham and Nia work Monday to Friday, excluding Indonesian national
holidays and joint leave days (plus Nia's school-holiday dates for Nia).
At 08:00 WIB, Ilham's missed-attendance check runs even on holidays/weekends
(e.g., Saturday 08:00 after a missed Friday), while Nia's missed-attendance
check runs only on Nia's working days.
State (who replied, recent daily history, missed-notification markers, Telegram
update offset, last send slot) is stored in state.json in the same repository.
"""

import base64
import copy
from dataclasses import dataclass
import datetime as dt
import json
import os
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

try:
    WIB = ZoneInfo("Asia/Jakarta")
except ZoneInfoNotFoundError:
    WIB = dt.timezone(dt.timedelta(hours=7), "WIB")

STATE_FILE = "state.json"
HOLIDAY_FILE = "holidays.json"
NIA_OFF_FILE = "nia_off.json"

START_HOUR, START_MINUTE = 16, 30
END_HOUR, END_MINUTE = 21, 30  # final 21:00 slot, with grace for late triggers
MORNING_START_HOUR, MORNING_START_MINUTE = 8, 0
MORNING_END_HOUR, MORNING_END_MINUTE = 9, 30  # 90-min grace for GitHub Actions delays
SLOT_SECONDS = 30 * 60  # at most one reminder per 30-minute slot
WINDOW_EARLY_GRACE_SECONDS = 2 * 60  # accept triggers up to 2 min before window start
SLOT_TOLERANCE_SECONDS = 2 * 60  # avoid skipping a slot on early cron jitter
REPLY_EARLY_MINUTES = 30  # count replies starting from 16:00 WIB
HISTORY_RETENTION_DAYS = 60  # keep enough days across multi-week school breaks
MAX_API_ATTEMPTS = 4
RETRYABLE_HTTP_CODES = {429, 500, 502, 503, 504}

INDONESIAN_DAYS = (
    "Senin",
    "Selasa",
    "Rabu",
    "Kamis",
    "Jumat",
    "Sabtu",
    "Minggu",
)
INDONESIAN_MONTHS = (
    "Januari",
    "Februari",
    "Maret",
    "April",
    "Mei",
    "Juni",
    "Juli",
    "Agustus",
    "September",
    "Oktober",
    "November",
    "Desember",
)

FIRST_REMINDERS = [
    # English
    "⏰ Friendly check-in reminder\n\nHi {who}, hope your day’s going well! Have you had a chance to check in today? Just drop a quick reply here when you can ✅",
    "⏰ A little check-in nudge\n\nHey {who}, just saying hi with a smile 😊 Have you done your check-in yet? A quick reply here would be lovely ✅",
    "⏰ Gentle reminder\n\nHi {who}, hope you’re having a nice afternoon! Don’t forget to check in — just send a quick message here when you’re ready ✅",
    "⏰ Warm check-in reminder\n\nHey {who}, sending a little reminder your way! Have you checked in today? Let us know with a quick reply 💛",
    "⏰ Quick hello & reminder\n\nHi {who}, hope everything’s going smoothly! When you get a moment, please check in with a short reply here ✅",
    "⏰ Friendly ping\n\nHey {who}, just a warm little ping! Have you checked in for today? A quick “done” here would be perfect 😊",
    "⏰ Sweet reminder\n\nHi {who}, hope you’re doing great today! Please remember to check in — we’d love to hear from you here ✅",
    "⏰ Check-in time\n\nHey {who}, hope your afternoon is treating you kindly! Have you checked in yet? Drop a quick reply when you can 🌼",
    "⏰ Cozy reminder\n\nHi {who}, just a cozy reminder to check in today. A small reply here is all we need ✅",
    "⏰ Afternoon check-in\n\nHey {who}, hope you’re having a good one! Please check in when you have a moment — we’re cheering for you 💫",
    # Indonesian
    "⏰ Pengingat hangat untuk check-in\n\nHai {who}, semoga harimu menyenangkan ya! Sudah sempat check-in belum? Balas sebentar di sini kalau sudah ✅",
    "⏰ Ngingetin dengan sayang\n\nHai {who}, semoga soremu nyaman! Jangan lupa check-in ya, cukup balas singkat di grup ini 😊",
    "⏰ Pengingat kecil\n\nHalo {who}, semoga hari ini baik-baik saja! Sudah check-in belum? Yuk, balas sebentar di sini ya ✅",
    "⏰ Check-in yuk\n\nHai {who}, semoga semuanya lagi lancar ya! Kalau sudah check-in, kabari dengan balasan singkat di sini ya 💛",
    "⏰ Pengingat sore yang hangat\n\nHalo {who}, semoga soremu menyenangkan! Sudah check-in hari ini? Tinggal balas sebentar di sini ya ✅",
    "⏰ Halo hangat sore ini\n\nHai {who}, ngingetin dengan lembut nih 😊 Sudah check-in belum? Balas sebentar di sini ya kalau sudah ✅",
    "⏰ Pengingat lembut\n\nHalo {who}, semoga harimu penuh hal baik! Jangan lupa check-in ya, cukup satu balasan singkat di sini 🌼",
    "⏰ Yuk check-in\n\nHai {who}, semoga semuanya berjalan baik! Sudah check-in hari ini? Kasih kabar sebentar di sini ya ✅",
    "⏰ Pengingat hangat\n\nHalo {who}, semoga sore ini menyenangkan! Kalau sudah check-in, yuk balas singkat di grup ini ya 💫",
    "⏰ Sapaan hangat sore ini\n\nHai {who}, cuma mau ngingetin dengan sayang: sudah check-in belum? Balas di sini ya kalau sudah ✅",
    # Arabic
    "⏰ تذكير لطيف بالحضور\n\nمرحبًا {who}، أتمنى أن يكون اليوم جميلًا! هل تمّ تسجيل الحضور اليوم؟ يكفي إرسال ردّ قصير هنا عند الإمكان ✅",
    "⏰ تذكير دافئ\n\nأهلًا {who}، أتمنى لكم وقتًا لطيفًا! لا تنسوا تسجيل الحضور، ويكفي ردّ قصير هنا 😊",
    "⏰ تذكير لطيف وودود\n\nمرحبًا {who}، نذكّركم بلطف بتسجيل الحضور اليوم. بانتظار ردّكم هنا عندما يتسنّى الوقت ✅",
    "⏰ وقت تسجيل الحضور\n\nأهلًا {who}، أتمنى أن يكون يومكم ميسّرًا! هل تمّ تسجيل الحضور؟ ننتظر ردًّا قصيرًا هنا 💛",
    "⏰ تذكير صغير وودود\n\nمرحبًا {who}، مجرد تذكير لطيف! إذا تمّ تسجيل الحضور، يكفي إرسال ردّ سريع هنا ✅",
    "⏰ تحية وتذكير\n\nأهلًا {who}، أتمنى لكم وقتًا طيبًا! هل تمّ تسجيل الحضور اليوم؟ يكفي الرد هنا بكلمة قصيرة 🌼",
    "⏰ تذكير العصر\n\nمرحبًا {who}، نرسل تذكيرًا دافئًا بتسجيل الحضور. بانتظار ردّ لطيف هنا ✅",
    "⏰ تنبيه لطيف\n\nأهلًا {who}، نتمنى لكم يومًا سعيدًا! لا تنسوا تسجيل الحضور، وردّ بسيط هنا يكفي 😊",
    "⏰ تذكير ودي\n\nمرحبًا {who}، نذكّركم بلطف: هل تمّ تسجيل الحضور؟ يسعدنا وصول ردّكم هنا ✅",
    "⏰ رسالة صغيرة ودافئة\n\nأهلًا {who}، أتمنى أن يكون كل شيء بخير! هل سجّلتم الحضور؟ اتركوا لنا ردًّا سريعًا هنا 💫",
]

FOLLOWUP_REMINDERS = [
    # English
    "⏰ Just a friendly nudge\n\nStill waiting to hear from: {who}.\nNo worries — just send a quick reply here when you’re ready ✅",
    "⏰ Gentle follow-up\n\nHaven’t heard from {who} yet.\nWhenever you get a chance, a quick check-in reply here would be great 😊",
    "⏰ Little reminder\n\nStill waiting on: {who}.\nHope everything’s okay! Please drop a quick check-in message when you can 💛",
    "⏰ Warm nudge\n\nWe’re still missing a check-in from: {who}.\nJust a small reply here is all that’s needed ✅",
    "⏰ Friendly check-in ping\n\n{who}, we’re still waiting to hear from you.\nNo rush — just drop in a quick reply when you’re free 🌼",
    "⏰ Soft reminder\n\nStill no check-in from: {who}.\nSending a gentle nudge your way — please reply here when you can ✅",
    "⏰ Quick follow-up\n\nWe haven’t heard from {who} yet.\nA tiny reply here will do the trick! 😊",
    "⏰ Cozy reminder\n\nStill waiting for: {who}.\nHope your day is going well — please check in with a quick message here 💫",
    "⏰ Just checking in again\n\n{who}, we’re still looking out for your check-in.\nSend a quick reply here whenever it’s convenient ✅",
    "⏰ Kind reminder\n\nStill missing: {who}.\nNo pressure, just a little reminder to check in when you can 💛",
    # Indonesian
    "⏰ Ngingetin lagi dengan lembut\n\nYang belum balas: {who}.\nNggak apa-apa, kalau sudah sempat langsung balas singkat di sini ya ✅",
    "⏰ Pengingat lanjutan\n\nMasih menunggu kabar dari: {who}.\nSemoga semuanya baik — jangan lupa check-in ya 😊",
    "⏰ Pengingat kecil lagi\n\nBelum ada balasan dari: {who}.\nKalau sudah sempat, yuk balas sebentar di sini ya 💛",
    "⏰ Sapaan lembut\n\nYang belum check-in: {who}.\nSantai saja, tapi jangan lupa kabari di sini ya kalau sudah ✅",
    "⏰ Masih menunggu nih\n\nMasih menunggu balasan dari: {who}.\nBalas singkat saja di sini kalau sudah check-in ya 🌼",
    "⏰ Pengingat lembut\n\nBelum ada kabar dari: {who}.\nSemoga harinya lancar! Jangan lupa balas di sini ya ✅",
    "⏰ Check-in lagi yuk\n\nYang masih belum balas: {who}.\nTinggal satu balasan singkat kok, ditunggu ya 😊",
    "⏰ Pengingat hangat\n\nMasih belum ada check-in dari: {who}.\nKalau sudah siap, balas singkat di sini ya 💫",
    "⏰ Ngingetin pelan-pelan\n\nBelum check-in: {who}.\nNggak buru-buru kok, tapi jangan lupa ya. Balas di sini kalau sudah ✅",
    "⏰ Masih ditunggu\n\nMasih menunggu {who} untuk check-in.\nKabari lewat balasan singkat di sini ya, terima kasih 💛",
    # Arabic
    "⏰ تذكير لطيف مرة أخرى\n\nما زلنا ننتظر ردّ: {who}.\nلا بأس، يمكنكم الرد هنا عند الاستعداد ✅",
    "⏰ متابعة ودودة\n\nلم يصلنا تسجيل حضور من: {who}.\nنتمنى أن يكون كل شيء بخير! ننتظر ردًّا قصيرًا هنا 😊",
    "⏰ تذكير بسيط\n\nما زلنا بانتظار: {who}.\nعندما يتسنّى الوقت، أرسلوا ردًّا سريعًا هنا 💛",
    "⏰ تنبيه لطيف\n\nننتظر تسجيل الحضور من: {who}.\nيكفي ردّ قصير هنا عندما يكون الوقت مناسبًا ✅",
    "⏰ تذكير خفيف\n\nلم يصلنا ردّ من: {who} بعد.\nأرسلوا رسالة قصيرة هنا عند الإمكان 🌼",
    "⏰ متابعة دافئة\n\nما زلنا بانتظار: {who}.\nتذكير لطيف فقط — يكفي الرد هنا في الوقت المناسب ✅",
    "⏰ تنبيه ودي\n\nلم يصلنا تسجيل حضور من: {who} حتى الآن.\nردّ قصير هنا سيكون كافيًا 😊",
    "⏰ رسالة تذكير لطيفة\n\nننتظر ردًّا من: {who}.\nنتمنى لكم وقتًا طيبًا، ولا تنسوا الرد هنا 💫",
    "⏰ نذكّركم بلطف\n\nما زلنا ننتظر تسجيل حضور: {who}.\nبانتظار ردّ قصير هنا ✅",
    "⏰ تذكير لطيف\n\nما زلنا بانتظار ردّ: {who}.\nيكفي إرسال كلمة بسيطة هنا عند الإمكان 💛",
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
    "✅ Semua sudah hadir!\n\nMakasih banyak, Ilham dan Nia! Kalian keren. Selamat beristirahat dan semoga malamnya indah 💛",
    "✅ Check-in beres!\n\nTerima kasih ya, Ilham dan Nia. Senang dengar kabarnya — semoga sisa harinya hangat dan nyaman 😊",
    "✅ Lengkap semua!\n\nMakasih Ilham dan Nia sudah check-in. Semoga malam kalian menyenangkan dan penuh ketenangan 🌼",
    "✅ Sudah absen semua!\n\nTerima kasih banyak, Ilham dan Nia! Semoga sisa hari ini berjalan baik dan menyenangkan ya 💫",
    "✅ Sip, lengkap!\n\nMakasih ya Ilham dan Nia sudah kabari. Semoga malamnya nyaman dan hati tetap hangat 😊",
    "✅ Semua sudah check-in!\n\nTerima kasih, Ilham dan Nia. Senang semuanya sudah lengkap — selamat menikmati sisa hari ini!",
    "✅ Beres semua!\n\nMakasih banyak buat Ilham dan Nia. Semoga malam ini tenang, nyaman, dan menyenangkan 💛",
    "✅ Lengkap!\n\nTerima kasih Ilham dan Nia sudah check-in hari ini. Semoga sisa harinya manis dan menyenangkan ya 🌼",
    "✅ Sudah komplet!\n\nMakasih ya, Ilham dan Nia! Senang banget kalian sudah check-in. Semoga malamnya indah 💫",
    # Arabic
    "✅ تمّ تسجيل الحضور!\n\nشكرًا لكما، إلهام ونيا — سعدنا جدًا بردّكما. نتمنى لكما أمسية لطيفة!",
    "✅ اكتمل الحضور!\n\nشكرًا جزيلًا، إلهام ونيا! سعدنا بسماع أخباركما. نتمنى لكما أمسية جميلة 💛",
    "✅ تمّ التجاوب!\n\nشكرًا لكما، إلهام ونيا، على التسجيل. نتمنى لكما أمسية هادئة وممتعة 😊",
    "✅ الجميع حاضر!\n\nشكرًا إلهام ونيا! نقدّر تجاوبكما. نتمنى لكما أمسية دافئة وجميلة 🌼",
    "✅ اكتمل كل شيء!\n\nشكرًا من القلب، إلهام ونيا. سعدنا بتسجيل حضوركما — نتمنى لكما وقتًا ممتعًا 💫",
    "✅ تمّ الحضور!\n\nشكرًا لكما، إلهام ونيا. وجودكما يسعدنا دائمًا — نتمنى لكما أمسية رائعة!",
    "✅ اكتمل التسجيل!\n\nشكرًا جزيلًا إلهام ونيا! نتمنى لكما مساءً هادئًا وسعيدًا 😊",
    "✅ كل شيء تمام!\n\nشكرًا لكما، إلهام ونيا، على الرد السريع. نتمنى لكما أمسية مليئة بالراحة 💛",
    "✅ تمّ!\n\nشكرًا إلهام ونيا، سعدنا بتسجيل حضوركما اليوم. نتمنى لكما أمسية لطيفة وجميلة 🌼",
    "✅ الحضور مكتمل!\n\nشكرًا لكما، إلهام ونيا. ممتنون لكما — نتمنى لكما أمسية سعيدة 💫",
]

# Used on Nia's school-holiday dates, when Ilham is the only person expected.
# These messages name Ilham alone so Nia is not asked to reply.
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
    "✅ Got your check-in!\n\nThanks, Ilham! Lovely to hear from you — have a beautiful evening 💛",
    # Indonesian
    "✅ Sudah tercatat!\n\nTerima kasih, Ilham — senang banget sudah check-in. Semoga malamnya menyenangkan ya!",
    "✅ Kamu sudah hadir!\n\nMakasih banyak, Ilham! Kamu keren. Selamat beristirahat dan semoga malamnya indah 💛",
    "✅ Check-in beres!\n\nTerima kasih ya, Ilham. Senang dengar kabarnya — semoga sisa harinya hangat dan nyaman 😊",
    "✅ Check-in selesai!\n\nMakasih Ilham sudah check-in. Semoga malamnya menyenangkan dan penuh ketenangan 🌼",
    "✅ Sudah absen!\n\nTerima kasih banyak, Ilham! Semoga sisa hari ini berjalan baik dan menyenangkan ya 💫",
    "✅ Sip, beres!\n\nMakasih ya Ilham sudah kabari. Semoga malamnya nyaman dan hati tetap hangat 😊",
    "✅ Kamu sudah check-in!\n\nTerima kasih, Ilham. Senang sudah terima kabarnya — selamat menikmati sisa hari ini!",
    "✅ Beres deh!\n\nMakasih banyak buat Ilham. Semoga malam ini tenang, nyaman, dan menyenangkan 💛",
    "✅ Sudah beres!\n\nTerima kasih Ilham sudah check-in hari ini. Semoga sisa harinya manis dan menyenangkan ya 🌼",
    "✅ Check-in aman!\n\nMakasih ya, Ilham! Senang banget kamu sudah check-in. Semoga malamnya indah 💫",
    # Arabic
    "✅ تمّ تسجيل حضورك!\n\nشكرًا لك، إلهام — سعدنا جدًا بردّك. نتمنى لك أمسية لطيفة!",
    "✅ اكتمل الحضور!\n\nشكرًا جزيلًا، إلهام! سعدنا بسماع أخبارك. نتمنى لك أمسية جميلة 💛",
    "✅ تمّ التجاوب!\n\nشكرًا لك، إلهام، على التسجيل. نتمنى لك أمسية هادئة وممتعة 😊",
    "✅ أنت حاضر!\n\nشكرًا إلهام! نقدّر تجاوبك. نتمنى لك أمسية دافئة وجميلة 🌼",
    "✅ اكتمل كل شيء!\n\nشكرًا من القلب، إلهام. سعدنا بتسجيل حضورك — نتمنى لك وقتًا ممتعًا 💫",
    "✅ تمّ الحضور!\n\nشكرًا لك، إلهام. وجودك يسعدنا دائمًا — نتمنى لك أمسية رائعة!",
    "✅ اكتمل التسجيل!\n\nشكرًا جزيلًا إلهام! نتمنى لك مساءً هادئًا وسعيدًا 😊",
    "✅ كل شيء تمام!\n\nشكرًا لك، إلهام، على الرد السريع. نتمنى لك أمسية مليئة بالراحة 💛",
    "✅ تمّ!\n\nشكرًا إلهام، سعدنا بتسجيل حضورك اليوم. نتمنى لك أمسية لطيفة وجميلة 🌼",
    "✅ الحضور مكتمل!\n\nشكرًا لك، إلهام. ممتنون لك — نتمنى لك أمسية سعيدة 💫",
]

MISSED_REMINDERS = [
    "⚠️ Pengingat kehadiran terlewat\n\nSelamat pagi {who}, tercatat pada hari kerja terakhir ({date}) kamu belum melakukan check-in. Mohon segera konfirmasi untuk kehadiran yang terlewat ya 🙏",
    "⏰ Pengingat pagi & konfirmasi absen\n\nHai {who}, semoga pagimu menyenangkan! Pada {date} belum ada konfirmasi check-in darimu. Yuk segera konfirmasi kehadiran yang terlewat ya ✅",
    "📋 Konfirmasi kehadiran terlewat\n\nHalo {who}, selamat pagi. Terlihat pada {date} kamu belum check-in di hari kerja terakhir — mohon segera lakukan konfirmasi kehadiran yang terlewat ya 💛",
    "⚠️ Info kehadiran belum tercatat\n\nSelamat pagi {who}, pada {date} kemarin absenmu belum tercatat di grup. Jangan lupa segera konfirmasi untuk kehadiran yang terlewat ya 🙏",
    "⏰ Pengingat lembut pagi ini\n\nHai {who}, semoga harimu lancar! Tercatat kamu belum check-in pada {date}. Mohon segera konfirmasi kehadiran yang terlewat ya 🌼",
    "📋 Catatan kehadiran terlewat\n\nHalo {who}, selamat pagi. Pada hari kerja terakhir ({date}) belum ada balasan check-in darimu. Tolong segera konfirmasi kehadiran yang terlewat ya ✅",
    "⚠️ Jangan lupa konfirmasi absen\n\nSelamat pagi {who}, cek ulang ya — pada {date} kehadiranmu belum terkonfirmasi. Yuk segera konfirmasi untuk kehadiran yang terlewat 🙏",
    "⏰ Sapaan pagi & pengingat absen\n\nHai {who}, semoga pagi ini penuh semangat! Di hari kerja terakhir ({date}) kamu belum sempat check-in. Mohon segera konfirmasi kehadiran yang terlewat ya 💫",
]


@dataclass(frozen=True)
class Config:
    """Runtime configuration loaded from environment variables."""

    bot_token: str
    chat_id: int
    ilham_id: int
    nia_id: int
    nia_id_2: int
    gh_token: str
    repo: str
    dry_run: bool = False
    force: bool = False
    morning_check: bool = False

    @property
    def people(self):
        # Order matters: Ilham first, then Nia.
        # Nia has two accounts; a reply from either one counts as a reply from Nia.
        mapping = {self.ilham_id: "Ilham", self.nia_id: "Nia"}
        if self.nia_id_2:
            mapping[self.nia_id_2] = "Nia"
        return mapping

    @property
    def all_people(self):
        return list(dict.fromkeys(self.people.values()))


def env_flag(name, env=None):
    source = os.environ if env is None else env
    return str(source.get(name, "")).strip().lower() in {"1", "true", "yes"}


def load_dotenv(path=None):
    """Populate os.environ from a local .env file without overriding existing vars."""
    dotenv_path = path or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), ".env"
    )
    try:
        with open(dotenv_path, encoding="utf-8") as handle:
            lines = handle.readlines()
    except OSError:
        return

    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if key:
            os.environ.setdefault(key, value)


def load_config(env=None):
    """Build Config from environment variables (loading .env when using os.environ)."""
    if env is None:
        load_dotenv()
        env = os.environ
    return Config(
        bot_token=env["BOT_TOKEN"],
        chat_id=int(env["CHAT_ID"]),
        ilham_id=int(env["ILHAM_ID"]),
        nia_id=int(env["NIA_ID"]),
        nia_id_2=int(env.get("NIA_ID_2", "0") or 0),
        gh_token=env["GH_TOKEN"],
        repo=env["REPO"],
        dry_run=env_flag("DRY_RUN", env),
        force=env_flag("FORCE", env),
        morning_check=env_flag("MORNING_CHECK", env),
    )


def daily_pick(options, today, purpose):
    """Pick one message variant deterministically for the given day."""
    return random.Random(f"{today}:{purpose}").choice(options)


def pick_followup(options, last_idx=None, rng=None):
    """Pick a random follow-up reminder, avoiding repeating the previous one."""
    chooser = rng or random
    candidates = [idx for idx in range(len(options)) if idx != last_idx]
    if not candidates:
        candidates = list(range(len(options)))
    idx = chooser.choice(candidates)
    return idx, options[idx]


def load_holidays(today=None, path=None):
    """Load the tracked holiday calendar, failing open with a warning."""
    holiday_path = path or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), HOLIDAY_FILE
    )
    try:
        with open(holiday_path, encoding="utf-8") as handle:
            holidays = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"WARNING: could not load {HOLIDAY_FILE}: {exc}")
        return {}
    if not isinstance(holidays, dict):
        print(f"WARNING: {HOLIDAY_FILE} must contain a JSON object; ignoring it")
        return {}
    if today and holidays:
        year_prefix = f"{today.year:04d}-"
        if not any(str(key).startswith(year_prefix) for key in holidays):
            print(
                f"WARNING: {HOLIDAY_FILE} has no entries for {today.year}; "
                "update it when the new calendar is published"
            )
    return holidays


def load_nia_off(today=None, path=None):
    """Load Nia's school-holiday ranges, failing open with a warning."""
    nia_off_path = path or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), NIA_OFF_FILE
    )
    try:
        with open(nia_off_path, encoding="utf-8") as handle:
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

    if today and ranges and max(end for _, end, _ in ranges) < today:
        print(
            f"WARNING: all ranges in {NIA_OFF_FILE} are before {today.isoformat()}; "
            "update it for the new academic year"
        )
    return ranges


def nia_off_reason(today, ranges):
    """Return Nia's school-holiday name for today, or None on a workday."""
    for start, end, name in ranges:
        if start <= today <= end:
            return name
    return None


def nia_day_off_reason(today_date, holidays, nia_off_ranges):
    """Return why Nia is off on today_date (holiday, weekend, or school break), or None."""
    holiday = holidays.get(today_date.isoformat())
    if holiday:
        if isinstance(holiday, dict):
            return str(holiday.get("name") or "Holiday")
        return str(holiday)
    if today_date.weekday() >= 5:
        return "Weekend"
    return nia_off_reason(today_date, nia_off_ranges)


def last_workday(today_date, holidays=None, nia_off_ranges=None, max_lookback_days=120):
    """Return the most recent working date before today_date, or None."""
    for offset in range(1, max_lookback_days + 1):
        candidate = today_date - dt.timedelta(days=offset)
        if candidate.weekday() >= 5:
            continue
        if holidays and candidate.isoformat() in holidays:
            continue
        if nia_off_ranges is not None and nia_off_reason(candidate, nia_off_ranges):
            continue
        return candidate
    return None


def format_indonesian_date(date_obj):
    """Format a date in Indonesian without relying on system locale."""
    day_name = INDONESIAN_DAYS[date_obj.weekday()]
    month_name = INDONESIAN_MONTHS[date_obj.month - 1]
    return f"{day_name}, {date_obj.day} {month_name} {date_obj.year}"


def _retry_delay(attempt, retry_after=None):
    if retry_after is not None:
        return min(int(retry_after) + 1, 30)
    return min(2 ** attempt, 15)


def telegram(config, method, params=None):
    """Call the Bot API, retrying briefly on rate limits and transient failures."""
    url = f"https://api.telegram.org/bot{config.bot_token}/{method}"
    data = urllib.parse.urlencode(params or {}).encode()
    for attempt in range(MAX_API_ATTEMPTS):
        request = urllib.request.Request(url, data=data)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                payload = json.load(response)
            if not payload.get("ok"):
                desc = payload.get("description", "unknown error")
                raise RuntimeError(f"Telegram {method} returned ok=false: {desc}")
            return payload
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read().decode(errors="replace")
            finally:
                exc.close()
            if exc.code in RETRYABLE_HTTP_CODES and attempt < MAX_API_ATTEMPTS - 1:
                retry_after = None
                if exc.code == 429:
                    try:
                        retry_after = json.loads(body).get("parameters", {}).get("retry_after", 5)
                    except ValueError:
                        retry_after = 5
                time.sleep(_retry_delay(attempt, retry_after))
                continue
            raise RuntimeError(
                f"Telegram {method} failed: {exc.code} {body[:200]}"
            ) from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if attempt < MAX_API_ATTEMPTS - 1:
                time.sleep(_retry_delay(attempt))
                continue
            raise RuntimeError(f"Telegram {method} network error: {exc}") from None


def github(config, method, path, payload=None):
    """Read or write a file through the GitHub contents API with transient retries."""
    url = f"https://api.github.com/repos/{config.repo}/{path}"
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {
        "Authorization": f"Bearer {config.gh_token}",
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
    }
    for attempt in range(MAX_API_ATTEMPTS):
        request = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            try:
                if exc.code == 404 and method == "GET":
                    return None
                body = exc.read().decode(errors="replace")
            finally:
                exc.close()
            if exc.code in RETRYABLE_HTTP_CODES and attempt < MAX_API_ATTEMPTS - 1:
                time.sleep(_retry_delay(attempt))
                continue
            raise RuntimeError(
                f"GitHub {method} {path} failed: {exc.code} {body[:200]}"
            ) from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if attempt < MAX_API_ATTEMPTS - 1:
                time.sleep(_retry_delay(attempt))
                continue
            raise RuntimeError(
                f"GitHub {method} {path} network error: {exc}"
            ) from None


def _empty_day_state(today, offset=0, history=None, missed_notified=None):
    return {
        "date": today,
        "offset": offset,
        "replied": [],
        "last_sent": 0,
        "last_slot": -1,
        "reminded": False,
        "last_followup": None,
        "thanked": False,
        "morning_checked": False,
        "missed_notified": missed_notified if missed_notified is not None else {},
        "history": history if history is not None else {},
    }


def _prune_history(history, today_date):
    cutoff = today_date - dt.timedelta(days=HISTORY_RETENTION_DAYS)
    pruned = {}
    for date_str, entry in history.items():
        if not isinstance(entry, dict):
            continue
        try:
            entry_date = dt.date.fromisoformat(date_str)
        except ValueError:
            continue
        if entry_date >= cutoff:
            replied = entry.get("replied")
            pruned[date_str] = {"replied": list(replied) if isinstance(replied, list) else []}
    return pruned


def read_state(config):
    file_info = github(config, "GET", f"contents/{STATE_FILE}")
    if not file_info:
        return _empty_day_state(""), None
    state = json.loads(base64.b64decode(file_info["content"]).decode())
    return state, file_info["sha"]


def write_state(config, state, sha):
    payload = {
        "message": "Update attendance reminder state",
        "content": base64.b64encode(json.dumps(state).encode()).decode(),
        "branch": "main",
    }
    if sha:
        payload["sha"] = sha
    github(config, "PUT", f"contents/{STATE_FILE}", payload)


def fetch_updates(config, offset):
    """Fetch all pending Telegram updates.

    In dry-run mode, read without an offset so Telegram never acknowledges
    updates on the server.
    """
    if config.dry_run:
        updates = telegram(config, "getUpdates", {"limit": 100}).get("result", [])
        return updates, offset

    all_updates = []
    next_offset = offset
    while True:
        batch = telegram(
            config, "getUpdates", {"offset": next_offset, "limit": 100}
        ).get("result", [])
        if not batch:
            break
        all_updates.extend(batch)
        next_offset = max(item["update_id"] for item in batch) + 1
        if len(batch) < 100:
            break
    return all_updates, next_offset


def _record_replied(replied_list, name):
    if name not in replied_list:
        replied_list.append(name)


def _reply_window_start_ts(date_obj):
    return (
        dt.datetime.combine(date_obj, dt.time(START_HOUR, START_MINUTE), tzinfo=WIB)
        - dt.timedelta(minutes=REPLY_EARLY_MINUTES)
    ).timestamp()


def _parse_command(text):
    if not text.startswith("/"):
        return None, ""
    parts = text.split(maxsplit=1)
    command = parts[0].split("@")[0].lower()
    arg = parts[1].strip().lower() if len(parts) > 1 else ""
    return command, arg


def process_updates(updates, config, state, now):
    """Record check-in replies and /off or /status commands from updates."""
    today_date = now.date()
    name_lookup = {name.lower(): name for name in config.all_people}
    history = state.get("history") if isinstance(state.get("history"), dict) else {}
    status_requested = False

    for item in updates:
        is_new_message = "message" in item
        message = item.get("message") or item.get("edited_message") or {}
        if not message:
            continue
        sender = message.get("from", {})
        if sender.get("is_bot"):
            continue
        if message.get("chat", {}).get("id") != config.chat_id:
            continue

        sender_name = config.people.get(sender.get("id"))
        if not sender_name:
            continue

        msg_ts = message.get("date", 0)
        if msg_ts <= 0:
            continue
        msg_date_obj = dt.datetime.fromtimestamp(msg_ts, WIB).date()
        if msg_date_obj == today_date:
            target_replied = state["replied"]
            allow_status = is_new_message
        elif msg_date_obj < today_date:
            day_record = history.get(msg_date_obj.isoformat())
            if not isinstance(day_record, dict):
                continue
            target_replied = day_record.setdefault("replied", [])
            allow_status = False
        else:
            continue

        text = (message.get("text") or "").strip()
        command, arg = _parse_command(text)
        if command in {"/off", "/cuti", "/izin"}:
            target = name_lookup.get(arg, sender_name) if arg else sender_name
            _record_replied(target_replied, target)
            continue
        if command == "/status":
            if allow_status:
                status_requested = True
            continue

        if msg_ts >= _reply_window_start_ts(msg_date_obj):
            _record_replied(target_replied, sender_name)

    return status_requested


def format_status_message(expected, replied, pending, nia_off):
    """Format a concise status summary for /status commands."""
    replied_text = ", ".join(replied) if replied else "-"
    pending_text = ", ".join(pending) if pending else "-"
    lines = [
        "📋 Today's check-in status",
        f"• Expected: {', '.join(expected)}",
        f"• Replied: {replied_text}",
        f"• Pending: {pending_text}",
    ]
    if nia_off:
        lines.append(f"• Note: Nia off ({nia_off})")
    return "\n".join(lines)


def run(config, now=None, holiday_path=None, nia_off_path=None, rng=None):
    """Run one attendance check cycle."""
    now = now or dt.datetime.now(WIB)
    today = now.date().isoformat()

    morning_start_dt = dt.datetime.combine(
        now.date(), dt.time(MORNING_START_HOUR, MORNING_START_MINUTE), tzinfo=WIB
    ) - dt.timedelta(seconds=WINDOW_EARLY_GRACE_SECONDS)
    morning_end_dt = dt.datetime.combine(
        now.date(), dt.time(MORNING_END_HOUR, MORNING_END_MINUTE), tzinfo=WIB
    )
    in_morning_window = morning_start_dt <= now < morning_end_dt
    morning_allowed = in_morning_window or config.morning_check

    holidays = load_holidays(today=now.date(), path=holiday_path)
    holiday = holidays.get(today)
    is_weekend = now.weekday() >= 5

    # Evening check-in skips weekends and national holidays completely.
    # At 08:00 WIB (or with MORNING_CHECK=true), we still run so Ilham can be
    # notified after a missed workday even when today is a weekend or holiday.
    if holiday and not morning_allowed:
        if isinstance(holiday, dict):
            kind = holiday.get("type", "holiday").replace("_", " ")
            name = holiday.get("name", "Holiday")
        else:
            kind, name = "holiday", str(holiday)
        print(f"{now:%Y-%m-%d %H:%M WIB} | {kind}: {name} | skipped, no reminders sent")
        return
    if is_weekend and not morning_allowed and not config.force:
        print(f"{now:%Y-%m-%d %H:%M WIB} | weekend | skipped, no reminders sent")
        return

    nia_off_ranges = load_nia_off(today=now.date(), path=nia_off_path)

    # On Nia's school holidays (and holidays/weekends), Nia is off; on normal
    # weekdays both Ilham and Nia are expected.
    nia_off = nia_day_off_reason(now.date(), holidays, nia_off_ranges)
    expected = ["Ilham"] if nia_off else config.all_people

    state, sha = read_state(config)
    original_state = copy.deepcopy(state)

    if state.get("date") != today:
        history = _prune_history(
            state.get("history") if isinstance(state.get("history"), dict) else {},
            now.date(),
        )
        prev_date = state.get("date")
        if prev_date:
            try:
                dt.date.fromisoformat(prev_date)
                history[prev_date] = {"replied": list(state.get("replied", []))}
                history = _prune_history(history, now.date())
            except ValueError:
                pass
        prev_missed = (
            dict(state.get("missed_notified"))
            if isinstance(state.get("missed_notified"), dict)
            else {}
        )
        state = _empty_day_state(
            today,
            offset=state.get("offset", 0),
            history=history,
            missed_notified=prev_missed,
        )

    updates, next_offset = fetch_updates(config, state.get("offset", 0))
    if not config.dry_run:
        state["offset"] = next_offset

    status_requested = process_updates(updates, config, state, now)

    # Nia's replies are still recorded, but only expected people count toward
    # pending reminders and the thank-you.
    pending = [name for name in expected if name not in state["replied"]]

    raw_slot = int((now.timestamp() + SLOT_TOLERANCE_SECONDS) // SLOT_SECONDS)
    final_slot = int(
        dt.datetime.combine(now.date(), dt.time(21, 0), tzinfo=WIB).timestamp()
        // SLOT_SECONDS
    )
    slot = raw_slot if config.force else min(raw_slot, final_slot)
    slot_ready = slot > state.get("last_slot", -1)

    morning_ready = not state.get("morning_checked", False) or config.force

    start_dt = dt.datetime.combine(
        now.date(), dt.time(START_HOUR, START_MINUTE), tzinfo=WIB
    ) - dt.timedelta(seconds=WINDOW_EARLY_GRACE_SECONDS)
    end_dt = dt.datetime.combine(
        now.date(), dt.time(END_HOUR, END_MINUTE), tzinfo=WIB
    )
    in_window = start_dt <= now < end_dt
    allowed = (in_window or config.force) and not holiday and (not is_weekend or config.force)

    already_reminded = state.get("reminded", bool(state.get("last_sent", 0)))
    actions = []

    try:
        if status_requested:
            actions.append("status")
            if not config.dry_run:
                status_text = format_status_message(
                    expected, state["replied"], pending, nia_off
                )
                telegram(config, "sendMessage", {"chat_id": config.chat_id, "text": status_text})

        if morning_allowed and morning_ready:
            history = state.get("history") if isinstance(state.get("history"), dict) else {}
            missed_notified = (
                state.get("missed_notified")
                if isinstance(state.get("missed_notified"), dict)
                else {}
            )
            checks = [
                ("Ilham", last_workday(now.date(), holidays=holidays)),
            ]
            if not nia_off:
                checks.append(
                    (
                        "Nia",
                        last_workday(
                            now.date(), holidays=holidays, nia_off_ranges=nia_off_ranges
                        ),
                    )
                )
            for person, prev_workday in checks:
                if not prev_workday:
                    continue
                prev_date_str = prev_workday.isoformat()
                if not config.force and missed_notified.get(person) == prev_date_str:
                    continue
                prev_record = history.get(prev_date_str)
                if not isinstance(prev_record, dict):
                    continue
                prev_replied = prev_record.get("replied") or []
                if person not in prev_replied:
                    actions.append(f"missed_{person.lower()}")
                    if not config.dry_run:
                        text = daily_pick(
                            MISSED_REMINDERS, today, f"missed:{person}"
                        ).format(who=person, date=format_indonesian_date(prev_workday))
                        telegram(
                            config,
                            "sendMessage",
                            {"chat_id": config.chat_id, "text": text},
                        )
                        missed_notified[person] = prev_date_str
                        state["missed_notified"] = missed_notified
            if not config.dry_run:
                state["missed_notified"] = missed_notified
                state["morning_checked"] = True

        if pending and (slot_ready or config.force) and allowed:
            who = ", ".join(pending)
            if not already_reminded:
                text = daily_pick(FIRST_REMINDERS, today, "first").format(who=who)
                action = "first_reminder"
                followup_idx = None
            else:
                followup_idx, template = pick_followup(
                    FOLLOWUP_REMINDERS, state.get("last_followup"), rng=rng
                )
                text = template.format(who=who)
                action = "followup_reminder"
            actions.append(action)
            if not config.dry_run:
                telegram(config, "sendMessage", {"chat_id": config.chat_id, "text": text})
                state["last_sent"] = now.timestamp()
                state["last_slot"] = slot
                state["reminded"] = True
                if followup_idx is not None:
                    state["last_followup"] = followup_idx

        just_completed = not pending and not state.get("thanked", False)
        if just_completed and allowed:
            if nia_off:
                text = daily_pick(THANK_YOU_SOLO_MESSAGES, today, "thanks_solo")
            else:
                text = daily_pick(THANK_YOU_MESSAGES, today, "thanks")
            actions.append("thank_you")
            if not config.dry_run:
                telegram(config, "sendMessage", {"chat_id": config.chat_id, "text": text})
                state["thanked"] = True
                state["last_sent"] = now.timestamp()
                state["last_slot"] = slot
    finally:
        # Persist any offset or partially completed sends even if a later API call fails.
        if not config.dry_run and state != original_state:
            write_state(config, state, sha)

    sent = bool(actions) and not config.dry_run
    action_label = ",".join(actions) if actions else "-"
    print(
        f"{now:%Y-%m-%d %H:%M WIB} | expected: {expected} | "
        f"replied: {state['replied'] or '-'} | pending: {pending or '-'} | "
        f"thanked: {state.get('thanked', False)} | nia_off: {nia_off or '-'} | "
        f"slot: {slot} | actions: {action_label} | sent: {sent} | "
        f"dry_run: {config.dry_run}"
    )


def main():
    config = load_config()
    run(config)


if __name__ == "__main__":
    main()
