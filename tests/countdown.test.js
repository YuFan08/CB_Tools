const test = require("node:test");
const assert = require("node:assert/strict");
const { CountdownClock } = require("../src/cb_tools/services/web_static/countdown.js");

test("unchanged API refresh does not skip the local countdown", () => {
  const clock = new CountdownClock();
  const deadline = "2026-07-12T00:10:00.000Z";

  clock.sync(deadline, false, Date.parse("2026-07-12T00:00:00.000Z"));
  assert.equal(clock.remaining, 600);
  clock.tick();
  assert.equal(clock.remaining, 599);

  clock.sync(deadline, false, Date.parse("2026-07-12T00:00:02.000Z"));
  assert.equal(clock.remaining, 599);
  clock.tick();
  assert.equal(clock.remaining, 598);
});

test("changed deadline resynchronizes and pause clears the countdown", () => {
  const clock = new CountdownClock();
  clock.sync("2026-07-12T00:01:00.000Z", false, Date.parse("2026-07-12T00:00:00.000Z"));
  assert.equal(clock.remaining, 60);

  clock.sync("2026-07-12T00:02:00.000Z", false, Date.parse("2026-07-12T00:00:00.000Z"));
  assert.equal(clock.remaining, 120);

  clock.sync(null, true, Date.parse("2026-07-12T00:00:00.000Z"));
  assert.equal(clock.remaining, null);
});
