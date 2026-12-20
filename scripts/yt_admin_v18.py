import json, os, sys, urllib.parse, urllib.request

CID = os.environ["YT_CLIENT_ID"]; SEC = os.environ["YT_CLIENT_SECRET"]; RT = os.environ["YT_REFRESH_TOKEN"]
TASK = os.environ.get("TASK", "audit")
PAYLOAD = json.loads(os.environ.get("PAYLOAD") or "{}")

def token():
    d = urllib.parse.urlencode({"client_id": CID, "client_secret": SEC, "refresh_token": RT, "grant_type": "refresh_token"}).encode()
    return json.loads(urllib.request.urlopen("https://oauth2.googleapis.com/token", data=d, timeout=30).read())["access_token"]

TOK = token()

def call(method, path, params=None, body=None):
    url = "https://www.googleapis.com/youtube/v3/" + path
    if params: url += "?" + urllib.parse.urlencode(params)
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", "Bearer " + TOK)
    if data: req.add_header("Content-Type", "application/json")
    try:
        return json.loads(urllib.request.urlopen(req, timeout=60).read())
    except urllib.error.HTTPError as e:
        return {"__error": e.code, "body": e.read().decode("utf-8", "replace")[:800]}

def paged(path, params):
    out = []; tok = None
    while True:
        p = dict(params)
        if tok: p["pageToken"] = tok
        r = call("GET", path, p)
        if "__error" in r: return r
        out.extend(r.get("items", []))
        tok = r.get("nextPageToken")
        if not tok: return out

def audit():
    ch = call("GET", "channels", {"part": "snippet,brandingSettings,contentDetails", "mine": "true"})
    c = ch["items"][0]
    print("CHANNEL", c["id"], "|", c["snippet"]["title"])
    bs = c.get("brandingSettings", {})
    print("CH_DESC_LEN", len(c["snippet"].get("description", "")))
    print("CH_DESC:", json.dumps(c["snippet"].get("description", ""), ensure_ascii=False))
    print("CH_KEYWORDS:", json.dumps(bs.get("channel", {}).get("keywords", ""), ensure_ascii=False))
    print("CH_COUNTRY:", bs.get("channel", {}).get("country"))
    print("RELATED:", [p.get("title") for p in c["snippet"].get("localized", {}) and [] or []])
    pls = paged("playlists", {"part": "snippet,contentDetails,status", "mine": "true", "maxResults": 50})
    if isinstance(pls, dict): print("PLAYLIST_ERR", pls); return
    print("PLAYLISTS", len(pls))
    for p in pls:
        sn = p["snippet"]
        print("PL", p["id"], "| items:", p["contentDetails"]["itemCount"], "| title:", json.dumps(sn["title"], ensure_ascii=False), "| status:", p.get("status", {}).get("privacyStatus"), "| desc:", json.dumps(sn.get("description", ""), ensure_ascii=False)[:400])
    secs = paged("channelSections", {"part": "snippet,contentDetails", "mine": "true"})
    if isinstance(secs, dict): print("SECTION_ERR", secs)
    else:
        print("SECTIONS", len(secs))
        for s in secs:
            sn = s["snippet"]; cd = s.get("contentDetails", {})
            print("SEC", s["id"], "| type:", sn.get("type"), "| style:", sn.get("style"), "| title:", json.dumps(sn.get("title", ""), ensure_ascii=False), "| pos:", sn.get("position"), "| playlists:", cd.get("playlists"), "| channels:", cd.get("channels"))
    if PAYLOAD.get("with_items"):
        for p in pls:
            items = paged("playlistItems", {"part": "snippet,contentDetails", "playlistId": p["id"], "maxResults": 50})
            if isinstance(items, dict): print("ITEMS_ERR", p["id"], items); continue
            print("ITEMS", p["id"], len(items))
            for it in items:
                print("  PI", it["id"], "| pos:", it["snippet"].get("position"), "|", it["contentDetails"]["videoId"], "|", json.dumps(it["snippet"]["title"], ensure_ascii=False)[:90])

def apply_ops(ops):
    for op in ops:
        kind = op["op"]
        if kind == "playlist_update":
            body = {"id": op["id"]}
            if "snippet" in op: body["snippet"] = op["snippet"]
            if "status" in op: body["status"] = op["status"]
            r = call("PUT", "playlists", {"part": op.get("part", "snippet")}, body)
            print("WROTE playlist_update", op["id"], "err" if "__error" in r else "ok")
            if "__error" in r: print("  ", r)
        elif kind == "section_update":
            body = {"id": op["id"]}
            if "snippet" in op: body["snippet"] = op["snippet"]
            if "contentDetails" in op: body["contentDetails"] = op["contentDetails"]
            r = call("PUT", "channelSections", {"part": ",".join(op.get("part", ["snippet", "contentDetails"]))}, body)
            print("WROTE section_update", op["id"], "err" if "__error" in r else "ok")
            if "__error" in r: print("  ", r)
        elif kind == "section_insert":
            body = {"snippet": op["snippet"]}
            if "contentDetails" in op: body["contentDetails"] = op["contentDetails"]
            r = call("POST", "channelSections", {"part": ",".join(op.get("part", ["snippet", "contentDetails"]))}, body)
            print("WROTE section_insert", "err" if "__error" in r else "ok", r.get("id", "") if "__error" not in r else r)
        elif kind == "playlist_item_insert":
            body = {"snippet": {"playlistId": op["playlistId"], "resourceId": {"kind": "youtube#video", "videoId": op["videoId"]}}}
            if "position" in op: body["snippet"]["position"] = op["position"]
            r = call("POST", "playlistItems", {"part": "snippet"}, body)
            print("WROTE playlist_item_insert", op["playlistId"], op["videoId"], "err" if "__error" in r else "ok")
            if "__error" in r: print("  ", r)
        elif kind == "playlist_item_move":
            r = call("PUT", "playlistItems", {"part": "snippet"}, {"id": op["id"], "snippet": {"playlistId": op["playlistId"], "resourceId": {"kind": "youtube#video", "videoId": op["videoId"]}, "position": op["position"]}})
            print("WROTE playlist_item_move", op["id"], "->", op["position"], "err" if "__error" in r else "ok")
            if "__error" in r: print("  ", r)
        elif kind == "channel_update":
            r = call("PUT", "channels", {"part": op.get("part", "brandingSettings")}, {"id": op["id"], "brandingSettings": op["brandingSettings"]})
            print("WROTE channel_update", "err" if "__error" in r else "ok")
            if "__error" in r: print("  ", r)
        else:
            print("SKIP unknown op", kind)


def coverage():
    ch = call("GET", "channels", {"part": "contentDetails", "mine": "true"})
    up = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    ups = paged("playlistItems", {"part": "snippet,contentDetails", "playlistId": up, "maxResults": 50})
    if isinstance(ups, dict): print("UPLOADS_ERR", ups); return
    vids = [(it.get("contentDetails", {}).get("videoId") or it["snippet"]["resourceId"]["videoId"], it["snippet"]["title"]) for it in ups]
    pls = paged("playlists", {"part": "contentDetails", "mine": "true", "maxResults": 50})
    members = {}
    for p in pls:
        items = paged("playlistItems", {"part": "contentDetails", "playlistId": p["id"], "maxResults": 50})
        if isinstance(items, dict): continue
        for it in items:
            vid = it.get("contentDetails", {}).get("videoId") or it["snippet"]["resourceId"]["videoId"]
            members.setdefault(vid, []).append(p["id"])
    missing = [(v, t) for (v, t) in vids if v not in members]
    multi = sum(1 for v, _ in vids if len(members.get(v, [])) > 1)
    print("TOTAL_UPLOADS", len(vids))
    print("IN_AT_LEAST_ONE", len(vids) - len(missing))
    print("IN_MORE_THAN_ONE", multi)
    print("NOT_IN_ANY", len(missing))
    for v, t in missing[:60]:
        print("MISS", v, "|", json.dumps(t, ensure_ascii=False)[:80])


def _uploads():
    ch = call("GET", "channels", {"part": "contentDetails", "mine": "true"})
    up = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    ups = paged("playlistItems", {"part": "snippet,contentDetails", "playlistId": up, "maxResults": 50})
    if isinstance(ups, dict): return []
    out = []
    for it in ups:
        vid = it.get("contentDetails", {}).get("videoId") or it["snippet"]["resourceId"]["videoId"]
        out.append((vid, it["snippet"]["title"]))
    return out

def _membership():
    pls = paged("playlists", {"part": "contentDetails", "mine": "true", "maxResults": 50})
    mem = {}
    for p in pls:
        items = paged("playlistItems", {"part": "contentDetails", "playlistId": p["id"], "maxResults": 50})
        if isinstance(items, dict): continue
        for it in items:
            vid = it.get("contentDetails", {}).get("videoId") or it["snippet"]["resourceId"]["videoId"]
            mem.setdefault(vid, set()).add(p["id"])
    return mem

def place_bulletin():
    target = PAYLOAD.get("playlistId", "PLDT9EAz792V4")
    dry = PAYLOAD.get("dry_run", False)
    vids = _uploads()
    mem = _membership()
    todo = [(v, t) for (v, t) in vids if target not in mem.get(v, set()) and ("نشرة" in t)]
    print("BULLETIN_CANDIDATES", len(todo), "dry_run", dry)
    ok = 0
    for v, t in todo:
        if dry:
            print("WOULD", v, "|", json.dumps(t, ensure_ascii=False)[:70]); continue
        r = call("POST", "playlistItems", {"part": "snippet"}, {"snippet": {"playlistId": target, "resourceId": {"kind": "youtube#video", "videoId": v}}})
        if "__error" in r:
            print("FAIL", v, json.dumps(t, ensure_ascii=False)[:50], str(r)[:200])
        else:
            ok += 1
    print("BULLETIN_PLACED", ok)

def place_rules():
    rules = PAYLOAD.get("rules", [])
    dry = PAYLOAD.get("dry_run", True)
    vids = _uploads()
    mem = _membership()
    unplaced = [(v, t) for (v, t) in vids if not mem.get(v)]
    print("UNPLACED_START", len(unplaced), "dry_run", dry)
    planned = []
    used = set()
    for rule in rules:
        pid = rule["playlistId"]; keys = rule.get("any", [])
        hits = [(v, t) for (v, t) in unplaced if v not in used and any(k in t for k in keys)]
        print("RULE", pid, "keys", json.dumps(keys, ensure_ascii=False), "hits", len(hits))
        for v, t in hits[:5]:
            print("   sample", v, json.dumps(t, ensure_ascii=False)[:60])
        for v, t in hits:
            used.add(v); planned.append((pid, v, t))
    left = [(v, t) for (v, t) in unplaced if v not in used]
    print("PLANNED", len(planned), "LEFTOVER", len(left))
    for v, t in left[:80]:
        print("LEFT", v, "|", json.dumps(t, ensure_ascii=False)[:80])
    if not dry:
        ok = 0
        for pid, v, t in planned:
            r = call("POST", "playlistItems", {"part": "snippet"}, {"snippet": {"playlistId": pid, "resourceId": {"kind": "youtube#video", "videoId": v}}})
            if "__error" in r: print("FAIL", v, str(r)[:160])
            else: ok += 1
        print("PLACED", ok)


def new_playlists():
    made = {}
    for spec in PAYLOAD.get("playlists", []):
        body = {"snippet": {"title": spec["title"], "description": spec["description"]},
                "status": {"privacyStatus": spec.get("privacyStatus", "public")}}
        r = call("POST", "playlists", {"part": "snippet,status"}, body)
        if "__error" in r:
            print("FAIL_CREATE", json.dumps(spec["title"], ensure_ascii=False), str(r)[:200])
        else:
            made[spec["title"]] = r["id"]
            print("CREATED", r["id"], json.dumps(r["snippet"]["title"], ensure_ascii=False), "| items:", r["contentDetails"]["itemCount"] if "contentDetails" in r else "?")

def list_unplaced():
    vids = _uploads()
    mem = _membership()
    un = [(v, t) for (v, t) in vids if not mem.get(v)]
    print("UNPLACED", len(un))
    ids = [v for v, _ in un]
    for i in range(0, len(ids), 50):
        chunk = ids[i:i+50]
        r = call("GET", "videos", {"part": "contentDetails,snippet", "id": ",".join(chunk)})
        if "__error" in r: print("DETAIL_ERR", str(r)[:200]); continue
        for it in r.get("items", []):
            print("U", it["id"], "|", it["contentDetails"]["duration"], "|", json.dumps(it["snippet"]["title"], ensure_ascii=False)[:110])

def place_list():
    ok = 0; fail = 0
    for pl in PAYLOAD.get("placements", []):
        pid = pl["playlistId"]
        for v in pl["videoIds"]:
            r = call("POST", "playlistItems", {"part": "snippet"}, {"snippet": {"playlistId": pid, "resourceId": {"kind": "youtube#video", "videoId": v}}})
            if "__error" in r:
                fail += 1; print("FAIL", v, str(r)[:160])
            else:
                ok += 1
    print("PLACED_OK", ok, "FAILED", fail)


QSTARTS = ("ليه", "إزاي", "ازاي", "كيف", "هل", "امتى", "إمتى", "فين", "مين", "إيه", "ايه", "لماذا")

def place_question():
    pid = PAYLOAD["playlistId"]
    dry = PAYLOAD.get("dry_run", False)
    vids = _uploads(); mem = _membership()
    un = [(v, t) for (v, t) in vids if not mem.get(v)]
    import re as _re
    def _norm(x):
        return _re.sub(r"[\u200e\u200f\u061c\u202a-\u202e]", "", x).strip()
    def _is_q(t):
        n = _norm(t)
        if "؟" not in n: return False
        return any(k in n for k in ("ليه", "إزاي", "ازاي", "كيف", "هل ", "امتى", "فين ", "مين "))
    hits = [(v, t) for (v, t) in un if _is_q(t)]
    print("QUESTION_HITS", len(hits), "of", len(un), "dry", dry)
    ok = 0
    for v, t in hits:
        if dry:
            print("WOULD", v, json.dumps(t, ensure_ascii=False)[:70]); continue
        r = call("POST", "playlistItems", {"part": "snippet"}, {"snippet": {"playlistId": pid, "resourceId": {"kind": "youtube#video", "videoId": v}}})
        if "__error" in r: print("FAIL", v, str(r)[:140])
        else: ok += 1
    print("QUESTION_PLACED", ok)

def longest():
    n = int(PAYLOAD.get("n", 20))
    vids = _uploads(); mem = _membership()
    un = [v for (v, _) in vids if not mem.get(v)]
    rows = []
    for i in range(0, len(un), 50):
        r = call("GET", "videos", {"part": "contentDetails,snippet", "id": ",".join(un[i:i+50])})
        if "__error" in r: continue
        for it in r.get("items", []):
            d = it["contentDetails"]["duration"]
            mins = 0
            if "H" in d: mins = 999
            elif "M" in d: mins = int(d.split("PT")[1].split("M")[0])
            rows.append((mins, it["id"], it["snippet"]["title"], it["snippet"].get("description", "")))
    rows.sort(reverse=True)
    for mins, vid, t, desc in rows[:n]:
        print("LONG", mins, vid, "|", json.dumps(t, ensure_ascii=False)[:80], "| DESC:", json.dumps(desc[:160], ensure_ascii=False))

def delete_playlist():
    pid = PAYLOAD["playlistId"]
    r = call("GET", "playlists", {"part": "snippet,contentDetails", "id": pid})
    if "__error" in r:
        print("GET_ERR", str(r)[:200]); return
    items = r.get("items", [])
    if not items:
        print("ALREADY_GONE", pid); return
    it = items[0]
    count = it["contentDetails"]["itemCount"]
    print("FOUND", pid, "| items:", count, "| title:", json.dumps(it["snippet"]["title"], ensure_ascii=False))
    if count != 0:
        print("REFUSED not empty, count:", count); return
    try:
        req = urllib.request.Request("https://www.googleapis.com/youtube/v3/playlists?" + urllib.parse.urlencode({"id": pid}), method="DELETE")
        req.add_header("Authorization", "Bearer " + TOK)
        resp = urllib.request.urlopen(req, timeout=60)
        print("DELETE_CALL_OK status", resp.status)
    except urllib.error.HTTPError as e:
        print("DELETE_ERR", e.code, e.read().decode("utf-8", "replace")[:200]); return
    v = call("GET", "playlists", {"part": "id", "id": pid})
    if "__error" in v:
        print("VERIFY_GONE", str(v)[:120])
    else:
        print("VERIFY_STILL_THERE", len(v.get("items", [])))

def video_desc():
    vid = PAYLOAD["videoId"]
    new = PAYLOAD["description"]
    r = call("GET", "videos", {"part": "snippet", "id": vid})
    if "__error" in r or not r.get("items"):
        print("GET_ERR", str(r)[:200]); return
    sn = r["items"][0]["snippet"]
    print("BEFORE len:", len(sn.get("description", "")), "| title:", json.dumps(sn.get("title", ""), ensure_ascii=False))
    sn["description"] = new
    body = {"id": vid, "snippet": {"title": sn["title"], "description": sn["description"], "categoryId": sn.get("categoryId", "22"), "tags": sn.get("tags", [])}}
    w = call("PUT", "videos", {"part": "snippet"}, body)
    if "__error" in w:
        print("WRITE_ERR", str(w)[:300]); return
    print("WRITE_OK")
    v = call("GET", "videos", {"part": "snippet", "id": vid})
    got = v["items"][0]["snippet"].get("description", "") if v.get("items") else ""
    print("AFTER len:", len(got), "match:", got == new)
    print("AFTER_TEXT:", json.dumps(got, ensure_ascii=False))

def day_videos():
    d = PAYLOAD["date"]
    vids = _uploads()
    ids = [v for v, _ in vids]
    out = []
    for i in range(0, len(ids), 50):
        r = call("GET", "videos", {"part": "snippet", "id": ",".join(ids[i:i+50])})
        if "__error" in r: continue
        for it in r.get("items", []):
            if it["snippet"].get("publishedAt", "").startswith(d):
                out.append(it)
    out.sort(key=lambda x: x["snippet"]["publishedAt"])
    print("DAY", d, "count", len(out))
    for it in out:
        print("V", it["id"], "|", it["snippet"]["publishedAt"], "|", json.dumps(it["snippet"]["title"], ensure_ascii=False)[:90], "| DESC:", json.dumps(it["snippet"].get("description", "")[:200], ensure_ascii=False))

def captions_text():
    vid = PAYLOAD["videoId"]
    r = call("GET", "captions", {"part": "snippet", "videoId": vid})
    if "__error" in r:
        print("LIST_ERR", str(r)[:250]); return
    items = r.get("items", [])
    print("CAPTIONS", len(items))
    for it in items:
        sn = it["snippet"]
        print("CAP", it["id"], "|", sn.get("language"), "|", sn.get("trackKind"), "|", sn.get("name"))
    if not items:
        return
    target = None
    for it in items:
        if (it["snippet"].get("language") or "").startswith("ar"):
            target = it; break
    if target is None:
        target = items[0]
    url = "https://www.googleapis.com/youtube/v3/captions/" + target["id"] + "?tfmt=vtt"
    req = urllib.request.Request(url)
    req.add_header("Authorization", "Bearer " + TOK)
    try:
        raw = urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        print("DL_ERR", e.code, e.read().decode("utf-8", "replace")[:200]); return
    import re as _re
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip() and "-->" not in ln and not ln.strip().isdigit() and not ln.strip().startswith("WEBVTT")]
    clean = [_re.sub(r"<[^>]*>", "", ln).strip() for ln in lines]
    out = []
    for seg in clean:
        if not seg: continue
        if out and seg == out[-1]: continue
        out.append(seg)
    dedup = []
    for seg in out:
        if dedup and (seg in dedup[-1] or dedup[-1] in seg):
            if len(seg) > len(dedup[-1]): dedup[-1] = seg
            continue
        dedup.append(seg)
    text = " ".join(dedup)
    print("TRANSCRIPT_LEN", len(text))
    needles = PAYLOAD.get("needles", [])
    if needles:
        for nd in needles:
            start = 0; hits = 0
            while hits < 2:
                k = text.find(nd, start)
                if k < 0: break
                print("CTX", json.dumps(nd, ensure_ascii=False), "->", json.dumps(text[k:k+300], ensure_ascii=False))
                start = k + len(nd); hits += 1
    else:
        print("TEXT:", json.dumps(text[:1800], ensure_ascii=False))

def status_sweep():
    import datetime as _dt
    hours = int(PAYLOAD.get("hours", 24))
    now = _dt.datetime.now(_dt.timezone.utc)
    cutoff = now - _dt.timedelta(hours=hours)
    vids = _uploads()
    ids = [v for v, _ in vids]
    rows = []
    for i in range(0, len(ids), 50):
        r = call("GET", "videos", {"part": "status,snippet", "id": ",".join(ids[i:i+50])})
        if "__error" in r: print("DETAIL_ERR", str(r)[:200]); continue
        rows.extend(r.get("items", []))
    counts = {}
    recent = []
    nonpub = []
    for it in rows:
        st = it.get("status", {})
        ps = st.get("privacyStatus", "?")
        counts[ps] = counts.get(ps, 0) + 1
        pub = it["snippet"].get("publishedAt", "")
        try:
            pdt = _dt.datetime.strptime(pub, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=_dt.timezone.utc)
        except Exception:
            pdt = None
        if pdt and pdt >= cutoff:
            recent.append((pdt, it))
        if ps in ("private", "unlisted"):
            nonpub.append((pdt, it))
    print("SWEEP_NOW", now.strftime("%Y-%m-%dT%H:%M:%SZ"), "window_h", hours, "total", len(rows))
    print("COUNTS", json.dumps(counts))
    print("RECENT", len(recent))
    for pdt, it in sorted(recent):
        st = it["status"]
        print("R", it["id"], "|", pdt.strftime("%Y-%m-%dT%H:%M:%SZ"), "|", st.get("privacyStatus"), "|", st.get("uploadStatus"), "|", st.get("publishAt", "-"), "|", json.dumps(it["snippet"]["title"], ensure_ascii=False)[:70])
    print("NONPUBLIC", len(nonpub))
    for pdt, it in sorted(nonpub, key=lambda x: (x[0] or now)):
        st = it["status"]
        print("N", it["id"], "|", st.get("privacyStatus"), "|", st.get("uploadStatus"), "|", st.get("publishAt", "-"), "|", (pdt.strftime("%Y-%m-%dT%H:%M:%SZ") if pdt else "?"), "|", json.dumps(it["snippet"]["title"], ensure_ascii=False)[:70])

if TASK == "place_question":
    place_question()
elif TASK == "longest":
    longest()
elif TASK == "delete_playlist":
    delete_playlist()
elif TASK == "video_desc":
    video_desc()
elif TASK == "day_videos":
    day_videos()
elif TASK == "captions_text":
    captions_text()
elif TASK == "status_sweep":
    status_sweep()
elif TASK == "new_playlists":
    new_playlists()
elif TASK == "list_unplaced":
    list_unplaced()
elif TASK == "place_list":
    place_list()
elif TASK == "place_bulletin":
    place_bulletin()
elif TASK == "place_rules":
    place_rules()
elif TASK == "coverage":
    coverage()
elif TASK == "audit":
    audit()
elif TASK == "apply":
    apply_ops(PAYLOAD.get("ops", []))
    print("APPLIED", len(PAYLOAD.get("ops", [])))
else:
    print("unknown task", TASK)
