# Lessons: right-sizing agent orchestration (and softening the superpowers nudge)

**Date:** 2026-06-07
**Context:** Captured after a session where a small change ("AIOS emails several times a day → make it once a day") was executed with the full multi-agent ceremony. The outcome was correct, but the *process* was far heavier than the task warranted. This doc records why, and the changes made so it doesn't recur.

---

## 1. What happened

A ~150-line behavioral change in one subsystem was run through the **subagent-driven-development** workflow: a written plan, a git worktree, and **24 subagents** (implementer + spec reviewer + code-quality reviewer + fix agents, per task, across 6 tasks), plus a final review. It worked — 536 tests passing, merged, pushed — but it cost roughly **6–10× the tokens** of a direct fix and took about an hour.

The user's mental model was right: for a change this size, the path should have been *investigate → fix → verify → show the diff*.

## 2. Root cause (two layers)

1. **A reflexive nudge.** The `superpowers` plugin injects its `using-superpowers` skill at every session start, wrapped in `<EXTREMELY_IMPORTANT>` / "1% chance → you MUST invoke, not negotiable" framing. This biases the assistant toward auto-reaching for skills (TDD, worktrees, plans, subagent orchestration) regardless of task size.
2. **No right-sizing by the assistant.** When the user picked "subagent-driven," the assistant ran the *full* ceremony on every task — including trivial ones (a docs commit, a two-line schema change) — instead of scaling process to task size or pushing back on whether orchestration fit.

A large share of the wall-clock was also **environment friction unrelated to the change**: an old local `uv` rewriting `uv.lock`, `pytest` missing from the venv, a Redis auth/passwordless mismatch, and `origin/main` advancing mid-task (needing a rebase).

## 3. By the numbers

| Dimension | This session | A right-sized direct fix |
|---|---|---|
| Subagents | 24 (23 Sonnet, 1 Opus) | 0–1 |
| Pattern | Sequential, dependent tasks | Direct, single pass |
| Token cost | ~670k subagent tokens + orchestration | ~70–120k (est.) |
| Review | Two-stage (spec + quality) per task | One review pass |

**Model note:** implementers/reviewers ran on **Sonnet** (cheaper/faster, fine for fully-specified mechanical work); only the final holistic review used **Opus** (judgment-heavy). Model selection was the one genuinely cost-disciplined part — the *number* of agents was the problem, not their model.

## 4. The key distinction (this is the real lesson)

There are two ways a skill/agent gets used, and they are NOT the same:

- **Reflexive / automatic** — the assistant spins up heavy process *on its own initiative* because a nudge told it to. This is what bloated the session.
- **Deliberate / on-demand** — *you* invoke a well-scoped tool when you decide the rigor is worth it. Example: **`/code-challenge`** — a parallel panel (does-it-run / failure-modes / security / ops-readiness) pointed at a specific diff, returning a go/no-go. One scoped invocation, you hold the trigger.

**`/code-challenge` is the *good* shape of multi-agent**, and softening the reflexive nudge does **not** touch it (it isn't even part of superpowers). The goal is: keep heavyweight rigor **opt-in and on-demand**, and stop the assistant from applying it uninvited.

### Right-sizing heuristic

- **Direct, in-session by default.** Investigate → change → test → show diff.
- **Orchestrate only when** the work is *large*, *parallelizable*, or *high-risk/blast-radius*. Sequential, dependent steps are a sign **not** to orchestrate (you pay the overhead without the parallel speedup).
- **Confirm before escalating** to subagents, worktrees, or a formal plan — one line on why it's warranted.
- **Scale the review too:** small change → one pass; reserve multi-reviewer rounds for risky or optional/extra scope.

## 5. What was changed (three levers, in precedence order)

Instruction priority is: **user instructions / CLAUDE.md > skills > defaults.** The levers exploit that.

1. **`~/CLAUDE.md` — "Process right-sizing" block (durable, primary).** A new top section states the right-sizing rules above and that they override skill defaults. Survives plugin updates. This is the real fix.
2. **Softened the plugin SessionStart hook (immediate, fragile).** Edited `…/superpowers/<ver>/hooks/session-start` to inject a calm "skills available; right-size; user instructions take precedence" pointer instead of the coercive block. Takes effect immediately **but is overwritten when the superpowers plugin auto-updates.**
3. **Re-apply script (maintenance).** `~/.claude/scripts/soften-superpowers-sessionstart.py` re-patches the hook after an update. Idempotent. **Run it whenever superpowers updates:**
   ```bash
   python3 ~/.claude/scripts/soften-superpowers-sessionstart.py
   ```

## 6. How to drive going forward (cheat-sheet)

- **For most tasks, say nothing special** — direct implementation is now the default.
- **To force lightness explicitly:** "Small fix — implement directly, single review, no worktree, no subagents."
- **To opt INTO rigor when you want it:** `/code-challenge` on a diff for ops-grade validation; or "use subagent-driven dev / write a plan" for genuinely large or risky work.
- **If a session ever feels heavy again:** that's the signal to interrupt with "right-size this."

## 7. Maintenance

- After any `superpowers` plugin update, re-run the re-apply script (§5.3) — the softened hook reverts otherwise.
- The CLAUDE.md block needs no maintenance; it is the durable backstop even if the hook reverts.

---
*Not committed by default — move or commit this wherever fits your notes. The cross-project levers (CLAUDE.md global, the re-apply script) live under `~/` and `~/.claude/`, independent of this repo.*
