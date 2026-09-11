# Sprint 001 — CI runs the gate, and the gate is a question

Status: done   Updated: 2026-09-11

## Outcome

An operator can run one command, `make check`, and know it is exactly what CI will run — and
running it never changes the tree. Today the two are separate hand-maintained lists: the
pre-push hook runs `make check`, `ci.yml` re-implements the same four steps by hand, and
`make check`'s first two targets *rewrite* files rather than judging them, so a formatting
fault cannot fail locally at all. It is silently repaired, and CI is the first thing that can
object.

## Acceptance criteria

- [x] `make check` runs `ruff format --check`, `ruff check` (no `--fix`), `pyright`, `pytest` —
      and leaves the working tree byte-identical
- [x] `.github/workflows/ci.yml` runs `make check` and nothing that no make target reproduces
- [x] `make fix` exists and is the only target that edits files
- [x] The CI job is named `Gate`, and `main`'s required status check is `Gate`
- [x] A green run on the PR, then on `main`

## Scope / non-goals

- In: `Makefile`, `.github/workflows/ci.yml`, the branch-protection contexts on `main`.
- Out: the tests themselves, the redis service and env the test job needs (carried over
  unchanged), and `homepage-app`, which has the same fork and a bigger fix.

## Approach

`ci.yml` collapses from two jobs to one named `Gate`, keeping the redis service and the
`POSTGRES_PASSWORD` / `REDIS_PASSWORD` env the tests need, and running `make check`.

The Makefile splits acting from asking, the way `house/ci.md` requires: `fmt` and `lint` check,
`fix` applies. `format` and `lint` are referenced in `README.md:215` and
`scripts/bootstrap.sh:84` only as part of `make check`, so renaming the mutating behaviour into
`fix` breaks no documented workflow.

Changing the job name changes the required-status-check context. Protection currently requires
`Lint & Type Check` and `Tests`; a required context that never reports blocks the merge
outright, so the contexts must be updated to `Gate` after the new job has reported once on the
PR and before the merge.

## Tasks

- [ ] Makefile: `fmt`/`lint` become checks, `fix` applies, `check` is the union
- [ ] ci.yml: one `Gate` job running `make check`
- [ ] Run `make check` locally and fix whatever the mutating targets were hiding
- [ ] PR, green, re-point branch protection to `Gate`, merge

## Verification

`make check` twice in a row with `git status --porcelain` empty after each. `gh pr checks`
showing `Gate` pass. `gh api repos/BigCandyBunny/aios/branches/main/protection` reporting
`contexts: ["Gate"]` with `enforce_admins: true`. A direct push to `main` refused.

## Decisions & learnings (living log)

<!-- Append a dated entry whenever reality contradicts the plan or a decision is made.
     A behavior change isn't done until it's reflected here. -->

- 2026-08-24: Found by `/ci-standard audit`. `.claude/guard.toml` already claimed the fork was
  "impossible rather than merely discouraged" because both callers run one target — but only
  the hook ever did. `ci.yml` never invoked `make check`, so the two lists stayed
  hand-maintained and the comment described a state the repo had not reached. The audit's
  finding is the mismatch between facts 1, 2 and 3, and this is that mismatch.
- 2026-08-24: `make check` is not idempotent today: `format` is `ruff format .` and `lint` is
  `ruff check . --fix`. A gate that edits the tree makes CI and the pre-push hook disagree
  about what they even tested, and it means the local gate can never fail on formatting.
  Splitting into `fmt`/`lint` (ask) and `fix` (act) is the house rule, not a preference.
- 2026-08-24: Collapsing two CI jobs into one is not cosmetic — it renames the required status
  checks. Sequencing matters: the new context must exist before protection can require it, so
  the protection update lands between the first green run and the merge.
- 2026-09-11: Sprint closed. All five criteria verified live: `make check` = `fmt lint typecheck test` (check-only), `make fix` is the only mutating target, `ci.yml` has one job `Gate` running `make check`, `main` protection requires context `Gate` with `enforce_admins`, and CI is green on the branch and on `main`.
