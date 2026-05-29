# Content Autoresearch Loop

Iterative optimization for blog posts, LinkedIn content, presentations, copy.

## Target Artifacts
- Blog posts and articles
- LinkedIn posts and threads
- Presentation scripts and narratives
- Email sequences and newsletters
- Marketing copy

## Optional integrations
- Export the final report to Word / slides / PDF using whatever your runtime supports
- An embedding model (any sentence-transformer) can score voice consistency — see
  `references/tool-integration.md`, Pattern 5

## Frozen Evaluation: Composite Content Score

```python
#!/usr/bin/env python3
"""evaluate_content.py — Frozen evaluation for written content."""
import json, re, sys

def evaluate(filepath):
    with open(filepath) as f:
        content = f.read()
    scores = {}
    words = content.split()
    sentences = re.split(r'[.!?]+', content)
    paragraphs = [p.strip() for p in content.split('\n\n') if p.strip()]

    # 1. Readability (25%)
    avg_wps = len(words) / max(len(sentences), 1)
    scores['readability'] = 100 if 15 <= avg_wps <= 20 else max(0, 100 - min(abs(avg_wps-15), abs(avg_wps-20)) * 10)

    # 2. Structure (25%)
    has_hook = len(paragraphs[0].split()) < 50 if paragraphs else False
    has_headers = content.count('#') >= 2
    has_conclusion = any(kw in content.lower()[-500:] for kw in ['in summary', 'takeaway', 'action', 'try this', 'start by'])
    scores['structure'] = sum([has_hook * 40, has_headers * 30, has_conclusion * 30])

    # 3. Voice (20%)
    conversational = sum(1 for w in ['you', "you're", "let's", 'actually', 'look'] if w in content.lower())
    jargon = sum(1 for w in ['leverage', 'synergy', 'utilize', 'paradigm'] if w in content.lower())
    scores['voice'] = max(0, min(100, conversational * 15 - jargon * 20))

    # 4. Engagement (15%)
    questions = content.count('?')
    examples = sum(1 for kw in ['for example', 'for instance', 'like when', 'imagine'] if kw in content.lower())
    scores['engagement'] = min(100, questions * 15 + examples * 20)

    # 5. Length (15%)
    wc = len(words)
    scores['length'] = 100 if 1200 <= wc <= 1800 else max(0, 100 - min(abs(wc-1200), abs(wc-1800)) * 0.1)

    weights = {'readability': 0.25, 'structure': 0.25, 'voice': 0.20, 'engagement': 0.15, 'length': 0.15}
    scores['composite'] = round(sum(scores.get(k, 50) * w for k, w in weights.items()), 1)
    scores['word_count'] = wc
    return scores

if __name__ == '__main__':
    print(json.dumps(evaluate(sys.argv[1]), indent=2))
```

## Search Space
- Opening hook style (question, statement, anecdote, data point)
- Analogy selection and placement
- Section ordering
- Paragraph length and rhythm
- Subheading wording
- CTA placement and strength
- Example density and detail level

## Tips
- Start with structural experiments before micro-optimizations
- Hook is disproportionately important — test 3-4 variants early
- Voice consistency: human review every 5 experiments
- Social posts: shorter paragraphs, more white space, separate dimensions
- Score candidates against your best-performing reference posts with embeddings
