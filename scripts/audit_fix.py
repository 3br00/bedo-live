"""Channel audit fixes for @3brrhman, 31 Dec 2026.

Each op is a defect found by scripts/audit_dump.py and verified by hand.
Dry run by default: set FIX_APPLY=1 to write.

What each op fixes, and why:
 1 channel_snippet  the About text still advertises "two hours, 8-10 PM" and three
                    segments; the programme has run four hours (8 PM - midnight) with
                    four segments since 29 Dec.
 2 playlist_snippet the daily programme playlist repeats the same stale 8-10 PM line
                    and describes two hours that no longer exist.
 3/4 playlist_add   the two newest broadcasts (27 and 30 Dec) were never added to the
                    programme playlist, so its first item is still 28 Dec.
 5 playlist_dedupe  the same video sits twice in the programme playlist.
 6 video_snippet    the 30 Dec broadcast has no tags and sits in category 24 while every
                    other broadcast is in 28.
 7 video_snippet    the 21 Dec broadcast was published with an empty description.
"""
import json, os, sys, urllib.parse, urllib.request, urllib.error

CID = os.environ["YT_CLIENT_ID"]; SEC = os.environ["YT_CLIENT_SECRET"]; RT = os.environ["YT_REFRESH_TOKEN"]
APPLY = os.environ.get("FIX_APPLY", "").strip().lower() in ("1", "yes", "true")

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
        raw = urllib.request.urlopen(req, timeout=60).read()
        return json.loads(raw) if raw.strip() else {"__empty_body": True}
    except urllib.error.HTTPError as e:
        return {"__error": e.code, "body": e.read().decode("utf-8", "replace")[:700]}

PROG_PL = "PLDT9EAz792V4"

CH_DESC = """مدار الذكاء — برنامج يومي عن أخبار الذكاء الاصطناعي، أربع ساعات كل يوم من الثامنة مساءً حتى منتصف الليل بتوقيت القاهرة.

أقسام الحلقة: نشرة أخبار الذكاء الاصطناعي بمصادرها، ثم «جرّبها» — أداة واحدة بتتجرب قدامك، ثم «حقيقة أم خرافة»، ثم أسئلة الناس من الشات.

قناة بيدو — مدار الذكاء"""

PL_DESC = """كل يوم من ٨ مساءً لحد منتصف الليل بتوقيت القاهرة: نشرة أخبار الذكاء الاصطناعي بالعربي، ثم «جرّبها» و«حقيقة أم خرافة» وأسئلة الناس من الشات.

الحلقات مرتبة من الأحدث للأقدم."""

SERIES_TAGS = ["معلومات", "حقائق", "برسمة", "Barsama", "3brrhman", "شورتس", "shorts", "تعلم", "تكنولوجيا", "قصص"]

DESC_21DEC = """نشرة أخبار الذكاء الاصطناعي — الأحد ٢٠ ديسمبر ٢٠٢٦.

حلقة «مدار الذكاء» الكاملة: أخبار الذكاء الاصطناعي بمصادرها، ثم شرح وتفسير، ثم المستقبل والخرافات.

كل يوم من ٨ مساءً لحد منتصف الليل بتوقيت القاهرة.

قناة بيدو — مدار الذكاء: https://www.youtube.com/@3brrhman"""

def log(*a): print(*a, flush=True)

def channel_snippet():
    r = call("GET", "channels", {"part": "snippet", "mine": "true"})
    if "__error" in r: return log("FAIL channel read", r)
    s = r["items"][0]["snippet"]
    log("BEFORE channel description:", json.dumps(s.get("description", ""), ensure_ascii=False))
    if not APPLY:
        return log("WOULD set channel description to:", json.dumps(CH_DESC, ensure_ascii=False))
    body = {"id": r["items"][0]["id"], "snippet": {"title": s["title"], "description": CH_DESC}}
    w = call("PUT", "channels", {"part": "snippet"}, body)
    log("WROTE channel_snippet", "err" if "__error" in w else "ok", "" if "__error" not in w else w)
    a = call("GET", "channels", {"part": "snippet", "mine": "true"})
    if "__error" not in a:
        log("AFTER channel description:", json.dumps(a["items"][0]["snippet"].get("description", ""), ensure_ascii=False)[:300])

def playlist_snippet():
    r = call("GET", "playlists", {"part": "snippet", "id": PROG_PL})
    if "__error" in r or not r.get("items"): return log("FAIL playlist read", r)
    s = r["items"][0]["snippet"]
    log("BEFORE playlist description:", json.dumps(s.get("description", ""), ensure_ascii=False))
    if not APPLY:
        return log("WOULD set playlist description to:", json.dumps(PL_DESC, ensure_ascii=False))
    w = call("PUT", "playlists", {"part": "snippet"}, {"id": PROG_PL, "snippet": {"title": s["title"], "description": PL_DESC}})
    log("WROTE playlist_snippet", "err" if "__error" in w else "ok", "" if "__error" not in w else w)

def playlist_add(video_id):
    if not APPLY:
        return log("WOULD add to programme playlist:", video_id)
    # the programme playlist is date-ordered in Studio, so a plain add lands the newest first;
    # sending a position is refused unless the playlist is switched to manual sorting, which
    # would change how the broadcast pipeline appends every future episode.
    w = call("POST", "playlistItems", {"part": "snippet"}, {"snippet": {"playlistId": PROG_PL, "resourceId": {"kind": "youtube#video", "videoId": video_id}}})
    log("WROTE playlist_add", video_id, "err" if "__error" in w else "ok", "" if "__error" not in w else w)

def playlist_dedupe():
    items = []; tok = None
    while True:
        p = {"part": "contentDetails,snippet", "playlistId": PROG_PL, "maxResults": 50}
        if tok: p["pageToken"] = tok
        r = call("GET", "playlistItems", p)
        if "__error" in r: return log("FAIL playlistItems read", r)
        items.extend(r.get("items", []))
        tok = r.get("nextPageToken")
        if not tok: break
    seen = {}
    for it in items:
        vid = it["contentDetails"]["videoId"]
        seen.setdefault(vid, []).append(it["id"])
    dups = [(vid, ids[1:]) for vid, ids in seen.items() if len(ids) > 1]
    if not dups:
        return log("playlist_dedupe: no duplicates")
    for vid, extra in dups:
        log("duplicate in programme playlist:", vid, "extra item ids:", extra)
        for item_id in extra:
            if not APPLY:
                log("  WOULD delete item", item_id)
                continue
            w = call("DELETE", "playlistItems", {"id": item_id})
            log("  WROTE delete", item_id, "err" if "__error" in w else "ok", "" if "__error" not in w else w)

def video_snippet(video_id, fields):
    r = call("GET", "videos", {"part": "snippet", "id": video_id})
    if "__error" in r or not r.get("items"): return log("FAIL video read", video_id, r)
    s = r["items"][0]["snippet"]
    log("BEFORE", video_id, "| tags", len(s.get("tags", [])), "| cat", s.get("categoryId"), "| desc", len(s.get("description", "")))
    if not APPLY:
        return log("WOULD set", video_id, json.dumps(fields, ensure_ascii=False)[:200])
    body = {"id": video_id, "snippet": {
        "title": s["title"],
        "description": fields.get("description", s.get("description", "")),
        "categoryId": fields.get("categoryId", s.get("categoryId", "28")),
        "tags": fields.get("tags", s.get("tags", [])),
        "defaultLanguage": s.get("defaultLanguage", "ar"),
    }}
    if s.get("defaultAudioLanguage"): body["snippet"]["defaultAudioLanguage"] = s["defaultAudioLanguage"]
    w = call("PUT", "videos", {"part": "snippet"}, body)
    log("WROTE video_snippet", video_id, "err" if "__error" in w else "ok", "" if "__error" not in w else w)
    if "__error" not in w:
        log("AFTER", video_id, "| tags", len(w["snippet"].get("tags", [])), "| cat", w["snippet"].get("categoryId"), "| desc", len(w["snippet"].get("description", "")))

log("MODE", "APPLY" if APPLY else "DRY RUN")
channel_snippet()
playlist_snippet()
playlist_add("bU3FUkQdZks")   # 27 Dec broadcast, never added
playlist_add("Xes2UGarLr0")   # 30 Dec broadcast, never added
playlist_dedupe()
video_snippet("Xes2UGarLr0", {"tags": SERIES_TAGS, "categoryId": "28"})
video_snippet("4TxDXyTrW0k", {"description": DESC_21DEC})
log("DONE")
