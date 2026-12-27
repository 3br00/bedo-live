# overlay-on is a dry-run branch

This branch exists to prove the live overlay path before it goes anywhere near a
real broadcast. It is never dispatched with push=true.

Two things on it that must not reach main:

- `overlay_on.txt` switches the overlay push on. Main has no such file, which is
  what makes main the kill switch.
- `show-v2.json` here has its `date` set to 2026-12-27 while its 300 items are the
  26 December parts. The pre-air gate refuses a manifest whose date is not today,
  so a dry run on an old manifest cannot reach the overlay step without this. The
  content is yesterday's on purpose: it is a master to burn the overlay onto, not
  a show to air.

The real dispatch for the night comes from main.
