import json, os, sys, urllib.parse, urllib.request, urllib.error

CID = os.environ["YT_CLIENT_ID"]; SEC = os.environ["YT_CLIENT_SECRET"]; RT = os.environ["YT_REFRESH_TOKEN"]

def token():
    d = urllib.parse.urlencode({"client_id": CID, "client_secret": SEC, "refresh_token": RT, "grant_type": "refresh_token"}).encode()
    return json.loads(urllib.request.urlopen("https://oauth2.googleapis.com/token", data=d, timeout=30).read())["access_token"]

TOK = token()

def call(path, params):
    url = "https://www.googleapis.com/youtube/v3/" + path + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url)
    req.add_header("Authorization", "Bearer " + TOK)
    try:
        return json.loads(urllib.request.urlopen(req, timeout=60).read())
    except urllib.error.HTTPError as e:
        return {"__error": e.code, "body": e.read().decode("utf-8", "replace")[:600]}

def paged(path, params):
    out = []; tok = None
    while True:
        p = dict(params)
        if tok: p["pageToken"] = tok
        r = call(path, p)
        if isinstance(r, dict) and "__error" in r: return r
        out.extend(r.get("items", []))
        tok = r.get("nextPageToken")
        if not tok: return out

def dur_seconds(iso):
    # PT#H#M#S
    s = 0; num = ""
    for ch in iso.replace("PT", ""):
        if ch.isdigit(): num += ch
        elif ch == "H": s += int(num or 0) * 3600; num = ""
        elif ch == "M": s += int(num or 0) * 60; num = ""
        elif ch == "S": s += int(num or 0); num = ""
    return s

ch = call("channels", {"part": "snippet,brandingSettings,contentDetails,statistics", "mine": "true"})
if "__error" in ch:
    print("ERR_CHANNEL", json.dumps(ch, ensure_ascii=False)); sys.exit(1)
c = ch["items"][0]
sn = c["snippet"]; bs = c.get("brandingSettings", {}); bch = bs.get("channel", {})
print("CHANNEL_JSON " + json.dumps({
    "id": c["id"], "title": sn.get("title"), "description": sn.get("description", ""),
    "description_len": len(sn.get("description", "")), "keywords": bch.get("keywords", ""),
    "country": bch.get("country"), "trailer": bch.get("unsubscribedTrailer", ""),
    "default_language": sn.get("defaultLanguage"), "customUrl": sn.get("customUrl"),
    "published_at": sn.get("publishedAt"), "subs": c.get("statistics", {}).get("subscriberCount"),
    "views": c.get("statistics", {}).get("viewCount"),
    "video_count": c.get("statistics", {}).get("videoCount"),
    "featured_channels": bch.get("featuredChannelsUrls", []),
}, ensure_ascii=False))

uploads = c["contentDetails"]["relatedPlaylists"]["uploads"]
items = paged("playlistItems", {"part": "contentDetails", "playlistId": uploads, "maxResults": 50})
if isinstance(items, dict):
    print("ERR_UPLOADS", json.dumps(items, ensure_ascii=False)); sys.exit(1)
ids = [it["contentDetails"]["videoId"] for it in items]
print("UPLOAD_COUNT", len(ids))

videos = []
for i in range(0, len(ids), 50):
    chunk = ids[i:i + 50]
    r = call("videos", {"part": "snippet,status,contentDetails,statistics", "id": ",".join(chunk), "maxResults": 50})
    if "__error" in r:
        print("ERR_VIDEOS", json.dumps(r, ensure_ascii=False)); continue
    videos.extend(r.get("items", []))

rows = []
for v in videos:
    s = v["snippet"]; st = v.get("status", {}); cd = v.get("contentDetails", {}); stats = v.get("statistics", {})
    thumbs = s.get("thumbnails", {})
    rows.append({
        "id": v["id"],
        "title": s.get("title", ""),
        "desc": s.get("description", ""),
        "desc_len": len(s.get("description", "")),
        "tags": s.get("tags", []),
        "category": s.get("categoryId"),
        "published_at": s.get("publishedAt"),
        "privacy": st.get("privacyStatus"),
        "upload_status": st.get("uploadStatus"),
        "made_for_kids": st.get("madeForKids"),
        "self_declared_kids": st.get("selfDeclaredMadeForKids"),
        "synthetic": st.get("containsSyntheticMedia"),
        "duration_s": dur_seconds(cd.get("duration", "PT0S")),
        "thumb": "maxres" if "maxres" in thumbs else ("standard" if "standard" in thumbs else ("high" if "high" in thumbs else "low")),
        "views": int(stats.get("viewCount", 0) or 0),
        "likes": int(stats.get("likeCount", 0) or 0) if "likeCount" in stats else None,
        "comments": int(stats.get("commentCount", 0) or 0) if "commentCount" in stats else None,
        "default_language": s.get("defaultLanguage"),
        "default_audio": s.get("defaultAudioLanguage"),
        "has_chapters": "0:00" in s.get("description", "") or "\n0:0" in s.get("description", ""),
    })

for r in rows:
    print("VIDEO_JSON " + json.dumps(r, ensure_ascii=False))

pls = paged("playlists", {"part": "snippet,contentDetails,status", "mine": "true", "maxResults": 50})
pl_rows = []
if isinstance(pls, dict):
    print("ERR_PLAYLISTS", json.dumps(pls, ensure_ascii=False))
else:
    for p in pls:
        pn = p["snippet"]
        pl_rows.append({
            "id": p["id"], "title": pn.get("title", ""), "desc": pn.get("description", ""),
            "items": p["contentDetails"]["itemCount"], "privacy": p.get("status", {}).get("privacyStatus"),
            "published_at": pn.get("publishedAt"),
        })
    print("PLAYLISTS_JSON " + json.dumps(pl_rows, ensure_ascii=False))

secs = paged("channelSections", {"part": "snippet,contentDetails"}, )
sec_rows = []
if isinstance(secs, dict):
    print("ERR_SECTIONS", json.dumps(secs, ensure_ascii=False))
else:
    for s in secs:
        s2 = s["snippet"]; cd = s.get("contentDetails", {})
        sec_rows.append({
            "id": s["id"], "type": s2.get("type"), "style": s2.get("style"),
            "title": s2.get("title", ""), "position": s2.get("position"),
            "playlists": cd.get("playlists", []), "channels": cd.get("channels", []),
        })
    print("SECTIONS_JSON " + json.dumps(sec_rows, ensure_ascii=False))

# membership: which videos sit in which playlist
member = {}
for p in pl_rows:
    its = paged("playlistItems", {"part": "contentDetails", "playlistId": p["id"], "maxResults": 50})
    if isinstance(its, dict):
        print("ERR_PL_ITEMS", p["id"], json.dumps(its, ensure_ascii=False)); continue
    ids_in = [it["contentDetails"]["videoId"] for it in its]
    member[p["id"]] = ids_in
    print("PL_ITEMS " + json.dumps({"playlist": p["id"], "title": p["title"], "count": len(ids_in), "videos": ids_in}, ensure_ascii=False))

# flags
titles = {}
for r in rows:
    titles[r["title"]] = titles.get(r["title"], 0) + 1
in_any = set()
for vids in member.values():
    in_any.update(vids)
flags = []
for r in rows:
    f = []
    if not r["desc"].strip(): f.append("empty_description")
    elif r["desc_len"] < 100: f.append("short_description")
    if not r["tags"]: f.append("no_tags")
    if titles.get(r["title"], 0) > 1: f.append("duplicate_title")
    if r["privacy"] != "public": f.append("not_public:" + str(r["privacy"]))
    if r["thumb"] == "low": f.append("no_custom_thumb")
    if r["duration_s"] > 120 and not r["has_chapters"]: f.append("long_no_chapters")
    if r["id"] not in in_any and r["duration_s"] > 62: f.append("in_no_playlist")
    if "http" not in r["desc"] and r["duration_s"] > 62: f.append("no_links")
    if f: flags.append({"id": r["id"], "title": r["title"][:60], "flags": f})
print("FLAGS_JSON " + json.dumps(flags, ensure_ascii=False))
print("DONE rows=%d playlists=%d sections=%d" % (len(rows), len(pl_rows), len(sec_rows)))
