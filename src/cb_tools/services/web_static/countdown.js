(function (root, factory) {
  const exports = factory();
  if (typeof module === "object" && module.exports) module.exports = exports;
  if (root) root.CountdownClock = exports.CountdownClock;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  class CountdownClock {
    constructor() {
      this.deadline = null;
      this.remaining = null;
    }

    sync(nextCheckAt, paused, nowMs = Date.now()) {
      const deadline = !paused && nextCheckAt ? nextCheckAt : null;
      if (deadline === this.deadline) return;
      this.deadline = deadline;
      this.remaining = deadline
        ? Math.max(0, Math.ceil((new Date(deadline).getTime() - nowMs) / 1000))
        : null;
    }

    tick() {
      if (this.remaining !== null) this.remaining = Math.max(0, this.remaining - 1);
      return this.remaining;
    }
  }

  return { CountdownClock };
});
