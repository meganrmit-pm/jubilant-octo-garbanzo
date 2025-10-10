#!/usr/bin/env python3
import os
import sys
import time
import csv
import pathlib
from datetime import datetime, timezone, timedelta
import praw

# ----- Read inputs from environment (set by the workflow inputs) -----
SUBREDDIT = os.getenv("SUBREDDIT", "crossfit").strip()
DAYS_BACK = int(os.getenv("DAYS_BACK", "365"))
MAX_POSTS = int(os.getenv("MAX_POSTS", "300"))
PER_QUERY_LIMIT = int(os.getenv("PER_QUERY_LIMIT", "200"))
TOP_N_COMMENTS = int(os.getenv("TOP_N_COMMENTS", "3"))

# Keywords you can tweak anytime (add/remove phrases)
KEYWORDS = [
    "cap",
    "the cap",
    "affiliate programming",
    "crossfit affiliate programming",
    "crossfit cap",
    "cap program",
    "programming from hq",
    "hq programming",
    "atk",
    "affiliate toolkit",
]

# ----- Reddit API setup -----
CLIENT_ID = os.getenv("REDDIT_CLIENT_ID")
CLIENT_SECRET = os.getenv("REDDIT_CLIENT_SECRET")
USER_AGENT = os.getenv("REDDIT_USER_AGENT", "voice-of-athlete-cap/1.0")

if not CLIENT_ID or not CLIENT_SECRET:
    print("ERROR: Missing Reddit credentials. Set REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET as repo secrets.")
    sys.exit(1)

reddit = praw.Reddit(
    client_id=CLIENT_ID,
    client_secret=CLIENT_SECRET,
    user_agent=USER_AGENT,
    check_for_async=False,
)

print(
    f"✅ Using subreddit={SUBREDDIT} days_back={DAYS_BACK} "
    f"max_posts={MAX_POSTS} per_query_limit={PER_QUERY_LIMIT}"
)

# ----- Time window -----
now = datetime.now(timezone.utc)
since = now - timedelta(days=DAYS_BACK)

# PRAW search can't do exact days easily, so we map days to Reddit time_filters (approx)
def pick_time_filter(days: int) -> str:
    if days <= 7:
        return "week"
    if days <= 31:
        return "month"
    if days <= 365:
        return "year"
    return "all"

TIME_FILTER = pick_time_filter(DAYS_BACK)

# ----- Prepare output folder/file -----
out_dir = pathlib.Path("data")
out_dir.mkdir(parents=True, exist_ok=True)
stamp = datetime.utcnow().strftime("%Y%m%d-%H%M%S")
csv_path = out_dir / f"{SUBREDDIT}_cap_results_{stamp}.csv"

# ----- Helpers -----
def build_queries(keywords):
    # Build simple OR-queries in small groups to avoid overly long queries
    # e.g. ("cap" OR "affiliate programming")
    group = []
    groups = []
    max_terms_per_query = 4
    for kw in keywords:
        group.append(f'"{kw}"')
        if len(group) == max_terms_per_query:
            groups.append("(" + " OR ".join(group) + ")")
            group = []
    if group:
        groups.append("(" + " OR ".join(group) + ")")
    return groups

def get_top_comments(submission, top_n):
    submission.comment_sort = "top"
    submission.comments.replace_more(limit=0)
    comments = []
    for c in submission.comments[:top_n]:
        comments.append(

