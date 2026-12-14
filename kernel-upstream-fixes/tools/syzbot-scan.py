#!/usr/bin/env python3
"""List fresh, likely fixable syzbot upstream bugs.

Keeps bugs that were reported recently, have a C reproducer, are not
fix-bisected, have no patch on the mailing list, and have a concrete
crash type (KASAN, UBSAN, WARNING, BUG, GPF). Bugs with a cause
bisection are shown first, with the suspected commit.

Usage:
  syzbot-scan.py [--days 3] [--subsystems mm,block,ext4] [--need-cause] [--any-repro]
"""
import argparse
import html
import re
import sys
import time
import urllib.request
from html.parser import HTMLParser

BASE = "https://syzkaller.appspot.com"
DEFAULT_SUBS = "mm,block,ext4,xfs,btrfs,nbd,kernel,kvm,fs,udf,jfs,hfs,ntfs3,ocfs2"
GOOD = re.compile(r"KASAN|UBSAN|KMSAN|WARNING|kernel BUG|BUG:|general protection fault"
                  r"|null-ptr-deref|use-after-free|out-of-bounds")
BAD = re.compile(r"task hung|rcu detected stall|soft lockup|hard lockup|no output"
                 r"|lost connection|MAX_LOCKDEP|workqueue lockup|unregister_netdevice"
                 r"|possible deadlock|circular locking")


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "syzbot-scan"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", "replace")


class Table(HTMLParser):
    """Collect rows of the first table.list_table: cell texts + title href."""

    def __init__(self):
        super().__init__()
        self.rows, self.in_table, self.depth = [], False, 0
        self.row = self.cell = None
        self.href = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table" and "list_table" in (a.get("class") or "") and not self.in_table:
            self.in_table, self.depth = True, 1
            return
        if not self.in_table:
            return
        if tag == "table":
            self.depth += 1
        elif tag == "tr":
            self.row, self.href = [], None
        elif tag == "td" and self.row is not None:
            self.cell = []
        elif tag == "a" and self.href is None and "/bug?" in (a.get("href") or ""):
            self.href = a["href"]

    def handle_endtag(self, tag):
        if not self.in_table:
            return
        if tag == "table":
            self.depth -= 1
            if self.depth == 0:
                self.in_table = False
        elif tag == "td" and self.cell is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row:
            self.rows.append((self.row, self.href))
            self.row = None

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)


def age_days(s):
    """'4d16h' -> 4.67, '48m' -> 0.03."""
    total = 0.0
    for n, u in re.findall(r"(\d+)([dhm])", s):
        total += int(n) * {"d": 1, "h": 1 / 24, "m": 1 / 1440}[u]
    return total if total else 9999


def cause_commit(href):
    text = html.unescape(re.sub(r"<[^>]+>", " ", get(BASE + href)))
    text = " ".join(text.split())
    m = re.search(r"(AI )?cause bisection: introduced by .{0,40}?commit ([0-9a-f]{12,40}) "
                  r"Author: .*? Date: .*? \d{4} [+-]\d{4} (.{1,100}?) (?:✨|Crash:|Repro:)",
                  text, re.I)
    if m:
        return m.group(2)[:12], ("(AI) " if m.group(1) else "") + m.group(3)
    return None, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=3, help="reported within N days")
    ap.add_argument("--subsystems", default=DEFAULT_SUBS)
    ap.add_argument("--need-cause", action="store_true", help="only cause-bisected bugs")
    ap.add_argument("--any-repro", action="store_true", help="also keep bugs without a C repro")
    ap.add_argument("--all-types", action="store_true",
                    help="keep hangs, stalls and lockdep reports too")
    ap.add_argument("--last-days", type=float, default=0,
                    help="only bugs that crashed within N days (0 = any)")
    ap.add_argument("--no-cause", action="store_true",
                    help="skip fetching each bug page for the cause commit")
    args = ap.parse_args()

    seen, hits = set(), []
    for sub in args.subsystems.split(","):
        try:
            p = Table()
            p.feed(get(f"{BASE}/upstream" + ("" if sub == "all" else f"/s/{sub}")))
        except Exception as e:  # keep going on one bad subsystem
            print(f"warn: {sub}: {e}", file=sys.stderr)
            continue
        for cells, href in p.rows:
            # Title | Rank | Repro | Cause bisect | Fix bisect | Count | Last | Reported | Discussions
            if len(cells) < 9 or not href or href in seen:
                continue
            seen.add(href)
            title, _, repro, cause, fix, count, last, reported, disc = cells[:9]
            if age_days(reported) > args.days or fix or ("C" not in repro and not args.any_repro):
                continue
            if "PATCH" in disc:
                continue
            if not args.all_types and (not GOOD.search(title) or BAD.search(title)):
                continue
            if args.last_days and age_days(last) > args.last_days:
                continue
            if args.need_cause and cause != "done":
                continue
            hits.append(dict(sub=sub, title=title, cause=cause, count=count,
                             last=last, reported=reported, href=href))
        time.sleep(1)

    for h in hits:
        h["commit"], h["subject"] = (None, None) if args.no_cause else cause_commit(h["href"])
        if not args.no_cause:
            time.sleep(1)
    hits.sort(key=lambda h: (h["commit"] is None, age_days(h["reported"])))

    print(f"# syzbot scan: reported within {args.days:g} days, {len(hits)} bugs\n")
    if not hits:
        return
    print("| Bug | Subsystem | Reported | Count | Last | Suspected commit |")
    print("|---|---|---|---|---|---|")
    for h in hits:
        title = re.sub(r" prio:\w+.*$", "", h["title"]).replace("|", "/")
        cause = f"`{h['commit']}` {h['subject']}" if h["commit"] else h["cause"] or "-"
        print(f"| [{title}]({BASE}{h['href']}) | {h['sub']} | {h['reported']} | "
              f"{h['count']} | {h['last']} | {cause} |")


if __name__ == "__main__":
    main()
