---
name: diagnosing-bugs
description: Diagnosis loop for hard bugs and performance regressions. Use when the user says "diagnose"/"debug this", or when a first fix did not hold, the bug is intermittent, or the cause is unclear.
---

# Diagnosing bugs

For bugs whose cause is not visible in the code. A bug you can explain from the stack trace needs a regression test and a fix, not this skill.

Replace secrets with `<REDACTED>` in anything you show.

## 1. Get a red command

Find one command, already run, that fails on the user's exact symptom, gives the same verdict every time and takes seconds. Everything after consumes it. Usual routes, cheapest first: a failing test, a curl or CLI call, a browser script, a replayed payload, `git bisect run`, a diff between two versions or configs. When only a human can trigger it, drive them with `scripts/hitl-loop.template.sh`.

- **Intermittent**: raise the failure rate (loop, parallelise, narrow the timing window) until a run tells you something.
- **Slow**: measure a baseline (timing, profiler, query plan) and bisect on the number.
- **No red command possible**: stop and say what you tried. Ask for access, a captured artifact, or leave to add temporary instrumentation.

Then cut the scenario until every remaining element is needed for the failure.

## 2. Find the cause

List the plausible causes with what each one predicts, and show the list to the user without waiting for an answer: they may know which one changed yesterday. Test the prediction that separates the most causes, one variable at a time. Tag temporary logs with one prefix (`[DEBUG-a4f2]`) so a grep removes them.

The cause is found when it explains every symptom, and when removing it turns the command green and restoring it turns it red.

## 3. Fix

Put the regression test where the real call pattern runs, and see it red before the fix. If no such place exists, report that: the design prevents this bug from being locked down. Grep for the same pattern elsewhere.

Done when the original scenario passes, the tagged logs are gone, and the commit message states the cause.
