import os
import json
from flask import Flask, request, jsonify, render_template

from code_raptor import (
    scout,
    search,
    create_workspace,
    apply_patch,
    run_pipeline,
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

app = Flask(__name__)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/scout", methods=["POST"])
def api_scout():
    data = request.json
    repo = os.path.abspath(data.get("repo", "").strip())
    task = data.get("task", "").strip()

    if not repo or not task:
        return jsonify({"error": "Repository path and task are required"}), 400

    try:
        results = scout(repo, task, max_results=10)
        output = [
            {
                "path": r.path,
                "score": r.relevance_score,
                "reason": r.reason,
                "symbols": r.symbols,
            }
            for r in results
        ]
        return jsonify({"results": output})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/search", methods=["POST"])
def api_search():
    data = request.json
    repo = os.path.abspath(data.get("repo", "").strip())
    task = data.get("task", "").strip()
    dry_run = data.get("dry_run", False)

    if not repo or not task:
        return jsonify({"error": "Repository path and task are required"}), 400

    try:
        if dry_run:
            llm = DryRunProvider()
        else:
            llm = LLMProvider()
            if not llm.available:
                return (
                    jsonify(
                        {
                            "error": "No LLM provider configured. Set ANTHROPIC_API_KEY, OPENAI_API_KEY, or ensure Ollama is running."
                        }
                    ),
                    400,
                )

        result = search(
            repo_path=repo,
            task=task,
            llm=llm if llm and llm.available else None,
            max_plans=data.get("plans", 3),
            attempts_per_plan=data.get("attempts", 2),
            dry_run=dry_run,
        )
        output = {
            "stats": result.stats,
            "patches": [p.to_dict() for p in result.patches],
            "ranked_ids": result.ranked_ids,
            "best_patch": result.best_patch.to_dict() if result.best_patch else None,
        }
        return jsonify(output)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/verify", methods=["POST"])
def api_verify():
    data = request.json
    repo = os.path.abspath(data.get("repo", "").strip())
    patch_text = data.get("patch", "").strip()
    fail_fast = data.get("fail_fast", False)

    if not repo or not patch_text:
        return jsonify({"error": "Repository path and patch text are required"}), 400

    workspace = None
    try:
        workspace = create_workspace(repo)
        success, apply_output = apply_patch(patch_text, workspace)
        if not success:
            return (
                jsonify({"error": f"Patch failed to apply: {apply_output[:500]}"}),
                400,
            )

        result = run_pipeline(patch_text, workspace, fail_fast=fail_fast)
        return jsonify(
            {
                "passed": result.passed,
                "total_duration_ms": result.total_duration_ms,
                "stage_results": result.stage_results,
            }
        )
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    finally:
        if workspace:
            cleanup_workspace(workspace)


@app.route("/api/create", methods=["POST"])
def api_create():
    data = request.json
    target_dir = os.path.abspath(data.get("dir", "").strip())
    task = data.get("task", "").strip()

    if not target_dir or not task:
        return jsonify({"error": "Target directory and task are required"}), 400

    try:
        llm = LLMProvider()
        if not llm.available:
            return (
                jsonify({"error": "No LLM provider configured."}),
                400,
            )

        success = create_software(
            target_dir=target_dir,
            task=task,
            llm=llm,
            attempts=data.get("attempts", 3),
        )

        return jsonify({"success": success, "dir": target_dir})

    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/explain", methods=["POST"])
def api_explain():
    data = request.json
    repo = os.path.abspath(data.get("repo", "").strip())
    target = data.get("target", "").strip()
    if not repo or not target:
        return jsonify({"error": "Repository path and target are required"}), 400
    try:
        llm = LLMProvider()
        if not llm.available:
            return jsonify({"error": "No LLM provider configured."}), 400
        result = explain_code(repo, target, llm=llm)
        return jsonify({"result": result})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/refactor", methods=["POST"])
def api_refactor():
    data = request.json
    repo = os.path.abspath(data.get("repo", "").strip())
    target = data.get("target", "").strip()
    instruction = data.get("instruction", "").strip()
    if not repo or not target or not instruction:
        return (
            jsonify({"error": "Repository, target, and instruction are required"}),
            400,
        )
    try:
        llm = LLMProvider()
        if not llm.available:
            return jsonify({"error": "No LLM provider configured."}), 400
        result = refactor_code(repo, target, instruction, llm=llm)
        return jsonify({"result": result})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/review", methods=["POST"])
def api_review():
    data = request.json
    repo = os.path.abspath(data.get("repo", "").strip())
    target = data.get("target", "").strip()
    if not repo or not target:
        return jsonify({"error": "Repository path and target are required"}), 400
    try:
        llm = LLMProvider()
        if not llm.available:
            return jsonify({"error": "No LLM provider configured."}), 400
        result = review_code(repo, target, llm=llm)
        return jsonify({"result": result})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/test-gen", methods=["POST"])
def api_test_gen():
    data = request.json
    repo = os.path.abspath(data.get("repo", "").strip())
    target = data.get("target", "").strip()
    if not repo or not target:
        return jsonify({"error": "Repository path and target are required"}), 400
    try:
        llm = LLMProvider()
        if not llm.available:
            return jsonify({"error": "No LLM provider configured."}), 400
        result = generate_tests(repo, target, llm=llm)
        return jsonify({"result": result})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/doc-gen", methods=["POST"])
def api_doc_gen():
    data = request.json
    repo = os.path.abspath(data.get("repo", "").strip())
    doc_type = data.get("type", "readme").strip()
    if not repo:
        return jsonify({"error": "Repository path is required"}), 400
    try:
        llm = LLMProvider()
        if not llm.available:
            return jsonify({"error": "No LLM provider configured."}), 400
        result = generate_docs(repo, doc_type=doc_type, llm=llm)
        return jsonify({"result": result})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/agent", methods=["POST"])
def api_agent():
    data = request.json
    repo = os.path.abspath(data.get("repo", "").strip())
    objective = data.get("objective", "").strip()
    max_iterations = int(data.get("max_iterations", 10))
    if not repo or not objective:
        return jsonify({"error": "Repository path and objective are required"}), 400
    try:
        llm = LLMProvider()
        if not llm.available:
            return jsonify({"error": "No LLM provider configured."}), 400
        result = agent_loop(repo, objective, llm=llm, max_iterations=max_iterations)
        return jsonify({"result": result})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    print("Code Raptor local dashboard starting up...")
    print("Serving at http://127.0.0.1:5000")
    app.run(host="127.0.0.1", port=5000, debug=False)
