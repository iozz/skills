---
name: test-first
description: Test-driven development, edge-case matrix and failing tests before the fix or feature. Use when the user asks for TDD, red-green-refactor or test-first work; when implementing a ticket or fixing a bug that has branches, parses input, checks permissions, handles money or time, or must stay deterministic; and always for guards, hooks, validators and other security-sensitive code (adversarial mode).
---

# Test first

Review rounds that each find one more bug are the cost of discovering edge cases late. This skill moves the discovery before the code: the cases are listed and red before the implementation exists.

A test worth keeping:

- goes through a public interface (a **seam**) and checks the result through it too, so a refactor leaves it green;
- takes its expected value from a source other than the code: a literal, a worked example, the spec;
- mocks only what you do not control (external APIs, time, randomness), never your own modules.

When the interface itself is in question, `laurent:codebase-design` has the vocabulary.

## 1. Matrix

Write the **edge-case matrix** for the behaviour under change: one row per case, `input / state → expected outcome`, with the expected value taken from the spec, the issue or a worked example, never from the code. Walk every probe below and keep the rows that apply:

| Probe | Typical rows |
|---|---|
| Size | empty, one, many, the limit and limit + 1 (pagination caps, max lengths) |
| Boundaries | off-by-one on ranges, inclusive vs exclusive ends, zero, negative |
| Shape | missing field, null, wrong type, duplicate, unexpected order |
| Identity | anonymous, another tenant or owner, admin, the owner themself |
| Time | timezone and DST, past and future, frozen or closed states, clock injected |
| Text | accents and other non-ASCII, whitespace, quoting, very long strings |
| Repetition | same action twice (idempotency), retry after partial failure, concurrent calls |
| Failure | dependency down, timeout, malformed response: the outcome is the safe one |
| Determinism | same seed and inputs → same output, across frame rates or runs |

For a bug fix, the first row is the reported bug, reproduced. Then `git grep` the faulty pattern: sibling sites with the same bug get rows too.

The matrix goes into the plan you present before coding, with the seam each row is tested at. It informs the user and does not wait for an answer, unless a row's expected outcome is a product question. In a delegated run, put it in the report.

## 2. Adversarial mode

Required when the code decides allow/deny or parses hostile input: git or shell guards, hooks, auth and RLS, webhooks, file and packet parsers, payment amounts.

1. **Attacker.** Dispatch a subagent with the spec and the public interface only, not your planned fix. Its job: produce inputs that should be denied but might pass, and legitimate inputs that might be wrongly denied, grouped by bypass class (quoting and substitution, heredocs and here-strings, aliases and indirection, encodings and lookalikes, odd file names, limits and timeouts, partial parses). Ask for at least 30.
2. **Fail-closed rows.** Every parse error, timeout, depth cap or unknown construct gets a row whose expected outcome is deny.
3. **Corpus.** Each case becomes a test, kept as a permanent regression corpus beside the other tests. Run the guard's tests with the guard itself inactive for your own shell, so it cannot block the test commands.
4. **Second round after green.** Rerun the attacker on the finished implementation. New escapes go back to step 3; stop when a round finds none.

## 3. Red, then green

- Write the tests at the cheapest layer that can fail on each row. Run them and watch each fail on its assertion; a test that fails on an import or a typo is not red yet.
- Turn them green one slice at a time with the minimal code. Never weaken an expected value or raise a timeout to get there.
- Visual, motion or feel changes: a passing test is not proof. Add a measurable probe (values sampled over time, frame times, a screenshot diff) or capture the behaviour in the browser, and put the evidence in the report.

## Done when

- Every matrix row has a test, or a one-line reason it is covered elsewhere or out of scope.
- Every test was seen red before it went green.
- Adversarial mode: the last attacker round found no new escape, and every fail-closed row passes.
