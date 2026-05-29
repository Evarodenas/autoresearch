# Code Autoresearch Loop

Iterative optimization for code artifacts. Mirrors Karpathy's train.py pattern:
the entire codebase fits in one context window, the evaluation is frozen, and
the agent binary-searches through the solution space.

## The Karpathy Constraint

Karpathy's train.py is ~630 lines — the entire system fits within an LLM
context window. When setting up code autoresearch:

- **Keep the target small.** If >1000 lines, extract the optimizable section.
- **Keep the evaluation separate.** Like Karpathy's `prepare.py` — never touched.
- **Keep the budget fixed.** Pick a time limit equivalent: "tests pass in <30s".

## Cross-references

For deploying and testing web artifacts live, see the deploy-and-test pattern
in `references/tool-integration.md` (works with any preview host + browser
automation).

## Target Artifacts
- React/JSX components
- HTML pages (performance + accessibility)
- Python scripts and tools
- CSS/styling optimization
- API implementations

## Frozen Evaluation: The Trust Boundary

Create an evaluation script that the agent CANNOT modify.

### Web Artifacts (HTML/React)

```python
#!/usr/bin/env python3
"""evaluate_web.py — Frozen evaluation for web artifacts."""
import os, subprocess, sys, json

def evaluate(filepath):
    scores = {}
    # 1. Syntax check (30%)
    if filepath.endswith(('.jsx', '.js', '.tsx', '.ts')):
        result = subprocess.run(['node', '-e', f'require("{filepath}")'],
                                capture_output=True, timeout=10)
        scores['syntax'] = 100 if result.returncode == 0 else 0
    elif filepath.endswith('.html'):
        with open(filepath) as f:
            content = f.read()
        scores['syntax'] = 100 if content.count('<script') == content.count('</script>') else 50

    # 2. Size score (25%)
    size_kb = os.path.getsize(filepath) / 1024
    scores['size_kb'] = round(size_kb, 1)
    scores['size_score'] = max(0, 100 - max(0, (size_kb - 20) * 2))

    # 3. Accessibility (20%)
    if filepath.endswith('.html'):
        with open(filepath) as f: content = f.read()
        aria_count = content.count('aria-')
        alt_count = content.count('alt=')
        semantic = sum(content.count(f'<{t}') for t in
                      ['nav', 'main', 'header', 'footer', 'article', 'section'])
        scores['accessibility'] = min(100, (aria_count + alt_count + semantic) * 10)

    # 4. Code quality (15%)
    with open(filepath) as f: content = f.read()
    long_lines = sum(1 for l in content.split('\n') if len(l) > 120)
    scores['quality'] = max(0, 100 - long_lines * 5)

    # 5. Composite (visual fidelity = 10%, assume 50 baseline)
    weights = {'syntax': 0.30, 'size_score': 0.25, 'accessibility': 0.20, 'quality': 0.15}
    scores['composite'] = round(sum(scores.get(k, 50) * w for k, w in weights.items()) * 0.9 + 5, 2)
    return scores

if __name__ == '__main__':
    print(json.dumps(evaluate(sys.argv[1]), indent=2))
```

### Python Scripts

```python
#!/usr/bin/env python3
"""evaluate_python.py — Frozen evaluation for Python artifacts."""
import subprocess, sys, json, time, os

def evaluate(filepath, test_dir="tests/"):
    scores = {}
    # 1. Tests pass (40%)
    if os.path.exists(test_dir):
        result = subprocess.run(['python', '-m', 'pytest', test_dir, '--tb=short', '-q'],
                                capture_output=True, text=True, timeout=60)
        scores['tests_pass'] = 100 if result.returncode == 0 else 0
    else:
        result = subprocess.run(['python', '-c',
            f'import py_compile; py_compile.compile("{filepath}", doraise=True)'],
            capture_output=True, text=True)
        scores['tests_pass'] = 100 if result.returncode == 0 else 0

    # 2. Performance (25%)
    start = time.time()
    result = subprocess.run(['python', filepath], capture_output=True, timeout=30)
    elapsed = time.time() - start
    scores['performance'] = max(0, 100 - elapsed * 10)

    # 3. Compiles (20%)
    result = subprocess.run(['python', '-m', 'py_compile', filepath],
                            capture_output=True, text=True)
    scores['compiles'] = 100 if result.returncode == 0 else 0

    # 4. Error handling (15%)
    with open(filepath) as f: content = f.read()
    scores['error_handling'] = min(100,
        (content.count('try:') + content.count('except') +
         content.count('->') + content.count(': str') + content.count(': int')) * 8)

    weights = {'tests_pass': 0.40, 'performance': 0.25, 'compiles': 0.20, 'error_handling': 0.15}
    scores['composite'] = round(sum(scores.get(k, 50) * w for k, w in weights.items()), 2)
    return scores

if __name__ == '__main__':
    print(json.dumps(evaluate(sys.argv[1]), indent=2))
```

## Search Space

### HTML/React
- Component structure (split vs monolithic)
- CSS approach (Tailwind vs CSS variables vs inline)
- State management (useState vs useReducer vs derived)
- Rendering optimization (memoization, lazy loading)
- Accessibility (ARIA, focus management, semantic HTML)
- Responsive design (breakpoints, fluid typography)
- Animation (CSS vs JS, prefers-reduced-motion)
- Bundle optimization (tree-shaking, code splitting)

### Python
- Algorithm selection
- Data structures (list vs set vs dict for lookups)
- Caching (memoization, LRU, precomputation)
- Error handling (try/except scope, custom exceptions)
- Type hints and validation (Pydantic vs manual)
- Async patterns (sync vs async for I/O)

## Karpathy's Binary Search Pattern

The agent found transformer init scale 0.68× was optimal by searching through
0.8, 0.7, 0.68, 0.66, 0.65. Apply this to code:

1. Hypothesis: "reducing bundle size improves load time"
2. Experiment 1: Remove 50% unused CSS → measure
3. Experiment 2: Remove 25% more → measure
4. Binary search until optimal point found

## Constraints (defaults — override in program.md)
- Functional behavior unchanged (same inputs → same outputs)
- API contracts stable
- Dependencies don't increase without justification
- Accessibility never decreases
- Tests continue passing

## Tips
- Run full test suite BEFORE and AFTER each change.
- Visual changes: screenshots every 5 experiments. Human review.
- Performance follows 80/20 — first 2-3 changes give biggest gains.
- Don't refactor during optimization — separate concerns.
- React: measure re-render counts, not just load time.
- Check the latest API docs (docs MCP or web search) before modifying a library.
- Test a live deployment every few experiments for web artifacts.
