#!/usr/bin/env python3
import os
import re
import csv
import sys
import time
import argparse
from datetime import datetime, timezone
from typing import Iterable, Dict, List, Optional

from dotenv import load_dotenv
import praw
import prawcore


def init_reddit() -> praw.Reddit:
    load_dotenv()  # allow .env
    client_id = os.getenv("REDDIT_CLIENT_ID")
    client_secret = os.getenv("REDDIT_CLIENT_SECRET")
    user_agent = os.getenv("REDDIT_USER_AGENT")

    missing = [k for k, v in [
        ("REDDIT_CLIENT_ID", client_id),
        ("REDDIT_CLIENT_SECRET", client_secret),
        ("REDDIT_USER_AGENT", user_agent),
    ] if not v]
    if missing:
        raise RuntimeError(f"Missing env vars: {', '.join(missing)}")

    return praw.Reddit(
        client_id=client_id,
        client_secret=client_secret,
        user_agent=user_agent,
        ratelimit_seconds=5,
    )


def utc_to_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def make_snippet(text: str, term: str, window: int = 80) -> str:
    """Return a short snippet highlighting the first match of term in text."""
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text:
        return ""
    m = re.search(re.escape(term), text, re.IGNORECASE)
    if not m:
        return text[: window * 2 + 10]
    start = max(0, m.start() - window)
    end = min(len(text), m.end() + window)
    snippet = text[start:end]
    if start > 0:
        snippet = "…" + snippet
    if end < len(text):
        snippet = snippet + "…"
    return snippet


def safe_author_name(obj) -> str:
    try:
        a = obj.author
        return getattr(a, "name", "[deleted]") if a else "[deleted]"
    except Exception:
        return "[unknown]"


def write_csv(path: str, rows: List[Dict[str, str]]) -> None:
    fieldnames = [
        "type", "id", "permalink", "author", "created_utc", "created_iso",
        "score", "subreddit", "title", "text", "match_snippet"
    ]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fieldnames})


def search_submissions(sr, query: str, limit: int, time_filter: str) -> Iterable:
    """Search submissions by query in a subreddit."""
    # time_filter in {"all","day","hour","month","week","year"}
    return sr.search(query=query, sort="new", time_filter=time_filter, limit=limit)


def scan_recent_comments(sr, limit: int) -> Iterable:
    """Pull recent comments in a subreddit (Reddit API returns most recent first)."""
    return sr.comments(limit=limit)


def should_include(created_utc: float, since_ts: Optional[float]) -> bool:
    if since_ts is None:
        return True
    return created_utc >= since_ts


def collect(
    subreddit: str,
    term: str,
    out_csv: str,
    post_limit: int,
    comment_limit: int,
    time_filter: str,
    since: Optional[str],
) -> None:
    reddit = init_reddit()
    sr = reddit.subreddit(subreddit)

    term_lower = term.lower()
    since_ts = None
    if since:
        # Accept YYYY-MM-DD
        try:
            since_ts = datetime.strptime(since, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            raise RuntimeError("Invalid --since format. Use YYYY-MM-DD.")

    rows: List[Dict[str, str]] = []
    backoff = 5

    # 1) Submissions (title + selftext)
    try:
        for s in search_submissions(sr, query=term, limit=post_limit, time_filter=time_filter):
            if not should_include(s.created_utc, since_ts):
                continue
            body = (s.selftext or "")  # may be empty for link posts
            title = s.title or ""
            haystack = f"{title}\n{body}".lower()
            if term_lower in haystack:
                rows.append({
                    "type": "submission",
                    "id": s.id,
                    "permalink": f"https://reddit.com{s.permalink}",
                    "author": safe_author_name(s),
                    "created_utc": str(int(s.created_utc)),
                    "created_iso": utc_to_iso(s.created_utc),
                    "score": str(getattr(s, "score", 0)),
                    "subreddit": str(s.subreddit),
                    "title": title,
                    "text": body,
                    "match_snippet": make_snippet(f"{title}\n{body}", term),
                })
    except prawcore.exceptions.ResponseException as e:
        print(f"[WARN] Submission search failed: {e}", file=sys.stderr)

    # 2) Recent comments (scan & filter)
    fetched = 0
    while fetched < comment_limit:
        batch = min(1000, comment_limit - fetched)  # PRAW slices internally; this just tracks progress
        try:
            for c in scan_recent_comments(sr, limit=batch):
                fetched += 1
                if not should_include(c.created_utc, since_ts):
                    continue
                body = c.body or ""
                if term_lower in body.lower():
                    rows.append({
                        "type": "comment",
                        "id": c.id,
                        "permalink": f"https://reddit.com{c.permalink}",
                        "author": safe_author_name(c),
                        "created_utc": str(int(c.created_utc)),
                        "created_iso": utc_to_iso(c.created_utc),
                        "score": str(getattr(c, "score", 0)),
                        "subreddit": str(c.subreddit),
                        "title": getattr(getattr(c, "submission", None), "title", ""),
                        "text": body,
                        "match_snippet": make_snippet(body, term),
                    })
            # If we get here without exception, reset backoff
            backoff = 5
        except (prawcore.exceptions.ServerError,
                prawcore.exceptions.RequestException,
                prawcore.exceptions.ResponseException,
                prawcore.exceptions.Forbidden) as e:
            print(f"[WARN] Comment fetch error: {e}. Backing off {backoff}s…", file=sys.stderr)
            time.sleep(backoff)
            backoff = min(backoff * 2, 120)

        # PRAW handles paging internally for .comments(limit=...), so we just loop until fetched >= comment_limit.

    # De-duplicate (some items could collide across runs)
    seen = set()
    deduped = []
    for r in rows:
        key = (r["type"], r["id"])
        if key not in seen:
            seen.add(key)
            deduped.append(r)

    # Sort newest first
    deduped.sort(key=lambda r: int(r["created_utc"]), reverse=True)

    write_csv(out_csv, deduped)
    print(f"Saved {len(deduped)} matches to {out_csv}")
    print(f"Breakdown: {sum(1 for r in deduped if r['type']=='submission')} submissions, "
          f"{sum(1 for r in deduped if r['type']=='comment')} comments")


def main():
    parser = argparse.ArgumentParser(
        description="Scrape r/crossfit for mentions of a term (default: 'hiller') and save to CSV."
    )
    parser.add_argument("--subreddit", default="crossfit", help="Subreddit name without r/")
    parser.add_argument("--term", default="hiller", help="Search term (case-insensitive)")
    parser.add_argument("--out", default="crossfit_hiller.csv", help="Output CSV path")
    parser.add_argument("--post-limit", type=int, default=400, help="Max submissions to search")
    parser.add_argument("--comment-limit", type=int, default=3000, help="Max recent comments to scan")
    parser.add_argument("--time-filter", default="all",
                        choices=["hour", "day", "week", "month", "year", "all"],
                        help="Reddit search time filter for submissions")
    parser.add_argument("--since", default=None, help="Only include items created on/after this date (YYYY-MM-DD)")
    args = parser.parse_args()

    try:
        collect(
            subreddit=args.subreddit,
            term=args.term,
            out_csv=args.out,
            post_limit=args.post_limit,
            comment_limit=args.comment_limit,
            time_filter=args.time_filter,
            since=args.since,
        )
    except KeyboardInterrupt:
        print("\nInterrupted by user.", file=sys.stderr)
        sys.exit(130)


if __name__ == "__main__":
    main()
