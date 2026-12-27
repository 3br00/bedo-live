# overlay-on is a dry-run branch

**overlay-on must never be dispatched with push=true, by anyone, for any reason.**
It carries a manifest that says 27 December over 26 December parts, so if it ever
airs, yesterday's show goes out labelled as tonight's.

Burn after use. Once the dry run is green and tonight's manifest is on main, the
air branch is created fresh from main carrying nothing but overlay_on.txt, and
this branch is deleted or left untouched and never dispatched again.

Two things on this branch must not reach main:

- `overlay_on.txt` switches the overlay push on. Main has no such file, which is
  what makes main the kill switch.
- `show-v2.json` here has its `date` set to 2026-12-27 while its 300 items are the
  26 December parts. The pre-air gate refuses a manifest whose date is not today,
  so a dry run on an old manifest cannot reach the overlay step without this. The
  content is yesterday's on purpose: it is a master to burn the overlay onto, not
  a show to air.

The real dispatch for the night comes from main.
