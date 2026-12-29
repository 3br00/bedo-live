#!/usr/bin/env python3
"""Set the scheduled start and the description on tonight's broadcast, or take it live.

Written 29 Dec, after the retitle path wrote an empty description over the
2,001-character one: the workflow input for the description defaults to an
empty string, and env() only falls back when a variable is absent, so
"blank keeps the current one" never happened.

MODE=set    never writes an empty description. An empty NEW_DESC means rebuild
            it from the meta through the same build_description() that created
            it; an empty NEW_START keeps the scheduled start the broadcast has.
MODE=golive calls liveBroadcasts/transition with broadcastStatus=live, the
            manual backstop for an auto-start that has not fired, and reads the
            lifecycle back afterwards.

env: MODE, BROADCAST_ID, META, DESC_BASE, NEW_START, NEW_DESC
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from yt_broadcast import build_description, die, env, load_json, token, try_call


def readback(tok, bid, tag):
    ok, rb = try_call(tok, "GET", "liveBroadcasts",
                      {"part": "id,snippet,status,contentDetails", "id": bid})
    if not ok:
        die("readback failed: %s" % rb)
    f = (rb.get("items") or [{}])[0]
    fsn = f.get("snippet") or {}
    fst = f.get("status") or {}
    fcd = f.get("contentDetails") or {}
    lines = ["%s id=%s" % (tag, f.get("id")),
             "%s title=%s" % (tag, fsn.get("title")),
             "%s title_chars=%d" % (tag, len(fsn.get("title") or "")),
             "%s description_chars=%d" % (tag, len(fsn.get("description") or "")),
             "%s scheduled=%s" % (tag, fsn.get("scheduledStartTime")),
             "%s privacy=%s" % (tag, fst.get("privacyStatus")),
             "%s lifecycle=%s" % (tag, fst.get("lifeCycleStatus")),
             "%s autoStart=%s" % (tag, fcd.get("enableAutoStart")),
             "%s boundStream=%s" % (tag, fcd.get("boundStreamId") or "NONE")]
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    for line in lines:
        print(line, flush=True)
        if summary:
            try:
                with open(summary, "a", encoding="utf-8") as fh:
                    fh.write("- %s\n" % line)
            except Exception:
                pass


def do_set(tok):
    bid = env("BROADCAST_ID")
    ok, cur = try_call(tok, "GET", "liveBroadcasts",
                       {"part": "id,snippet,status,contentDetails", "id": bid})
    if not ok:
        die("read of %s failed: %s" % (bid, cur))
    it = (cur.get("items") or [{}])[0]
    if not it.get("id"):
        die("broadcast %s not found" % bid)
    sn = it.get("snippet") or {}
    st = it.get("status") or {}
    desc = env("NEW_DESC", required=False, default="")
    if not desc:
        desc = build_description(
            load_json(env("META", required=False, default="show-meta.json")),
            env("DESC_BASE", required=False, default="desc/description-base.txt"))
    if not desc:
        die("refusing to write an empty description")
    start = env("NEW_START", required=False, default="") or sn.get("scheduledStartTime")
    body = {
        "id": bid,
        "snippet": {"title": sn.get("title"), "description": desc,
                    "scheduledStartTime": start},
        "status": {"privacyStatus": st.get("privacyStatus") or "public",
                   "selfDeclaredMadeForKids": False},
    }
    ok2, r2 = try_call(tok, "PUT", "liveBroadcasts", {"part": "id,snippet,status"}, body)
    if not ok2:
        die("update of %s failed: %s" % (bid, r2))
    readback(tok, bid, "SETB")


def do_golive(tok):
    bid = env("BROADCAST_ID")
    ok, cur = try_call(tok, "GET", "liveBroadcasts",
                       {"part": "id,status", "id": bid})
    if not ok:
        die("read of %s failed: %s" % (bid, cur))
    it = (cur.get("items") or [{}])[0]
    life = (it.get("status") or {}).get("lifeCycleStatus")
    print("GOLIVE before lifecycle=%s" % life, flush=True)
    if life == "live":
        print("GOLIVE already live, nothing to do", flush=True)
        readback(tok, bid, "GOLIVE")
        return
    if life != "ready":
        die("broadcast %s is %r, not ready - refusing to transition" % (bid, life))
    ok2, r2 = try_call(tok, "POST", "liveBroadcasts/transition",
                       {"part": "id,status", "broadcastStatus": "live", "id": bid})
    if not ok2:
        die("transition to live failed: %s" % r2)
    print("GOLIVE transition returned: %s" % (r2,), flush=True)
    readback(tok, bid, "GOLIVE")


def main():
    mode = env("MODE", required=False, default="set")
    tok = token()
    if mode == "golive":
        do_golive(tok)
    elif mode == "set":
        do_set(tok)
    else:
        die("MODE is %r, expected set or golive" % mode)


if __name__ == "__main__":
    main()
