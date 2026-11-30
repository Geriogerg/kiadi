---
name: step
description: Execute one roadmap step (e.g. /step S07) from docs/05-roadmap.md using the project's standard protocol (plan, tests first, small commits, acceptance check, docs update).
argument-hint: [step-id e.g. S07]
disable-model-invocation: true
---

Execute roadmap step $ARGUMENTS.

1. Read CLAUDE.md, then the section for step $ARGUMENTS in docs/05-roadmap.md (objective, prerequisites, tasks, files,
   acceptance criteria, tests, risks, and the Claude Code prompt if present). Read the docs it references.
2. Check prerequisites: are previous steps done (ticked in the "Suivi" list) and do required files/data exist?
   If something is missing, stop and tell me exactly what.
3. If the step has no prompt (e.g. V2/V3 steps), write a detailed prompt in the same style as S21 and show it to me first.
4. Produce a PLAN: files to create/modify, tests to write first, migrations, new dependencies (with justification), risks,
   and how each acceptance criterion will be verified. Wait for my approval.
5. Implement in small Conventional Commits, tests first for domain logic. Keep `make lint` and `make test` green.
6. Verify every acceptance criterion and show evidence (command output, EXPLAIN, metrics, screenshots description).
7. If DB code changed, ask the schema-reviewer subagent. If UI text or prompts changed, ask the neutrality-reviewer subagent.
   If ML behavior changed, ask the ml-evaluator subagent. Apply BLOCKER findings.
8. Update docs (architecture/quality/evaluation as relevant), write an ADR with /adr for any decision, and tick $ARGUMENTS in docs/05-roadmap.md.
9. Summarize: what was done, what remains, follow-up issues to open.
