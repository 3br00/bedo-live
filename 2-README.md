# bedo-live

Pushes the 20:00 Africa/Cairo show to YouTube: the bulletin, then the film, 7200 seconds.
The workflow is `.github/workflows/daily-show.yml`.

## How the show is started

The `schedule:` cron is **not** the trigger. It is a bonus: if it happens to fire on time, fine,
but nothing depends on it. Between 11 and 13 December 2026 the scheduled runs arrived 13 to 15
hours late, and on 13 December no run was created at all. Do not assume the schedule works.

The real trigger is a daily check at **18:30 Africa/Cairo**:

1. Look for a `daily-show` run created today.
2. If there is none, dispatch by hand with:
   - `push` = `true`
   - `wait_for_start` = `true`
   - `broadcast_id` = that night's YouTube broadcast id
   - everything else as usual: pack links in `bulletin_urls.txt`, the secrets, `seconds` = 7200.
3. If a run already exists today, do nothing.

The build takes about two hours and then waits inside `Wait for 19:59:00 Africa/Cairo`, so the
dispatch has to happen by about 18:30, not later.

## wait_for_start

`wait_for_start` defaults to **true**. A manual dispatch with no inputs still stops at the clock
gate: the gate step runs on `schedule` or when `wait_for_start` is true, and nothing reaches
YouTube before it. Pass `wait_for_start=false` only when you want a build to finish early
without airing.

## Dry run

Dispatch with no inputs at all. `push` is false by default, so the job builds and plays the whole
master to a local FLV and never touches YouTube. The run is named `daily-show dry run`.

## One run at a time

The workflow has `concurrency: daily-show` with `cancel-in-progress: false`, so a stray run
blocks the next one. Cancel any leftover dry run before the evening dispatch.
