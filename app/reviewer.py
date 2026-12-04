"""Ties it together: fetch PR -> run agent -> post review -> log it."""
import logging
import time

import httpx

from . import db
from .agent import ReviewAgent, ReviewResult
from .github_client import GitHubClient

log = logging.getLogger(__name__)


def format_review_body(result: ReviewResult) -> str:
    body = f"## 🤖 AI Review\n\n{result.summary}"
    if result.dropped:
        body += "\n\n### Other notes\n" + "\n".join(
            f"- `{c['path']}` line {c['line']}: {c['body']}" for c in result.dropped
        )
    body += (f"\n\n<sub>{len(result.comments)} inline comments · {result.steps} agent steps · "
             f"{result.input_tokens + result.output_tokens:,} tokens</sub>")
    return body


async def review_pull_request(gh: GitHubClient, owner: str, repo: str, number: int,
                              post: bool = True) -> ReviewResult:
    start = time.monotonic()
    full_name = f"{owner}/{repo}"
    try:
        pr = await gh.get_pr(owner, repo, number)
        files = await gh.get_pr_files(owner, repo, number)
        log.info("Reviewing %s#%d (%d files)", full_name, number, len(files))

        result = await ReviewAgent(gh, owner, repo, pr, files).run()

        if post:
            try:
                await gh.post_review(owner, repo, number, pr["head"]["sha"],
                                     format_review_body(result), result.comments)
            except httpx.HTTPStatusError as e:
                # 422 usually means a comment pointed at a line GitHub rejected.
                # Fall back to putting everything in the review body.
                if e.response.status_code != 422:
                    raise
                log.warning("Inline comments rejected, posting as summary only")
                result.dropped.extend(result.comments)
                result.comments = []
                await gh.post_review(owner, repo, number, pr["head"]["sha"],
                                     format_review_body(result), [])

        db.log_review(full_name, number, "ok", len(result.comments) + len(result.dropped),
                      result.steps, result.input_tokens, result.output_tokens,
                      round(time.monotonic() - start, 2))
        return result
    except Exception as e:
        db.log_review(full_name, number, "error", duration_s=round(time.monotonic() - start, 2),
                      error=str(e)[:500])
        raise
