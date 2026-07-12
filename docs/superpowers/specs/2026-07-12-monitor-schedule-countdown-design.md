# Monitor Schedule and Countdown Design

## Goal

Remove the transient "online but not recording" state after a recording ends, schedule the next check through the normal configured interval, and make the WebUI countdown advance one displayed second at a time.

## Backend behavior

- When any recording process finishes normally or abnormally, an enabled model becomes `offline`.
- The model is returned to the monitoring set and its next check is randomly scheduled between `min_sleep_seconds` and `max_sleep_seconds`.
- The former fixed 60-second post-download retry is removed.
- A manually paused model remains `paused`; consuming a queued downloader completion must not re-enable it.
- The overview continues to expose the earliest enabled model schedule as `next_check_at`.

## Frontend behavior

- The browser stores a local countdown deadline and displayed remaining seconds.
- An API refresh resets this local countdown only when `next_check_at` actually changes.
- Each timer tick reduces the displayed value by exactly one second, preventing the two-second API refresh from causing visible skips.
- Paused or missing schedules continue to show the existing status text.

## Verification

- Backend regression tests cover completed and failed recordings, configured interval bounds, and paused models.
- A focused JavaScript unit test covers deadline synchronization and one-second ticking.
- The full Python test suite and lint checks must remain clean.
