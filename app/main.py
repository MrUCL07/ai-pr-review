"""FastAPI server that receives GitHub webhooks.

Run with:  uvicorn app.main:app --reload --port 8000
"""
import hashlib
import hmac
import json
import logging
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request

from . import db
from .config import settings
from .github_client import GitHubClient, get_installation_token
from .reviewer import review_pull_request

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("pr-reviewer")

PR_ACTIONS = {"opened", "synchronize", "reopened", "ready_for_review"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    yield


app = FastAPI(title="PR Reviewer Agent", lifespan=lifespan)


def verify_signature(body: bytes, signature: str | None, secret: str) -> bool:
    """GitHub signs every webhook with your secret. Reject anything that doesn't match."""
    if not secret or not signature:
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


async def handle_review(installation_id: int, owner: str, repo: str, number: int) -> None:
    gh = None
    try:
        token = await get_installation_token(settings.github_app_id, settings.private_key(), installation_id)
        gh = GitHubClient(token)
        await review_pull_request(gh, owner, repo, number)
        log.info("Posted review on %s/%s#%d", owner, repo, number)
    except Exception:
        log.exception("Review failed for %s/%s#%d", owner, repo, number)
    finally:
        if gh:
            await gh.close()


@app.get("/")
async def health():
    return {"status": "ok", "service": "pr-reviewer"}


@app.get("/stats")
async def stats():
    return db.get_stats()


@app.post("/webhook")
async def webhook(request: Request, background_tasks: BackgroundTasks):
    body = await request.body()
    if not verify_signature(body, request.headers.get("X-Hub-Signature-256"), settings.webhook_secret):
        raise HTTPException(status_code=401, detail="Invalid signature")

    event = request.headers.get("X-GitHub-Event", "")
    payload = json.loads(body)

    if event == "ping":
        return {"msg": "pong"}

    installation_id = payload.get("installation", {}).get("id")
    repo_info = payload.get("repository", {})
    owner, repo = repo_info.get("owner", {}).get("login"), repo_info.get("name")

    # 1) Automatic review when a PR is opened or updated
    if event == "pull_request" and payload.get("action") in PR_ACTIONS:
        pr = payload["pull_request"]
        if pr.get("draft"):
            return {"status": "ignored", "reason": "draft PR"}
        background_tasks.add_task(handle_review, installation_id, owner, repo, pr["number"])
        return {"status": "queued"}

    # 2) Manual re-review: someone comments "/review" on a PR
    if event == "issue_comment" and payload.get("action") == "created":
        issue, comment = payload["issue"], payload["comment"]
        is_pr = "pull_request" in issue
        is_bot = comment.get("user", {}).get("type") == "Bot"
        if is_pr and not is_bot and comment.get("body", "").strip().lower().startswith("/review"):
            background_tasks.add_task(handle_review, installation_id, owner, repo, issue["number"])
            return {"status": "queued"}

    return {"status": "ignored"}
