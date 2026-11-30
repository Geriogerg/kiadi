---
name: eval
description: Run an evaluation (retrieval, stance, topics, verification, smoke) on the dev split and compare to previous results.
argument-hint: [task] [split=dev] [config]
disable-model-invocation: true
allowed-tools: Bash(uv run paroles eval:*)
---

Run evaluation with arguments: $ARGUMENTS (format: task [split] [config]; default split = dev; default config = the production config).

- Refuse to run on `test` unless the arguments contain the words "final test" explicitly.
- Use cassettes for `smoke`. For live runs, first print the estimated API cost and ask for confirmation.
- Then delegate the analysis to the ml-evaluator subagent and present its report.
- Regenerate evals/results/LEADERBOARD.md and propose (do not make) a commit.
