#!/usr/bin/env python3
"""Create tonight's YouTube live broadcast, bind it to the persistent stream, or delete a test one.

Why this exists: the workflow never created a broadcast. It pushed to the reusable
stream key and YouTube created the broadcast on ingest, inheriting the previous
night's title, description and privacy. On 28 Dec that put a four-hour show on
air private, titled with a bulletin from the 14th, and it had to be fixed by hand
in Studio while it was already live.

Everything here is env-driven so no secret is ever written down:
  YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN   OAuth client
  STREAM_KEY                                          the stream key the push uses
  MODE            create | delete | neutralize | selftest | delstream | inspect | tonight | retitle
  NEUTRAL_SCHEDULED_START  far-future ISO8601 used by neutralize (default 2030-01-01T00:00:00+02:00)
  META            path to the night's meta json (see build_title/build_description)
  DESC_BASE       path to the standing description text
  SCHEDULED_START ISO8601 with offset, e.g. 2026-12-29T20:00:00+02:00
  TEST            1 to create a private throwaway instead of the night's broadcast
  BROADCAST_ID    required for delete

Exit codes: 0 ok, 1 anything failed (the run must stop before the push).
"""
import json
import os
import subprocess
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

API = "https://www.googleapis.com/youtube/v3/"
BRAND = "بيدو AI"
HOOK_MAX = 48


def env(name, required=True, default=""):
    v = os.environ.get(name, default)
    if required and not v:
        die("missing environment variable %s" % name)
    return v


def die(msg):
    print("::error::yt_broadcast: %s" % msg, flush=True)
    sys.exit(1)


def token():
    d = urllib.parse.urlencode({
        "client_id": env("YT_CLIENT_ID"),
        "client_secret": env("YT_CLIENT_SECRET"),
        "refresh_token": env("YT_REFRESH_TOKEN"),
        "grant_type": "refresh_token",
    }).encode()
    try:
        return json.loads(urllib.request.urlopen("https://oauth2.googleapis.com/token", data=d, timeout=30).read())["access_token"]
    except urllib.error.HTTPError as e:
        die("token refresh failed: %s %s" % (e.code, e.read().decode("utf-8", "replace")[:300]))
    except Exception as e:
        die("token refresh failed: %s" % e)


def call(tok, method, path, params=None, body=None):
    url = API + path
    if params:
        url = url + "?" + urllib.parse.urlencode(params)
    data = None
    headers = {"Authorization": "Bearer " + tok}
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        raw = urllib.request.urlopen(req, timeout=60).read()
        # DELETE answers 204 with an empty body; that is success, not a parse error
        if not raw.strip():
            return {}
        return json.loads(raw)
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:600]
        die("%s %s failed: %s %s" % (method, path, e.code, detail))
    except Exception as e:
        die("%s %s failed: %s" % (method, path, e))


def try_call(tok, method, path, params=None, body=None):
    """Like call() but returns (ok, payload_or_error_string) instead of dying."""
    url = API + path
    if params:
        url = url + "?" + urllib.parse.urlencode(params)
    data = None
    headers = {"Authorization": "Bearer " + tok}
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        raw = urllib.request.urlopen(req, timeout=60).read()
        return True, (json.loads(raw) if raw.strip() else {})
    except urllib.error.HTTPError as e:
        return False, "HTTP %s %s" % (e.code, e.read().decode("utf-8", "replace")[:400])
    except Exception as e:
        return False, str(e)


def readback(tok, bid, label):
    ok, b = try_call(tok, "GET", "liveBroadcasts", {"part": "id,snippet,contentDetails,status", "id": bid})
    if not ok:
        print("READBACK(%s) failed: %s" % (label, b), flush=True)
        return None
    it = (b.get("items") or [{}])[0]
    cd = it.get("contentDetails") or {}
    print("READBACK(%s) id=%s" % (label, it.get("id")), flush=True)
    print("READBACK(%s) title=%s" % (label, (it.get("snippet") or {}).get("title")), flush=True)
    print("READBACK(%s) privacy=%s" % (label, (it.get("status") or {}).get("privacyStatus")), flush=True)
    print("READBACK(%s) autoStart=%s" % (label, cd.get("enableAutoStart")), flush=True)
    print("READBACK(%s) boundStream=%s" % (label, cd.get("boundStreamId") or "NONE"), flush=True)
    print("READBACK(%s) scheduled=%s" % (label, (it.get("snippet") or {}).get("scheduledStartTime")), flush=True)
    print("READBACK(%s) lifeCycle=%s" % (label, (it.get("status") or {}).get("lifeCycleStatus")), flush=True)
    return it


def neutralize(tok, bid):
    """Take a broadcast out of the air path without deleting it: private, no auto-start, far future, unbound."""
    it = readback(tok, bid, "before")
    if it is None:
        die("cannot read broadcast %s - nothing changed" % bid)
    when = env("NEUTRAL_SCHEDULED_START", required=False, default="2030-01-01T00:00:00+02:00")
    cd = it.get("contentDetails") or {}
    mon = cd.get("monitorStream") or {}

    minimal = {
        "id": bid,
        "snippet": {"title": (it.get("snippet") or {}).get("title", "TEST - do not air"),
                    "scheduledStartTime": when},
        "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False},
        "contentDetails": {"enableAutoStart": False, "enableAutoStop": False,
                           "enableDvr": cd.get("enableDvr", True), "recordFromStart": cd.get("recordFromStart", True),
                           "enableEmbed": cd.get("enableEmbed", True),
                           "enableContentEncryption": cd.get("enableContentEncryption", False),
                           "monitorStream": {"enableMonitorStream": mon.get("enableMonitorStream", False),
                                             "broadcastStreamDelayMs": mon.get("broadcastStreamDelayMs", 0)}},
    }
    ok, res = try_call(tok, "PUT", "liveBroadcasts", {"part": "id,snippet,status,contentDetails"}, minimal)
    print("UPDATE(minimal) %s%s" % ("ok" if ok else "rejected", "" if ok else ": " + str(res)), flush=True)

    after = readback(tok, bid, "after-update")

    # Unbinding: the bind endpoint takes an empty streamId to remove the binding.
    if after and (after.get("contentDetails") or {}).get("boundStreamId"):
        ok2, res2 = try_call(tok, "POST", "liveBroadcasts/bind",
                             {"part": "id,contentDetails", "id": bid, "streamId": ""})
        print("UNBIND %s%s" % ("ok" if ok2 else "rejected", "" if ok2 else ": " + str(res2)), flush=True)
        readback(tok, bid, "after-unbind")

    final = readback(tok, bid, "final")
    if final is None:
        die("cannot verify the final state of %s" % bid)
    fcd = final.get("contentDetails") or {}
    fst = final.get("status") or {}
    problems = []
    if fst.get("privacyStatus") != "private":
        problems.append("privacy=%s" % fst.get("privacyStatus"))
    if fcd.get("enableAutoStart") is not False:
        problems.append("autoStart=%s" % fcd.get("enableAutoStart"))
    sched = (final.get("snippet") or {}).get("scheduledStartTime") or ""
    if sched[:4] < "2028":
        problems.append("scheduled=%s" % sched)
    print("NEUTRALIZED %s" % ("yes" if not problems else "INCOMPLETE: " + ", ".join(problems)), flush=True)
    if problems:
        die("broadcast %s is still a hazard: %s" % (bid, ", ".join(problems)))
    if fcd.get("boundStreamId"):
        print("NOTE: still bound to %s - it cannot auto-start, but the binding remains" % fcd.get("boundStreamId"), flush=True)


def load_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        die("cannot read %s: %s" % (path, e))


def find_stream(tok):
    key = env("STREAM_KEY")
    res = call(tok, "GET", "liveStreams", {"part": "id,snippet,cdn,status", "mine": "true", "maxResults": "50"})
    items = res.get("items") or []
    for it in items:
        ing = (it.get("cdn") or {}).get("ingestionInfo") or {}
        if ing.get("streamName") == key:
            print("stream: %s (%s)" % (it["id"], (it.get("snippet") or {}).get("title", "")), flush=True)
            return it["id"]
    die("no liveStream matches the STREAM_KEY secret (%d streams on the channel); refusing to create a broadcast that nothing can bind to" % len(items))


def build_title(meta):
    hook = (meta.get("lead_hook") or "").strip()
    if not hook:
        die("meta has no lead_hook - the title is the night's lead hook and this run will not invent one")
    if len(hook) > HOOK_MAX:
        die("lead_hook is %d characters, over the %d limit: %s" % (len(hook), HOOK_MAX, hook))
    return "%s | %s" % (hook, BRAND)


def cairo_clock(hhmm):
    """24h HH:MM -> the 12h form the description template uses, e.g. 20:04 -> 08:04 م."""
    m = re.match(r"^([01][0-9]|2[0-3]):([0-5][0-9])$", hhmm.strip())
    if not m:
        die("segment start %r is not HH:MM in 24-hour Cairo time" % hhmm)
    h, mi = int(m.group(1)), m.group(2)
    suffix = "ص" if h < 12 else "م"
    h12 = h % 12
    if h12 == 0:
        h12 = 12
    return "%02d:%s %s" % (h12, mi, suffix)


def build_description(meta, base_path):
    try:
        with open(base_path, "r", encoding="utf-8") as f:
            base = f.read().strip()
    except Exception as e:
        die("cannot read the description base %s: %s" % (base_path, e))
    if not base:
        die("the description base %s is empty" % base_path)

    segs = meta.get("segments") or []
    if not segs:
        die("meta has no segments - the description's table would keep its placeholders")

    lines = base.split("\n")
    seg_rows = [i for i, l in enumerate(lines) if re.match(r"^\u2022\s+\d{2}:\d{2}\s+(ص|م)\s+\u2014\s+", l)]
    if len(seg_rows) != len(segs):
        die("the base has %d segment rows but the meta has %d segments - refusing to guess which line is which"
            % (len(seg_rows), len(segs)))

    source_start = None
    source_end = None
    handle_start = None
    for i, l in enumerate(lines):
        if l.startswith("\U0001f517"):
            source_start = i + 1
        elif source_start is not None and source_end is None and l.startswith("\U0001f4ac"):
            source_end = i
        if l.startswith("\U0001f4ac"):
            handle_start = i + 1

    sources = meta.get("sources") or []
    handles = meta.get("handles") or []
    hashtags = meta.get("hashtags") or []
    if not sources:
        die("meta has no sources - the description's source block would keep its placeholders")
    if source_start is None or source_end is None:
        die("could not find the source block in the description base")

    last_hash = None
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].strip().startswith("#"):
            last_hash = i
            break

    out = []
    for i, l in enumerate(lines):
        if i in seg_rows:
            seg = segs[seg_rows.index(i)]
            title = (seg.get("title") or "").strip()
            if not title:
                die("segment %d has no title" % (seg_rows.index(i) + 1))
            row = re.sub(r"^\u2022\s+\d{2}:\d{2}\s+(ص|م)", "\u2022 " + cairo_clock(seg.get("start", "")), l, count=1)
            row = re.sub(r"(\u2014\s+).*$", lambda mm: mm.group(1) + title, row, count=1)
            out.append(row)
            continue
        if source_start <= i < source_end:
            if i == source_start:
                for src in sources:
                    out.append("\u2022 " + src.strip())
            continue
        if handle_start is not None and i == handle_start - 1 and out and out[-1].strip():
            out.append("")
        if handle_start is not None and i == handle_start:
            for h in handles:
                out.append("\u2022 " + h.strip())
            continue
        if handle_start is not None and i > handle_start and l.strip().startswith("\u2022"):
            continue
        if last_hash is not None and i == last_hash:
            if hashtags:
                out.append(" ".join(hashtags))
            continue
        out.append(l)

    text = "\n".join(out)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()

    if "[" in text or "]" in text:
        die("the finished description still contains a bracket placeholder - refusing to publish it")

    if len(text) > 4900:
        die("the description is %d characters, over YouTube's 4900 limit" % len(text))
    return text


def create(tok, stream_id, title, description, start, privacy):
    body = {
        "snippet": {"title": title, "description": description, "scheduledStartTime": start},
        "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False},
        "contentDetails": {"enableAutoStart": True, "enableAutoStop": True, "enableDvr": True, "latencyPreference": "normal"},
    }
    b = call(tok, "POST", "liveBroadcasts", {"part": "snippet,status,contentDetails"}, body)
    bid = b.get("id")
    if not bid:
        die("liveBroadcasts.insert returned no id: %r" % (b,))
    call(tok, "POST", "liveBroadcasts/bind", {"part": "id,contentDetails,status", "id": bid, "streamId": stream_id})
    print("broadcast: %s  https://youtube.com/live/%s" % (bid, bid), flush=True)
    print("title: %s" % title, flush=True)
    print("privacy: %s  autoStart: true  scheduled: %s" % (privacy, start), flush=True)
    print("description: %d characters" % len(description), flush=True)
    return bid



def selftest(tok):
    """Prove the RTMP path without touching the show.

    Creates its own live stream (its own key), its own private broadcast with
    auto-start off, pushes for SELFTEST_SECONDS, reads the health and the
    lifecycle, then deletes both. The key is created here, used here and
    destroyed here: it is never printed, never written to a file and never
    reaches an environment the show uses. Nothing in here reads STREAM_KEY.
    """
    seconds = int(env("SELFTEST_SECONDS", required=False, default="30"))
    # Sweep anything a previous self-test left behind, so a failed setup cannot
    # leave a stream on the channel for the rest of the evening.
    ok, old = try_call(tok, "GET", "liveStreams", {"part": "id,snippet", "mine": "true", "maxResults": "50"})
    swept = 0
    if ok:
        for it in (old.get("items") or []):
            title = ((it.get("snippet") or {}).get("title") or "")
            if title.startswith("selftest - do not air"):
                okd, _ = try_call(tok, "DELETE", "liveStreams", {"id": it["id"]})
                print("selftest sweep: %s %s" % (it["id"], "deleted" if okd else "delete FAILED"), flush=True)
                swept += 1
    print("selftest sweep: %d leftover stream(s) removed" % swept, flush=True)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        try:
            with open(summary, "a", encoding="utf-8") as f:
                f.write("\n### RTMP self-test\n")
        except Exception:
            pass

    stream_body = {
        "snippet": {"title": "selftest - do not air - %s" % env("SELFTEST_TAG", required=False, default="probe")},
        "cdn": {"frameRate": "variable", "resolution": "variable", "ingestionType": "rtmp"},
        "contentDetails": {"isReusable": False},
    }
    st = call(tok, "POST", "liveStreams", {"part": "id,snippet,cdn,status,contentDetails"}, stream_body)
    sid = st.get("id")
    key = ((st.get("cdn") or {}).get("ingestionInfo") or {}).get("streamName")
    if not sid or not key:
        die("liveStreams.insert returned no id or no ingestion key")
    print("selftest stream created: %s (key held in memory only)" % sid, flush=True)

    # YouTube refuses a scheduled start far from now ("must be close enough to
    # the current date"), so the self-test schedules itself an hour out rather
    # than taking a date from the caller.
    import datetime as _dt
    _tz = _dt.timezone(_dt.timedelta(hours=2))
    _off = int(env("SELFTEST_START_OFFSET", required=False, default="3600"))
    _start = (_dt.datetime.now(_tz) + _dt.timedelta(seconds=_off)).replace(microsecond=0).isoformat()
    print("selftest scheduled start: %s" % _start, flush=True)
    bbody = {
        "snippet": {"title": "selftest - do not air - %s" % env("SELFTEST_TAG", required=False, default="probe"),
                    "scheduledStartTime": _start},
        "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False},
        "contentDetails": {"enableAutoStart": env("SELFTEST_AUTOSTART", required=False, default="0") == "1",
                           "enableAutoStop": False, "enableDvr": True,
                           "recordFromStart": True, "enableEmbed": False, "enableContentEncryption": False,
                           "latencyPreference": "normal",
                           "monitorStream": {"enableMonitorStream": True, "broadcastStreamDelayMs": 0}},
    }
    bid = None
    try:
        okb, bc = try_call(tok, "POST", "liveBroadcasts", {"part": "snippet,status,contentDetails"}, bbody)
        if not okb:
            die("liveBroadcasts.insert failed: %s" % bc)
        bid = bc.get("id")
        if not bid:
            die("liveBroadcasts.insert returned no id")
        okbind, bindr = try_call(tok, "POST", "liveBroadcasts/bind",
                                 {"part": "id,contentDetails,status", "id": bid, "streamId": sid})
        if not okbind:
            die("bind failed: %s" % bindr)
        print("selftest broadcast created and bound: %s (private, autoStart false)" % bid, flush=True)
    except SystemExit:
        # whatever happened, the stream this run created must not survive it
        try_call(tok, "DELETE", "liveStreams", {"id": sid})
        print("selftest stream deleted after a failed setup: %s" % sid, flush=True)
        raise

    def report(label):
        ok, r = try_call(tok, "GET", "liveBroadcasts", {"part": "id,status,contentDetails", "id": bid})
        lc = ((r.get("items") or [{}])[0].get("status") or {}).get("lifeCycleStatus") if ok else "unreadable"
        ok2, s2 = try_call(tok, "GET", "liveStreams", {"part": "id,status", "id": sid})
        ss = (s2.get("items") or [{}])[0].get("status") or {} if ok2 else {}
        health = (ss.get("healthStatus") or {}).get("status")
        line = ("SELFTEST %s lifecycle=%s streamStatus=%s health=%s"
                % (label, lc, ss.get("streamStatus"), health))
        print(line, flush=True)
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            try:
                with open(summary, "a", encoding="utf-8") as f:
                    f.write("- %s\n" % line)
            except Exception:
                pass
        return lc, health

    report("before-push")
    pushed = None
    if seconds > 0:
        url = "rtmps://a.rtmp.youtube.com/live2/" + key
        cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error",
               "-re", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30",
               "-f", "lavfi", "-i", "sine=frequency=440", "-t", str(seconds),
               "-c:v", "libx264", "-preset", "veryfast", "-b:v", "2500k", "-pix_fmt", "yuv420p",
               "-c:a", "aac", "-b:a", "128k", "-f", "flv", url]
        try:
            # run the push in the background so health and lifecycle can be read
            # WHILE it is live, which is the only moment they mean anything
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            import time as _time
            for tick in range(1, 5):
                _time.sleep(max(3, seconds // 5))
                if proc.poll() is not None:
                    break
                report("during-push-%d" % tick)
            try:
                _, err = proc.communicate(timeout=seconds + 120)
            except Exception:
                proc.kill()
                _, err = proc.communicate()
            pushed = proc.returncode
            tail = (err or "").strip().splitlines()[-3:]
            print("selftest push rc=%s%s" % (pushed, ("" if not tail else " | " + " / ".join(tail))), flush=True)
        except Exception as e:
            print("selftest push raised %s" % e, flush=True)
    report("after-push")

    okb, _ = try_call(tok, "DELETE", "liveBroadcasts", {"id": bid})
    print("selftest broadcast delete: %s" % ("ok" if okb else "FAILED"), flush=True)
    oks, _ = try_call(tok, "DELETE", "liveStreams", {"id": sid})
    print("selftest stream delete: %s" % ("ok" if oks else "FAILED"), flush=True)
    print("SELFTEST done stream=%s broadcast=%s pushed=%s" % (sid, bid, pushed), flush=True)
    if not (okb and oks):
        die("the throwaway was not fully cleaned up - check the channel for %s / %s" % (bid, sid))


def inspect(tok):
    """Read tonight's broadcast through the show's own stream. Read-only."""
    sid = find_stream(tok)
    ok, res = try_call(tok, "GET", "liveBroadcasts",
                       {"part": "id,snippet,status,contentDetails", "mine": "true", "maxResults": "50"})
    if not ok:
        die("liveBroadcasts.list failed: %s" % res)
    found = 0
    today = __import__("datetime").datetime.now(__import__("datetime").timezone(
        __import__("datetime").timedelta(hours=2))).strftime("%Y-%m-%d")
    for b in (res.get("items") or []):
        cd = b.get("contentDetails") or {}
        sn = b.get("snippet") or {}
        st0 = b.get("status") or {}
        # anything scheduled for today is worth seeing whether or not it is bound
        if str(sn.get("scheduledStartTime") or "").startswith(today):
            print("TODAY broadcast=%s scheduled=%s lifecycle=%s bound=%s title=%s"
                  % (b.get("id"), sn.get("scheduledStartTime"), st0.get("lifeCycleStatus"),
                     cd.get("boundStreamId") or "NONE", sn.get("title")), flush=True)
        if cd.get("boundStreamId") != sid:
            continue
        found += 1
        st = b.get("status") or {}
        print("INSPECT broadcast=%s" % b.get("id"), flush=True)
        print("INSPECT title=%s" % (b.get("snippet") or {}).get("title"), flush=True)
        print("INSPECT privacy=%s lifecycle=%s recordingStatus=%s"
              % (st.get("privacyStatus"), st.get("lifeCycleStatus"), st.get("recordingStatus")), flush=True)
        print("INSPECT autoStart=%s autoStop=%s recordFromStart=%s enableDvr=%s"
              % (cd.get("enableAutoStart"), cd.get("enableAutoStop"),
                 cd.get("recordFromStart"), cd.get("enableDvr")), flush=True)
        print("INSPECT scheduled=%s" % (b.get("snippet") or {}).get("scheduledStartTime"), flush=True)
    if not found:
        print("INSPECT no broadcast is bound to the show's stream right now", flush=True)



def create_tonight(tok):
    """Create and bind tonight's real broadcast. Additive: nothing the show's
    create path calls is touched. Parameters come from the environment so the
    same code proves itself with a private throwaway and then does the real one.
      TONIGHT_TITLE, TONIGHT_DESC   title and description, built by the caller
      TONIGHT_START                 ISO8601 with offset, e.g. 2026-12-29T19:55:00+02:00
      TONIGHT_PRIVACY               public | unlisted | private
      TONIGHT_AUTOSTART             1 or 0
    Binds to the stream whose streamName is STREAM_KEY. Read-only use of the key.
    """
    sid = find_stream(tok)
    meta = load_json(env("META"))
    title = build_title(meta)
    desc = build_description(meta, env("DESC_BASE"))
    start = env("TONIGHT_START")
    privacy = env("TONIGHT_PRIVACY", required=False, default="public")
    auto = env("TONIGHT_AUTOSTART", required=False, default="0") == "1"
    body = {
        "snippet": {"title": title, "description": desc, "scheduledStartTime": start},
        "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False},
        # auto-stop closes the broadcast about a minute after the data stops, so a push
        # that dies badly leaves a closed stream instead of a frozen one still marked
        # live for half an hour (30 Dec: the push ended 22:05:48, the channel stayed
        # LIVE until someone pressed End Stream at 22:39).
        "contentDetails": {"enableAutoStart": auto, "enableAutoStop": True, "enableDvr": True,
                           "recordFromStart": True, "enableEmbed": True,
                           "latencyPreference": "normal",
                           "monitorStream": {"enableMonitorStream": True, "broadcastStreamDelayMs": 0}},
    }
    ok, b = try_call(tok, "POST", "liveBroadcasts", {"part": "snippet,status,contentDetails"}, body)
    if not ok:
        die("liveBroadcasts.insert failed: %s" % b)
    bid = b.get("id")
    if not bid:
        die("liveBroadcasts.insert returned no id")
    ok2, r2 = try_call(tok, "POST", "liveBroadcasts/bind",
                       {"part": "id,contentDetails,status", "id": bid, "streamId": sid})
    if not ok2:
        die("bind of %s to %s failed: %s" % (bid, sid, r2))
    print("TONIGHT created and bound: broadcast=%s stream=%s" % (bid, sid), flush=True)
    # read it back rather than echoing what was asked for
    ok3, rb = try_call(tok, "GET", "liveBroadcasts", {"part": "id,snippet,status,contentDetails", "id": bid})
    if not ok3:
        die("readback of %s failed: %s" % (bid, rb))
    it = (rb.get("items") or [{}])[0]
    cd, st, sn = it.get("contentDetails") or {}, it.get("status") or {}, it.get("snippet") or {}
    for line in [
        "READBACK id=%s" % it.get("id"),
        "READBACK boundStream=%s" % (cd.get("boundStreamId") or "NONE"),
        "READBACK scheduled=%s" % sn.get("scheduledStartTime"),
        "READBACK privacy=%s" % st.get("privacyStatus"),
        "READBACK lifecycle=%s" % st.get("lifeCycleStatus"),
        "READBACK autoStart=%s" % cd.get("enableAutoStart"),
        "READBACK recordFromStart=%s" % cd.get("recordFromStart"),
        "READBACK title=%s" % sn.get("title"),
        "READBACK description_chars=%d" % len(sn.get("description") or ""),
    ]:
        print(line, flush=True)
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            try:
                with open(summary, "a", encoding="utf-8") as f:
                    f.write("- %s\n" % line)
            except Exception:
                pass



def retitle(tok):
    """Set the title (and optionally the description) on tonight's broadcast.

    Takes the exact strings, because the title shape is a decision made by a
    person, not something this script should derive: "مدار الذكاء | " then a
    hook of 32 or fewer. Reads the broadcast back afterwards and prints what the
    API holds, not what was asked for.
    """
    bid = env("BROADCAST_ID")
    title = env("NEW_TITLE")
    if len(title) > 100:
        die("title is %d characters, over YouTube's 100" % len(title))
    ok, cur = try_call(tok, "GET", "liveBroadcasts", {"part": "id,snippet,status", "id": bid})
    if not ok:
        die("read of %s failed: %s" % (bid, cur))
    it = (cur.get("items") or [{}])[0]
    if not it.get("id"):
        die("broadcast %s not found" % bid)
    sn = it.get("snippet") or {}
    st = it.get("status") or {}
    # A blank NEW_DESC means "keep what is there", not "blank it". The workflow
    # input defaults to an empty string, and env() only falls back when the
    # variable is absent, so on 29 Dec this path wrote an empty description over
    # a 2,001-character one. Never again: keep the current text, and refuse
    # outright rather than publish an empty description.
    desc = env("NEW_DESC", required=False, default="").strip()
    if not desc:
        desc = (sn.get("description") or "").strip()
    if not desc:
        die("refusing to write an empty description on %s" % bid)
    body = {
        "id": bid,
        "snippet": {"title": title,
                    "description": desc,
                    "scheduledStartTime": sn.get("scheduledStartTime")},
        "status": {"privacyStatus": st.get("privacyStatus") or "public", "selfDeclaredMadeForKids": False},
    }
    ok2, r2 = try_call(tok, "PUT", "liveBroadcasts", {"part": "id,snippet,status"}, body)
    if not ok2:
        die("update of %s failed: %s" % (bid, r2))
    ok3, rb = try_call(tok, "GET", "liveBroadcasts", {"part": "id,snippet,status,contentDetails", "id": bid})
    if not ok3:
        die("readback failed: %s" % rb)
    f = (rb.get("items") or [{}])[0]
    fsn, fst, fcd = f.get("snippet") or {}, f.get("status") or {}, f.get("contentDetails") or {}
    for line in ["RETITLE id=%s" % f.get("id"),
                 "RETITLE title=%s" % fsn.get("title"),
                 "RETITLE title_chars=%d" % len(fsn.get("title") or ""),
                 "RETITLE scheduled=%s" % fsn.get("scheduledStartTime"),
                 "RETITLE privacy=%s" % fst.get("privacyStatus"),
                 "RETITLE lifecycle=%s" % fst.get("lifeCycleStatus"),
                 "RETITLE autoStart=%s" % fcd.get("enableAutoStart"),
                 "RETITLE boundStream=%s" % (fcd.get("boundStreamId") or "NONE"),
                 "RETITLE description_chars=%d" % len(fsn.get("description") or "")]:
        print(line, flush=True)
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            try:
                with open(summary, "a", encoding="utf-8") as f2:
                    f2.write("- %s\n" % line)
            except Exception:
                pass


def main():
    mode = env("MODE", default="create")
    tok = token()
    if mode == "delete":
        bid = env("BROADCAST_ID")
        call(tok, "DELETE", "liveBroadcasts", {"id": bid})
        print("deleted broadcast %s" % bid, flush=True)
        return
    if mode == "retitle":
        retitle(tok)
        return
    if mode == "tonight":
        create_tonight(tok)
        return
    if mode == "inspect":
        inspect(tok)
        return
    if mode == "delstream":
        sid = env("STREAM_ID")
        ok, r = try_call(tok, "DELETE", "liveStreams", {"id": sid})
        print("stream %s delete: %s%s" % (sid, "ok" if ok else "FAILED", "" if ok else ": " + str(r)), flush=True)
        if not ok:
            die("could not delete stream %s" % sid)
        return
    if mode == "selftest":
        selftest(tok)
        return
    if mode == "neutralize":
        neutralize(tok, env("BROADCAST_ID"))
        return
    stream_id = find_stream(tok)
    meta = load_json(env("META"))
    title = build_title(meta)
    if env("TEST", default="0") == "1":
        title = "TEST - do not air - " + title
        privacy = "private"
    else:
        privacy = "public"
    description = build_description(meta, env("DESC_BASE"))
    bid = create(tok, stream_id, title, description, env("SCHEDULED_START"), privacy)
    print("BROADCAST_ID=%s" % bid, flush=True)


if __name__ == "__main__":
    main()
