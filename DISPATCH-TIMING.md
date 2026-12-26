# Dispatch timing for the nightly show

Everything the `show` job does shares one clock: `timeout-minutes` in
`.github/workflows/3-daily-show-v2.yml`. That covers the build, the assembly,
the measure, keep-the-file, the pre-air gate, the wait for 19:58:40 Cairo, the
two-hour push and the archive verify.

Current budget: 360 minutes. GitHub caps a job on `ubuntu-latest` at 6 hours, so
a larger number in the file would be silently capped there.

## The rule: dispatch at 17:00 Cairo with wait_for_start=true

- build (288 items, one second between each): 13-14 min
- assemble + measure + keep + pre-air gate: about 2 min
- wait for 19:58:40 Cairo: about 2h44m
- push: 120 min
- verify: about 1 min

That is about 299 minutes against a 360-minute budget, an hour of margin. At
16:30 it is 329 minutes with half an hour, which works but is tighter than it
needs to be.

Never dispatch before 16:30. The earliest the arithmetic allows is about 16:02.
At 15:00 the job dies around 21:00 with the push half done; at 13:50 it dies
inside the wait step with nothing on air.

## Why the wait matters more than the clock risk

The master is built so its opening runs from 19:58:40 to 20:00:00 and the
on-screen clock starts at 20:00:00 exactly. That is why the wait step targets
19:58:40 rather than the hour. A no-wait dispatch at 19:40 puts the push on air
about 19:54, and for the whole two hours the clock in the corner reads four and a
half minutes ahead of the viewer's phone. On a programme whose look is a live
news clock, that is a visible defect every night.

## The fallback, only when the main route fails

If the build dies or anything else goes wrong before 19:58, dispatch again at
about 19:40 with `wait_for_start=false`. The wait step is skipped entirely, the
build lands about 19:54 and auto-start takes the broadcast live then. Accept the
roughly four and a half minutes of clock drift, because the alternative is no
show.

## What a job kill looks like

The job ends with `The job has exceeded the maximum execution time of ...`, the
push step shows conclusion `cancelled`, and because auto-stop is off the
broadcast stays live on a frozen frame until someone presses End Stream. The
"Verify the saved stream is public" step has `if: always()`, so it still runs and
reports success - it is not evidence the push finished.

Measured 25 Dec 2026: a 13:50 dispatch with `wait_for_start=true` spent 4h08m in
the wait step, was killed at 20:51 with 52 minutes of the push done, and left a
52-minute archive of a 120-minute programme. The same manifest and segments,
re-dispatched at 21:39 with `wait_for_start=false`, pushed the full 7200 s and
archived 1:59:56.
