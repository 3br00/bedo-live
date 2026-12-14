# bedo-live

Pushes the 20:00 Africa/Cairo show to YouTube: the bulletin, then the film, 7200 seconds.
The workflow is `.github/workflows/daily-show.yml`.

## Naming the master (changed 14 December 2026)

A run must name its master. The mode step reads the inputs and stops if none of them names one:

| inputs | mode | what it builds |
| --- | --- | --- |
| `bulletin_mp4` and `bulletin_md5` | `bulletin_mp4` | tonight's bulletin: fetched, hashed, and checked against `bulletin_seconds` |
| `use_packs=1` | packs | the pack list: `url`, else `bulletin_urls.txt`, else `bulletin_url.txt`, else `BULLETIN_URL` |
| `use_finished=1` | finished | the finished master from the private manifest |

Nothing else runs. Before 14 December the mode step was pinned to `finished=true`, so every
dispatch fetched the previous night's master whatever the inputs said, and the `bulletin_mp4`
path could never run. A run that names no master now stops at the mode step with
`::error::no master named for this run` instead of falling back to a file sitting in the repo.

`bulletin_md5` is required with `bulletin_mp4`. A master without a hash is refused.

## How the show is started

The `schedule:` cron is **not** the trigger. It is a bonus: if it happens to fire on time, fine,
but nothing depends on it. Between 11 and 13 December 2026 the scheduled runs arrived 13 to 15
hours late, and on 13 December no run was created at all. Do not assume the schedule works.

The real trigger is a daily check at **18:30 Africa/Cairo**:

1. Look for a `daily-show` run created today.
2. If there is none, dispatch by hand with:
   - `bulletin_mp4` = tonight's finished bulletin link
   - `bulletin_md5` = its md5
   - `bulletin_seconds` = its duration in whole seconds
   - `push` = `true`
   - `wait_for_start` = `true`
   - `broadcast_id` = that night's YouTube broadcast id
   - `seconds` = 7200
3. If a run already exists today, do nothing.

The build takes about two hours and then waits inside `Wait for 19:59:00 Africa/Cairo`, so the
dispatch has to happen by about 18:30, not later.

## wait_for_start

`wait_for_start` defaults to **true**. A manual dispatch stops at the clock gate: the gate step
runs on `schedule` or when `wait_for_start` is true, and nothing reaches YouTube before it. Pass
`wait_for_start=false` only when you want a build to finish early without airing.

## Dry run

A dry run names a master too. Pass `bulletin_mp4` with `bulletin_md5` and `bulletin_seconds` and
leave `push` false, or pass `use_finished=1` to rehearse the finished path. A dispatch with no
inputs at all now stops at the mode step, on purpose. The run is named `daily-show dry run` when
`push` is not true.

## The pack list is not a fallback

`bulletin_urls.txt` holds 27 links. They are one file cut into 27 byte parts,
`2026-12-12-bulletin-cards.mp4.part00` to `.part26`, 627,134,377 bytes in all, uploaded on
12 December at 07:54. That is the 12 December cards bulletin, not tonight's news. It is reachable
only with `use_packs=1`, and it must never be reached by accident.

## One run at a time

The workflow has `concurrency: daily-show` with `cancel-in-progress: false`, so a stray run
blocks the next one. Cancel any leftover dry run before the evening dispatch.
