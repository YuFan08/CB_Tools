# Monitor Schedule and Countdown Design

## Goal

Use one global monitoring cycle for every broadcaster, remove transient post-download retries, and make the WebUI countdown advance one displayed second at a time.

## Backend behavior

- The orchestrator owns exactly one `next_check_at`; there is no per-model schedule.
- At each cycle, all enabled models that are not currently recording are checked concurrently.
- After each cycle, the next global interval is randomly selected between `min_sleep_seconds` and `max_sleep_seconds`.
- When any recording process finishes normally or abnormally, an enabled model becomes `offline` and waits for the existing global deadline.
- Recording completion, model addition, model removal, pause, and resume do not wake or reset the global cycle.
- A manual check triggers one immediate global cycle for all eligible models and then starts a new full interval.
- A manually paused model remains `paused`; consuming a queued downloader completion must not re-enable it.
- The overview exposes only the global cycle deadline as `next_check_at`.

## Frontend behavior

- The browser stores a local countdown deadline and displayed remaining seconds.
- An API refresh resets this local countdown only when `next_check_at` actually changes.
- Each timer tick reduces the displayed value by exactly one second, preventing the two-second API refresh from causing visible skips.
- Paused or missing schedules continue to show the existing status text.

## Verification

- Backend regression tests cover global batch membership, configured interval bounds, completed recordings, manual global checks, and paused models.
- A focused JavaScript unit test covers deadline synchronization and one-second ticking.
- The full Python test suite and lint checks must remain clean.
