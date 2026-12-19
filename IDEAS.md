# Feature ideas

These are ideas for possible later work, not current behavior.

## Optional idle monologue

Let the robot make an occasional short, playful remark during a cleaning job
when it has been quiet for a while. Possible sources:

- AI-generated thoughts grounded in events observed during the current job.
- Randomly selected, user-provided audio clips, such as a short whistle or
  melody.

Configuration should include an enable switch, minimum quiet interval, and a
maximum number of monologues per cleaning job. Keep it quiet by default, avoid
interrupting status announcements or active robot speech, and stop scheduling
them when the job ends. Any event-based “memory” should use only information
the server actually observed and retained for that job.

## Home Assistant state context

Optionally make an allowlist of Home Assistant entity states available as
context for AI-generated robot announcements. Home Assistant automations would
continue to decide when to call the server; the server would only enrich the
announcement context. If unavailable, robot announcements should continue
without the extra context.
