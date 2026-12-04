"""The review agent: a local LLM (via Ollama) in a loop that can call tools to explore the repo."""
import json
import logging
import re
from dataclasses import dataclass, field

import httpx

from .config import settings
from .diff_utils import annotate_patch, commentable_lines
from .github_client import GitHubClient

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a senior software engineer reviewing a GitHub pull request.

Your goal is to find problems that matter: bugs, security issues, missing error handling,
race conditions, performance problems, and missing tests. Do NOT nitpick formatting or
personal style preferences.

How to work:
1. Read the diff. Each new-file line is prefixed with its line number.
2. If you need more context (a function that's called, a class definition), use the tools
   read_file, list_files or search_code. Be efficient: only a few tool calls.
3. When done, call the submit_review tool exactly once.

Rules for comments:
- Only comment on lines that have a line number in the diff.
- Each comment must be specific: say what is wrong and how to fix it.
- If you are not confident something is a real problem, leave it out.
- It is fine to submit zero comments if the change looks good.
"""

FINAL_INSTRUCTION = """Stop using tools now. Reply with ONLY a JSON object in this exact format:
{"summary": "2-5 sentence overall assessment",
 "comments": [{"path": "file.py", "line": 12, "severity": "bug", "body": "what is wrong and how to fix it"}]}
severity must be one of: bug, security, performance, tests, readability."""


def _tool(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required},
        },
    }


TOOLS = [
    _tool("read_file", "Read a file from the PR's head commit. Returns numbered lines.",
          {"path": {"type": "string"},
           "start_line": {"type": "integer", "description": "1-based, default 1"},
           "end_line": {"type": "integer", "description": "inclusive, default start_line+199"}},
          ["path"]),
    _tool("list_files", "List file paths in the repo, optionally filtered by a prefix like 'src/'.",
          {"prefix": {"type": "string"}}, []),
    _tool("search_code", "Search the repo's default branch for a symbol or text. Returns file paths.",
          {"query": {"type": "string"}}, ["query"]),
    _tool("submit_review", "Submit the final review. Call exactly once when finished.",
          {"summary": {"type": "string", "description": "2-5 sentence overall assessment"},
           "comments": {
               "type": "array",
               "items": {
                   "type": "object",
                   "properties": {
                       "path": {"type": "string"},
                       "line": {"type": "integer"},
                       "severity": {"type": "string",
                                    "enum": ["bug", "security", "performance", "tests", "readability"]},
                       "body": {"type": "string"},
                   },
                   "required": ["path", "line", "severity", "body"],
               },
           }},
          ["summary", "comments"]),
]

SEVERITY_LABEL = {
    "bug": "🐛 **Bug**",
    "security": "🔒 **Security**",
    "performance": "⚡ **Performance**",
    "tests": "🧪 **Tests**",
    "readability": "📖 **Readability**",
}


@dataclass
class ReviewResult:
    summary: str
    comments: list[dict] = field(default_factory=list)  # ready for the GitHub API
    dropped: list[dict] = field(default_factory=list)   # comments on lines outside the diff
    steps: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


def parse_json_review(text: str) -> dict | None:
    """Small models sometimes write the review as JSON text instead of calling the tool."""
    text = re.sub(r"```(?:json)?", "", text or "")
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) and "summary" in data else None


class ReviewAgent:
    def __init__(self, gh: GitHubClient, owner: str, repo: str, pr: dict, files: list[dict]):
        self.gh, self.owner, self.repo = gh, owner, repo
        self.pr, self.files = pr, files
        self.head_sha = pr["head"]["sha"]
        self.valid_lines = {f["filename"]: commentable_lines(f.get("patch", "")) for f in files}
        self._tree: list[str] | None = None
        self.in_tok = self.out_tok = 0

    # ---------- talking to Ollama ----------
    async def _chat(self, messages: list[dict], use_tools: bool = True) -> dict:
        payload = {
            "model": settings.model,
            "messages": messages,
            "stream": False,
            "options": {"num_ctx": settings.num_ctx, "temperature": 0.2},
        }
        if use_tools:
            payload["tools"] = TOOLS
        # Local models can be slow, especially without a GPU, so allow a long timeout.
        async with httpx.AsyncClient(timeout=600) as client:
            r = await client.post(f"{settings.ollama_url}/api/chat", json=payload)
            if r.status_code == 404:
                raise RuntimeError(f"Model '{settings.model}' not found. Run: ollama pull {settings.model}")
            r.raise_for_status()
            data = r.json()
        self.in_tok += data.get("prompt_eval_count", 0)
        self.out_tok += data.get("eval_count", 0)
        return data["message"]

    # ---------- prompt ----------
    def _initial_prompt(self) -> str:
        parts = [
            f"# PR #{self.pr['number']}: {self.pr['title']}",
            f"Repository: {self.owner}/{self.repo}",
            f"Description:\n{self.pr.get('body') or '(none)'}",
            "\n# Changed files",
        ]
        budget = settings.max_patch_chars
        skipped = []
        for f in self.files:
            patch = f.get("patch")
            if not patch:
                skipped.append(f"{f['filename']} ({f['status']}, binary or too large)")
                continue
            block = f"\n## {f['filename']} ({f['status']})\n```diff\n{annotate_patch(patch)}\n```"
            if len(block) > budget:
                skipped.append(f"{f['filename']} (omitted to save space; use read_file if needed)")
                continue
            budget -= len(block)
            parts.append(block)
        if skipped:
            parts.append("\nFiles not shown:\n" + "\n".join(f"- {s}" for s in skipped))
        return "\n".join(parts)

    # ---------- tools ----------
    async def _run_tool(self, name: str, args: dict) -> str:
        try:
            if name == "read_file":
                text = await self.gh.get_file(self.owner, self.repo, args["path"], self.head_sha)
                if text is None:
                    return f"File not found: {args['path']}"
                lines = text.splitlines()
                start = max(1, int(args.get("start_line") or 1))
                end = min(len(lines), int(args.get("end_line") or start + 199))
                body = "\n".join(f"{i:>5}  {lines[i - 1]}" for i in range(start, end + 1))
                return f"{args['path']} (lines {start}-{end} of {len(lines)})\n{body}"
            if name == "list_files":
                if self._tree is None:
                    self._tree = await self.gh.list_tree(self.owner, self.repo, self.head_sha)
                prefix = args.get("prefix") or ""
                matches = [p for p in self._tree if p.startswith(prefix)]
                more = f"\n... and {len(matches) - 200} more" if len(matches) > 200 else ""
                return ("\n".join(matches[:200]) + more) or "(no files)"
            if name == "search_code":
                paths = await self.gh.search_code(self.owner, self.repo, args["query"])
                return "\n".join(paths) or "No matches."
            return f"Unknown tool: {name}"
        except Exception as e:  # report errors back to the model instead of crashing
            log.warning("tool %s failed: %s", name, e)
            return f"Tool error: {e}"

    # ---------- main loop ----------
    async def run(self) -> ReviewResult:
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": self._initial_prompt()},
        ]

        for step in range(1, settings.max_agent_steps + 1):
            msg = await self._chat(messages)
            messages.append(msg)
            tool_calls = msg.get("tool_calls") or []

            if not tool_calls:
                # The model answered in plain text. Accept it if it's a JSON review.
                data = parse_json_review(msg.get("content", ""))
                if data:
                    return self._build_result(data, step)
                messages.append({"role": "user", "content": "Please finish by calling submit_review."})
                continue

            for call in tool_calls:
                fn = call.get("function", {})
                name, args = fn.get("name", ""), fn.get("arguments") or {}
                if isinstance(args, str):  # some models send arguments as a JSON string
                    args = json.loads(args or "{}")
                log.info("step %d: %s %s", step, name, json.dumps(args)[:120])
                if name == "submit_review":
                    return self._build_result(args, step)
                output = await self._run_tool(name, args)
                messages.append({"role": "tool", "tool_name": name, "content": output[:12000]})

        # Step limit reached: ask for the final answer as JSON, with tools switched off.
        messages.append({"role": "user", "content": FINAL_INSTRUCTION})
        msg = await self._chat(messages, use_tools=False)
        data = parse_json_review(msg.get("content", "")) or {
            "summary": msg.get("content") or "Review stopped: step limit reached.", "comments": []}
        return self._build_result(data, settings.max_agent_steps + 1)

    def _build_result(self, data: dict, steps: int) -> ReviewResult:
        result = ReviewResult(summary=str(data.get("summary", "")), steps=steps,
                              input_tokens=self.in_tok, output_tokens=self.out_tok)
        comments = data.get("comments") or []
        if isinstance(comments, str):
            try:
                comments = json.loads(comments)
            except json.JSONDecodeError:
                comments = []
        for c in comments:
            if not isinstance(c, dict) or not c.get("body"):
                continue
            try:
                line = int(c.get("line"))
            except (TypeError, ValueError):
                continue
            label = SEVERITY_LABEL.get(c.get("severity"), "💬")
            body = f"{label}: {c['body']}"
            path = c.get("path", "")
            if line in self.valid_lines.get(path, set()):
                result.comments.append({"path": path, "line": line, "side": "RIGHT", "body": body})
            else:
                result.dropped.append({"path": path, "line": line, "body": body})
        return result
