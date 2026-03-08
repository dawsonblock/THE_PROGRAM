<p align="center">
  <img src="https://img.shields.io/badge/Python-3.9+-3776AB?style=for-the-badge&logo=python&logoColor=white" />
  <img src="https://img.shields.io/badge/Docker-Sandboxed-2496ED?style=for-the-badge&logo=docker&logoColor=white" />
  <img src="https://img.shields.io/badge/MCP-Compatible-8B5CF6?style=for-the-badge" />
  <img src="https://img.shields.io/badge/License-MIT-22C55E?style=for-the-badge" />
</p>

<h1 align="center">🦖 Code Raptor</h1>
<p align="center"><strong>AI-Powered Code Analysis, Autonomous Repair & Software Genesis Platform</strong></p>

<p align="center">
  <em>Scout codebases · Generate repair patches · Create entire projects · Review & refactor code — all powered by your choice of LLM.</em>
</p>

---

## ⚡ What Is Code Raptor?

Code Raptor is a **single-file, zero-config AI coding engine** that can:

| Capability | Description |
|------------|-------------|
| 🔍 **Autonomous Search & Repair** | Scans a repo, generates fix plans, produces patches, and verifies them — all autonomously |
| 🏗️ **Software Genesis** | Creates entire multi-file projects from scratch with built-in TDD verification |
| 🧠 **AI Code Explainer** | Reads source files and produces structured architecture breakdowns |
| ♻️ **Refactoring Agent** | Accepts natural-language instructions and outputs verified unified diffs |
| 📋 **Automated Code Review** | Severity-rated findings (CRITICAL/WARNING/INFO) with a quality score |
| 🧪 **Test Suite Generator** | Generates comprehensive `pytest` suites with edge-case coverage |
| 📖 **Documentation Generator** | Produces README, API Reference, or Developer Guides from source |
| 🔭 **Heuristic Scout** | AST-aware file discovery without using AI — fast relevance scanning |
| ✅ **Sandbox Verification** | Tests patches inside isolated Docker containers before applying |

---

## 🚀 Quick Start

### Prerequisites

- **Python 3.9+**
- **Docker** (optional, for sandboxed verification)
- At least one LLM API key

### Installation

```bash
git clone https://github.com/dawsonblock/THE_PROGRAM.git
cd THE_PROGRAM
pip install -r requirements.txt
```

### Set Your API Key

Code Raptor auto-detects your provider from environment variables:

```bash
# Pick one (or more):
export ANTHROPIC_API_KEY="sk-ant-..."
export OPENAI_API_KEY="sk-..."
export GEMINI_API_KEY="AI..."
export DEEPSEEK_API_KEY="sk-..."
export GROQ_API_KEY="gsk_..."
```

---

## 🛠️ Usage

### CLI Commands

```bash
# 🔍 Autonomous search & repair
python code_raptor.py search --repo ./my-app --task "fix the login bug"

# 🏗️ Create a new project from scratch
python code_raptor.py create --dir ./new-project --task "REST API with Flask and SQLite"

# 🧠 Explain a codebase
python code_raptor.py explain --repo ./my-app --target src/auth.py

# ♻️ Refactor code
python code_raptor.py refactor --repo ./my-app --target src/db.py \
    --instruction "extract database queries into a repository pattern"

# 📋 AI code review
python code_raptor.py review --repo ./my-app --target src/main.py

# 🧪 Generate test suite
python code_raptor.py test-gen --repo ./my-app --target src/auth.py

# 📖 Generate documentation
python code_raptor.py doc-gen --repo ./my-app --type readme

# 🔭 Scout relevant files (no AI needed)
python code_raptor.py scout --repo ./my-app --task "authentication"

# ✅ Verify a patch in Docker sandbox
python code_raptor.py verify --repo ./my-app --patch fix.diff
```

### Override LLM Provider

All AI commands accept `--llm-provider` and `--llm-model`:

```bash
python code_raptor.py review --repo . --target main.py \
    --llm-provider groq --llm-model llama-3.3-70b-versatile
```

---

## 🖥️ Interactive Dashboard

Launch the local web dashboard for a point-and-click experience:

```bash
python dashboard_app.py
# → Open http://127.0.0.1:5000
```

**9 tabs** covering every Code Raptor capability — no terminal required.

---

## 🤖 MCP Server (AI Agent Integration)

Code Raptor exposes all tools via [Model Context Protocol](https://modelcontextprotocol.io) JSON-RPC 2.0 over `stdio`, making it usable as a tool by any MCP-compatible AI agent (Claude, Cursor, Gemini, etc.):

```json
{
  "mcpServers": {
    "code-raptor": {
      "command": "python",
      "args": ["mcp_server.py"],
      "cwd": "/path/to/THE_PROGRAM"
    }
  }
}
```

### Exposed Tools

| Tool Name | Parameters |
|-----------|-----------|
| `code_raptor_search` | `repo`, `task`, `dry_run`, `llm_provider`, `llm_model` |
| `code_raptor_scout` | `repo`, `task` |
| `code_raptor_verify` | `repo`, `patch` |
| `code_raptor_create` | `dir`, `task`, `llm_provider`, `llm_model` |
| `code_raptor_explain` | `repo`, `target` |
| `code_raptor_refactor` | `repo`, `target`, `instruction` |
| `code_raptor_review` | `repo`, `target` |
| `code_raptor_test_gen` | `repo`, `target` |
| `code_raptor_doc_gen` | `repo`, `type` |

---

## 🏗️ Architecture

```
code_raptor.py          — Unified 2,300-line engine (18 sections)
├── PlatformConfig      — Auto-detection, Docker, proxy support
├── PlatformLogger      — Structured JSON audit trail
├── PatchIR             — Immutable patch representation
├── LLMProvider         — Multi-provider abstraction (6 backends)
├── Scout Agent         — AST-aware file discovery
├── Planner Agent       — Strategy generation
├── Implementer Agent   — Real patch generation with feedback
├── Critic Agent        — Quality filtering
├── Verification        — Build, test, lint, security stages
├── Sandbox             — Isolated workspace management
├── Evaluator           — Sandboxed scoring
├── Pareto Selection    — Multi-objective ranking
├── Search Engine       — Full autonomous pipeline
├── Creation Engine     — Multi-file software genesis
└── Enhancement Tools   — explain, refactor, review, test-gen, doc-gen

mcp_server.py           — JSON-RPC 2.0 MCP server (9 tools)
dashboard_app.py        — Flask web dashboard (9 tabs)
```

### Supported LLM Providers

| Provider | Model Default | API Key |
|----------|--------------|---------|
| **Anthropic** | `claude-sonnet-4-20250514` | `ANTHROPIC_API_KEY` |
| **OpenAI** | `gpt-4o` | `OPENAI_API_KEY` |
| **Google Gemini** | `gemini-2.5-pro` | `GEMINI_API_KEY` |
| **DeepSeek** | `deepseek-chat` | `DEEPSEEK_API_KEY` |
| **Groq** | `llama-3.3-70b-versatile` | `GROQ_API_KEY` |
| **Ollama** | `codellama` | Local (no key) |

---

## 🔒 Security

- **Docker Sandbox**: All LLM-generated code is executed inside isolated containers
- **Path Traversal Guard**: Prevents file reads outside the repository boundary
- **Static Security Analysis**: Built-in scanner for `eval`, `exec`, `os.system`, and injection patterns
- **Patch Critique**: Pre-screens patches for size, quality, and suspicious patterns before evaluation

---

## 📦 Dependencies

```
anthropic
openai
google-genai
flask
```

> All providers are optional — install only what you need. The core engine uses only the Python standard library.

---

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/amazing`)
3. Commit your changes (`git commit -m 'Add amazing feature'`)
4. Push to the branch (`git push origin feature/amazing`)
5. Open a Pull Request

---

## 📄 License

MIT License — see [LICENSE](LICENSE) for details.

---

<p align="center">
  <strong>Built with 🦖 by <a href="https://github.com/dawsonblock">@dawsonblock</a></strong>
</p>
