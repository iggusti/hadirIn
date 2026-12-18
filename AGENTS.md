# AGENTS.md

Instructions for agents working on this repository.

## Project

`hadirIn` is a Telegram attendance reminder bot for Ilham and Nia. Both Ilham and
Nia work Monday to Friday, excluding Indonesian national holidays/joint leave
(plus Nia's school-holiday dates for Nia). Every day at 08:00 WIB, it checks
whether Ilham missed his last working day (running even on weekends or national
holidays, e.g., Saturday 08:00 after a missed Friday, deduplicated via
`missed_notified`) and (only when today is Nia's working day) whether Nia missed
her last working day, sending separate Indonesian missed-attendance
notifications if needed. At 16:30 WIB on weekdays (non-holidays) it sends the
daily check-in reminder, then checks every 30 minutes until 21:00 WIB and
reminds only people expected that day who have not replied in the group. Once
everyone expected that day has replied, it sends one warm thank-you message and
stops for the day. Weekends and national holidays skip evening check-ins. On
Nia's school-holiday dates, only Ilham is expected. First reminders and
thank-you messages rotate daily across English, Indonesian, and Arabic variants,
while follow-up reminders are picked randomly per notification.

## Active files

- `attendance_bot.py` — the active bot. Uses only the Python standard library.
- `holidays.json` — Indonesian national holidays and joint leave dates. Evening
  reminders skip these dates before reading state or Telegram; the 08:00 WIB
  morning check still runs for Ilham.
- `nia_off.json` — Nia's MAN 2 Kota Cilegon school-holiday date ranges. On these
  dates only Ilham is expected, named, and thanked.
- `test_attendance_bot.py` — standard-library unit tests (`python -m unittest`).
- `legacy/simple_reminder_bot.py` — legacy one-shot version; do not use for new work.
- `.github/workflows/reminder.yml` — GitHub Actions workflow.
- `state.json` — runtime state, created/updated by the bot. Never edit by hand
  unless debugging, and never commit secrets inside it.

## Rules

1. Keep all code, comments, filenames, and documentation in English. Notification messages sent to Telegram may be multilingual (English, Indonesian, Arabic) and should stay warm, clear, and respectful.
2. Never put tokens, chat IDs, or Telegram user IDs in README or any tracked
   file. Secrets belong only in `.env` (local, gitignored) and GitHub Secrets.
3. Never commit `.env`.
4. GitHub Actions evaluates `cron` in UTC. The `timezone` option was tested and
   was not honoured on this repository. Use explicit UTC values:
   - `0 1 * * *` = 08:00 WIB daily (missed previous workday check)
   - `30 9 * * 1-5` = 16:30 WIB Mon-Fri (first reminder)
   - `0,30 10-13 * * 1-5` = 17:00-20:30 WIB Mon-Fri, every 30 minutes
   - `0 14 * * 1-5` = 21:00 WIB Mon-Fri (final reminder)
5. GitHub `schedule` events are not reliable here. The recommended trigger is
   cron-job.org calling the `workflow_dispatch` endpoint every 30 minutes.
6. The bot's morning window is 07:58-09:30 WIB daily (deduplicated via
   `morning_checked` and `missed_notified`, checking Ilham even on weekends or
   national holidays, and checking Nia only on Nia's workdays; overridable via
   `MORNING_CHECK=true`). Weekends (Saturday and Sunday) and national holidays
   skip evening check-ins. The evening window guard prevents sends outside
   16:30-21:30 WIB (the 21:00 slot has a grace period for late triggers) unless
   `FORCE=true`, which also overrides the 30-minute slot and deduplication
   guards. `DRY_RUN=true` exercises logic without sending or writing state, and
   reads Telegram updates without an offset so no reply is acknowledged. Use it
   for safe tests.
7. Deduplication is slot-based: at most one reminder per 30-minute slot, and one
   thank-you per day via the `thanked` flag. Anyone still pending must be
   reminded at every new slot; do not revert to a time-based interval.
8. Indonesian national holidays and joint leave (cuti bersama) skip evening
   reminders before reading state, fetching Telegram updates, or sending
   messages; during the 08:00 WIB morning window, Ilham's missed-attendance
   check still runs. Keep `holidays.json` aligned with the official SKB 3
   Menteri calendar and update it when the next year's SKB is published. If the
   file is missing or invalid, log a warning and continue normally (fail open).
9. Nia's school holidays are tracked in `nia_off.json` as inclusive date ranges,
   based on the Kanwil Kemenag Provinsi Banten madrasah Kaldik (currently
   Keputusan Nomor 025/B/Tahun 2026). On those dates only Ilham is expected,
   named, and thanked; Nia's replies may still be recorded but must not affect
   pending or thank-you logic. Keep reading state, fetching updates, and sending
   to the group. Do not put school breaks in `holidays.json`; that file is only
   for national holidays and cuti bersama. If `nia_off.json` is missing or
   invalid, log a warning and expect both people on weekdays (fail open).

## Environment notes for this workspace

- Plain `git push` and `curl` crash here because of a broken libcurl. Use
  `gh api` for GitHub operations, or `dulwich` if a real git push is needed.
- Updating files under `.github/workflows/` via the GitHub API requires the
  `workflow` scope. Refresh it with `gh auth refresh -s workflow --hostname github.com`.
- Verify workflow changes with `gh api repos/iggusti/hadirIn/actions/workflows`
  and inspect runs with `gh run view <id> --log`.
- The workflow uses a `concurrency` group so overlapping triggers cannot
  double-send before state is written.

## Safe test command

Run a dry check locally with environment variables from `.env`, plus
`ILHAM_ID`, `NIA_ID`, `NIA_ID_2`, `GH_TOKEN`, `REPO`, and `DRY_RUN=true`.
