#!/usr/bin/env python3
"""Give tonight's push a fresh set of Drive file ids.

Why: Google Drive enforces a per-file download quota. A part pulled too many
times answers HTTP 200 with an HTML "Quota exceeded" page while every other
file still serves, and the push dies on a part that was fine yesterday. The fix
is a new id per night: copy each part, share the copy to anyone-with-link, and
prove the copy is fetchable and byte-identical before the manifest points at it.

Two modes, because the copy needs the Drive integration and the anonymous
fetch needs plain HTTP, and those live in different places:

  copy    tools google-drive copy + share for each part, recording the new ids.
          usage: freshen-parts.py copy OUT.json name:srcid:md5 [...]
  verify  fetch each copy with no session, compare md5 to the expected value,
          and fail on the first mismatch instead of carrying on.
          usage: freshen-parts.py verify COPIES.json [WORKDIR]

A fresh copy is PRIVATE by default: until it is shared it serves a sign-in HTML
page, so the share call is not optional and its result is checked.
"""
import hashlib, json, os, subprocess, sys, time, urllib.request

UA = {"User-Agent": "Mozilla/5.0 (compatible; bedo-live/1.0)"}


def die(msg):
    print("::error::freshen-parts: %s" % msg, flush=True)
    sys.exit(1)


def copy_mode(out_path, specs):
    rows, t0 = [], time.time()
    for spec in specs:
        name, src, md5 = spec.split(":")
        cp = subprocess.run(["tools", "google-drive", "copy", "--file-id", src,
                             "--new-name", name, "--json"], capture_output=True, text=True)
        if cp.returncode != 0:
            die("copy %s (%s) failed: %s" % (name, src, cp.stderr[:300]))
        new_id = json.loads(cp.stdout)["file"]["id"]
        sh = subprocess.run(["tools", "google-drive", "share", "--file-id", new_id,
                             "--type", "anyone", "--role", "reader", "--json"],
                            capture_output=True, text=True)
        if sh.returncode != 0:
            die("share %s (%s) failed: %s" % (name, new_id, sh.stderr[:300]))
        shared = json.loads(sh.stdout).get("shared")
        if not shared:
            die("share of %s (%s) did not report shared=true" % (name, new_id))
        rows.append({"name": name, "src": src, "new": new_id, "md5": md5})
        print("%s src=%s new=%s" % (name, src, new_id), flush=True)
    json.dump(rows, open(out_path, "w"), indent=1)
    el = time.time() - t0
    print("copied %d in %.1fs (%.2fs/part)" % (len(rows), el, el / max(len(rows), 1)), flush=True)


def verify_mode(copies_path, workdir="/tmp/verify"):
    rows = json.load(open(copies_path, encoding="utf-8"))
    os.makedirs(workdir, exist_ok=True)
    bad, t0 = [], time.time()
    for r in rows:
        url = "https://drive.google.com/uc?export=download&id=%s" % r["new"]
        path = os.path.join(workdir, r["name"])
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as resp:
                code, body = resp.getcode(), resp.read()
        except Exception as e:
            die("fetch of %s (%s) failed: %s" % (r["name"], r["new"], e))
        got = hashlib.md5(body).hexdigest()
        ok = (code == 200 and got == r["md5"] and not body.lstrip()[:15].lower().startswith(b"<!doctype"))
        print("%s http=%s bytes=%d md5=%s want=%s %s"
              % (r["name"], code, len(body), got, r["md5"], "OK" if ok else "MISMATCH"), flush=True)
        if not ok:
            bad.append(r["name"])
        else:
            open(path, "wb").close()  # the bytes are checked; do not keep 7 GB around
    el = time.time() - t0
    print("verified %d in %.1fs (%.2fs/part); %d bad" % (len(rows), el, el / max(len(rows), 1), len(bad)), flush=True)
    if bad:
        die("%d copies did not match: %s" % (len(bad), ", ".join(bad[:10])))


if __name__ == "__main__":
    if len(sys.argv) < 3:
        die("usage: copy OUT.json name:srcid:md5 [...] | verify COPIES.json [WORKDIR]")
    if sys.argv[1] == "copy":
        copy_mode(sys.argv[2], sys.argv[3:])
    elif sys.argv[1] == "verify":
        verify_mode(sys.argv[2], *sys.argv[3:4])
    else:
        die("unknown mode %r" % sys.argv[1])
