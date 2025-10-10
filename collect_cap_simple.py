# Reddit CAP Scraper — Polished v2

A safer, slightly sturdier version of your coworker’s setup. It keeps the same no‑code GitHub Action flow, adds optional keyword input at run‑time, a few extra columns in the CSV, gentler rate‑limit handling, and clearer logging.

---

## 1) `requirements.txt`

```txt
praw
pandas
```

---

## 2) `collect_reddit.py`

```python
import os, sys, time, csv, pathlib
from datetime import datetime, timezone, timedelta
from typing import List
import praw

# ---------------- Inputs from environment (set by the workflow inputs) ----------------
SUBREDDIT = os.getenv("SUBREDDIT", "crossfit").strip()
DAYS_BACK = int(os.getenv("DAYS_BACK", "365"))
MAX_POSTS = int(os.getenv("MAX_POSTS", "300"))
PER_QUERY_LIMIT = int(os.getenv("PER_QUERY_LIMIT", "200"))
TOP_N_COMMENTS = int(os.getenv("TOP_N_COMMENTS", "3"))
KEYWORDS_INPUT = os.getenv("KEYWORDS_INPUT", "").strip()

# Default keywords (used if KEYWORDS_INPUT is blank)
DEFAULT_KEYWORDS = [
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


def parse_keywords(raw: str) -> List[str]:
    if not raw:
        return DEFAULT_KEYWORDS
    # Accept comma or newline separated input; strip quotes/spaces
    parts = []
    for line in raw.replace("\r", "\n").split("\n"):
        for chunk in line.split(","):
            kw = chunk.strip().strip('"').strip("'")
            if kw:
                parts.append(kw)
    # De‑dupe while preserving order
    seen = set()
    uniq = []
    for kw in parts:
        k = kw.lower()
        if k not in seen:
            seen.add(k)
            uniq.append(kw)
    return uniq or DEFAULT_KEYWORDS

KEYWORDS = parse_keywords(KEYWORDS_INPUT)

# ---------------- Reddit API setup ----------------
CLIENT_ID = os.getenv("REDDIT_CLIENT_ID")
CLIENT_SECRET = os.getenv("REDDIT_CLIENT_SECRET")
USER_AGENT = os.getenv("REDDIT_USER_AGENT", "voice-of-athlete-cap/2.0")

if not CLIENT_ID or not CLIENT_SECRET:
    print("ERROR: Missing Reddit credentials. Set REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET as repo secrets.")
    sys.exit(1)

reddit = praw.Reddit(
    client_id=CLIENT_ID,
    client_secret=CLIENT_SECRET,
    user_agent=USER_AGENT,
    check_for_async=False,
)

print(f"✅ Using subreddit={SUBREDDIT} days_back={DAYS_BACK} max_posts={MAX_POSTS} per_query_limit={PER_QUERY_LIMIT} top_n_comments={TOP_N_COMMENTS}")
print(f"🔎 Keywords: {KEYWORDS}")

# ---------------- Time window ----------------
now = datetime.now(timezone.utc)
since = now - timedelta(days=DAYS_BACK)


def pick_time_filter(days: int) -> str:
    # Reddit time filters are coarse; this keeps behavior predictable
    if days <= 7:
        return "week"
    if days <= 31:
        return "month"
    if days <= 365:
        return "year"
    return "all"

TIME_FILTER = pick_time_filter(DAYS_BACK)

# ---------------- Output path ----------------
out_dir = pathlib.Path("data")
out_dir.mkdir(parents=True, exist_ok=True)
stamp = datetime.utcnow().strftime("%Y%m%d-%H%M%S")
csv_path = out_dir / f"{SUBREDDIT}_cap_results_{stamp}.csv"

# ---------------- Helpers ----------------

def build_queries(keywords: List[str]) -> List[str]:
    # Build OR-queries in small groups to avoid overly long queries
    group, groups = [], []
    max_terms_per_query = 4
    for kw in keywords:
        group.append(f'"{kw}"')
        if len(group) == max_terms_per_query:
            groups.append("(" + " OR ".join(group) + ")")
            group = []
    if group:
        groups.append("(" + " OR ".join(group) + ")")
    return groups


def get_top_comments(submission, top_n: int):
    try:
        submission.comment_sort = "top"
        submission.comments.replace_more(limit=0)
        comments = []
        for c in submission.comments[: top_n]:
            comments.append({
                "comment_id": getattr(c, "id", ""),
                "comment_author": getattr(getattr(c, "author", None), "name", ""),
                "comment_body": (getattr(c, "body", "") or "").replace("\n", " ").strip(),
                "comment_score": getattr(c, "score", 0),
                "comment_permalink": f"https://reddit.com{getattr(c, 'permalink', '')}",
            })
        return comments
    except Exception as e:
        print(f"⚠️ Failed to load comments for {submission.id}: {e}")
        return []


# ---------------- Collect ----------------
queries = build_queries(KEYWORDS)
seen = set()
rows = []

for q in queries:
    if len(rows) >= MAX_POSTS:
        break

    print(f"🔍 Search query: {q} | time_filter={TIME_FILTER}")
    try:
        results = reddit.subreddit(SUBREDDIT).search(
            query=q,
            sort="new",
            time_filter=TIME_FILTER,
            syntax="lucene",
            limit=min(PER_QUERY_LIMIT, MAX_POSTS - len(rows)),
        )
    except Exception as e:
        print(f"❌ Search failed for {q}: {e}")
        continue

    for post in results:
        if post.id in seen:
            continue

        post_dt = datetime.fromtimestamp(getattr(post, "created_utc", 0), tz=timezone.utc)
        if post_dt < since:
            continue

        seen.add(post.id)

        comments = get_top_comments(post, TOP_N_COMMENTS)

        base = {
            "subreddit": getattr(post, "subreddit", ""),
            "matched_query": q,
            "post_id": post.id,
            "post_title": (getattr(post, "title", "") or "").strip(),
            "post_selftext": (getattr(post, "selftext", "") or "").replace("\n", " ").strip(),
            "post_url": f"https://reddit.com{getattr(post, 'permalink', '')}",
            "post_score": getattr(post, "score", 0),
            "post_created_utc": datetime.utcfromtimestamp(getattr(post, "created_utc", 0)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "post_author": getattr(getattr(post, "author", None), "name", ""),
            "post_flair": getattr(post, "link_flair_text", ""),
            "post_num_comments": getattr(post, "num_comments", 0),
            "post_over_18": getattr(post, "over_18", False),
            "post_is_self": getattr(post, "is_self", False),
        }

        if not comments:
            rows.append({**base,
                        "comment_rank": 0,
                        "comment_id": "",
                        "comment_author": "",
                        "comment_body": "",
                        "comment_score": "",
                        "comment_permalink": ""})
        else:
            for rank, c in enumerate(comments, start=1):
                rows.append({**base,
                            "comment_rank": rank,
                            **c})

        if len(rows) >= MAX_POSTS:
            break

        # Gentle pacing to respect API limits
        time.sleep(0.3)

# ---------------- Write CSV ----------------
fieldnames = [
    "subreddit","matched_query",
    "post_id","post_title","post_selftext","post_url","post_score","post_created_utc",
    "post_author","post_flair","post_num_comments","post_over_18","post_is_self",
    "comment_rank","comment_id","comment_author","comment_body","comment_score","comment_permalink"
]

with open(csv_path, "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=fieldnames)
    w.writeheader()
    for r in rows:
        w.writerow(r)

print(f"✅ Wrote {len(rows)} rows to {csv_path}")
```

---

## 3) `.github/workflows/collect-reddit.yml`

```yaml
name: Collect CAP Mentions (simple v2)

on:
  workflow_dispatch:
    inputs:
      subreddit:
        description: 'Subreddit name (without r/)'
        required: true
        default: 'crossfit'
      days_back:
        description: 'How many days back to search'
        required: true
        default: '365'
      max_posts:
        description: 'Max rows to write (posts × comments)'
        required: true
        default: '300'
      per_query_limit:
        description: 'Max posts per search query'
        required: true
        default: '200'
      top_n_comments:
        description: 'Number of top comments to include per post'
        required: true
        default: '3'
      keywords:
        description: 'Optional: comma or newline separated keywords; leave blank to use defaults'
        required: false
        default: ''
      push_csv:
        description: 'Also commit CSVs back to the repo?'
        type: choice
        options: ['false', 'true']
        default: 'false'

jobs:
  run:
    runs-on: ubuntu-24.04
    permissions:
      contents: write
    concurrency:
      group: reddit-cap-${{ github.ref }}
      cancel-in-progress: false
    steps:
      - name: Checkout
        uses: actions/checkout@v4
        with:
          fetch-depth: 0

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.11'
          cache: 'pip'

      - name: Install dependencies
        run: pip install -r requirements.txt

      - name: Echo inputs (for debugging)
        run: |
          echo "subreddit=${{ github.event.inputs.subreddit }}"
          echo "days_back=${{ github.event.inputs.days_back }}"
          echo "max_posts=${{ github.event.inputs.max_posts }}"
          echo "per_query_limit=${{ github.event.inputs.per_query_limit }}"
          echo "top_n_comments=${{ github.event.inputs.top_n_comments }}"
          echo "push_csv=${{ github.event.inputs.push_csv }}"
          echo "keywords=\n${{ github.event.inputs.keywords }}"

      - name: Run collector (v2)
        env:
          REDDIT_CLIENT_ID: ${{ secrets.REDDIT_CLIENT_ID }}
          REDDIT_CLIENT_SECRET: ${{ secrets.REDDIT_CLIENT_SECRET }}
          SUBREDDIT: ${{ github.event.inputs.subreddit }}
          DAYS_BACK: ${{ github.event.inputs.days_back }}
          MAX_POSTS: ${{ github.event.inputs.max_posts }}
          PER_QUERY_LIMIT: ${{ github.event.inputs.per_query_limit }}
          TOP_N_COMMENTS: ${{ github.event.inputs.top_n_comments }}
          KEYWORDS_INPUT: ${{ github.event.inputs.keywords }}
        run: |
          set -e
          python --version
          ls -la
          python collect_reddit.py

      - name: List outputs (for debugging)
        run: |
          echo "---- repo root ----" && ls -la
          echo "---- data/ ----" && ls -la data || true
          echo "---- reports/ ----" && ls -la reports || true

      - name: Upload CSV artifact
        uses: actions/upload-artifact@v4
        with:
          name: cap-results-${{ github.run_id }}
          path: |
            data/*.csv
          if-no-files-found: error

      - name: Optionally commit CSVs to repo
        if: ${{ github.event.inputs.push_csv == 'true' }}
        run: |
          set -e
          mkdir -p reports
          cp data/*.csv reports/ || true
          git config user.name "github-actions[bot]"
          git config user.email "github-actions[bot]@users.noreply.github.com"
          git add reports/*.csv || true
          git commit -m "Add CAP results CSVs (run ${{ github.run_id }})" || echo "Nothing to commit"
          git push || echo "Nothing pushed"

# Optional: uncomment to run nightly at 1:15 UTC
#  schedule:
#    - cron: '15 1 * * *'
```

---

## What changed vs. your original

* **Keywords at run‑time**: paste a comma/newline list into the Action input; leaves your defaults if blank.
* **CSV columns**: adds `subreddit`, `matched_query`, `post_author`, `post_flair`, `post_num_comments`, `post_over_18`, `post_is_self`, and `comment_author`.
* **Safer comment fetching** with try/except so single failures don’t halt the run.
* **Gentle pacing** (`sleep(0.3)`) to respect API limits.
* **ISO 8601 timestamps** for easier parsing.
* **Minor hygiene**: concurrency group and clearer logs.

## How to use

1. Add these three files (same locations as before).
2. In **Actions → Collect CAP Mentions (simple v2)**, click **Run workflow**.
3. Optional: paste custom keywords (comma or newline separated).
4. Download the artifact ZIP → `data/…csv`.

## Nice-to‑have next

* A second artifact as **Parquet** for large datasets.
* A scheduled nightly run (uncomment the cron block).
* A small README with screenshots of where to click.
