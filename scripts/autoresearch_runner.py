#!/usr/bin/env python3
"""
autoresearch_runner.py — Generalized autoresearch experiment loop.

Inspired by Karpathy's autoresearch, adapted for any artifact domain.
This is the engine. The human writes program.md. This script executes the loop.

Usage:
    python autoresearch_runner.py --program program.md --experiments 10
    python autoresearch_runner.py --program program.md --experiments 10 --domain content
"""

import argparse
import csv
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

RESULTS_FILE = "results.tsv"
RESULTS_HEADER = ["id", "timestamp", "hypothesis", "metric_before", "metric_after", "delta", "outcome", "duration_sec", "notes"]

SUPPORTED_DOMAINS = ["content", "prompt", "code", "model", "custom"]


# ---------------------------------------------------------------------------
# Git helpers
# ---------------------------------------------------------------------------

def ensure_log_ignored(workdir: str):
    """Keep the append-only log and generated dashboard out of the git ratchet.

    A revert (`git reset --hard` / `git checkout -- .`) would otherwise wipe the
    experiment row just written, so results.tsv/review.html must be git-ignored.
    """
    gitignore = os.path.join(workdir, ".gitignore")
    existing = ""
    if os.path.exists(gitignore):
        with open(gitignore) as f:
            existing = f.read()
    missing = [n for n in ("results.tsv", "review.html") if n not in existing.split()]
    if missing:
        with open(gitignore, "a") as f:
            if existing and not existing.endswith("\n"):
                f.write("\n")
            f.write("\n".join(missing) + "\n")


def git_init_if_needed(workdir: str):
    """Initialize git repo if not already initialized."""
    if not os.path.exists(os.path.join(workdir, ".git")):
        subprocess.run(["git", "init"], cwd=workdir, capture_output=True)
        ensure_log_ignored(workdir)
        subprocess.run(["git", "add", "-A"], cwd=workdir, capture_output=True)
        subprocess.run(["git", "commit", "-m", "autoresearch: initial baseline"], cwd=workdir, capture_output=True)
    else:
        ensure_log_ignored(workdir)


def git_create_branch(workdir: str, branch_name: str):
    """Create and switch to an autoresearch branch."""
    result = subprocess.run(
        ["git", "checkout", "-b", f"autoresearch/{branch_name}"],
        cwd=workdir, capture_output=True, text=True
    )
    if result.returncode != 0:
        # Branch might already exist
        subprocess.run(
            ["git", "checkout", f"autoresearch/{branch_name}"],
            cwd=workdir, capture_output=True
        )


def git_commit(workdir: str, message: str):
    """Stage all changes and commit."""
    subprocess.run(["git", "add", "-A"], cwd=workdir, capture_output=True)
    subprocess.run(["git", "commit", "-m", message], cwd=workdir, capture_output=True)


def git_revert(workdir: str):
    """Revert all uncommitted changes and reset to last commit."""
    subprocess.run(["git", "checkout", "--", "."], cwd=workdir, capture_output=True)
    subprocess.run(["git", "clean", "-fd"], cwd=workdir, capture_output=True)


def git_get_diff(workdir: str) -> str:
    """Get the current diff for logging."""
    result = subprocess.run(
        ["git", "diff", "--stat"], cwd=workdir, capture_output=True, text=True
    )
    return result.stdout.strip()


# ---------------------------------------------------------------------------
# Results logging
# ---------------------------------------------------------------------------

def init_results(workdir: str):
    """Create results.tsv with header if it doesn't exist."""
    results_path = os.path.join(workdir, RESULTS_FILE)
    if not os.path.exists(results_path):
        with open(results_path, "w", newline="") as f:
            writer = csv.writer(f, delimiter="\t")
            writer.writerow(RESULTS_HEADER)


def log_result(workdir: str, experiment: dict):
    """Append an experiment result to results.tsv."""
    results_path = os.path.join(workdir, RESULTS_FILE)
    with open(results_path, "a", newline="") as f:
        writer = csv.writer(f, delimiter="\t")
        writer.writerow([
            experiment.get("id", ""),
            experiment.get("timestamp", datetime.now().isoformat()),
            experiment.get("hypothesis", ""),
            experiment.get("metric_before", ""),
            experiment.get("metric_after", ""),
            experiment.get("delta", ""),
            experiment.get("outcome", ""),
            experiment.get("duration_sec", ""),
            experiment.get("notes", ""),
        ])


def load_results(workdir: str) -> list[dict]:
    """Load all experiment results from results.tsv."""
    results_path = os.path.join(workdir, RESULTS_FILE)
    if not os.path.exists(results_path):
        return []
    with open(results_path, "r") as f:
        reader = csv.DictReader(f, delimiter="\t")
        return list(reader)


# ---------------------------------------------------------------------------
# Content evaluation metrics
# ---------------------------------------------------------------------------

def evaluate_content(filepath: str, config: dict = None) -> dict:
    """
    Evaluate a text file for content quality.
    Returns a dict of scores and a composite score.
    """
    try:
        import textstat
    except ImportError:
        # Try a best-effort install, but fail with a clear message if the
        # environment is externally managed (PEP 668) or offline.
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "textstat", "-q"],
            capture_output=True,
        )
        try:
            import textstat
        except ImportError:
            sys.exit(
                "The content evaluator needs `textstat`. Install it with:\n"
                "    pip install textstat\n"
                "(or: pip install -r requirements.txt)"
            )

    with open(filepath, "r") as f:
        text = f.read()

    word_count = len(text.split())
    scores = {}

    # Readability (Flesch-Kincaid)
    fk_grade = textstat.flesch_kincaid_grade(text)
    target_min = config.get("fk_target_min", 8) if config else 8
    target_max = config.get("fk_target_max", 10) if config else 10

    if target_min <= fk_grade <= target_max:
        scores["readability"] = 100
    elif (target_min - 2) <= fk_grade <= (target_max + 2):
        scores["readability"] = 70
    else:
        scores["readability"] = 40

    # Flesch reading ease (0-100, higher = easier)
    scores["reading_ease"] = textstat.flesch_reading_ease(text)

    # Question density (engagement proxy)
    questions = text.count("?")
    q_per_1000 = (questions / word_count) * 1000 if word_count > 0 else 0
    scores["question_density"] = min(100, q_per_1000 * 33)

    # Paragraph variety (sentence rhythm proxy)
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    if paragraphs:
        para_lengths = [len(p.split()) for p in paragraphs]
        avg_len = sum(para_lengths) / len(para_lengths)
        variance = sum((l - avg_len) ** 2 for l in para_lengths) / len(para_lengths)
        # Higher variance = more rhythm variety = better
        scores["rhythm_variety"] = min(100, variance / 5)
    else:
        scores["rhythm_variety"] = 0

    # SEO keyword presence
    keywords = config.get("keywords", []) if config else []
    if keywords:
        found = sum(1 for kw in keywords if kw.lower() in text.lower())
        scores["seo_keywords"] = (found / len(keywords)) * 100
    else:
        scores["seo_keywords"] = 50  # neutral if no keywords defined

    # CTA presence
    cta_phrases = ["try this", "start with", "here's what", "next step", "take action",
                   "do this", "your turn", "get started", "sign up", "reach out"]
    cta_found = any(phrase in text.lower() for phrase in cta_phrases)
    scores["has_cta"] = 100 if cta_found else 30

    # Word count compliance
    wc_min = config.get("word_count_min", 800) if config else 800
    wc_max = config.get("word_count_max", 2000) if config else 2000
    if wc_min <= word_count <= wc_max:
        scores["word_count_compliance"] = 100
    elif word_count < wc_min:
        scores["word_count_compliance"] = max(0, 100 - (wc_min - word_count) / 2)
    else:
        scores["word_count_compliance"] = max(0, 100 - (word_count - wc_max) / 2)

    # Composite score (weighted)
    weights = {
        "readability": 0.25,
        "rhythm_variety": 0.15,
        "question_density": 0.15,
        "seo_keywords": 0.15,
        "has_cta": 0.10,
        "word_count_compliance": 0.10,
        "reading_ease": 0.10,
    }
    composite = sum(scores.get(k, 50) * w for k, w in weights.items())

    return {
        "composite": round(composite, 2),
        "components": scores,
        "word_count": word_count,
        "fk_grade": fk_grade,
    }


# ---------------------------------------------------------------------------
# Code evaluation metrics
# ---------------------------------------------------------------------------

def evaluate_code(filepath: str, config: dict = None) -> dict:
    """
    Evaluate a code file for quality metrics.
    """
    with open(filepath, "r") as f:
        content = f.read()

    scores = {}
    lines = content.split("\n")

    # File size
    size_kb = os.path.getsize(filepath) / 1024
    scores["size_kb"] = round(size_kb, 2)
    scores["size_score"] = max(0, min(100, 100 - (size_kb - 20) * 1.5))

    # Line count
    scores["line_count"] = len(lines)

    # Syntax check
    if filepath.endswith(".py"):
        result = subprocess.run(
            [sys.executable, "-c", f"import ast; ast.parse(open('{filepath}').read())"],
            capture_output=True, text=True
        )
        scores["syntax_valid"] = 100 if result.returncode == 0 else 0
    elif filepath.endswith((".js", ".jsx")):
        # Basic check — look for obvious syntax issues
        scores["syntax_valid"] = 100  # Would need node for proper check
    elif filepath.endswith(".html"):
        # Check for balanced tags (basic)
        open_tags = content.count("<") - content.count("</") - content.count("/>")
        scores["syntax_valid"] = 100 if abs(open_tags) < 5 else 60
    else:
        scores["syntax_valid"] = 100

    # Code quality proxies
    # Comment density
    comment_lines = sum(1 for l in lines if l.strip().startswith(("#", "//", "/*", "*")))
    scores["comment_density"] = min(100, (comment_lines / max(1, len(lines))) * 500)

    # Function/method count (complexity proxy)
    func_count = content.count("def ") + content.count("function ") + content.count("const ") + content.count("=>")
    scores["modularity"] = min(100, func_count * 10) if func_count > 0 else 20

    # Dead code indicators
    unused_imports = content.count("import ") - len(set(
        l.strip() for l in lines if l.strip().startswith("import ") or l.strip().startswith("from ")
    ))
    scores["dead_code_risk"] = max(0, 100 - abs(unused_imports) * 20)

    # Composite
    weights = {
        "syntax_valid": 0.30,
        "size_score": 0.20,
        "comment_density": 0.15,
        "modularity": 0.15,
        "dead_code_risk": 0.20,
    }
    composite = sum(scores.get(k, 50) * w for k, w in weights.items())

    return {
        "composite": round(composite, 2),
        "components": scores,
    }


# ---------------------------------------------------------------------------
# Program.md parser
# ---------------------------------------------------------------------------

def parse_program(program_path: str) -> dict:
    """
    Parse a program.md file into a structured configuration.
    Extracts: goal, target, metric, constraints, search_space, budget.
    """
    with open(program_path, "r") as f:
        content = f.read()

    config = {
        "raw": content,
        "goal": "",
        "target": "",
        "budget": 10,
        "domain": "custom",
        "constraints": [],
        "search_space": [],
    }

    current_section = None
    for line in content.split("\n"):
        stripped = line.strip()
        lower = stripped.lower()

        # Detect sections
        if lower.startswith("## goal"):
            current_section = "goal"
            continue
        elif lower.startswith("## target"):
            current_section = "target"
            continue
        elif lower.startswith("## metric"):
            current_section = "metric"
            continue
        elif lower.startswith("## constraint"):
            current_section = "constraints"
            continue
        elif lower.startswith("## search space"):
            current_section = "search_space"
            continue
        elif lower.startswith("## budget"):
            current_section = "budget"
            continue
        elif stripped.startswith("## "):
            current_section = None
            continue

        # Parse content
        if current_section == "goal" and stripped:
            config["goal"] += stripped + " "
        elif current_section == "target" and stripped:
            # Extract path from backticks or bare text
            if "`" in stripped:
                config["target"] = stripped.strip("`").strip()
            elif stripped and not stripped.startswith("<!--"):
                config["target"] = stripped
        elif current_section == "constraints" and stripped.startswith("- "):
            config["constraints"].append(stripped[2:])
        elif current_section == "search_space" and stripped.startswith("- "):
            config["search_space"].append(stripped[2:])
        elif current_section == "budget" and stripped:
            # Extract number
            import re
            nums = re.findall(r"\d+", stripped)
            if nums:
                config["budget"] = int(nums[0])

    config["goal"] = config["goal"].strip()

    # Auto-detect domain from target file extension
    target = config["target"]
    if target.endswith((".md", ".txt", ".html")) and "blog" in content.lower():
        config["domain"] = "content"
    elif "prompt" in content.lower() or "system" in content.lower():
        config["domain"] = "prompt"
    elif target.endswith((".py", ".js", ".jsx", ".ts", ".tsx")):
        config["domain"] = "code"
    elif target.endswith(".json") or "model" in content.lower() or "config" in content.lower():
        config["domain"] = "model"

    return config


# ---------------------------------------------------------------------------
# Summary generator
# ---------------------------------------------------------------------------

def generate_summary(workdir: str) -> str:
    """Generate a summary report from results.tsv."""
    results = load_results(workdir)
    if not results:
        return "No experiments run yet."

    total = len(results)
    kept = sum(1 for r in results if r.get("outcome") == "keep")
    discarded = sum(1 for r in results if r.get("outcome") == "discard")
    errors = sum(1 for r in results if r.get("outcome") == "error")

    # Find best metric
    metrics = []
    for r in results:
        try:
            metrics.append(float(r.get("metric_after", 0)))
        except (ValueError, TypeError):
            pass

    best_metric = max(metrics) if metrics else "N/A"

    # Get baseline
    try:
        baseline = float(results[0].get("metric_before", 0))
    except (ValueError, TypeError):
        baseline = "N/A"

    # Top improvements
    improvements = [r for r in results if r.get("outcome") == "keep"]
    improvements.sort(key=lambda r: float(r.get("delta", 0)), reverse=True)

    summary = f"""
## Autoresearch Report — {datetime.now().strftime('%Y-%m-%d %H:%M')}

### Overview
- Experiments run: {total}
- Improvements found: {kept}
- Discarded: {discarded}
- Errors: {errors}
- Best metric: {best_metric} (baseline: {baseline})

### Top improvements (by impact)
"""
    for i, imp in enumerate(improvements[:5], 1):
        summary += f"{i}. {imp.get('hypothesis', 'N/A')} — delta: {imp.get('delta', 'N/A')}\n"

    if errors > 0:
        summary += "\n### Errors\n"
        error_runs = [r for r in results if r.get("outcome") == "error"]
        for e in error_runs[:3]:
            summary += f"- {e.get('hypothesis', 'N/A')}: {e.get('notes', 'N/A')}\n"

    return summary


# ---------------------------------------------------------------------------
# Main loop (interactive mode — designed to be called by an AI agent)
# ---------------------------------------------------------------------------

def run_baseline(workdir: str, config: dict) -> float:
    """Run baseline evaluation and return the metric."""
    target = os.path.join(workdir, config["target"])
    if not os.path.exists(target):
        print(f"ERROR: Target file not found: {target}")
        return 0.0

    domain = config.get("domain", "custom")

    if domain == "content":
        result = evaluate_content(target, config)
        return result["composite"]
    elif domain == "code":
        result = evaluate_code(target, config)
        return result["composite"]
    else:
        print(f"Domain '{domain}' requires custom evaluation. Returning 0 as baseline.")
        return 0.0


def main():
    parser = argparse.ArgumentParser(description="Autoresearch experiment runner")
    parser.add_argument("--program", required=True, help="Path to program.md")
    parser.add_argument("--experiments", type=int, default=10, help="Number of experiments to run")
    parser.add_argument("--workdir", default=".", help="Working directory")
    parser.add_argument("--domain", choices=SUPPORTED_DOMAINS, help="Override domain detection")
    parser.add_argument("--baseline-only", action="store_true", help="Just run baseline and exit")
    parser.add_argument("--summary", action="store_true", help="Print summary and exit")
    args = parser.parse_args()

    workdir = os.path.abspath(args.workdir)

    if args.summary:
        print(generate_summary(workdir))
        return

    # Parse program.md
    config = parse_program(args.program)
    if args.domain:
        config["domain"] = args.domain

    experiments = args.experiments or config.get("budget", 10)

    print(f"=== Autoresearch Runner ===")
    print(f"Domain:      {config['domain']}")
    print(f"Target:      {config['target']}")
    print(f"Goal:        {config['goal']}")
    print(f"Experiments: {experiments}")
    print(f"===========================\n")

    # Initialize results log (safe in any directory)
    init_results(workdir)

    # Run baseline
    baseline = run_baseline(workdir, config)
    print(f"Baseline metric: {baseline}\n")

    if args.baseline_only:
        # --baseline-only is a read-only measurement: never touch git.
        log_result(workdir, {
            "id": 0,
            "hypothesis": "baseline",
            "metric_before": baseline,
            "metric_after": baseline,
            "delta": 0,
            "outcome": "baseline",
            "notes": "Initial measurement",
        })
        return

    # Full loop: set up the git ratchet
    git_init_if_needed(workdir)
    branch_name = datetime.now().strftime("%b%d").lower()
    git_create_branch(workdir, branch_name)

    # Log baseline
    log_result(workdir, {
        "id": 0,
        "hypothesis": "baseline",
        "metric_before": baseline,
        "metric_after": baseline,
        "delta": 0,
        "outcome": "baseline",
        "notes": "Initial measurement",
    })

    print(f"Ready for {experiments} experiments.")
    print(f"The agent should now start the experiment loop.")
    print(f"Use --summary to see results after experiments complete.\n")

    # In autonomous mode, the AI agent drives the loop:
    # 1. Reads this output + program.md
    # 2. Forms a hypothesis
    # 3. Modifies the target file
    # 4. Calls: python autoresearch_runner.py --program program.md --baseline-only
    # 5. Compares metric to previous best
    # 6. Git commits or reverts
    # 7. Repeats

    print("To evaluate after each change:")
    print(f"  python {__file__} --program {args.program} --baseline-only --workdir {workdir}")
    print(f"\nTo see results summary:")
    print(f"  python {__file__} --program {args.program} --summary --workdir {workdir}")


if __name__ == "__main__":
    main()
