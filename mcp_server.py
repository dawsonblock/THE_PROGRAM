#!/usr/bin/env python3
import sys
import json
import logging
import traceback
from contextlib import contextmanager

# Local import of the unified architecture
try:
    from code_raptor import (
        search,
        scout,
        apply_patch,
        run_pipeline,
        create_workspace,
        cleanup_workspace,
        LLMProvider,
        DryRunProvider,
        create_software,
        explain_code,
        refactor_code,
        review_code,
        generate_tests,
        generate_docs,
        agent_loop,
    )
except ImportError:
    print(
        json.dumps(
            {
                "jsonrpc": "2.0",
                "error": {
                    "code": -32000,
                    "message": "Failed to import code_raptor. Ensure mcp_server.py is in the code-raptor directory.",
                },
                "id": None,
            }
        )
    )
    sys.exit(1)

logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="[MCP] %(message)s")
logger = logging.getLogger("mcp_server")


@contextmanager
def suppress_stdout():
    """
    Context manager to safely divert all inner print statements / stdout
    writes to stderr to prevent corrupting the JSON-RPC stdio stream.
    """
    original_stdout = sys.stdout
    sys.stdout = sys.stderr
    try:
        yield
    finally:
        sys.stdout = original_stdout


def send_response(response: dict):
    """Write the JSON-RPC response to stdout as a single line."""
    try:
        sys.stdout.write(json.dumps(response) + "\n")
        sys.stdout.flush()
    except Exception as e:
        logger.error(f"Failed to send response: {e}")


def handle_initialize(msg_id, params):
    """Handle the MCP initialize protocol handshake."""
    response = {
        "jsonrpc": "2.0",
        "id": msg_id,
        "result": {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "code-raptor-mcp-server", "version": "1.0.0"},
        },
    }
    send_response(response)


def handle_tools_list(msg_id):
    """Return the list of tools exposed by Code Raptor."""
    response = {
        "jsonrpc": "2.0",
        "id": msg_id,
        "result": {
            "tools": [
                {
                    "name": "code_raptor_search",
                    "description": "Execute the full autonomous Code Raptor search and repair agent loop. Provide a repo path and a task description to generate, evaluate, and iteratively repair code patches inside a Docker Sandbox.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "repo": {
                                "type": "string",
                                "description": "Absolute path to the repository directory to repair.",
                            },
                            "task": {
                                "type": "string",
                                "description": "The specific bug to fix or feature to implement.",
                            },
                            "dry_run": {
                                "type": "boolean",
                                "description": "If true, skip the LLM generation and just run heuristic planning.",
                            },
                            "llm_provider": {
                                "type": "string",
                                "description": "Optional override for the AI provider (anthropic, openai, ollama, gemini, deepseek, groq).",
                            },
                            "llm_model": {
                                "type": "string",
                                "description": "Optional override for the specific model to use.",
                            },
                        },
                        "required": ["repo", "task"],
                    },
                },
                {
                    "name": "code_raptor_scout",
                    "description": "Perform a heuristic, non-AI scan of the codebase to identify files, functions, and classes relevant to a specific task keyword.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "repo": {
                                "type": "string",
                                "description": "Absolute path to the repository directory.",
                            },
                            "task": {
                                "type": "string",
                                "description": "Keywords or error messages to search for.",
                            },
                        },
                        "required": ["repo", "task"],
                    },
                },
                {
                    "name": "code_raptor_verify",
                    "description": "Safely apply a provided unified diff patch and execute the isolated verification sandbox (testing/linting/security) to see if it passes.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "repo": {
                                "type": "string",
                                "description": "Absolute path to the repository directory.",
                            },
                            "patch": {
                                "type": "string",
                                "description": "The unified diff containing code changes to verify.",
                            },
                        },
                        "required": ["repo", "patch"],
                    },
                },
                {
                    "name": "code_raptor_create",
                    "description": "Autonomously generate a multi-file software project from scratch using Test-Driven Development iteratively evaluated inside the Docker Sandbox.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "dir": {
                                "type": "string",
                                "description": "Absolute path to the new directory where the software should be created.",
                            },
                            "task": {
                                "type": "string",
                                "description": "Detailed prompt describing the software to build.",
                            },
                            "llm_provider": {
                                "type": "string",
                                "description": "Optional override for the AI provider.",
                            },
                            "llm_model": {
                                "type": "string",
                                "description": "Optional override for the specific model to use.",
                            },
                        },
                        "required": ["dir", "task"],
                    },
                },
                {
                    "name": "code_raptor_explain",
                    "description": "Read source code and produce a structured Markdown architecture breakdown with overview, key components, data flow, and complexity hotspots.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "repo": {
                                "type": "string",
                                "description": "Absolute path to the repository.",
                            },
                            "target": {
                                "type": "string",
                                "description": "File or directory path relative to repo.",
                            },
                        },
                        "required": ["repo", "target"],
                    },
                },
                {
                    "name": "code_raptor_refactor",
                    "description": "Refactor a source file per a natural-language instruction, producing a unified diff patch.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "repo": {
                                "type": "string",
                                "description": "Absolute path to the repository.",
                            },
                            "target": {
                                "type": "string",
                                "description": "File to refactor relative to repo.",
                            },
                            "instruction": {
                                "type": "string",
                                "description": "Refactoring instruction.",
                            },
                        },
                        "required": ["repo", "target", "instruction"],
                    },
                },
                {
                    "name": "code_raptor_review",
                    "description": "Produce an automated code review with severity-rated findings (CRITICAL/WARNING/INFO) and a quality score out of 10.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "repo": {
                                "type": "string",
                                "description": "Absolute path to the repository.",
                            },
                            "target": {
                                "type": "string",
                                "description": "File to review relative to repo.",
                            },
                        },
                        "required": ["repo", "target"],
                    },
                },
                {
                    "name": "code_raptor_test_gen",
                    "description": "Generate a comprehensive pytest test suite for the specified source file and write it to tests/test_<filename>.py.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "repo": {
                                "type": "string",
                                "description": "Absolute path to the repository.",
                            },
                            "target": {
                                "type": "string",
                                "description": "Source file to generate tests for.",
                            },
                        },
                        "required": ["repo", "target"],
                    },
                },
                {
                    "name": "code_raptor_doc_gen",
                    "description": "Generate project documentation (README, API reference, or developer guide) from the source tree.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "repo": {
                                "type": "string",
                                "description": "Absolute path to the repository.",
                            },
                            "type": {
                                "type": "string",
                                "description": "Document type: readme, api, or guide.",
                                "enum": ["readme", "api", "guide"],
                            },
                        },
                        "required": ["repo"],
                    },
                },
                {
                    "name": "code_raptor_agent",
                    "description": "Autonomous agent loop. Give a high-level objective and the LLM will chain scout, explain, review, refactor, test-gen, doc-gen, search, and create tools as it sees fit.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "repo": {
                                "type": "string",
                                "description": "Absolute path to the repository.",
                            },
                            "objective": {
                                "type": "string",
                                "description": "High-level objective for the agent.",
                            },
                            "max_iterations": {
                                "type": "integer",
                                "description": "Max agent turns (default 10).",
                            },
                        },
                        "required": ["repo", "objective"],
                    },
                },
            ]
        },
    }
    send_response(response)


# --- Tool Execution Handlers ---


def run_search(
    repo: str, task: str, dry_run: bool = False, provider: str = None, model: str = None
):
    with suppress_stdout():
        llm = (
            DryRunProvider() if dry_run else LLMProvider(provider=provider, model=model)
        )
        if not dry_run and not llm.available:
            return [
                {
                    "type": "text",
                    "text": "Error: No LLM provider found. Set an API key or pass a local provider.",
                }
            ]

        result = search(
            repo_path=repo,
            task=task,
            llm=llm if llm.available else None,
            max_plans=3,
            attempts_per_plan=2,
            dry_run=dry_run,
        )

        output_data = {
            "stats": result.stats,
            "best_patch": result.best_patch.to_dict() if result.best_patch else None,
        }

        report = f"Search completed in {result.stats.get('duration_s', '?')}s.\n"
        report += f"Generated {result.stats.get('patches_generated', 0)} patches. Accepted {result.stats.get('patches_accepted', 0)}.\n\n"
        if result.best_patch:
            report += (
                f"BEST PATCH FOUND (Confidence: {result.best_patch.confidence}):\n"
            )
            report += f"Strategy: {result.best_patch.strategy}\n"
            report += f"Target Files: {', '.join(result.best_patch.target_files)}\n\n"
            report += result.best_patch.patch_text
        else:
            report += "No valid patch found that passed verification."

        return [
            {"type": "text", "text": report},
            {"type": "text", "text": json.dumps(output_data)},
        ]


def run_scout(repo: str, task: str):
    with suppress_stdout():
        results = scout(repo, task, max_results=10)

        if not results:
            return [{"type": "text", "text": "No highly relevant files found."}]

        report = f"Scout found {len(results)} relevant files:\n\n"
        output_list = []
        for r in results:
            output_list.append(
                {
                    "path": r.path,
                    "score": r.relevance_score,
                    "symbols": r.symbols,
                    "reason": r.reason,
                }
            )
            report += f"- {r.path} (Score: {r.relevance_score:.1f})\n"
            report += f"  Reason: {r.reason}\n"
            if r.symbols:
                report += f"  Symbols: {', '.join(r.symbols)}\n"
            report += "\n"

        return [
            {"type": "text", "text": report},
            {"type": "text", "text": json.dumps(output_list)},
        ]


def run_verify(repo: str, patch: str):
    with suppress_stdout():
        workspace = None
        try:
            workspace = create_workspace(repo)
            success, apply_output = apply_patch(patch, workspace)
            if not success:
                return [
                    {
                        "type": "text",
                        "text": f"Patch failed to apply directly:\n{apply_output[:500]}",
                    }
                ]

            result = run_pipeline(patch, workspace, fail_fast=False)

            report = f"Verification {'PASSED' if result.passed else 'FAILED'} (Duration: {result.total_duration_ms}ms)\n\n"
            for stage, info in result.stage_results.items():
                report += f"[{'PASS' if info['passed'] else 'FAIL'}] {stage.upper()} ({info['duration_ms']}ms)\n"

                if not info["passed"] and "details" in info:
                    details = info["details"]
                    if "stderr" in details and details["stderr"]:
                        report += f"  ERROR:\n{details['stderr']}\n"
                    if "issues" in details and details["issues"]:
                        for idx, issue in enumerate(details["issues"]):
                            report += f"  THREAT: {issue}\n"
                report += "\n"

            return [{"type": "text", "text": report}]

        except Exception as e:
            return [
                {
                    "type": "text",
                    "text": f"Verification sandbox error: {str(e)}\n\n{traceback.format_exc()}",
                }
            ]
        finally:
            if workspace:
                cleanup_workspace(workspace)


def run_create(target_dir: str, task: str, provider: str = None, model: str = None):
    with suppress_stdout():
        llm = LLMProvider(provider=provider, model=model)
        if not llm.available:
            return [{"type": "text", "text": "Error: No LLM provider found."}]

        success = create_software(target_dir=target_dir, task=task, llm=llm, attempts=3)
        if success:
            return [
                {
                    "type": "text",
                    "text": f"Software creation SUCCESS in {target_dir}. The generated code compiled and passed all tests.",
                }
            ]
        else:
            return [
                {
                    "type": "text",
                    "text": f"Software creation FAILED in {target_dir}. Exhausted all repair attempts.",
                }
            ]


def run_explain(repo: str, target: str):
    with suppress_stdout():
        llm = LLMProvider()
        result = explain_code(repo, target, llm=llm)
        return [{"type": "text", "text": result}]


def run_refactor(repo: str, target: str, instruction: str):
    with suppress_stdout():
        llm = LLMProvider()
        result = refactor_code(repo, target, instruction, llm=llm)
        return [{"type": "text", "text": result}]


def run_review(repo: str, target: str):
    with suppress_stdout():
        llm = LLMProvider()
        result = review_code(repo, target, llm=llm)
        return [{"type": "text", "text": result}]


def run_test_gen(repo: str, target: str):
    with suppress_stdout():
        llm = LLMProvider()
        result = generate_tests(repo, target, llm=llm)
        return [{"type": "text", "text": result}]


def run_doc_gen(repo: str, doc_type: str = "readme"):
    with suppress_stdout():
        llm = LLMProvider()
        result = generate_docs(repo, doc_type=doc_type, llm=llm)
        return [{"type": "text", "text": result}]


def run_agent(repo: str, objective: str, max_iterations: int = 10):
    with suppress_stdout():
        llm = LLMProvider()
        result = agent_loop(repo, objective, llm=llm, max_iterations=max_iterations)
        return [{"type": "text", "text": result}]


def handle_tools_call(msg_id, params):
    """Dispatch the tool execution to the appropriate helper function."""
    requested_tool = params.get("name")
    tool_args = params.get("arguments", {})

    logger.info(f"Tool call requested: {requested_tool}")

    try:
        content = []
        if requested_tool == "code_raptor_search":
            content = run_search(
                repo=tool_args.get("repo"),
                task=tool_args.get("task"),
                dry_run=tool_args.get("dry_run", False),
                provider=tool_args.get("llm_provider"),
                model=tool_args.get("llm_model"),
            )
        elif requested_tool == "code_raptor_scout":
            content = run_scout(repo=tool_args.get("repo"), task=tool_args.get("task"))
        elif requested_tool == "code_raptor_verify":
            content = run_verify(
                repo=tool_args.get("repo"), patch=tool_args.get("patch")
            )
        elif requested_tool == "code_raptor_create":
            content = run_create(
                target_dir=tool_args.get("dir"),
                task=tool_args.get("task"),
                provider=tool_args.get("llm_provider"),
                model=tool_args.get("llm_model"),
            )
        elif requested_tool == "code_raptor_explain":
            content = run_explain(
                repo=tool_args.get("repo"), target=tool_args.get("target")
            )
        elif requested_tool == "code_raptor_refactor":
            content = run_refactor(
                repo=tool_args.get("repo"),
                target=tool_args.get("target"),
                instruction=tool_args.get("instruction"),
            )
        elif requested_tool == "code_raptor_review":
            content = run_review(
                repo=tool_args.get("repo"), target=tool_args.get("target")
            )
        elif requested_tool == "code_raptor_test_gen":
            content = run_test_gen(
                repo=tool_args.get("repo"), target=tool_args.get("target")
            )
        elif requested_tool == "code_raptor_doc_gen":
            content = run_doc_gen(
                repo=tool_args.get("repo"), doc_type=tool_args.get("type", "readme")
            )
        elif requested_tool == "code_raptor_agent":
            content = run_agent(
                repo=tool_args.get("repo"),
                objective=tool_args.get("objective"),
                max_iterations=tool_args.get("max_iterations", 10),
            )
        else:
            send_error(msg_id, -32601, f"Unknown tool: {requested_tool}")
            return

        send_response(
            {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {"content": content, "isError": False},
            }
        )
    except Exception as e:
        logger.error(f"Tool execution failed: {e}")
        send_error(msg_id, -32000, f"Tool execution failed: {str(e)}")


def send_error(msg_id, code, message):
    """Write a JSON-RPC error response to stdout."""
    response = {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {"code": code, "message": message},
    }
    send_response(response)


def main():
    logger.info("Initializing Code Raptor MCP Server over stdio")
    while True:
        try:
            line = sys.stdin.readline()
            if not line:
                break

            line = line.strip()
            if not line:
                continue

            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                logger.error(f"Failed to parse JSON: {line[:50]}...")
                send_error(None, -32700, "Parse error")
                continue

            # Fast-fail invalid payloads
            if msg.get("jsonrpc") != "2.0":
                continue

            msg_id = msg.get("id")
            method = msg.get("method")
            params = msg.get("params", {})

            if method == "initialize":
                handle_initialize(msg_id, params)
            elif method == "notifications/initialized":
                logger.info("Client marked initialization complete")
            elif method == "tools/list":
                handle_tools_list(msg_id)
            elif method == "tools/call":
                handle_tools_call(msg_id, params)
            elif method == "ping":
                # Return empty result string for ping
                send_response({"jsonrpc": "2.0", "id": msg_id, "result": {}})
            else:
                logger.warning(f"Unhandled method: {method}")

        except KeyboardInterrupt:
            break
        except Exception as e:
            logger.error(
                f"Unhandled exception in message loop: {e}\n{traceback.format_exc()}"
            )

    logger.info("Exiting MCP server")


if __name__ == "__main__":
    main()
