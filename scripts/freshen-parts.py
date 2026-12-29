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
import hashlib, json, os, re, subprocess, sys, time, urllib.request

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
    good = [r for r in rows if r["name"] not in bad]
    vpath = copies_path + ".verified.json"
    json.dump(good, open(vpath, "w"), indent=1)
    el = time.time() - t0
    print("verified %d in %.1fs (%.2fs/part); %d bad; passed list at %s"
          % (len(rows), el, el / max(len(rows), 1), len(bad), vpath), flush=True)
    if bad:
        die("%d copies did not match: %s" % (len(bad), ", ".join(bad[:10])))


def rewrite_mode(manifest_path, copies_path, out_path, verified_path=None):
    """Point the manifest at the copies. Nothing else moves: every md5, the
    byte counts, the order and the aggregate expected_parts_md5 are untouched,
    because copying a file does not change its bytes. Only url changes."""
    man = json.load(open(manifest_path, encoding="utf-8"))
    rows = json.load(open(copies_path, encoding="utf-8"))
    verified_path = verified_path or (copies_path + ".verified.json")
    verified = {r["new"] for r in json.load(open(verified_path, encoding="utf-8"))}
    by_name = {r["name"]: r for r in rows}
    original = {it.get("name"): it.get("url") for it in man["items"]}
    original_count = len(man["items"])
    before_md5s = [it.get("md5") for it in man["items"]]
    before_agg = man.get("expected_parts_md5")
    replaced = 0
    for it in man["items"]:
        r = by_name.get(it.get("name"))
        if not r:
            continue
        if it.get("md5") != r["md5"]:
            die("%s: manifest md5 %s but the copy was recorded against %s"
                % (it["name"], it.get("md5"), r["md5"]))
        if r["new"] not in verified:
            die("%s: copy %s was never verified anonymously - refusing to point the manifest at it"
                % (it["name"], r["new"]))
        it["url"] = "https://drive.google.com/file/d/%s/view" % r["new"]
        replaced += 1
    after_md5s = [it.get("md5") for it in man["items"]]
    if before_md5s != after_md5s:
        die("the rewrite changed a per-part md5 - refusing to write")
    if man.get("expected_parts_md5") != before_agg:
        die("the rewrite changed expected_parts_md5 - refusing to write")
    if replaced != len(rows):
        die("%d copies but only %d matched a manifest entry by name" % (len(rows), replaced))
    # pretty-printed on purpose: a single-line 178 KB file cannot be committed
    # through the GitHub editor, a pretty-printed one can.
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(man, f, ensure_ascii=False, indent=1)
    # Re-read what was actually written and check it, rather than trusting the
    # object still in memory. A rewrite that silently drops or duplicates a part
    # would otherwise surface as a missing twenty seconds at 21:14.
    back = json.load(open(out_path, encoding="utf-8"))
    if len(back["items"]) != original_count:
        die("the written manifest has %d items, the original had %d"
            % (len(back["items"]), original_count))
    if [it.get("name") for it in back["items"]] != [it.get("name") for it in man["items"]]:
        die("the written manifest's part order differs from the original")
    changed = 0
    for it in back["items"]:
        url = it.get("url") or ""
        m = re.search(r"/d/([A-Za-z0-9_-]{10,})", url)
        if not m:
            die("%s has no readable file id after the rewrite: %r" % (it.get("name"), url[:80]))
        fid = m.group(1)
        if fid in verified:
            changed += 1
            continue
        if original.get(it.get("name")) != url:
            die("%s points at %s, which is neither a verified copy nor its original"
                % (it.get("name"), fid))
    if changed != replaced:
        die("read back %d copy urls but rewrote %d" % (changed, replaced))
    print("rewrote %d of %d urls, all verified; read back %d items in the original order; "
          "expected_parts_md5 unchanged at %s; wrote %s"
          % (replaced, original_count, len(back["items"]), before_agg, out_path), flush=True)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        die("usage: copy OUT.json name:srcid:md5 [...] | verify COPIES.json [WORKDIR] | rewrite MANIFEST COPIES OUT.json")
    if sys.argv[1] == "copy":
        copy_mode(sys.argv[2], sys.argv[3:])
    elif sys.argv[1] == "rewrite":
        rewrite_mode(sys.argv[2], sys.argv[3], sys.argv[4], *sys.argv[5:6])
    elif sys.argv[1] == "verify":
        verify_mode(sys.argv[2], *sys.argv[3:4])
    else:
        die("unknown mode %r" % sys.argv[1])
