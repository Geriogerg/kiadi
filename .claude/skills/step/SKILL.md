---
name: step
description: Execute one roadmap step (e.g. /step S07) from docs/05-roadmap.md using the project's standard protocol (plan with the test list, test-driven development red → green → refactor, small green commits, acceptance check, docs update).
argument-hint: [step-id e.g. S07]
disable-model-invocation: true
---

Execute roadmap step $ARGUMENTS with test-driven development (TDD).

1. Read CLAUDE.md, then the section for step $ARGUMENTS in docs/05-roadmap.md (objective, prerequisites, tasks, files,
   acceptance criteria, tests, risks, and the Claude Code prompt if present). Read the docs it references.
2. Check prerequisites: are previous steps done (ticked in the "Suivi" list) and do required files/data exist?
   If something is missing, stop and tell me exactly what.
3. If the step has no prompt (e.g. V2/V3 steps), write a detailed prompt in the same style as S21 and show it to me first.
4. Produce a PLAN: files to create/modify, migrations, new dependencies (with justification), risks, and above all the
   **TEST LIST**: every behaviour to build, as an ordered list of tests (file, test name, what it asserts, unit or
   integration). Each acceptance criterion maps to at least one test (say which), or to a manual check when no test can
   cover it (say why). The test list is the spec: wait for my approval of the plan and the list before writing code.
5. Implement test by test, in the approved order. For each behaviour:
   a. **Red**: write the test (and only the fixtures it needs). Run it and show the output: it must FAIL, for the
      expected reason (an assertion or a missing name the test is about, not a typo or an import error elsewhere).
      A test that passes at once proves nothing: fix the test, or tell me the behaviour already exists.
   b. **Green**: write the minimal production code that makes it pass. Run the test, then the fast suite.
   c. **Refactor**: clean up code and tests with every test green.
   d. Commit the test with its code on `main` (Conventional Commit; no feature branch, no PR). Every commit is green; never commit a red test, never
      use `--no-verify`. Red and green happen in the same turn: the Stop hook refuses to end a turn with failing tests.
   No production code without a failing test that asks for it. A bug found on the way: first a test that reproduces it.
   If the plan proves wrong (a test is impossible, a behaviour is missing), stop and propose the change to the test list.
6. Verify every acceptance criterion and show evidence (test names and output, command output, EXPLAIN, metrics,
   screenshots description). Keep `make lint` and `make test` green, and `make test-int` if DB code changed.
7. If DB code changed, ask the schema-reviewer subagent. If ML behavior changed, ask the ml-evaluator subagent.
   Apply BLOCKER findings (test first, as in step 5).
8. Update docs (architecture/quality/evaluation as relevant), write an ADR with /adr for any decision, and tick $ARGUMENTS in docs/05-roadmap.md.
9. Summarize: what was done, the test list with its red → green evidence (one line per test), what remains,
   follow-up issues to open.
10. When I approve, `git push` to `main` and check the CI run (`gh run list --branch main --limit 1`).
