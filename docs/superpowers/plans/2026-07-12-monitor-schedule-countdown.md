# Monitor Schedule and Countdown Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make completed downloads return to the normal offline checking cycle and make the WebUI countdown visibly decrement one second per tick.

**Architecture:** The orchestrator owns status and schedule truth, using one helper for the configured random interval. A small browser-compatible countdown model owns display synchronization independently from the two-second overview refresh.

**Tech Stack:** Python 3.13, asyncio, unittest, vanilla JavaScript, Node.js built-in test runner

## Global Constraints

- Manual pause must remain `paused`.
- Finished downloads must schedule between `min_sleep_seconds` and `max_sleep_seconds`.
- The fixed 60-second post-download retry and visible `online` state must be removed.
- Countdown ticks must change the displayed value by at most one second.

---

### Task 1: Finished-download state and schedule

**Files:**
- Modify: `tests/test_orchestrator.py`
- Modify: `src/cb_tools/services/orchestrator.py`

**Interfaces:**
- Consumes: `AppConfig.min_sleep_seconds`, `AppConfig.max_sleep_seconds`, downloader completion queue.
- Produces: `_schedule_normal_check(name: str) -> None`, setting `offline` state and a bounded schedule.

- [ ] Add regression tests asserting finished downloads become `offline`, use the configured interval, and cannot revive paused models.
- [ ] Run the focused tests and confirm the old 60-second/`online` behavior fails them.
- [ ] Implement `_schedule_normal_check` and use it for offline API results and finished downloads.
- [ ] Run the focused and full orchestrator tests.

### Task 2: Stable WebUI countdown

**Files:**
- Create: `src/cb_tools/services/web_static/countdown.js`
- Create: `tests/countdown.test.js`
- Modify: `src/cb_tools/services/web_static/index.html`
- Modify: `src/cb_tools/services/web_static/app.js`

**Interfaces:**
- Produces: `CountdownClock.sync(nextCheckAt, paused, nowMs)`, `CountdownClock.tick()`, and `CountdownClock.remaining`.
- Consumes: overview `next_check_at` and `monitoring_paused` fields.

- [ ] Add JavaScript tests for initial synchronization, unchanged-deadline refreshes, exact one-second ticks, and changed deadlines.
- [ ] Run the focused JavaScript tests and confirm they fail before implementation.
- [ ] Implement the standalone countdown model and load it before `app.js`.
- [ ] Integrate it into `updateNextCheck`, separating API synchronization from timer ticking.
- [ ] Run JavaScript tests, the full Python test suite, and Ruff.

