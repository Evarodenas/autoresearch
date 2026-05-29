# Tool Integration

Autoresearch is deliberately tool-agnostic. The loop needs only a few
capabilities, and every agent runtime exposes them under different names. This
file maps the *capabilities* to whatever tools you happen to have.

## The Only Capabilities the Loop Needs

| Capability | Why the loop needs it | Required? |
|---|---|---|
| **Read a file** | Read the target artifact and `program.md` | Required |
| **Write/edit a file** | Apply one change per experiment | Required |
| **Run a command** | Execute the frozen evaluation | Required |
| **Git** | Commit (keep) / reset (revert) — the ratchet | Required |
| **Browser automation** | Live-test web artifacts, screenshots, a11y tree | Optional |
| **Docs lookup** | Check latest library APIs before code experiments | Optional |
| **Embeddings** | Voice/similarity scoring for content | Optional |
| **Email / calendar** | Send reports, schedule reviews | Optional |

If you can read a file, run a command, and commit to git, you can run
autoresearch. Everything else is a nice-to-have.

## Capability → Tool Map

| Capability | Claude Code | Claude.ai / MCP | Other agents |
|---|---|---|---|
| Read file | `Read` | Filesystem MCP `read_file` | editor/fs API |
| Write/edit file | `Write`, `Edit` | Filesystem MCP `write_file` | editor/fs API |
| Run command / git | `Bash` | a shell MCP (e.g. Desktop Commander `start_process`) | shell/exec |
| Browser automation | Playwright MCP | a browser MCP | Playwright, Selenium |
| Docs lookup | a docs MCP or `WebSearch` | Context7 MCP | web search |
| Embeddings | a model API | Hugging Face MCP | sentence-transformers |
| Email / calendar | n/a | Gmail / Calendar MCP | provider SDK |

> If your runtime exposes these as MCP tools, load each tool's schema before
> calling it (many CLIs require an explicit tool-search/registration step).

## Integration Patterns

### Pattern 1: Local File Autoresearch (the default)

The 90% case — optimizing files on your machine.

```
read target artifact + program.md      → file read
run frozen evaluation                   → run command: python evaluate.py target.py
edit the target                         → file write/edit
commit or revert                        → run command: git ...
```

No special tooling required beyond a shell and git.

### Pattern 2: Live Web Testing (optional)

For web artifacts where the metric is visual or functional, drive a browser:

```
navigate to the page (localhost or a preview URL)
take a "before" screenshot
[agent modifies the artifact]
take an "after" screenshot
read the accessibility tree
run JS assertions in the page (e.g. performance timings)
```

Any browser-automation tool works (Playwright, a browser MCP, Selenium).

### Pattern 3: Deploy-and-Test (optional)

For web artifacts that need real-world conditions, deploy a preview per
experiment (any host with preview deploys), then test the live URL with
browser automation. Superior to local testing for: load-time metrics, CDN
behavior, real HTTPS, mobile viewport simulation, and production CSS loading.

### Pattern 4: Library-Aware Code Optimization (optional)

Before modifying third-party library calls, check the latest docs (a docs MCP
or web search). This prevents experiments that use deprecated APIs or wrong
signatures.

### Pattern 5: Content Similarity via Embeddings (optional)

Use an embedding model to measure voice consistency against reference content,
and feed that similarity in as a "voice score" component of your content metric.

### Pattern 6: Reports + Scheduled Reviews (optional)

Automate the human-oversight layer: email a report when a batch finishes, and
put a short review on the calendar for the next morning.

## Composite Workflow: A Full Session

```
1. START
   ├─ read target artifact + program.md
   └─ (if applicable) read any handoff/context notes

2. BASELINE
   ├─ run the frozen evaluation
   ├─ (web) screenshot / deploy a preview for a visual baseline
   └─ log baseline to results.tsv

3. EXPERIMENT LOOP (repeat N times)
   ├─ (code) check latest API docs if changing a library
   ├─ modify the artifact (ONE change)
   ├─ run the frozen evaluation
   ├─ (web) screenshot / live-test every few experiments
   ├─ compare metric → git commit (keep) or git reset HEAD~1 (revert)
   └─ append to results.tsv

4. REPORT
   ├─ generate a markdown summary from results.tsv
   ├─ generate the review dashboard (scripts/generate_review.py)
   └─ (optional) email the report, schedule a review
```
