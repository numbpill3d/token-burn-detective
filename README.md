# Token Burn Detective

Sentry Agent Tracing for [Hermes Agent](https://github.com/NousResearch/hermes-agent), and a benchmark that asks what a "free" local model really costs. Built for the DEV Sentry Agent Tracing Challenge.

## Results

Qwen2.5 3B on Ollama, CPU only (i5-8365U). 12 questions about a fictional notes vault, two rounds each, medians per run.

| Version | Correct | Time | Input tokens |
|---|---|---|---|
| Before (Hermes with file tools) | 0/24 | 155 s | 6,317 |
| Pre-filter only | 12/24 | 136 s | 3,224 |
| Pre-filter + local route, first router | 24/24 | 42 s | 801 |
| Final router | 24/24 | 43 s | 802 |

On 8 extra questions meant to need the cloud, the final router sent all 8 there. The cloud agent got 5 right, gave 2 wrong answers, and once gave no answer after repeated Groq rate-limit errors.

Limits: small synthetic vault, short lookup questions, keyword grading (I read the graded answers by hand; the routed q10 answers pass with muddled reasoning, and one adds a reason the notes never give). q1 to q5 shaped the pre-filter. The final router was tuned against recorded answers to q1 to q12 and f1 to f4, so only f5 to f8 are held out for it: all 4 went to the cloud, 2 were answered correctly.

## What is here

- `profile/plugins/burn_detective/`: the Hermes plugin
  - `__init__.py`: Hermes hooks to Sentry spans (`invoke_agent`, `chat`, `execute_tool`)
  - `diagnose.py`: labels bad model responses and grades answers
  - `prefilter.py`: BM25 plus one step of `[[wikilinks]]`, and the two routing checks
- `bench/`: vault generator, questions, runner, router (`turn.py`), summary
- `results/`: raw logs, plus code hashes. `frozen.sha256` is the first router, which was replaced before the first commit, so it will not match this code. `frozen-router2.sha256` is the final router; only `bench/summary.py` has changed since. Groq organisation IDs are redacted.

## How routing works

1. Find notes with the pre-filter. If they cover under 45% of the question's words, go to the cloud.
2. Ask the local model with the notes, no tools and a JSON schema.
3. Keep its answer only if every number and at least 60% of its words are in the notes or question, and it isn't a "not found" in disguise. Otherwise go to the cloud.

The model's own `found: true` is not trusted: in an earlier version it was wrong on 3 of 4 fallback questions.

## Run it

Needs Linux, Ollama, and Hermes Agent v1.0.4 installed from git in `~/.hermes`.

```bash
uv pip install --python "$(ls ~/.hermes/installs/*/environments/*/venv/bin/python | head -1)" --target vendor sentry-sdk==3.1.0
ollama pull qwen2.5:3b && ollama create burn-qwen2.5:3b -f bench/Modelfile
mkdir -p logs ~/.config/sentry && echo 'SENTRY_DSN=your-dsn' > ~/.config/sentry/credentials.env

python3 tests/test_plugin.py
python3 bench/run.py before q3
python3 bench/run.py routed q3
python3 bench/summary.py results/local.jsonl
```

The cloud route reads a Groq key from `~/.hermes/.env`, under the variable name set in `bench/run.py`. The benchmark uses its own Hermes home and a temporary vault, so it does not touch your notes.

## Credits

Hermes Agent is by Nous Research. The plugin, router and benchmark are mine, built with help from Claude Code. MIT licensed.
