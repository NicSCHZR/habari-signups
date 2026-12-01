import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone

SAST = timezone(timedelta(hours=2))
START = "2026-11-19"
TITLES = [
    ("SA Rugby Mag", "O09R4JEE", ("rugbymag",)),
    ("Compleat Golfer", "H42ASPYG", ("compleatgolfer",)),
    ("CarMag and Leisure Wheels", "HIB5B6DY", ("carmag", "leisurewheels")),
    ("Bona", "00U2DERA", ("bona",)),
    ("Getaway", "F7XE71PV", ("getaway",)),
    ("JSE Magazine", "FEOIALMS", ("jse",)),
    ("Garden & Home", "76NF0E79", ("gardenhome", "gardenandhome")),
]
MAIN = ("Main Habari code", "P1WO38QE")
OTHER = ("Other Habari account", "")
STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")


def stop(message):
    print("STOP: " + message, file=sys.stderr)
    sys.exit(1)


def load_rows(path):
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError) as e:
        stop("cannot read the Zoho answer: " + str(e))
    if isinstance(raw, dict) and raw.get("status") == "failure":
        stop("the Zoho query failed")
    body = raw
    if isinstance(body, dict) and isinstance(body.get("data"), dict):
        body = body["data"]
    if isinstance(body, dict):
        if (body.get("info") or {}).get("more_records"):
            stop("Zoho has more rows than one page holds")
        rows = body.get("data")
    else:
        rows = body
    if not isinstance(rows, list) or not rows:
        stop("the Zoho answer has no rows")
    return rows


def blank(title, code):
    return {"key": code or "OTHER", "title": title, "code": code, "since": 0, "all_time": 0, "verified": 0, "last": None}


def build(rows, now):
    today = now.date().isoformat()
    titles = [blank(t, c) for t, c, _ in TITLES]
    main = blank(*MAIN)
    other = blank(*OTHER)
    summary = {"since": 0, "verified_since": 0, "all_time": 0, "verified_all": 0, "last": None}
    daily = {}

    for r in rows:
        if not isinstance(r, dict):
            stop("a row is not an object")
        stamp = str(r.get("Created_Time") or "")
        n = r.get("COUNT(id)")
        if not STAMP.match(stamp) or not isinstance(n, int) or isinstance(n, bool) or n < 1:
            stop("a row has no valid date or count")
        day = stamp[:10]
        if day > today:
            stop("a sign-up has a date after today")
        who = re.sub(r"[^a-z0-9]", "", str(r.get("Referring_Agent") or "").lower())
        ok = r.get("KYC_Status") == "Approved"

        row = None
        for i, (_, _, keys) in enumerate(TITLES):
            if any(k in who for k in keys):
                row = titles[i]
                break
        if row is None:
            row = other if "habari" in who else main

        cell = daily.setdefault((day, row["key"]), [0, 0])
        cell[0] += n
        row["all_time"] += n
        summary["all_time"] += n
        if ok:
            cell[1] += n
            row["verified"] += n
            summary["verified_all"] += n
        if day >= START:
            row["since"] += n
            summary["since"] += n
            if ok:
                summary["verified_since"] += n
        if row["last"] is None or day > row["last"]:
            row["last"] = day
        if summary["last"] is None or day > summary["last"]:
            summary["last"] = day

    out_titles = titles + [main] + ([other] if other["all_time"] else [])
    out_daily = [
        {"day": day, "key": key, "signups": cell[0], "verified": cell[1]}
        for (day, key), cell in sorted(daily.items())
    ]
    if sum(x["signups"] for x in out_daily) != summary["all_time"]:
        stop("the per-day rows do not add up to the total")

    return {
        "updated": now.replace(microsecond=0).isoformat(),
        "campaign_start": START,
        "first_day": min(x["day"] for x in out_daily),
        "last_day": today,
        "summary": summary,
        "titles": out_titles,
        "daily": out_daily,
    }


def previous_total(path):
    try:
        with open(path, encoding="utf-8") as f:
            return int(json.load(f)["summary"]["all_time"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("answer")
    p.add_argument("out")
    p.add_argument("--expect-total", type=int, required=True)
    a = p.parse_args()

    data = build(load_rows(a.answer), datetime.now(SAST))
    s = data["summary"]
    if s["all_time"] != a.expect_total:
        stop("the rows add up to %d but the Zoho count is %d" % (s["all_time"], a.expect_total))

    before = previous_total(a.out)
    with open(a.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")

    print("OK updated %s" % data["updated"])
    print("since 19 Nov: %d, verified since: %d, all time: %d, verified all time: %d, last: %s"
          % (s["since"], s["verified_since"], s["all_time"], s["verified_all"], s["last"]))
    for t in data["titles"]:
        print("  %-28s since %d, all time %d, verified %d" % (t["title"], t["since"], t["all_time"], t["verified"]))
    print("per-day rows: %d, from %s to %s" % (len(data["daily"]), data["first_day"], data["last_day"]))
    if before is not None and s["all_time"] < before:
        print("NOTE: the all-time total went down from %d to %d" % (before, s["all_time"]))
