"""Set the channel About text to the new live hours: 6 PM to 10 PM, Cairo.

He moved the live himself at 01:07 on 1 Jan («والبث يبقى من الساعه 6:00 للساعه 10:00»),
so the About line that said 8 PM to midnight is now wrong in the other direction.

Two routes are attempted, in order, because channels.update part=snippet has been
refused on this channel with 400 ERROR_PART_UNEXPECTED:
 1 channels.update  part=snippet          {id, snippet{title, description}}
 2 channels.update  part=brandingSettings {id, brandingSettings{channel{description,...}}}
Each attempt is followed by a read-back of both snippet.description and
brandingSettings.channel.description, so "written" and "changed" stay separate words.
"""
import json, os, urllib.parse, urllib.request, urllib.error

CID = os.environ["YT_CLIENT_ID"]; SEC = os.environ["YT_CLIENT_SECRET"]; RT = os.environ["YT_REFRESH_TOKEN"]
APPLY = os.environ.get("FIX_APPLY", "").strip().lower() in ("1", "yes", "true")

DESC = """مدار الذكاء — برنامج يومي عن أخبار الذكاء الاصطناعي، أربع ساعات كل يوم من السادسة مساءً حتى العاشرة مساءً بتوقيت القاهرة.

أقسام الحلقة: نشرة أخبار الذكاء الاصطناعي بمصادرها، ثم «جرّبها» — أداة واحدة بتتجرب قدامك، ثم «حقيقة أو خرافة»، ثم أسئلة الناس من الشات.

قناة بيدو — مدار الذكاء"""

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
        return {"__error": e.code, "body": e.read().decode("utf-8", "replace")[:500]}

def log(*a): print(*a, flush=True)

def read_state(tag):
    r = call("GET", "channels", {"part": "snippet,brandingSettings", "mine": "true"})
    if "__error" in r:
        return log(tag, "read failed", r)
    it = r["items"][0]
    log(tag, "snippet.description:", json.dumps(it["snippet"].get("description", ""), ensure_ascii=False)[:220])
    log(tag, "branding.description:", json.dumps(it.get("brandingSettings", {}).get("channel", {}).get("description", ""), ensure_ascii=False)[:220])
    return it

log("MODE", "APPLY" if APPLY else "DRY RUN")
cur = read_state("BEFORE")
if not APPLY:
    log("WOULD set:", json.dumps(DESC, ensure_ascii=False))
else:
    cid = cur["id"]; sn = cur["snippet"]; bs = cur.get("brandingSettings", {})
    # route 1
    w1 = call("PUT", "channels", {"part": "snippet"}, {"id": cid, "snippet": {"title": sn["title"], "description": DESC}})
    log("ROUTE1 snippet:", "ok" if "__error" not in w1 else w1)
    read_state("AFTER1")
    # route 2
    ch = bs.get("channel", {})
    ch["description"] = DESC
    bs["channel"] = ch
    w2 = call("PUT", "channels", {"part": "brandingSettings"}, {"id": cid, "brandingSettings": bs})
    log("ROUTE2 brandingSettings:", "ok" if "__error" not in w2 else w2)
    read_state("AFTER2")
log("DONE")
