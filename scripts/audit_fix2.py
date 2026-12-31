"""Second pass of channel fixes for @3brrhman, 31 Dec 2026: home sections and trailer.

Sections are the front door. The API reports zero channelSections today, so the home
page is whatever YouTube auto-arranges. Five curated rows, programme first, then
shorts, then the explainer playlist, then the series, then experiments.

Trailer: a non-subscriber currently meets lddfOCpZAIY, the full two-hour 25 Dec stream.
Set to is-t0-XJtIU (the 2060 film), main's call.

The banner image cannot be touched here: channels.update carries brandingSettings.image
.bannerExternalUrl as read-only output; the banner itself is set through channelBanners.
insert, which this script never calls. The before/after read proves it did not move.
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

TRAILER = "is-t0-XJtIU"

SECTIONS = [
    {"type": "singlePlaylist", "title": "", "position": 0,
     "playlists": ["PLDT9EAz792V4"]},                                    # مدار الذكاء — البرنامج اليومي
    {"type": "multiplePlaylists", "title": "شورتس", "position": 1,
     "playlists": ["PLRra0afAc3SY", "PLeCTqE0NuaEo"]},                    # أفضل الشورتس + حقائق في دقيقة
    {"type": "singlePlaylist", "title": "", "position": 2,
     "playlists": ["PLDCvVnYpe8KY"]},                                     # ليه وإزاي
    {"type": "multiplePlaylists", "title": "مسلسلات", "position": 3,
     "playlists": ["PLKniSjB33Ka8", "PLckmAC8G19mU", "PLQVlsTSUYjws",
                   "PLIbYHSce1ZbFH970Iq5kSyDPmbjGvdIX9", "PLL8uT8Otd2fU"]},
    {"type": "singlePlaylist", "title": "", "position": 4,
     "playlists": ["PLIbYHSce1ZbFLp67Nlp7x1Q2mE51BPsgQ"]},                # تجارب وأدوات
]

def log(*a): print(*a, flush=True)

def show_sections(tag):
    r = call("GET", "channelSections", {"part": "snippet,contentDetails", "mine": "true"})
    if "__error" in r:
        return log(tag, "read failed", r)
    log(tag, "sections:", len(r.get("items", [])))
    for s in r.get("items", []):
        sn = s["snippet"]
        log("  ", s["id"], "| pos", sn.get("position"), "| type", sn.get("type"),
            "| title", json.dumps(sn.get("title", ""), ensure_ascii=False),
            "| playlists", s.get("contentDetails", {}).get("playlists"))

def build_sections():
    show_sections("BEFORE")
    cur = call("GET", "channelSections", {"part": "snippet", "mine": "true"})
    have = len(cur.get("items", [])) if "__error" not in cur else -1
    log("existing sections:", have)
    if have >= 5:
        return log("SKIP inserts: the channel is already at the section limit, so the five have to replace what is there, not add to it")
    for s in SECTIONS:
        body = {"snippet": {"type": s["type"], "position": s["position"]},
                "contentDetails": {"playlists": s["playlists"]}}
        if s["title"]:
            body["snippet"]["title"] = s["title"]
        if not APPLY:
            log("WOULD insert section", json.dumps(body, ensure_ascii=False))
            continue
        w = call("POST", "channelSections", {"part": "snippet,contentDetails"}, body)
        log("WROTE section", s["type"], s["title"] or s["playlists"][0],
            "err" if "__error" in w else "ok", "" if "__error" not in w else w)
    show_sections("AFTER")

def set_trailer():
    r = call("GET", "channels", {"part": "brandingSettings", "mine": "true"})
    if "__error" in r: return log("FAIL branding read", r)
    bs = r["items"][0].get("brandingSettings", {})
    ch = bs.get("channel", {})
    log("BEFORE trailer:", repr(ch.get("unsubscribedTrailer")))
    log("BEFORE banner url:", (bs.get("image", {}) or {}).get("bannerExternalUrl", "")[:90])
    log("BEFORE channel title:", json.dumps(ch.get("title", ""), ensure_ascii=False))
    if not APPLY:
        return log("WOULD set trailer to", TRAILER)
    ch["unsubscribedTrailer"] = TRAILER
    bs["channel"] = ch
    w = call("PUT", "channels", {"part": "brandingSettings"}, {"id": r["items"][0]["id"], "brandingSettings": bs})
    log("WROTE trailer", "err" if "__error__" in w or "__error" in w else "ok", "" if "__error" not in w else w)
    a = call("GET", "channels", {"part": "brandingSettings", "mine": "true"})
    if "__error" not in a:
        bs2 = a["items"][0].get("brandingSettings", {})
        log("AFTER trailer:", repr(bs2.get("channel", {}).get("unsubscribedTrailer")))
        log("AFTER banner url:", (bs2.get("image", {}) or {}).get("bannerExternalUrl", "")[:90])

log("MODE", "APPLY" if APPLY else "DRY RUN")
build_sections()
set_trailer()
log("DONE")
