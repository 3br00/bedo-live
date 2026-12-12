#!/usr/bin/env bash
# Assemble the cards bulletin from its byte parts, in the order bulletin_urls.txt lists them.
# Byte-exact: the md5 below is the file that was verified on the build machine.
set -uo pipefail

WANT_MD5="66817439c8122fdc933025730a5fb6fd"
WANT_SIZE=627134377

mkdir -p parts
: > partlist.txt
i=0
while IFS= read -r url; do
  url=$(printf '%s' "$url" | tr -d '\r' | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')
  [ -z "$url" ] && continue
  i=$((i+1))
  n=$(printf "%02d" "$i")
  out="parts/p${n}"
  id=$(printf '%s' "$url" | sed -n 's#.*[?&]id=\([^&]*\).*#\1#p')
  if [ -z "$id" ]; then id=$(printf '%s' "$url" | sed -n 's#.*/file/d/\([^/]*\)/.*#\1#p'); fi
  if [ -z "$id" ]; then echo "::error::part ${n}: no drive id in the link"; exit 1; fi
  ok=0
  for form in "https://drive.usercontent.google.com/download?id=${id}&export=download&confirm=t" \
              "https://drive.google.com/uc?export=download&id=${id}"; do
    curl -sSL --fail --max-time 900 -o "$out" "$form" >/dev/null 2>&1 || true
    if [ -s "$out" ]; then ok=1; break; fi
  done
  if [ "$ok" -ne 1 ]; then
    python3 -m pip install -q gdown >/dev/null 2>&1 || true
    python3 -m gdown "https://drive.google.com/uc?id=${id}" -O "$out" >/dev/null 2>&1 || true
    if [ -s "$out" ]; then ok=1; fi
  fi
  if [ "$ok" -ne 1 ]; then echo "::error::part ${n} did not download"; exit 1; fi
  if head -c 200 "$out" | grep -qi '<!doctype html\|<html'; then
    echo "::error::part ${n} came back as an HTML page, not bytes"; exit 1
  fi
  echo "$out" >> partlist.txt
  echo "part ${n}: $(stat -c%s "$out") bytes"
done < bulletin_urls.txt

N=$(grep -c . partlist.txt || true)
N=${N:-0}
echo "parts: ${N}"
if [ "$N" -lt 27 ]; then echo "::error::only ${N} of 27 parts are listed - refusing to assemble a partial bulletin"; exit 1; fi

cat $(cat partlist.txt) > bulletin.mp4
SZ=$(stat -c%s bulletin.mp4 2>/dev/null || echo 0)
GOT=$(md5sum bulletin.mp4 | cut -d' ' -f1)
echo "assembled ${SZ} bytes, md5 ${GOT}"
if [ "$SZ" -ne "$WANT_SIZE" ]; then
  echo "::error::the assembled bulletin is ${SZ} bytes, expected ${WANT_SIZE} - refusing to stream it"; exit 1
fi
if [ "$GOT" != "$WANT_MD5" ]; then
  echo "::error::md5 ${GOT} is not ${WANT_MD5} - refusing to stream a file that is not the one built for this show"; exit 1
fi
D=$(ffprobe -v error -show_entries format=duration -of csv=p=0 bulletin.mp4 | cut -d. -f1)
echo "bulletin: ${D}s, ${SZ} bytes, md5 verified"
echo "--- loudness of the bulletin (EBU R128)"
ffmpeg -hide_banner -nostats -i bulletin.mp4 -map 0:a:0 -af ebur128=peak=true -f null - 2>&1 | grep -E "^ *I:|^ *Peak:" | tail -4 || true
echo "BULLETIN_DUR=${D}" >> "${GITHUB_ENV:-/dev/null}"
echo "BULLETIN_PARTS=${N}" >> "${GITHUB_ENV:-/dev/null}"
