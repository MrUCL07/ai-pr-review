"""Review any public PR from your terminal, without setting up the GitHub App.

Great for developing and tuning the agent. Prints the review instead of posting it.

Usage:
    python -m scripts.review_local https://github.com/owner/repo/pull/123

Optional: set GITHUB_TOKEN in .env (a personal access token) to avoid low rate limits
and to use the search_code tool.
"""
import argparse
import asyncio
import logging
import os
import re
import sys

from app import db
from app.github_client import GitHubClient
from app.reviewer import format_review_body, review_pull_request

PR_URL = re.compile(r"github\.com/([^/]+)/([^/]+)/pull/(\d+)")


async def main() -> None:
    parser = argparse.ArgumentParser(description="Run the review agent on a PR and print the result.")
    parser.add_argument("pr_url", help="e.g. https://github.com/psf/requests/pull/6000")
    args = parser.parse_args()

    match = PR_URL.search(args.pr_url)
    if not match:
        sys.exit("That doesn't look like a GitHub PR URL.")
    owner, repo, number = match.group(1), match.group(2), int(match.group(3))

    db.init_db()
    gh = GitHubClient(os.getenv("GITHUB_TOKEN"))
    try:
        result = await review_pull_request(gh, owner, repo, number, post=False)
    finally:
        await gh.close()

    print("\n" + "=" * 70)
    print(format_review_body(result))
    print("=" * 70)
    for c in result.comments:
        print(f"\n📍 {c['path']}:{c['line']}\n{c['body']}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    asyncio.run(main())
