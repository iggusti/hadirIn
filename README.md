# hadirIn — Telegram Attendance Reminder

A Telegram bot that reminds **Ilham** and **Nia** to check in for attendance on weekdays.

## How it works

- At **16:30 WIB**, the bot sends a reminder to the group and names Ilham and Nia on a normal weekday.
- After that it checks every **30 minutes** — 17:00, 17:30, 18:00, 18:30, 19:00, 19:30, 20:00, 20:30, and finally **21:00 WIB**.
- At every check, a reminder is sent if anyone is still pending. Someone who replied is no longer named in the reminder; someone who has not replied keeps getting reminded at every slot.
- Once everyone expected that day has replied, the next check sends a warm thank-you message and the bot stops until the next weekday. The thank-you is sent only once per day.
- On **Nia's school-holiday dates**, only Ilham is expected. The bot still posts in the group and reads replies, but it names and thanks only Ilham. Nia can see the messages and reply if she wants; her reply is not required.
- Message wording comes from a large pool of English, Indonesian, and Arabic variants: the first reminder and thank-you message are chosen deterministically per day, while follow-up reminders are picked randomly for each notification so consecutive pings stay fresh.
- Replies from **16:00 WIB** onward count as today's check-in. You can also send `/off` (or `/cuti`, `/izin`, optionally followed by a name like `/off nia`) any time that day to excuse someone, or `/status` to check who is still pending (processed on the next scheduled run).
- Runs **Monday to Friday** only. State resets automatically at 16:30 WIB each day.
- Indonesian **national holidays** and **joint leave days** (cuti bersama) are skipped completely: no reminder, no thank-you, and no state change.

Example follow-up message when Nia has not replied (varies by day/language):

```
⏰ Just a little nudge

Still waiting to hear from: Nia.
No worries — just send a quick reply here when you’re ready ✅
```

Example thank-you message (varies by day/language):

```
✅ All checked in!

Thank you, Ilham and Nia — really appreciate you both. Have a lovely rest of your day!
```

On Nia's school-holiday dates, the thank-you uses a separate single-person pool
and names only Ilham.

## Files

| File | Purpose |
| --- | --- |
| `attendance_bot.py` | Main logic: read updates, match user IDs, send reminders, save state. |
| `holidays.json` | Indonesian national holidays and joint leave dates. The bot skips these dates completely. |
| `nia_off.json` | Nia's MAN 2 Kota Cilegon school-holiday ranges. Only Ilham is expected on those dates. |
| `state.json` | Created automatically in the repo. Stores the date, Telegram offset, who replied, the last send slot, and whether the thank-you was sent. Contains no tokens. |
| `.github/workflows/reminder.yml` | GitHub Actions schedule. |
| `test_attendance_bot.py` | Standard-library unit tests (`python -m unittest`). |
| `legacy/simple_reminder_bot.py` | Legacy one-shot version (single 16:30 reminder, no escalation). |
| `AGENTS.md` | Instructions for coding agents working on this repository. |

## Holidays and school breaks

### National holidays

`holidays.json` follows the official **SKB 3 Menteri** calendar and currently
covers 2026 and 2027. It includes both national holidays and joint leave
(cuti bersama). Sources:
[SKB 2026](https://setneg.go.id/baca/index/inilah_skb_3_menteri_libur_nasional_dan_cuti_bersama_2026)
and
[SKB 2027](https://setneg.go.id/baca/index/inilah_skb_3_menteri_libur_nasional_dan_cuti_bersama_2027).

When the bot starts, it checks the current date in `Asia/Jakarta`. If the date
is listed, it logs the holiday and exits before reading state, fetching
Telegram updates, or sending anything.

Update the file once a year when the next SKB is published. If the file is
missing or invalid, the bot logs a warning and continues normally instead of
silently stopping.

### Nia's school holidays

`nia_off.json` contains inclusive date ranges when Nia is on a school break at
MAN 2 Kota Cilegon. The school does not publish a separate machine-readable
calendar, so the bot follows the **Kanwil Kemenag Provinsi Banten** madrasah
calendar: Keputusan Kepala Kantor Wilayah Kementerian Agama Provinsi Banten
Nomor **025/B/Tahun 2026** (23 June 2026). The signed PDF is available
[here](https://drive.google.com/file/d/1byAWx7N_evHzvpOTGtu42s_lIOCQYg9U/view).

Current ranges for TA 2026/2027:

| Dates | Reason |
| --- | --- |
| 21 December 2026 – 2 January 2027 | Libur Semester Ganjil |
| 9 February 2027 | Perkiraan Libur Awal Ramadhan |
| 2–13 March 2027 | Perkiraan Libur sekitar Hari Raya Idul Fitri 1448 H |
| 21 June – 10 July 2027 | Libur Akhir Tahun Pelajaran |

On these dates the bot still reads state and Telegram updates and still sends
to the group, but only **Ilham** is expected, named, and thanked. Nia can see
the messages and reply if she wants, but her reply is not required. National
holidays take precedence and still skip everyone.

If `nia_off.json` is missing or invalid, the bot logs a warning and expects
both people, so it fails open. Update the ranges when the next Kaldik is
published. Do not put school breaks in `holidays.json`; that file is only for
national holidays and cuti bersama.

## Schedule

GitHub Actions evaluates `cron` in UTC, so the schedule is written in UTC:

```
30 9 * * 1-5          -> 16:30 WIB (first reminder)
0,30 10-13 * * 1-5   -> 17:00, 17:30, 18:00, 18:30, 19:00, 19:30, 20:00, 20:30 WIB
0 14 * * 1-5          -> 21:00 WIB (final reminder)
```

The `timezone` option was tested but was not honoured on this repository, so explicit UTC is used instead. GitHub Actions schedules are best-effort and can be delayed or dropped during peak load.

## Reliable trigger (recommended)

Because the built-in `schedule` event is unreliable here, use free
[cron-job.org](https://cron-job.org/) jobs to call the `workflow_dispatch`
endpoint every 30 minutes. A successful call returns `204 No Content`.

| Setting | Value |
| --- | --- |
| URL | `https://api.github.com/repos/iggusti/hadirIn/actions/workflows/428908062/dispatches` |
| Method | `POST` |
| Header | `Authorization: Bearer <PAT>` |
| Header | `Accept: application/vnd.github+json` |
| Header | `X-GitHub-Api-Version: 2022-11-28` |
| Header | `Content-Type: application/json` |
| Header | `User-Agent: hadirIn-cron` |
| Body | `{"ref":"main","inputs":{"force":false,"dry_run":false}}` |
| Timezone | `Asia/Jakarta` |

Create three jobs with these crontab expressions:

```
30 16 * * 1-5         -> 16:30 WIB
0,30 17-20 * * 1-5   -> 17:00-20:30 WIB, every 30 minutes
0 21 * * 1-5         -> 21:00 WIB
```

The PAT must be a fine-grained token scoped to this repository with
**Actions: read and write**. A `403` usually means a missing `User-Agent`
header, a wrong token, or insufficient permission. Never paste the PAT into
this README or any tracked file.

## GitHub Secrets

| Secret | Value |
| --- | --- |
| `BOT_TOKEN` | Bot token from @BotFather |
| `CHAT_ID` | Telegram group ID where reminders are sent |
| `ILHAM_ID` | Ilham's Telegram user ID |
| `NIA_ID` | Nia's first Telegram user ID |
| `NIA_ID_2` | Nia's second Telegram user ID |

Nia has two accounts; a reply from either one counts as a reply from Nia.

The workflow uses the built-in `GITHUB_TOKEN` with `contents: write` permission to save `state.json`.

## Manual run

Open the **Actions** tab, select **Attendance Reminder**, then click **Run workflow**.

Two optional inputs are available:

- `force`: send even outside 16:30-21:30 WIB or within the same 30-minute slot.
- `dry_run`: exercise the logic without sending messages or changing state.

Manual runs outside the reminder window are skipped by default. Reminders are limited to at most one per 30-minute slot, so duplicate triggers in the same slot do not send twice. A new slot always sends again if somebody is still pending.

## Notes

- GitHub Actions may delay scheduled runs by a few minutes during peak load. The 21:00 slot is accepted until 21:30 WIB so a late trigger is not lost.
- Scheduled workflows can be disabled automatically after about 60 days of repository inactivity.
- Do not commit `.env`. The bot token should only live in GitHub Secrets.

## License

Released under the [MIT License](LICENSE).
