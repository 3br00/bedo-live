import json, os, sys, urllib.request, urllib.parse, urllib.error

CID = os.environ.get("YT_CLIENT_ID", "")
CSEC = os.environ.get("YT_CLIENT_SECRET", "")
RT = os.environ.get("YT_REFRESH_TOKEN", "")
TASK = os.environ.get("TASK", "")
try:
    PAYLOAD = json.loads(os.environ.get("PAYLOAD", "") or "{}")
except Exception:
    PAYLOAD = {}


def token():
    data = urllib.parse.urlencode({
        "client_id": CID, "client_secret": CSEC,
        "refresh_token": RT, "grant_type": "refresh_token",
    }).encode()
    r = urllib.request.urlopen("https://oauth2.googleapis.com/token", data=data, timeout=30)
    return json.load(r)["access_token"]


TOK = token()


def call(method, path, params=None, body=None):
    url = "https://www.googleapis.com/youtube/v3/" + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", "Bearer " + TOK)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        return json.load(urllib.request.urlopen(req, timeout=60))
    except urllib.error.HTTPError as e:
        return {"__error": e.code, "body": e.read().decode("utf-8", "replace")[:400]}


def show_sections():
    r = call("GET", "channelSections", {"part": "snippet,contentDetails", "mine": "true"})
    if "__error" in r:
        print("LIST_ERR", r)
        return
    items = r.get("items", [])
    print("SECTIONS", len(items))
    for s in items:
        sn = s.get("snippet", {})
        cd = s.get("contentDetails", {}) or {}
        print("SEC", s["id"], "| type:", sn.get("type"), "| pos:", sn.get("position"),
              "| playlists:", cd.get("playlists"), "| title:", json.dumps(sn.get("title", ""), ensure_ascii=False))


def set_positions():
    plan = PAYLOAD.get("positions", [])
    for step in plan:
        sid = step["id"]
        pos = int(step["position"])
        cur = call("GET", "channelSections", {"part": "snippet,contentDetails", "id": sid})
        if "__error" in cur or not cur.get("items"):
            print("GET_ERR", sid, cur)
            continue
        s = cur["items"][0]
        sn = s.get("snippet", {})
        body = {
            "id": sid,
            "snippet": {
                "type": sn.get("type", "singlePlaylist"),
                "position": pos,
            },
        }
        if sn.get("title"):
            body["snippet"]["title"] = sn["title"]
        cd = s.get("contentDetails") or {}
        if cd.get("playlists"):
            body["contentDetails"] = {"playlists": cd["playlists"]}
        w = call("PUT", "channelSections", {"part": "snippet,contentDetails"}, body)
        if "__error" in w:
            print("WRITE_ERR", sid, pos, w)
        else:
            print("WRITE_OK", sid, "-> pos", pos)


def fill_section():
    sid = PAYLOAD["sectionId"]
    pl = PAYLOAD["playlistId"]
    pos = int(PAYLOAD.get("position", 2))
    body = {
        "id": sid,
        "snippet": {"type": "singlePlaylist", "position": pos},
        "contentDetails": {"playlists": [pl]},
    }
    w = call("PUT", "channelSections", {"part": "snippet,contentDetails"}, body)
    if "__error" in w:
        print("WRITE_ERR", sid, w)
    else:
        print("WRITE_OK", sid, "-> singleplaylist", pl, "pos", pos)


def playlist_desc():
    pid = PAYLOAD["playlistId"]
    desc = PAYLOAD["description"]
    cur = call("GET", "playlists", {"part": "snippet", "id": pid})
    if "__error" in cur or not cur.get("items"):
        print("GET_ERR", pid, cur)
        return
    sn = cur["items"][0]["snippet"]
    print("BEFORE", json.dumps(sn.get("description", ""), ensure_ascii=False))
    body = {"id": pid, "snippet": {"title": sn["title"], "description": desc}}
    w = call("PUT", "playlists", {"part": "snippet"}, body)
    if "__error" in w:
        print("WRITE_ERR", pid, w)
        return
    print("WRITE_OK")
    v = call("GET", "playlists", {"part": "snippet", "id": pid})
    got = v["items"][0]["snippet"].get("description", "") if v.get("items") else ""
    print("AFTER len:", len(got), "match:", got == desc)
    print("AFTER_TEXT:", json.dumps(got, ensure_ascii=False))


def channel_desc():
    ch = call("GET", "channels", {"part": "snippet", "mine": "true"})
    if "__error" in ch or not ch.get("items"):
        print("GET_ERR", ch)
        return
    sn = ch["items"][0]["snippet"]
    print("BEFORE_LEN", len(sn.get("description", "")))
    print("BEFORE:", json.dumps(sn.get("description", ""), ensure_ascii=False))
    if PAYLOAD.get("description") is None:
        return
    w = call("PUT", "channels", {"part": "brandingSettings"},
             {"id": ch["items"][0]["id"],
              "brandingSettings": {"channel": {"description": PAYLOAD["description"]}}})
    if "__error" in w:
        print("WRITE_ERR", w)
        return
    print("WRITE_OK")
    v = call("GET", "channels", {"part": "snippet", "mine": "true"})
    got = v["items"][0]["snippet"].get("description", "") if v.get("items") else ""
    print("AFTER len:", len(got), "match:", got == PAYLOAD["description"])


if TASK == "sections":
    show_sections()
elif TASK == "set_positions":
    set_positions()
    show_sections()
elif TASK == "fill_section":
    fill_section()
    show_sections()
elif TASK == "playlist_desc":
    playlist_desc()
elif TASK == "channel_desc":
    channel_desc()
else:
    print("UNKNOWN_TASK", TASK)
