#!/usr/bin/env python3
"""
generate_review.py — Generate an interactive autoresearch review dashboard.

Reads results.tsv and program.md from a workspace, generates a self-contained
HTML dashboard for human review. The dashboard shows:
- Metric progression chart (baseline → current best)
- Experiment cards with hypothesis, outcome, delta, and reasoning
- Keep/discard distribution
- Patterns and anomalies highlighted
- Export-ready summary

Usage:
    python generate_review.py <workspace-path>
    python generate_review.py <workspace-path> --output review.html
    python generate_review.py <workspace-path> --static /path/to/output.html
"""

import argparse
import csv
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path


def read_results(workspace: str) -> list:
    """Read results.tsv and return list of experiment dicts."""
    results_path = os.path.join(workspace, "results.tsv")
    if not os.path.exists(results_path):
        print(f"Error: {results_path} not found")
        sys.exit(1)

    results = []
    with open(results_path, "r") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            # Parse numeric fields
            for field in ["metric_before", "metric_after", "delta", "duration_sec"]:
                try:
                    row[field] = float(row[field])
                except (ValueError, TypeError, KeyError):
                    row[field] = None  # empty for violations and some crashes
            if row.get("id"):
                try:
                    row["id"] = int(row["id"])
                except (ValueError, TypeError):
                    pass
            results.append(row)
    return results


def read_program(workspace: str) -> str:
    """Read program.md if it exists."""
    program_path = os.path.join(workspace, "program.md")
    if os.path.exists(program_path):
        with open(program_path) as f:
            return f.read()
    return ""


FAILED = ("crash", "violation", "error")  # "error" is v1's name for a crash
EXPERIMENTS = ("keep", "discard") + FAILED  # "baseline" and "revert" rows are not experiments


def read_direction(program: str) -> str:
    """'min' or 'max', from the oracle block of a v2 program.md. v1 programs were always max."""
    match = re.search(r"^\s+direction:\s*['\"]?(min|max)\b", program, re.M)
    return match.group(1) if match else "max"


def compute_stats(results: list, direction: str = "max") -> dict:
    """Compute summary statistics from results."""
    if not results:
        return {}
    sign = -1 if direction == "min" else 1

    experiments = [r for r in results if r.get("outcome") in EXPERIMENTS]
    kept = [r for r in experiments if r.get("outcome") == "keep"]
    discarded = [r for r in experiments if r.get("outcome") == "discard"]
    errors = [r for r in experiments if r.get("outcome") in FAILED]

    baseline = results[0].get("metric_before")
    # The branch's score after each row: it moves only on the baseline, a keep or a revert.
    series, current = [], baseline
    for r in results:
        if r.get("outcome") in ("baseline", "keep", "revert") and r.get("metric_after") is not None:
            current = r["metric_after"]
        series.append(current)
    best_metric = current

    improvement = 0
    if baseline and best_metric is not None:
        improvement = sign * (best_metric - baseline) / abs(baseline) * 100

    # Top improvements: the largest gains in the metric's own direction
    top_improvements = sorted(
        [r for r in kept if r.get("delta") is not None],
        key=lambda r: sign * r["delta"],
        reverse=True
    )[:5]

    # Durations
    durations = [r["duration_sec"] for r in results if r.get("duration_sec")]
    avg_duration = sum(durations) / len(durations) if durations else 0

    return {
        "total": len(experiments),
        "direction": direction,
        "series": series,
        "kept": len(kept),
        "discarded": len(discarded),
        "errors": len(errors),
        "hit_rate": round(len(kept) / len(experiments) * 100, 1) if experiments else 0,
        "baseline": baseline,
        "best_metric": best_metric,
        "improvement_pct": round(improvement, 2),
        "top_improvements": top_improvements,
        "avg_duration_sec": round(avg_duration, 1),
        "total_duration_min": round(sum(durations) / 60, 1) if durations else 0,
    }


def generate_html(results: list, stats: dict, program: str, workspace: str) -> str:
    """Generate self-contained HTML dashboard."""

    # "</" would end the <script> block early: agent-written text must stay data.
    results_json = json.dumps(results, default=str).replace("</", "<\\/")
    stats_json = json.dumps(stats, default=str).replace("</", "<\\/")

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Autoresearch Review — {os.path.basename(workspace)}</title>
<style>
:root {{
  --bg: #0a0a0f;
  --surface: #13131a;
  --surface-hover: #1a1a24;
  --border: #2a2a3a;
  --text: #e4e4ef;
  --text-muted: #8888a0;
  --accent: #6366f1;
  --accent-glow: #6366f133;
  --keep: #22c55e;
  --keep-bg: #22c55e15;
  --discard: #f97316;
  --discard-bg: #f9731615;
  --error: #ef4444;
  --error-bg: #ef444415;
  --chart-line: #6366f1;
  --chart-dot: #818cf8;
  --font: 'Inter', -apple-system, BlinkMacSystemFont, system-ui, sans-serif;
  --font-mono: 'JetBrains Mono', 'Fira Code', monospace;
}}
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
body {{
  font-family: var(--font);
  background: var(--bg);
  color: var(--text);
  line-height: 1.6;
  min-height: 100vh;
}}
.container {{ max-width: 1200px; margin: 0 auto; padding: 2rem; }}

/* Header */
.header {{
  text-align: center;
  padding: 3rem 0 2rem;
  border-bottom: 1px solid var(--border);
  margin-bottom: 2rem;
}}
.header h1 {{
  font-size: 1.75rem;
  font-weight: 700;
  letter-spacing: -0.02em;
  margin-bottom: 0.5rem;
}}
.header .subtitle {{
  color: var(--text-muted);
  font-size: 0.9rem;
}}

/* Stats Grid */
.stats-grid {{
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 1rem;
  margin-bottom: 2rem;
}}
.stat-card {{
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 1.25rem;
  text-align: center;
}}
.stat-card .value {{
  font-size: 2rem;
  font-weight: 700;
  font-family: var(--font-mono);
  color: var(--accent);
}}
.stat-card .label {{
  font-size: 0.8rem;
  color: var(--text-muted);
  text-transform: uppercase;
  letter-spacing: 0.05em;
  margin-top: 0.25rem;
}}
.stat-card.keep .value {{ color: var(--keep); }}
.stat-card.improve .value {{ color: var(--keep); }}

/* Chart */
.chart-section {{
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 1.5rem;
  margin-bottom: 2rem;
}}
.chart-section h2 {{
  font-size: 1.1rem;
  font-weight: 600;
  margin-bottom: 1rem;
}}
.chart-container {{
  width: 100%;
  height: 280px;
  position: relative;
}}
canvas {{ width: 100% !important; height: 100% !important; }}

/* Filter tabs */
.filter-tabs {{
  display: flex;
  gap: 0.5rem;
  margin-bottom: 1.5rem;
  flex-wrap: wrap;
}}
.filter-tab {{
  padding: 0.5rem 1rem;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text-muted);
  cursor: pointer;
  font-size: 0.85rem;
  transition: all 0.2s;
}}
.filter-tab:hover {{ background: var(--surface-hover); color: var(--text); }}
.filter-tab.active {{
  background: var(--accent);
  color: white;
  border-color: var(--accent);
}}
.filter-tab .count {{
  font-family: var(--font-mono);
  font-size: 0.75rem;
  opacity: 0.7;
  margin-left: 0.25rem;
}}

/* Experiment cards */
.experiment-card {{
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 1.25rem;
  margin-bottom: 0.75rem;
  transition: all 0.2s;
  cursor: pointer;
}}
.experiment-card:hover {{ background: var(--surface-hover); border-color: var(--accent); }}
.experiment-card.keep {{ border-left: 3px solid var(--keep); }}
.experiment-card.discard {{ border-left: 3px solid var(--discard); }}
.experiment-card.error {{ border-left: 3px solid var(--error); }}

.card-header {{
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  margin-bottom: 0.75rem;
}}
.card-id {{
  font-family: var(--font-mono);
  font-size: 0.75rem;
  color: var(--text-muted);
  background: var(--bg);
  padding: 0.15rem 0.5rem;
  border-radius: 4px;
}}
.card-outcome {{
  font-size: 0.75rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  padding: 0.2rem 0.6rem;
  border-radius: 4px;
}}
.card-outcome.keep {{ color: var(--keep); background: var(--keep-bg); }}
.card-outcome.discard {{ color: var(--discard); background: var(--discard-bg); }}
.card-outcome.error {{ color: var(--error); background: var(--error-bg); }}

.card-hypothesis {{
  font-size: 0.95rem;
  font-weight: 500;
  margin-bottom: 0.75rem;
  line-height: 1.5;
}}
.card-metrics {{
  display: flex;
  gap: 1.5rem;
  font-family: var(--font-mono);
  font-size: 0.8rem;
  color: var(--text-muted);
  flex-wrap: wrap;
}}
.card-metrics .delta-positive {{ color: var(--keep); }}
.card-metrics .delta-negative {{ color: var(--discard); }}
.card-notes {{
  margin-top: 0.75rem;
  padding-top: 0.75rem;
  border-top: 1px solid var(--border);
  font-size: 0.85rem;
  color: var(--text-muted);
  display: none;
}}
.experiment-card.expanded .card-notes {{ display: block; }}

/* Top improvements */
.top-section {{
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 1.5rem;
  margin-bottom: 2rem;
}}
.top-section h2 {{
  font-size: 1.1rem;
  font-weight: 600;
  margin-bottom: 1rem;
}}
.top-item {{
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 0.75rem 0;
  border-bottom: 1px solid var(--border);
}}
.top-item:last-child {{ border-bottom: none; }}
.top-item .hyp {{ font-size: 0.9rem; flex: 1; }}
.top-item .delta {{
  font-family: var(--font-mono);
  font-weight: 600;
  color: var(--keep);
  margin-left: 1rem;
  white-space: nowrap;
}}

/* Discussion prompt */
.discussion {{
  background: linear-gradient(135deg, var(--accent-glow), transparent);
  border: 1px solid var(--accent);
  border-radius: 12px;
  padding: 1.5rem;
  margin-top: 2rem;
}}
.discussion h2 {{ font-size: 1.1rem; margin-bottom: 0.75rem; }}
.discussion p {{ font-size: 0.9rem; color: var(--text-muted); }}
.discussion ul {{ margin-top: 0.5rem; padding-left: 1.5rem; }}
.discussion li {{
  font-size: 0.9rem;
  color: var(--text-muted);
  margin-bottom: 0.25rem;
}}

@media (max-width: 768px) {{
  .container {{ padding: 1rem; }}
  .stats-grid {{ grid-template-columns: repeat(2, 1fr); }}
  .card-metrics {{ flex-direction: column; gap: 0.25rem; }}
}}
</style>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;600;700&display=swap" rel="stylesheet">
</head>
<body>
<div class="container">

<div class="header">
  <h1>Autoresearch Review Dashboard</h1>
  <div class="subtitle" id="subtitle">Loading...</div>
</div>

<div class="stats-grid" id="statsGrid"></div>

<div class="chart-section">
  <h2>Metric Progression</h2>
  <div class="chart-container">
    <canvas id="metricChart"></canvas>
  </div>
</div>

<div class="top-section" id="topSection">
  <h2>Top Improvements (by Impact)</h2>
  <div id="topList"></div>
</div>

<div>
  <h2 style="font-size:1.1rem;font-weight:600;margin-bottom:1rem;">Experiment Log</h2>
  <div class="filter-tabs" id="filterTabs"></div>
  <div id="experimentList"></div>
</div>

<div class="discussion" id="discussion">
  <h2>Ready for Review</h2>
  <p>This dashboard is a snapshot of the autoresearch session. To continue the conversation:</p>
  <ul>
    <li>Click any experiment card to expand its notes and reasoning</li>
    <li>The top improvements are ranked by absolute delta — discuss which ones to keep</li>
    <li>Failed experiments often reveal constraints worth adding to program.md</li>
    <li>Ask Claude to explain any experiment in depth or suggest next hypotheses</li>
  </ul>
</div>

</div>

<script>
const RESULTS = {results_json};
const esc = t => String(t == null ? '' : t).replace(/[&<>"']/g, c => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}})[c]);

const STATS = {stats_json};
const SIGN = STATS.direction === 'min' ? -1 : 1;
const FAILED = ['crash', 'violation', 'error'];

// Render subtitle
document.getElementById('subtitle').textContent =
  `${{STATS.total}} experiments · ${{STATS.kept}} kept · ${{STATS.hit_rate}}% hit rate · ${{STATS.total_duration_min}}min total`;

// Render stats cards
const statsGrid = document.getElementById('statsGrid');
const statCards = [
  {{ value: STATS.total, label: 'Experiments', cls: '' }},
  {{ value: STATS.kept, label: 'Kept', cls: 'keep' }},
  {{ value: STATS.hit_rate + '%', label: 'Hit Rate', cls: STATS.hit_rate > 30 ? 'keep' : '' }},
  {{ value: STATS.baseline?.toFixed(4) || 'N/A', label: 'Baseline', cls: '' }},
  {{ value: STATS.best_metric?.toFixed(4) || 'N/A', label: 'Best', cls: 'improve' }},
  {{ value: (STATS.improvement_pct > 0 ? '+' : '') + STATS.improvement_pct + '%', label: 'Improvement', cls: 'improve' }},
];
statCards.forEach(s => {{
  statsGrid.innerHTML += `
    <div class="stat-card ${{s.cls}}">
      <div class="value">${{s.value}}</div>
      <div class="label">${{s.label}}</div>
    </div>`;
}});

// Render metric chart
const canvas = document.getElementById('metricChart');
const ctx = canvas.getContext('2d');
function drawChart() {{
  const rect = canvas.parentElement.getBoundingClientRect();
  canvas.width = rect.width * 2;
  canvas.height = rect.height * 2;
  ctx.scale(2, 2);
  const W = rect.width, H = rect.height;
  const pad = {{ top: 20, right: 20, bottom: 30, left: 60 }};

  // Data points: running best metric after each experiment
  const points = [];
  RESULTS.forEach((r, i) => {{
    if (STATS.series[i] != null) points.push({{ x: i, y: STATS.series[i], outcome: r.outcome }});
  }});

  if (points.length < 2) {{ ctx.fillStyle = '#888'; ctx.fillText('Not enough data', W/2 - 40, H/2); return; }}

  const lo = Math.min(...points.map(p => p.y)), hi = Math.max(...points.map(p => p.y));
  const margin = (hi - lo) * 0.05 || Math.abs(hi) * 0.01 || 1;
  const yMin = lo - margin, yMax = hi + margin;
  const xScale = (W - pad.left - pad.right) / (points.length - 1);
  const yScale = (H - pad.top - pad.bottom) / (yMax - yMin || 1);

  const toX = i => pad.left + i * xScale;
  const toY = v => H - pad.bottom - (v - yMin) * yScale;

  // Grid lines
  ctx.strokeStyle = '#2a2a3a';
  ctx.lineWidth = 0.5;
  for (let i = 0; i <= 4; i++) {{
    const y = pad.top + (H - pad.top - pad.bottom) * i / 4;
    ctx.beginPath(); ctx.moveTo(pad.left, y); ctx.lineTo(W - pad.right, y); ctx.stroke();
    const val = yMax - (yMax - yMin) * i / 4;
    ctx.fillStyle = '#8888a0';
    ctx.font = '11px JetBrains Mono';
    ctx.textAlign = 'right';
    ctx.fillText(val.toFixed(4), pad.left - 8, y + 4);
  }}

  // Line
  ctx.strokeStyle = '#6366f1';
  ctx.lineWidth = 2;
  ctx.beginPath();
  points.forEach((p, i) => {{
    const x = toX(i), y = toY(p.y);
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  }});
  ctx.stroke();

  // Dots
  points.forEach((p, i) => {{
    const x = toX(i), y = toY(p.y);
    ctx.beginPath();
    ctx.arc(x, y, p.outcome === 'keep' ? 5 : 3, 0, Math.PI * 2);
    ctx.fillStyle = p.outcome === 'keep' ? '#22c55e' : FAILED.includes(p.outcome) ? '#ef4444' : '#f97316';
    ctx.fill();
  }});

  // X-axis label
  ctx.fillStyle = '#8888a0';
  ctx.font = '11px Inter';
  ctx.textAlign = 'center';
  ctx.fillText('Experiment #', W / 2, H - 4);
}}
drawChart();
window.addEventListener('resize', drawChart);

// Render top improvements
const topList = document.getElementById('topList');
if (STATS.top_improvements && STATS.top_improvements.length > 0) {{
  STATS.top_improvements.forEach(r => {{
    const delta = r.delta != null ? (r.delta > 0 ? '+' : '') + parseFloat(r.delta).toFixed(4) : 'N/A';
    topList.innerHTML += `
      <div class="top-item">
        <div class="hyp">${{esc(r.hypothesis) || 'No hypothesis recorded'}}</div>
        <div class="delta">${{delta}}</div>
      </div>`;
  }});
}} else {{
  topList.innerHTML = '<div style="color:var(--text-muted);padding:1rem 0">No improvements found yet.</div>';
}}

// Filter tabs
const filterTabs = document.getElementById('filterTabs');
const outcomes = ['all', 'keep', 'discard', 'crash', 'violation', 'error', 'revert'];
const counts = {{ all: RESULTS.length }};
outcomes.slice(1).forEach(o => counts[o] = RESULTS.filter(r => r.outcome === o).length);
outcomes.forEach(o => {{
  if (o !== 'all' && counts[o] === 0) return;
  filterTabs.innerHTML += `
    <div class="filter-tab ${{o === 'all' ? 'active' : ''}}" data-filter="${{o}}">
      ${{o.charAt(0).toUpperCase() + o.slice(1)}}<span class="count">${{counts[o]}}</span>
    </div>`;
}});

let currentFilter = 'all';
filterTabs.addEventListener('click', e => {{
  const tab = e.target.closest('.filter-tab');
  if (!tab) return;
  currentFilter = tab.dataset.filter;
  document.querySelectorAll('.filter-tab').forEach(t => t.classList.remove('active'));
  tab.classList.add('active');
  renderExperiments();
}});

// Render experiment cards
function renderExperiments() {{
  const list = document.getElementById('experimentList');
  list.innerHTML = '';
  const filtered = currentFilter === 'all'
    ? RESULTS
    : RESULTS.filter(r => r.outcome === currentFilter);

  // Show newest first
  [...filtered].reverse().forEach(r => {{
    const delta = r.delta != null
      ? (parseFloat(r.delta) > 0 ? '+' : '') + parseFloat(r.delta).toFixed(4)
      : 'N/A';
    const deltaClass = r.delta != null
      ? (SIGN * parseFloat(r.delta) > 0 ? 'delta-positive' : 'delta-negative')
      : '';
    const cls = FAILED.includes(r.outcome) ? 'error' : esc(r.outcome);

    list.innerHTML += `
      <div class="experiment-card ${{cls}}" onclick="this.classList.toggle('expanded')">
        <div class="card-header">
          <span class="card-id">#${{r.id}}</span>
          <span class="card-outcome ${{cls}}">${{esc(r.outcome) || 'unknown'}}</span>
        </div>
        <div class="card-hypothesis">${{esc(r.hypothesis) || 'No hypothesis recorded'}}</div>
        <div class="card-metrics">
          <span>Before: ${{r.metric_before != null ? parseFloat(r.metric_before).toFixed(4) : 'N/A'}}</span>
          <span>After: ${{r.metric_after != null ? parseFloat(r.metric_after).toFixed(4) : 'N/A'}}</span>
          <span class="${{deltaClass}}">Δ ${{delta}}</span>
          ${{r.duration_sec ? '<span>' + parseFloat(r.duration_sec).toFixed(0) + 's</span>' : ''}}
          ${{r.timestamp ? '<span>' + esc(r.timestamp) + '</span>' : ''}}
          ${{r.agent ? '<span>agent ' + esc(r.agent) + '</span>' : ''}}
        </div>
        <div class="card-notes">
          <strong>Notes:</strong> ${{esc(r.notes) || 'No notes recorded.'}}<br>
          <em style="color:var(--accent);margin-top:0.5rem;display:inline-block">
            Click to ask Claude about this experiment →
          </em>
        </div>
      </div>`;
  }});
}}
renderExperiments();
</script>
</body>
</html>"""
    return html


def main():
    parser = argparse.ArgumentParser(description="Generate autoresearch review dashboard")
    parser.add_argument("workspace", help="Path to autoresearch workspace")
    parser.add_argument("--output", default="review.html", help="Output filename")
    parser.add_argument("--static", help="Write static HTML to this path (no server)")
    args = parser.parse_args()

    workspace = os.path.abspath(args.workspace)
    results = read_results(workspace)
    program = read_program(workspace)
    stats = compute_stats(results, read_direction(program))

    html = generate_html(results, stats, program, workspace)

    output_path = args.static or os.path.join(workspace, args.output)
    with open(output_path, "w") as f:
        f.write(html)
    print(f"Dashboard written to: {output_path}")
    print(f"  {stats.get('total', 0)} experiments, {stats.get('kept', 0)} kept, {stats.get('improvement_pct', 0)}% improvement")


if __name__ == "__main__":
    main()
