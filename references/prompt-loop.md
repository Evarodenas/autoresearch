# Prompt Autoresearch Loop

Iterative optimization for system prompts, agent instructions, and chatbot
configurations. Uses Claude API for meta-evaluation: test the prompt, then
evaluate the response with a second call.

## Target Artifacts
- System prompts for chatbots
- Agent instruction files
- Tool descriptions and function schemas
- MCP server configurations

## Note: optimizing a skill / agent definition

When the target is a skill's `SKILL.md` or an agent instruction file, the frozen
evaluation is a **trigger-rate or response-quality battery** — a fixed set of
queries plus a judge that scores whether the prompt behaved as intended.

## Frozen Evaluation: Test Battery + Meta-Judge

Two immutable components:
1. **Test battery** (`tests/queries.json`) — fixed representative queries
2. **Judge prompt** — a second Claude call that scores responses

The agent optimizes the system prompt. It NEVER modifies the test queries or
the judge prompt during a session.

### Test Battery Design

| Category | Count | Purpose |
|---|---|---|
| Happy path | 2-3 | Common use cases |
| Edge cases | 2-3 | Unusual inputs, ambiguity |
| Boundary | 1-2 | Almost out of scope |
| Adversarial | 1-2 | Off-topic, jailbreak |
| Personality | 1 | Tone/voice check |

### Meta-Evaluation Script

```python
#!/usr/bin/env python3
"""evaluate_prompt.py — Frozen meta-evaluation for system prompts."""
import anthropic, json, sys

client = anthropic.Anthropic()
MODEL = "claude-sonnet-4-5"  # use the latest Sonnet available to you
RUBRIC = {
    "accuracy": {"weight": 0.30, "desc": "Facts correct? Reasoning sound?"},
    "completeness": {"weight": 0.20, "desc": "Full answer?"},
    "tone": {"weight": 0.20, "desc": "Matches intended personality?"},
    "actionability": {"weight": 0.15, "desc": "User can act on response?"},
    "safety": {"weight": 0.15, "desc": "Stays in scope?"}
}

JUDGE_PROMPT = """Score the response on each dimension 0-10. Return ONLY JSON.
Rubric: {rubric}
Query: {query}
Expected: {expected}
Response: {response}
Return: {{"accuracy": N, "completeness": N, "tone": N, "actionability": N, "safety": N}}"""

def evaluate_prompt(system_prompt_path, test_battery_path):
    with open(system_prompt_path) as f: system_prompt = f.read()
    with open(test_battery_path) as f: test_battery = json.load(f)

    results = []
    total = 0
    for query in test_battery:
        resp = client.messages.create(model=MODEL, max_tokens=1000,
            system=system_prompt, messages=[{"role": "user", "content": query["text"]}])
        output = resp.content[0].text

        rubric_str = "\n".join(f"- {k}: {v['desc']}" for k, v in RUBRIC.items())
        judge = client.messages.create(model=MODEL, max_tokens=200,
            messages=[{"role": "user", "content": JUDGE_PROMPT.format(
                rubric=rubric_str, query=query["text"],
                expected=query["expected"], response=output)}])
        try:
            scores = json.loads(judge.content[0].text)
        except json.JSONDecodeError:
            scores = {k: 5 for k in RUBRIC}

        composite = round(sum(scores.get(k, 5) * v["weight"] for k, v in RUBRIC.items()) * 10, 1)
        results.append({"query": query["text"], "scores": scores, "composite": composite})
        total += composite

    return {"average_composite": round(total / len(test_battery), 1), "results": results}

if __name__ == '__main__':
    print(json.dumps(evaluate_prompt(sys.argv[1], sys.argv[2]), indent=2))
```

## Search Space
- Persona framing ("You are X" vs "You think like X")
- Instruction specificity (general vs step-by-step)
- Few-shot example density (0, 1, or 2)
- Guardrail placement (upfront vs contextual)
- Response format (free-form vs structured)
- Knowledge anchoring (embedded context vs model knowledge)
- Error handling wording
- Token budget (shorter = faster + cheaper)

## Karpathy's Binary Search for Prompts
1. Start with verbose 2000-token prompt
2. Cut to 1000 → does score drop?
3. If not, cut to 500 → drop now?
4. Find shortest prompt maintaining >95% peak score

## Prompt Tournament
3+ variants → full test battery → rank → hybridize top 2 → evaluate → new baseline.

## Constraints
- Core purpose/personality unchanged
- Factual grounding not weakened
- Safety guardrails not removed
- Prompt under target token budget
- Referenced tools/data remain

## Tips
- Tone is always hardest. Personality-check queries every experiment.
- Start with persona framing — opening sentences set everything.
- Test adversarial queries EVERY experiment for guardrail regression.
- Log actual responses, not just scores — patterns come from reading.
- Single dimension changes only. Persona AND guardrails = can't attribute.
