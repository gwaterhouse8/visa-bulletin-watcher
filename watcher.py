#!/usr/bin/env python3
"""
Visa Bulletin Watcher
---------------------
Runs daily on Render. Checks two things every run:

  1. Which chart USCIS has designated for EMPLOYMENT-BASED adjustment-of-status
     filings this month: "Final Action Dates" or "Dates for Filing".
  2. The EB-3 Worldwide *Final Action Date* in the bulletin USCIS points to.

It emails you when you can file an I-485, which happens when EITHER:

  (A) USCIS designates the **Dates for Filing** chart for employment-based cases
      (EB-3 Worldwide is "Current" on that chart, so you'd be immediately eligible), OR
  (B) the EB-3 Worldwide **Final Action Date** advances to on/after your priority
      date (you'd be current under Final Action regardless of which chart is used).

If neither is true, it stays quiet -- except for an optional once-a-month
heartbeat so you know it's still alive.

All configuration is via environment variables (set them in the Render dashboard,
NOT in code, so your email password never lives in the repo).
"""

import os
import re
import sys
import html
import smtplib
import datetime as dt
from email.message import EmailMessage

import requests

# ---------------------------------------------------------------------------
# Config (from environment)
# ---------------------------------------------------------------------------
PRIORITY_DATE = os.environ.get("PRIORITY_DATE", "2024-10-19")  # your EB-3 PD
CATEGORY_LABEL = os.environ.get("CATEGORY_LABEL", "EB-3 Worldwide")

SMTP_HOST = os.environ.get("SMTP_HOST", "")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASS = os.environ.get("SMTP_PASS", "")
EMAIL_FROM = os.environ.get("EMAIL_FROM", SMTP_USER)
EMAIL_TO = os.environ.get("EMAIL_TO", "")

HEARTBEAT_DAY = int(os.environ.get("HEARTBEAT_DAY", "1"))   # 0 disables heartbeat
EMAIL_ON_ERROR = os.environ.get("EMAIL_ON_ERROR", "1") == "1"
DRY_RUN = os.environ.get("DRY_RUN", "0") == "1"             # print, don't send

USCIS_URL = ("https://www.uscis.gov/green-card/green-card-processes-and-procedures/"
             "visa-availability-priority-dates/"
             "adjustment-of-status-filing-charts-from-the-visa-bulletin")
HEADERS = {"User-Agent": "Mozilla/5.0 (visa-bulletin-watcher)"}
MONTHS = ["january", "february", "march", "april", "may", "june",
          "july", "august", "september", "october", "november", "december"]
MON_ABBR = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN",
            "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def fetch(url):
    r = requests.get(url, headers=HEADERS, timeout=45)
    r.raise_for_status()
    return r.text


def strip(text):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(text)))


def parse_bulletin_date(token):
    """'01JUN24' -> date. Returns None for 'C'/'U'/anything non-date."""
    token = token.strip().upper()
    if not re.fullmatch(r"\d{2}[A-Z]{3}\d{2}", token):
        return None
    day = int(token[0:2])
    mon = MON_ABBR.index(token[2:5]) + 1
    yr = 2000 + int(token[5:7])
    return dt.date(yr, mon, day)


def get_uscis_designation():
    """Returns (chart_label, month_name, year:int) for employment-based filings."""
    t = strip(fetch(USCIS_URL))
    m = re.search(
        r"For Employment-Based Preference Filings:.*?"
        r"(Final Action Dates|Dates for Filing)"
        r".{0,80}?Visa Bulletin for ([A-Z][a-z]+)\s+(\d{4})",
        t,
    )
    if not m:
        raise RuntimeError("Could not locate the employment-based chart "
                           "designation on the USCIS page (page layout may have changed).")
    return m.group(1), m.group(2), int(m.group(3))


def get_eb3_final_action_date(month_name, year):
    """Best-effort: EB-3 Worldwide Final Action Date from the referenced bulletin."""
    mi = MONTHS.index(month_name.lower()) + 1
    folder = year + 1 if mi >= 10 else year   # DOS files Oct-Dec under next FY folder
    url = ("https://travel.state.gov/content/travel/en/legal/visa-law0/"
           f"visa-bulletin/{folder}/visa-bulletin-for-{month_name.lower()}-{year}.html")
    t = strip(fetch(url))
    emp = t.find("EMPLOYMENT-BASED PREFERENCES")
    if emp == -1:
        emp = 0
    # First "3rd <value>" after the employment section header is the
    # EB-3 Worldwide *Final Action* cell (the Dates-for-Filing table comes later).
    hits = re.findall(r"\b3rd\b\s+(\d{2}[A-Z]{3}\d{2}|C|U)", t[emp:])
    if not hits:
        raise RuntimeError("Could not parse the EB-3 row from the bulletin.")
    return hits[0], url


def send_email(subject, body):
    if DRY_RUN:
        print("---- DRY RUN: email not sent ----")
        print("SUBJECT:", subject)
        print(body)
        return
    if not (SMTP_HOST and SMTP_USER and SMTP_PASS and EMAIL_TO):
        raise RuntimeError("Email env vars are not fully configured "
                           "(need SMTP_HOST, SMTP_USER, SMTP_PASS, EMAIL_TO).")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = EMAIL_FROM
    msg["To"] = EMAIL_TO
    msg.set_content(body)
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=45) as s:
        s.starttls()
        s.login(SMTP_USER, SMTP_PASS)
        s.send_message(msg)
    print("Email sent to", EMAIL_TO)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    today = dt.date.today()
    my_pd = dt.date.fromisoformat(PRIORITY_DATE)

    chart, month_name, year = get_uscis_designation()
    print(f"[{today}] USCIS EB designation: {chart} (bulletin: {month_name} {year})")

    # Best-effort second signal; never let a parse failure suppress the chart alert.
    fa_token, fa_url, fa_date = None, None, None
    try:
        fa_token, fa_url = get_eb3_final_action_date(month_name, year)
        fa_date = parse_bulletin_date(fa_token)
        print(f"       {CATEGORY_LABEL} Final Action Date: {fa_token}")
    except Exception as e:  # noqa: BLE001
        print("       (could not read EB-3 final action date:", e, ")")

    chart_open = (chart == "Dates for Filing")
    fa_current = (fa_date is not None and fa_date >= my_pd)
    eligible = chart_open or fa_current

    if eligible:
        reasons = []
        if chart_open:
            reasons.append(
                "USCIS designated the DATES FOR FILING chart for employment-based "
                "cases this month. EB-3 Worldwide is Current on that chart, so you "
                "are eligible to file Form I-485 now."
            )
        if fa_current:
            reasons.append(
                f"The {CATEGORY_LABEL} FINAL ACTION date ({fa_token}) has reached or "
                f"passed your priority date ({my_pd:%d %b %Y}). You are current under "
                "Final Action and eligible to file Form I-485."
            )
        subject = "ACTION: You can file your I-485 (visa bulletin update)"
        body = (
            "Visa Bulletin Watcher — you may now be eligible to file.\n\n"
            + "\n\n".join(f"- {r}" for r in reasons)
            + f"\n\nBulletin month: {month_name} {year}"
            + f"\nUSCIS EB chart in effect: {chart}"
            + (f"\n{CATEGORY_LABEL} Final Action Date: {fa_token}" if fa_token else "")
            + f"\nYour priority date: {my_pd:%d %b %Y}"
            + "\n\nVerify before acting:\n"
            + f"  USCIS (operative chart): {USCIS_URL}\n"
            + (f"  Bulletin: {fa_url}\n" if fa_url else "")
            + "\nThen confirm filing readiness with your attorney immediately — this "
            "is the window that was missed last time.\n"
        )
        send_email(subject, body)
        return

    # Not eligible: stay quiet, except optional monthly heartbeat.
    if HEARTBEAT_DAY and today.day == HEARTBEAT_DAY:
        subject = f"Visa Bulletin Watcher — no action needed ({month_name} {year})"
        body = (
            "Monthly status check. No filing window for you yet.\n\n"
            f"USCIS EB chart in effect: {chart} (you must be current under this chart "
            "to file).\n"
            + (f"{CATEGORY_LABEL} Final Action Date: {fa_token}\n" if fa_token else "")
            + f"Your priority date: {my_pd:%d %b %Y}\n\n"
            "The watcher will email you the moment EITHER the chart flips to Dates for "
            "Filing OR the Final Action date passes your priority date.\n"
        )
        send_email(subject, body)
    else:
        print("       No action needed; staying quiet.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        print("ERROR:", e, file=sys.stderr)
        if EMAIL_ON_ERROR:
            try:
                send_email(
                    "Visa Bulletin Watcher — check failed",
                    "The watcher hit an error and could not complete a check:\n\n"
                    f"{e}\n\nThis usually means a source page changed layout or was "
                    "briefly unreachable. If it repeats, the parser may need a tweak.\n",
                )
            except Exception as e2:  # noqa: BLE001
                print("Also failed to send error email:", e2, file=sys.stderr)
        sys.exit(1)
