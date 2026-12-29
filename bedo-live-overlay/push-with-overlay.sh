#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# push-with-overlay.sh
#
# Drop-in replacement for the "Push (reconnects until 20:10 Cairo...)" step of
# .github/workflows/daily-show.yml. Same reconnect behaviour, same Cairo
# deadline, plus the live overlay (viewer chat + subscriber counter) burned in.
#
# In the workflow step, replace the inline `run: |` body with:
#
#   - name: Push (reconnects until 20:10 Cairo, then fails loudly)
#     env:
#       STREAM_KEY: ${{ secrets.STREAM_KEY }}
#       SECONDS_TO_PUSH: ${{ github.event.inputs.seconds || '7200' }}
#       DO_PUSH: ${{ github.event.inputs.push || 'true' }}
#     run: bash overlay/push-with-overlay.sh
#
# and add, before it, one step that puts this directory on the runner:
#
#   - name: Install the overlay component
#     run: |
#       sudo apt-get install -y -qq python3-pip fonts-dejavu-core
#       python3 -m pip install -q --break-system-packages pillow
#
# Nothing else in the workflow changes. The overlay needs no credentials.
# ---------------------------------------------------------------------------
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

MASTER="${MASTER:-master.mp4}"
SECONDS_TO_PUSH="${SECONDS_TO_PUSH:-7200}"
DO_PUSH="${DO_PUSH:-true}"
STREAM_KEY="${STREAM_KEY:-}"
OVERLAY="${OVERLAY:-1}"                 # 0 = original behaviour, -c copy, no overlay
CHANNEL="${CHANNEL:-@3brrhman}"
PIPE="${PIPE:-/tmp/overlay.pipe}"
BITRATE="${BITRATE:-6000k}"
TARGET="${TARGET:-1080}"                # 1080 or 720
PRESET="${PRESET:-veryfast}"            # veryfast | ultrafast
MIN_SPEED="${MIN_SPEED:-1.2}"           # below this the script downgrades itself

if [ "$DO_PUSH" != "false" ] && [ -z "$STREAM_KEY" ]; then
  echo "::error::STREAM_KEY secret is empty - nothing was sent to YouTube"; exit 1
fi
OUT="rtmps://a.rtmp.youtube.com/live2/${STREAM_KEY}"
[ "$DO_PUSH" = "false" ] && OUT="/tmp/show-test.flv"

WANT="${SECONDS_TO_PUSH:-7200}"

# --- refuse a mis-stamped master, before anything is started -------------- #
# The container can declare 30 fps and step something else: on 28 Dec a master
# stepped 0.017067 s per frame while claiming 30/1, which would have played the
# night at double speed and run out of picture. The step is measured from the
# packets, never from the declared rate, and there is deliberately no bypass
# flag: a different rate is a change to this guard with a reason, not a switch
# flipped at midnight.
PTS_STEP=$(ffprobe -v error -select_streams v:0 -show_entries packet=pts_time -of csv=p=0 -read_intervals "%+#60" "$MASTER" 2>/dev/null | sort -n | awk 'NF{ if (p != "") { d = $1 - p; if (d > 0) print d } p = $1 }' | sort -n | awk '{a[NR]=$1} END{ if (NR) printf "%.6f", a[int((NR+1)/2)] }')
DECLARED=$(ffprobe -v error -select_streams v:0 -show_entries stream=r_frame_rate -of csv=p=0 "$MASTER" 2>/dev/null | head -1)
FRAMES=$(ffprobe -v error -select_streams v:0 -show_entries stream=nb_frames -of csv=p=0 "$MASTER" 2>/dev/null | tr -dc '0-9')
DUR=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$MASTER" 2>/dev/null | cut -d. -f1)
BYTES=$(stat -c%s "$MASTER" 2>/dev/null)
NA=$(ffprobe -v error -select_streams a -show_entries stream=index -of csv=p=0 "$MASTER" 2>/dev/null | wc -l)
PTS_OK=$(awk -v s="${PTS_STEP:-0}" 'BEGIN{ print (s >= 0.0330 && s <= 0.03367) ? 1 : 0 }')
DRIFT_OK=$(awk -v f="${FRAMES:-0}" -v s="${PTS_STEP:-0}" -v d="${DUR:-0}" 'BEGIN{ if (f>0 && s>0) { x = f*s - d; if (x<0) x=-x; print (x <= 1.0) ? 1 : 0 } else print 0 }')
echo "master PTS check: step ${PTS_STEP:-unmeasured}s over up to 60 packets, declared ${DECLARED:-unknown}, ${FRAMES:-0} frames against ${DUR:-0}s, ${BYTES:-0} bytes, audio streams ${NA}"
if [ "${PTS_OK:-0}" != "1" ] || [ "${DRIFT_OK:-0}" != "1" ] || [ "${NA:-0}" -lt 1 ]; then
  FPS=$(awk -v s="${PTS_STEP:-0}" 'BEGIN{ if (s>0) printf "%.1f", 1/s; else printf "unmeasured" }')
  if [ "${PTS_OK:-0}" != "1" ]; then
    WHY="PTS step is ${PTS_STEP:-unmeasured}s (${FPS} fps), not 1/30 (0.033333s)"
  elif [ "${DRIFT_OK:-0}" != "1" ]; then
    WHY="${FRAMES:-0} frames at ${PTS_STEP:-0}s do not add up to the ${DUR:-0}s it claims"
  else
    WHY="it has no audio stream"
  fi
  echo "::error::master refused: ${WHY}. step=${PTS_STEP:-unmeasured}s frames=${FRAMES:-0} duration=${DUR:-0}s declared=${DECLARED:-unknown} bytes=${BYTES:-0} audio=${NA:-0}. Nothing was pushed and the stream was not started."
  echo "master refused: ${WHY}"
  echo "  measured PTS step  ${PTS_STEP:-unmeasured}s (${FPS} fps), median over up to 60 packets"
  echo "  frames             ${FRAMES:-0}"
  echo "  claimed duration   ${DUR:-0}s"
  echo "  declared rate      ${DECLARED:-unknown}"
  echo "  file size          ${BYTES:-0} bytes"
  echo "  audio streams      ${NA:-0}"
  echo "to fix: remux to 30 fps CFR with a fixed timescale, then dispatch again."
  echo "  guaranteed:  ffmpeg -i IN.mp4 -r 30 -fps_mode cfr -c:v libx264 -preset veryfast -crf 18 -c:a copy OUT.mp4"
  echo "  only if the frames are already right and the timestamps are not:"
  echo "               ffmpeg -i IN.mp4 -c copy -video_track_timescale 90000 -fps_mode cfr OUT.mp4"
  exit 1
fi

# --- the closing card at the end of the master ----------------------------
# The overlay drops its chat panel here. On 27 Dec the translucent panel sat
# over the end card's date line and dimmed the one line that tells a viewer
# when to come back, and the chat is empty at that point anyway. Measured from
# the aired replay: the card runs from about 6896 s to the end of a 7200 s
# master, so 321 s.
END_CARD_SECONDS="${END_CARD_SECONDS:-321}"
HIDE_CHAT_AT=$(awk -v w="$WANT" -v e="$END_CARD_SECONDS" 'BEGIN{printf "%.0f", (w>e ? w-e : 0)}')
echo "chat panel hides at ${HIDE_CHAT_AT}s (end card ${END_CARD_SECONDS}s of a ${WANT}s master)"

# --- geometry: the overlay region is 560x830 on a 1080p frame --------------
set_geometry() {
  if [ "$TARGET" = "720" ]; then
    BW=1280; BH=720; OV_W=373; OV_H=553; OV_X=20; OV_Y=40
  else
    BW=1920; BH=1080; OV_W=560; OV_H=830; OV_X=20; OV_Y=60
  fi
  GRAPH="[0:v]scale=${BW}:${BH}:force_original_aspect_ratio=decrease,pad=${BW}:${BH}:(ow-iw)/2:(oh-ih)/2,setsar=1[base];[1:v]scale=${OV_W}:${OV_H}[ov];[base][ov]overlay=${OV_X}:${OV_Y}[v]"
  GRAPH_PRE="[0:v]scale=${BW}:${BH}:force_original_aspect_ratio=decrease,pad=${BW}:${BH}:(ow-iw)/2:(oh-ih)/2,setsar=1[base];[1:v]scale=${OV_W}:${OV_H}[ov];[base][ov]overlay=${OV_X}:${OV_Y}[v]"
}
set_geometry

# --- preflight: measure real encode speed, downgrade on its own ------------
# The overlay forces a re-encode, so the push is no longer `-c copy`. Measure
# the actual graph with a synthetic overlay (no pipe needed) and step down
# preset, then resolution, if the runner cannot hold 1.0x with headroom.
measure() {
  ffmpeg -hide_banner -nostdin -loglevel info -stats -i "$MASTER" \
    -f lavfi -i "color=c=black@0.0:s=560x830:r=10,format=rgba" \
    -filter_complex "$GRAPH_PRE" -map "[v]" \
    -c:v libx264 -preset "$PRESET" -b:v "$BITRATE" -maxrate "$BITRATE" \
    -bufsize "$(echo "$BITRATE" | sed 's/k//' | awk '{print $1*2}')k" -g 60 -pix_fmt yuv420p \
    -t 20 -f null - 2>&1 | tr '\r' '\n' | grep -o 'speed=[0-9.]*x' | tail -1 | tr -d 'speed=x'
}

SPEED=0
if [ "$OVERLAY" = "1" ]; then
SPEED="$(measure)"; SPEED="${SPEED:-0}"
echo "preflight: ${TARGET}p preset=${PRESET} speed=${SPEED}x (need >= ${MIN_SPEED}x)"
if awk -v s="$SPEED" -v m="$MIN_SPEED" 'BEGIN{exit !(s<m)}'; then
  PRESET=ultrafast
  SPEED="$(measure)"; SPEED="${SPEED:-0}"
  echo "::warning::too slow - dropped to preset=ultrafast, speed=${SPEED}x"
  if awk -v s="$SPEED" -v m="$MIN_SPEED" 'BEGIN{exit !(s<m)}'; then
    TARGET=720; set_geometry
    SPEED="$(measure)"; SPEED="${SPEED:-0}"
    echo "::warning::still slow - dropped to 720p ultrafast, speed=${SPEED}x"
  fi
fi
echo "preflight done: ${TARGET}p preset=${PRESET} speed=${SPEED}x"
else
  echo "overlay disabled - preflight skipped"
fi

# --- the overlay's own log has to reach the job log -------------------------
# The writer's stderr goes to /tmp/overlay.log on the runner and nothing ever
# uploaded it: on 28 Dec the chat never connected, the panel said so all night,
# and the reason could not be read from outside because it existed only on that
# box. Every event that decides whether the chat works is echoed here as it
# happens; polls are counted in the summary rather than printed, they are one
# every two seconds and would bury the log.
overlay_summary() {
  [ -f /tmp/overlay.log ] || return 0
  echo "--- overlay log: $(wc -l < /tmp/overlay.log 2>/dev/null) lines on the runner"
  for ev in resolve_none resolved chat_open chat_error poll; do
    n=$(grep -c "\"event\": \"$ev\"" /tmp/overlay.log 2>/dev/null)
    echo "overlay events: $ev = ${n:-0}"
  done
  echo "--- overlay chat errors (first 5)"
  grep '"event": "chat_error"' /tmp/overlay.log 2>/dev/null | head -5
  echo "--- overlay resolved (first 3)"
  grep '"event": "resolved"' /tmp/overlay.log 2>/dev/null | head -3
  echo "--- overlay last 5 lines"
  tail -5 /tmp/overlay.log 2>/dev/null
}

# --- overlay writer, restarted if it ever exits ---------------------------
start_overlay() {
  ( while :; do
      python3 "$HERE/live_overlay.py" --pipe "$PIPE" --channel "$CHANNEL" --fps 10 \
                --hide-chat-after "$HIDE_CHAT_AT"
      echo "overlay exited rc=$? - restarting in 2s"
      sleep 2
    done ) >> /tmp/overlay.log 2>&1 &
  OV_LOOP=$!
  # mirror the writer's own events into this log as they happen
  ( tail -n +1 -F /tmp/overlay.log 2>/dev/null \
      | grep --line-buffered -E '"event": "(resolve_none|resolved|chat_open|chat_error)"' \
      | while IFS= read -r l; do echo "overlay: ${l}"; done ) &
  OV_REPORT=$!
  trap 'overlay_summary; kill "$OV_LOOP" "$OV_REPORT" 2>/dev/null; pkill -P "$OV_LOOP" 2>/dev/null' EXIT
  for _ in $(seq 1 40); do [ -p "$PIPE" ] && break; sleep 0.5; done
  if [ -p "$PIPE" ]; then echo "overlay pipe ready: $PIPE"; else echo "::warning::overlay pipe missing - pushing without overlay"; OVERLAY=0; fi
}

if [ "$OVERLAY" = "1" ]; then
  start_overlay
  INPUTS=(-re -stream_loop -1 -i "$MASTER"
          -f rawvideo -pix_fmt rgba -s 560x830 -r 10 -thread_queue_size 512 -i "$PIPE")
  VIDEO=(-filter_complex "$GRAPH" -map "[v]" -map 0:a
         -c:v libx264 -preset "$PRESET" -b:v "$BITRATE" -maxrate "$BITRATE"
         -bufsize "$(echo "$BITRATE" | sed 's/k//' | awk '{print $1*2}')k"
         -g 60 -pix_fmt yuv420p -c:a copy)
else
  echo "overlay disabled - pushing the master untouched (-c copy)"
  INPUTS=(-re -stream_loop -1 -i "$MASTER")
  VIDEO=(-c copy)
fi

  # Dry runs only: publish the master's contact sheets before the long encode,
  # so the left and right thirds of the bulletin and of the film can be measured
  # as soon as the master exists instead of after the whole push.
  if [ "$DO_PUSH" = "false" ]; then
    mkdir -p proof
    {
      echo "run ${GITHUB_RUN_ID:-local}"
      echo "want ${WANT}s target ${TARGET}p preset ${PRESET} preflight_speed ${SPEED}x"
      echo "master $(ffprobe -v error -show_entries format=duration -of csv=p=0 master.mp4 2>/dev/null)"
    } > proof/report.txt 2>/dev/null || true
    sheet() {
      ffmpeg -hide_banner -nostdin -loglevel error -ss "$2" -t "$3" -skip_frame nokey -i master.mp4 -vsync 0 -vf "crop=$1,scale=62:108,tile=20x15:padding=0:margin=0" -frames:v 1 -q:v 4 "$4" || true
    }
    sheet 620:1080:0:0    0    5957 proof/sheet_left_bulletin.jpg
    sheet 620:1080:1300:0 0    5957 proof/sheet_right_bulletin.jpg
    sheet 620:1080:0:0    5957 589  proof/sheet_left_film.jpg
    sheet 620:1080:1300:0 5957 589  proof/sheet_right_film.jpg
    python3 - <<'PY' | tee -a proof/report.txt
import subprocess
def frames(ss,t,crop,extra):
    vf='crop=%s,scale=155:270,format=gray'%crop
    if extra: vf=extra+','+vf
    p=subprocess.run(['ffmpeg','-hide_banner','-nostdin','-loglevel','error','-ss',ss,'-t',t,
        '-skip_frame','nokey','-i','master.mp4','-vsync','0','-vf',vf,'-f','rawvideo','-'],capture_output=True)
    d=p.stdout; n=155*270
    return [d[i:i+n] for i in range(0,len(d)-n+1,n)]
def bright(buf):
    tot=0; hit=0
    for y in range(50,222):
        base=y*155; row=buf[base:base+155]
        tot+=155
        for v in row:
            if v>70: hit+=1
    return hit/max(tot,1)
for name,crop,ss,t,extra,step in [
    ('left_bulletin','620:1080:0:0','0','5957','fps=1/10',10),
    ('right_bulletin','620:1080:1300:0','0','5957','fps=1/10',10),
    ('left_film','620:1080:0:0','5957','589','',2),
    ('right_film','620:1080:1300:0','5957','589','',2)]:
    fr=frames(ss,t,crop,extra)
    fl=[1 if bright(b)>0.02 else 0 for b in fr]
    best=cur=0
    for f in fl:
        cur=cur+1 if f else 0
        best=max(best,cur)
    print('REGION %s frames=%d flagged=%d pct=%.1f longest=%ds'%(name,len(fr),sum(fl),100*sum(fl)/max(len(fr),1),best*step))
PY
    ls -l proof >> proof/report.txt 2>&1 || true
    if git rev-parse --git-dir >/dev/null 2>&1; then
      git config user.email runner@localhost
      git config user.name runner
      git add -f proof >/dev/null 2>&1 || true
      git commit -q -m "dry-run proof: contact sheets of the master (run ${GITHUB_RUN_ID:-local})" >/dev/null 2>&1 || true
      if git push -q origin HEAD:refs/heads/proof-artifacts >/dev/null 2>&1; then
        echo "contact sheets pushed to the proof-artifacts branch"
      else
        echo "::warning::could not push the proof branch"
      fi
    fi
  fi

# Reconnects are allowed until this push's own end plus a quarter of an hour.
# It used to be a fixed 20:10 Cairo, which was fine for a two-hour show and is a
# show-killer for a four-hour one: nothing could be recovered after ten minutes
# in. Relative to WANT, a long show gets the same protection a short one had.
# --- start at the master's origin, or do not start at all ------------------ #
# The only clock on screen is burned into the parts by the renderer, and it
# reads the programme's own timeline. Nothing in the push or the overlay draws
# a clock. So the single thing that keeps the picture's clock and the wall
# clock together is that the push begins at the wall time of the master's first
# frame - show-meta.json's "origin", HH:MM:SS Cairo, written by the binder.
# It is read, never guessed, and never derived from a frame count: on 28 Dec the
# push started at 23:53 and the whole show aired at the wrong hour with nothing
# announcing it. A run that cannot establish origin stops here, before any
# packet is sent.
ORIGIN_ENFORCE="${ORIGIN_ENFORCE:-0}"
if [ "$DO_PUSH" = "true" ] || [ "$ORIGIN_ENFORCE" = "1" ]; then
  SHOW_META="${SHOW_META:-show-meta.json}"
  ORIGIN=$(python3 - "$SHOW_META" <<'PYORIGIN'
import json, re, sys
path = sys.argv[1]
try:
    with open(path, encoding="utf-8") as f:
        meta = json.load(f)
except Exception as e:
    sys.stderr.write("show-meta unreadable at %s: %s\n" % (path, e))
    sys.exit(1)
origin = str(meta.get("origin", "")).strip()
if not re.match(r"^([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]$", origin):
    sys.stderr.write("show-meta origin is %r, not HH:MM:SS Cairo\n" % origin)
    sys.exit(1)
print(origin)
PYORIGIN
  ) || { echo "::error::no usable origin in ${SHOW_META} - refusing to push at an unverified instant"; exit 1; }

  ORIGIN_DAY="${ORIGIN_DAY:-$(TZ=Africa/Cairo date +%Y-%m-%d)}"
  ORIGIN_EPOCH=$(TZ=Africa/Cairo date -d "${ORIGIN_DAY} ${ORIGIN}" +%s 2>/dev/null) || {
    echo "::error::could not turn origin ${ORIGIN} on ${ORIGIN_DAY} into a time"; exit 1; }
  WAIT=$(( ORIGIN_EPOCH - $(date +%s) ))
  # A dry run cannot wait hours for a 19:55 origin, so it can ask for the
  # verdict instead: parse the real file, say what the gate would do, exit 0.
  if [ "${ORIGIN_CHECK:-0}" = "1" ]; then
    if [ "$WAIT" -lt -60 ]; then VERDICT="refuse, origin was ${WAIT#-}s ago";
    elif [ "$WAIT" -gt 0 ]; then VERDICT="wait ${WAIT}s then start";
    else VERDICT="start now, ${WAIT#-}s inside the 60s window"; fi
    echo "ORIGIN_CHECK origin=${ORIGIN} day=${ORIGIN_DAY} epoch=${ORIGIN_EPOCH} now=$(date +%s) wait=${WAIT}s verdict=${VERDICT}"
    exit 0
  fi
  if [ "$WAIT" -lt -60 ]; then
    echo "::error::origin ${ORIGIN} Cairo was ${WAIT#-}s ago - the push cannot start on the master's clock any more"
    exit 1
  fi
  if [ "$WAIT" -gt 0 ]; then
    echo "origin ${ORIGIN} Cairo on ${ORIGIN_DAY}: waiting ${WAIT}s before the first packet"
    sleep "$WAIT"
  else
    echo "origin ${ORIGIN} Cairo on ${ORIGIN_DAY}: ${WAIT#-}s inside the 60s window, starting now"
  fi
  echo "ORIGIN_EPOCH=${ORIGIN_EPOCH}"
fi

DEADLINE=$(( $(date +%s) + WANT + 900 ))

attempt=0
while :; do
  attempt=$((attempt+1))
  START=$(date +%s)
  timeout $((WANT + 200)) ffmpeg -hide_banner -nostdin -loglevel info -stats \
    "${INPUTS[@]}" "${VIDEO[@]}" -t "$WANT" -f flv "$OUT" > /tmp/push.log 2>&1 &
  ENC=$!
  RC=0

  # Did the picture actually leave? ffmpeg writes its first "frame=" stats line
  # only once it has encoded and handed a frame to the output. Measured from
  # origin, not from the top of this loop, because the wait above is allowed to
  # overshoot by a little and the show's clock is what matters.
  if { [ "$DO_PUSH" = "true" ] || [ "$ORIGIN_ENFORCE" = "1" ]; } && [ "$attempt" -eq 1 ]; then
    SENT=""
    for _ in $(seq 1 60); do
      if grep -q 'frame=' /tmp/push.log 2>/dev/null; then SENT=$(date +%s); break; fi
      kill -0 "$ENC" 2>/dev/null || break
      sleep 1
    done
    if [ -z "$SENT" ]; then
      echo "::error::no frame left the encoder within 60s of the push start (origin ${ORIGIN:-unknown})"
      echo "--- first 20 lines of the encoder log"
      head -20 /tmp/push.log || true
      kill "$ENC" 2>/dev/null || true
      wait "$ENC" 2>/dev/null || true
      exit 1
    fi
    SKEW=$(( SENT - ORIGIN_EPOCH ))
    echo "first frame sent ${SKEW}s from origin ${ORIGIN} Cairo (limit +-60s)"
    if [ "$SKEW" -gt 60 ] || [ "$SKEW" -lt -60 ]; then
      echo "::error::the push began ${SKEW}s from origin ${ORIGIN} - the burned clock would be ${SKEW}s wrong for the whole show"
      kill "$ENC" 2>/dev/null || true
      wait "$ENC" 2>/dev/null || true
      exit 1
    fi
  fi

  wait "$ENC" || RC=$?
  RAN=$(( $(date +%s) - START ))
  echo "attempt $attempt: encoder exited rc=$RC after ${RAN}s"

  # Dry runs only: prove what was actually burned by pulling two frames out of
  # the file the encoder just wrote, and printing them in the log as base64.
  # Never runs on the live push (DO_PUSH is true there).
  if [ "$DO_PUSH" = "false" ] && [ -s "$OUT" ]; then
    echo "--- burned output proof (dry run only)"
    DUR=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$OUT" 2>/dev/null | cut -d. -f1)
    echo "burned file: $(stat -c%s "$OUT") bytes, duration ${DUR:-unknown}s, target ${WANT}s"
    T=90
    if [ -n "${DUR:-}" ] && [ "$DUR" -lt 120 ]; then T=5; fi
    echo "extracting a frame at ${T}s"
    ffmpeg -hide_banner -nostdin -loglevel error -ss "$T" -i "$OUT" -frames:v 1 -vf scale=1280:720 -q:v 6 /tmp/frame_full.jpg || true
    ffmpeg -hide_banner -nostdin -loglevel error -ss "$T" -i "$OUT" -frames:v 1 -vf "crop=${OV_W}:${OV_H}:${OV_X}:${OV_Y}" -q:v 6 /tmp/frame_ov.jpg || true
    for f in /tmp/frame_full.jpg /tmp/frame_ov.jpg; do
      if [ -s "$f" ]; then
        echo "=== begin $(basename "$f") $(stat -c%s "$f") bytes"
        base64 -w 0 "$f"
        echo
        echo "=== end $(basename "$f")"
      else
        echo "=== $f was not produced"
      fi
    done
  # Dry runs only: publish the proof so it can be read from outside the run.
  # Frames of the burned output, contact sheets of the master's left and right
  # thirds (bulletin and film separately), and the numbers that describe them.
  # Pushed to the proof-artifacts branch so main is never touched.
  if [ "$DO_PUSH" = "false" ]; then
    mkdir -p proof
    cp -f /tmp/frame_full.jpg proof/ 2>/dev/null || true
    cp -f /tmp/frame_ov.jpg proof/ 2>/dev/null || true
    {
      echo "run ${GITHUB_RUN_ID:-local}"
      echo "want ${WANT}s target ${TARGET}p preset ${PRESET} preflight_speed ${SPEED}x"
      echo "master $(ffprobe -v error -show_entries format=duration -of csv=p=0 master.mp4 2>/dev/null)"
      echo "burned $(ffprobe -v error -show_entries format=duration -of csv=p=0 "$OUT" 2>/dev/null)"
    } > proof/report.txt 2>/dev/null || true
    sheet() {
      ffmpeg -hide_banner -nostdin -loglevel error -ss "$2" -t "$3" -skip_frame nokey -i master.mp4 -vsync 0 -vf "crop=$1,scale=62:108,tile=20x15:padding=0:margin=0" -frames:v 1 -q:v 4 "$4" || true
    }
    sheet 620:1080:0:0    0    5957 proof/sheet_left_bulletin.jpg
    sheet 620:1080:1300:0 0    5957 proof/sheet_right_bulletin.jpg
    sheet 620:1080:0:0    5957 589  proof/sheet_left_film.jpg
    sheet 620:1080:1300:0 5957 589  proof/sheet_right_film.jpg
    ls -l proof >> proof/report.txt 2>&1 || true
    if git rev-parse --git-dir >/dev/null 2>&1; then
      git config user.email runner@localhost
      git config user.name runner
      git add -f proof >/dev/null 2>&1 || true
      git commit -q -m "dry-run proof: frames, contact sheets, numbers (run ${GITHUB_RUN_ID:-local})" >/dev/null 2>&1 || true
      if git push -q origin HEAD:refs/heads/proof-artifacts >/dev/null 2>&1; then
        echo "proof pushed to the proof-artifacts branch"
      else
        echo "::warning::could not push the proof branch; the frames are only in this log"
      fi
    fi
  fi
  fi
  if [ "$RC" -eq 0 ] && [ "$RAN" -ge $((WANT - 60)) ]; then
    echo "held the full ${RAN}s"; exit 0
  fi
  if [ "$RAN" -ge 120 ]; then
    echo "::warning::the push ran ${RAN}s then stopped (rc=$RC); reconnecting"
  else
    echo "::warning::the connection did not hold (rc=$RC after ${RAN}s)"
  fi
  if [ "$(date +%s)" -ge "$DEADLINE" ]; then
    echo "::error::could not hold the connection within ${WANT}s of the push start after $attempt attempts"
    echo "--- last encoder output"; tail -40 /tmp/push.log || true
    echo "--- overlay log"; tail -30 /tmp/overlay.log || true
    exit 1
  fi
  sleep 20
done
