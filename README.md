# 🤖 AI PR Reviewer Agent

An AI agent that automatically reviews GitHub pull requests using a **free, local, open-source LLM** (via Ollama).
When a pull request is opened, the agent reads the changes, explores the repository with tools,
and posts a code review on GitHub, with inline comments on bugs, security issues and missing tests.

> Built as a Generative AI project to learn **agentic AI (tool calling)**, **LLM integration**,
> **webhooks** and **GitHub App authentication**.

![AI review posted on a pull request](docs/review-screenshot.png)

---

## ✨ Features

- **Automatic reviews**: runs whenever a PR is opened or updated
- **Agentic workflow**: the model can `read_file`, `list_files` and `search_code` before deciding what to say
- **Inline comments**: posted on the exact changed lines, labelled 🐛 Bug, 🔒 Security, ⚡ Performance, 🧪 Tests, 📖 Readability
- **`/review` command**: comment on any PR to trigger a fresh review
- **Runs 100% free and locally**: uses Ollama, no paid API key needed
- **Robust to small models**: accepts reviews as tool calls *or* JSON text, and validates every comment against the diff
- **Usage stats**: every review's duration, steps and token count is logged to SQLite (`/stats` endpoint)
- **Tested**: unit tests, including the agent loop with a simulated model

---

## 🏗️ Architecture

```mermaid
flowchart LR
    A[Developer opens PR] --> B[GitHub]
    B -- webhook --> C[smee.io]
    C -- forward --> D[FastAPI server]
    D -- fetch diff --> B
    D --> E[AI agent loop]
    E -- chat + tools --> F[Ollama local LLM]
    E -- read_file / search_code --> B
    E --> G[Validate comments]
    G -- post review --> B
    D --> H[(SQLite log)]
```

### How a review happens

1. A PR is opened (or someone comments `/review`). GitHub sends a **webhook**.
2. The FastAPI server **verifies the HMAC signature** so only GitHub can trigger it, then queues the job.
3. The server authenticates as a **GitHub App** (JWT signed with a private key → installation token).
4. It fetches the PR's diff and numbers every changed line.
5. The **agent loop** sends the diff to the LLM with a set of tools. The model can:
   - call `read_file`, `list_files` or `search_code` to gather context (the result is sent back to it), or
   - call `submit_review` with a summary and line-level comments.
6. Comments are **validated** against the diff. GitHub rejects comments on unchanged lines, so those are moved into the summary.
7. The review is posted to the PR, and the run is logged.

---

## 🧰 Tech stack

| Area | Tools |
|---|---|
| LLM | Ollama (`qwen2.5:3b`, works with any tool-calling model) |
| Backend | Python, FastAPI, Uvicorn, httpx (async) |
| GitHub integration | GitHub Apps, webhooks, REST API, PyJWT |
| Storage | SQLite |
| Testing | pytest |
| Local webhook tunnel | smee.io |

---

## 📁 Project structure

```
pr-reviewer/
├── app/
│   ├── main.py           # FastAPI server: webhook endpoint, signature check, /stats
│   ├── agent.py          # Agent loop, tools, prompt, Ollama client
│   ├── reviewer.py       # Fetch PR → run agent → post review → log
│   ├── github_client.py  # GitHub REST API + App authentication
│   ├── diff_utils.py     # Parses diffs to find commentable lines
│   ├── db.py             # SQLite logging
│   └── config.py         # Settings from .env
├── scripts/review_local.py  # Review any public PR from the terminal (no GitHub App needed)
├── tests/                   # Unit tests
├── docs/                    # Screenshots
├── requirements.txt
└── .env.example
```

---

## 📊 Results and learnings

First end-to-end run on a test PR containing two deliberate bugs
(`average([])` divides by zero; `get_user()` returns the wrong user when the ID isn't found):

| Model | Review posted | Steps | Time | Bugs caught |
|---|---|---|---|---|
| qwen2.5-coder:7b | ❌ Out of memory on my laptop | - | - | - |
| qwen2.5:3b | ✅ Yes | 2 | ~23 s | 0 / 2 |

**What I learned**
- The full pipeline (webhook → agent → GitHub review) works reliably.
- Small local models tend to **summarise instead of analyse**, and often skip tools entirely.
  Prompting, model choice and evaluation matter as much as the code around them.
- Hardware limits are real: a 7B model needed ~4.3 GB of free memory, which my laptop didn't have.

**Next experiments**
- Add a checklist to the prompt (empty inputs, missing values, wrong return values) and re-measure.
- Build an evaluation set of PRs with known bugs and compare models on catch rate and false alarms.

---
## 📸 Screenshots

**The code under review**
![PR diff](docs/pr-diff.png)

**The agent working (server logs)**
![Terminal](docs/terminal.png)

**Webhook received via smee**
![smee](docs/smee.png)

**Webhook deliveries from GitHub**
![Webhook deliveries](docs/webhook-deliveries.png)

## 🚀 Run it yourself

### Prerequisites
- Python 3.10+
- [Ollama](https://ollama.com/download) with a tool-calling model: `ollama pull qwen2.5:3b`
- Node.js (for the smee webhook tunnel)

### 1. Install
```bash
git clone https://github.com/MrUCL07/ai-pr-reviewer.git
cd ai-pr-reviewer
pip install -r requirements.txt
cp .env.example .env        # Windows: copy .env.example .env
pytest                      # should print 6 passed
```

### 2. Quick try, without a GitHub App
Prints a review of any public PR in your terminal:
```bash
python -m scripts.review_local https://github.com/psf/requests/pull/6000
```

### 3. Full setup, posting real reviews
1. Create a channel at https://smee.io and run:
   `npx smee-client --url https://smee.io/YOUR-ID --target http://localhost:8000/webhook`
2. Create a GitHub App (Settings → Developer settings → GitHub Apps):
   - Webhook URL: your smee URL; webhook secret: any random string
   - Permissions: Pull requests (read & write), Contents (read), Issues (read), Metadata (read)
   - Events: Pull request, Issue comment
3. Generate a private key (app settings → Credentials → Key pairs), save it as `private-key.pem`.
4. Fill in `GITHUB_APP_ID`, `GITHUB_WEBHOOK_SECRET` and `MODEL` in `.env`.
5. Install the app on a repository, then start the server:
   `uvicorn app.main:app --reload --port 8000`
6. Open a pull request in that repository and watch the review appear.

### Configuration (`.env`)
| Variable | Default | Purpose |
|---|---|---|
| `MODEL` | `qwen2.5:3b` | Ollama model to use |
| `NUM_CTX` | `8192` | Context size; lower it if you run out of memory |
| `MAX_AGENT_STEPS` | `8` | Max tool-use rounds per review |
| `MAX_PATCH_CHARS` | `24000` | Max diff size sent to the model |

---

## ⚠️ Limitations

- Runs locally: Ollama needs to be on the same machine, so this isn't deployed as a public service.
- Small local models miss many bugs; a larger model gives much better reviews.
- Code search uses GitHub's search API, which only indexes the default branch.

## 🗺️ Roadmap

- [ ] Evaluation suite with known-bug PRs and a model comparison table
- [ ] Checklist-based prompting for small models
- [ ] Reply to developers who respond to review comments
- [ ] Per-repo rules via a `.reviewer.yml` file
