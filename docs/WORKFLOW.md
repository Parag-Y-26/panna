# Panna (पन्ना) — Workflow

## Step 1: Setup (Done once per project)
Create and maintain `/docs`:
- `DESIGN.md`
- `ARCHITECTURE.md`
- `SYSTEM_DESIGN.md`
- `RULES.md`
- `WORKFLOW.md`
- `TASKS.md`
- `DECISIONS.md`

If docs exist, read them first before coding.

## Step 2: Work Loop (Every Task)
1. Read `RULES.md`, `ARCHITECTURE.md`, and `TASKS.md`.
2. Pick the next task and mark it `[~]`.
3. Write a 3-line plan.
4. Write clean, small, simple code.
5. Run Step 3 quality check.
6. Run tests, lint/typecheck, and build; fix failures.
7. Mark the task `[x]` and add any newly discovered tasks.
8. Update any changed doc (`DESIGN.md`, `ARCHITECTURE.md`, `SYSTEM_DESIGN.md`, `DECISIONS.md`).
9. Give a 2-line plain-language progress update.

## Step 3: Quality Check (Before Marking `[x]`)
- Follows `RULES.md` and `ARCHITECTURE.md`
- No duplicate code, no dead code, no hardcoded secrets
- Clear names, small functions, explicit error handling
- Tests cover important logic
- Handles edge cases (empty, wrong, large input)
- Safe: validates input, no security holes
- If any check fails, fix it before moving on

## Step 4: Keeping Docs Alive
- Update `TASKS.md` automatically after every task.
- If code and docs disagree, fix the mismatch immediately.
- If requirements change, update `DESIGN.md`, `DECISIONS.md`, and `TASKS.md` before changing code.
