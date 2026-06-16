# Visa Bulletin Watcher

A tiny daily job that emails you the moment you become eligible to file Form I-485.

It checks two things each run and emails you if **either** is true:

1. **USCIS designates the *Dates for Filing* chart** for employment-based cases
   (EB-3 Worldwide is "Current" on that chart → you can file now).
2. **The EB-3 Worldwide *Final Action Date* reaches/passes your priority date**
   (you'd be current under Final Action regardless of which chart is operative).

Otherwise it's silent, except for an optional once-a-month "still alive, no action
needed" heartbeat.

## Deploy on Render (cron job)

1. Put these files in a Git repo (GitHub/GitLab) Render can read.
2. Render Dashboard → **New → Cron Job** → connect the repo.
3. Settings:
   - **Runtime:** Python
   - **Build command:** `pip install -r requirements.txt`
   - **Command:** `python watcher.py`
   - **Schedule:** `0 13 * * *`  (daily ~9am ET)
4. Add the environment variables below, then **Save** and **Trigger run** once to test.

## Environment variables

| Key | Required | Example | Notes |
|-----|----------|---------|-------|
| `EMAIL_TO` | yes | `you@example.com` | Where alerts go |
| `SMTP_HOST` | yes | `smtp.gmail.com` | Your mail provider's SMTP host |
| `SMTP_PORT` | no | `587` | Defaults to 587 (STARTTLS) |
| `SMTP_USER` | yes | `you@gmail.com` | SMTP login |
| `SMTP_PASS` | yes | *(app password)* | **Gmail: use an App Password, not your login password** |
| `EMAIL_FROM` | no | `you@gmail.com` | Defaults to `SMTP_USER` |
| `PRIORITY_DATE` | no | `2024-10-19` | Your EB-3 priority date (default already set to this) |
| `HEARTBEAT_DAY` | no | `1` | Day of month for the "no action needed" email; `0` disables |
| `EMAIL_ON_ERROR` | no | `1` | Email you if a source page changes layout / is unreachable |

> Keep `SMTP_PASS` in Render's env vars only — never commit it.

## Gmail setup (if using Gmail)

1. Enable 2-Step Verification on your Google account.
2. Create an **App Password** (Google Account → Security → App passwords).
3. Use that 16-char value as `SMTP_PASS`, with `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=587`.

## Test locally

```bash
pip install -r requirements.txt
DRY_RUN=1 HEARTBEAT_DAY=$(date +%d) python watcher.py   # prints, sends nothing
```

## How it stays low-noise

It's stateless by design: while you're *not* eligible it sends nothing (aside from
the monthly heartbeat). When you *are* eligible it emails every run until you act —
a deliberate safety net so the window can't be missed the way it was before. Pause
the cron job in Render once you've filed.
