"""Thin async wrapper around the GitHub REST API."""
import time
from urllib.parse import quote

import httpx
import jwt

API = "https://api.github.com"
BASE_HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "pr-reviewer-agent",
}


def make_app_jwt(app_id: str, private_key: str) -> str:
    """A short-lived JWT that proves we are the GitHub App."""
    now = int(time.time())
    payload = {"iat": now - 60, "exp": now + 9 * 60, "iss": str(app_id)}
    return jwt.encode(payload, private_key, algorithm="RS256")


async def get_installation_token(app_id: str, private_key: str, installation_id: int) -> str:
    """Exchange the app JWT for a token scoped to one installation (one user/org)."""
    headers = {**BASE_HEADERS, "Authorization": f"Bearer {make_app_jwt(app_id, private_key)}"}
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(f"{API}/app/installations/{installation_id}/access_tokens", headers=headers)
        r.raise_for_status()
        return r.json()["token"]


class GitHubClient:
    def __init__(self, token: str | None = None):
        headers = dict(BASE_HEADERS)
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self.http = httpx.AsyncClient(base_url=API, headers=headers, timeout=30)

    async def close(self):
        await self.http.aclose()

    async def get_pr(self, owner: str, repo: str, number: int) -> dict:
        r = await self.http.get(f"/repos/{owner}/{repo}/pulls/{number}")
        r.raise_for_status()
        return r.json()

    async def get_pr_files(self, owner: str, repo: str, number: int) -> list[dict]:
        files, page = [], 1
        while True:
            r = await self.http.get(
                f"/repos/{owner}/{repo}/pulls/{number}/files",
                params={"per_page": 100, "page": page},
            )
            r.raise_for_status()
            batch = r.json()
            files.extend(batch)
            if len(batch) < 100 or page >= 30:
                return files
            page += 1

    async def get_file(self, owner: str, repo: str, path: str, ref: str) -> str | None:
        r = await self.http.get(
            f"/repos/{owner}/{repo}/contents/{quote(path)}",
            params={"ref": ref},
            headers={"Accept": "application/vnd.github.raw+json"},
        )
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.text

    async def list_tree(self, owner: str, repo: str, ref: str) -> list[str]:
        r = await self.http.get(f"/repos/{owner}/{repo}/git/trees/{ref}", params={"recursive": "1"})
        r.raise_for_status()
        return [item["path"] for item in r.json().get("tree", []) if item["type"] == "blob"]

    async def search_code(self, owner: str, repo: str, query: str) -> list[str]:
        """GitHub code search (indexes the default branch only)."""
        r = await self.http.get("/search/code", params={"q": f"{query} repo:{owner}/{repo}", "per_page": 20})
        if r.status_code >= 400:
            raise RuntimeError(f"search failed ({r.status_code}): {r.text[:200]}")
        return [item["path"] for item in r.json().get("items", [])]

    async def post_review(self, owner, repo, number, commit_id, body, comments) -> dict:
        r = await self.http.post(
            f"/repos/{owner}/{repo}/pulls/{number}/reviews",
            json={"commit_id": commit_id, "event": "COMMENT", "body": body, "comments": comments},
        )
        r.raise_for_status()
        return r.json()

    async def post_issue_comment(self, owner, repo, number, body) -> None:
        r = await self.http.post(f"/repos/{owner}/{repo}/issues/{number}/comments", json={"body": body})
        r.raise_for_status()
