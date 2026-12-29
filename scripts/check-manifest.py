#!/usr/bin/env python3
"""Preflight the manifest before a dry run: can the parts actually be served?

Two things have gone wrong on this show that this catches in seconds:
  - a manifest half-pointed at a Drive account that cannot serve the bytes, so
    the failure lands in the middle of the night instead of here;
  - a part that answers HTTP 200 with an HTML page instead of video.

It samples parts across the whole night rather than the first few, checks the
authuser parameter agrees everywhere, and fetches each sample anonymously,
comparing bytes and md5 against what the manifest itself declares.

usage: check-manifest.py MANIFEST.json [SAMPLES]
exit 0 only if every sample served exactly the declared bytes and md5.
"""
import hashlib, json, re, sys, urllib.request

UA = {"User-Agent": "Mozilla/5.0 (compatible; bedo-live/1.0)"}


def die(msg):
    print("::error::check-manifest: %s" % msg, flush=True)
    sys.exit(1)


path = sys.argv[1]
want = int(sys.argv[2]) if len(sys.argv) > 2 else 5
man = json.load(open(path, encoding="utf-8"))
items = man.get("items") or []
if not items:
    die("no items in %s" % path)

# spread the sample: first, last, and the rest evenly through the night
if want >= len(items):
    idx = list(range(len(items)))
else:
    step = (len(items) - 1) / float(want - 1) if want > 1 else 0
    idx = sorted({int(round(i * step)) for i in range(want)})

accounts = {}
bad = []
for i in idx:
    it = items[i]
    url = it.get("url") or ""
    m = re.search(r"/d/([A-Za-z0-9_-]{10,})", url)
    if not m:
        bad.append("%s: no file id in url" % it.get("name")); continue
    acc = re.search(r"authuser=([^&]+)", url)
    acc = acc.group(1) if acc else None
    accounts.setdefault(acc, 0)
    accounts[acc] += 1
    fetch = "https://drive.google.com/uc?export=download&id=%s" % m.group(1)
    try:
        with urllib.request.urlopen(urllib.request.Request(fetch, headers=UA), timeout=120) as r:
            code, ctype, body = r.getcode(), r.headers.get("Content-Type", ""), r.read()
    except Exception as e:
        bad.append("%s (%s): fetch failed: %s" % (it.get("name"), acc, e)); continue
    md5 = hashlib.md5(body).hexdigest()
    ok = (code == 200 and len(body) == it.get("bytes") and md5 == it.get("md5")
          and not body.lstrip()[:15].lower().startswith(b"<!doctype"))
    print("%-12s idx=%-4d authuser=%-28s http=%s bytes=%d/%d md5=%s %s"
          % (it.get("name"), i, acc, code, len(body), it.get("bytes", 0),
             "match" if md5 == it.get("md5") else "MISMATCH", "OK" if ok else "BAD"), flush=True)
    if not ok:
        bad.append("%s: http=%s bytes=%d/%d md5 %s, content-type %s"
                   % (it.get("name"), code, len(body), it.get("bytes", 0),
                      "match" if md5 == it.get("md5") else "mismatch", ctype))

print("sampled %d of %d parts; authuser values seen: %s"
      % (len(idx), len(items), {str(k): v for k, v in accounts.items()}), flush=True)
if None in accounts:
    bad.append("at least one sampled url carries no authuser parameter")
if len([a for a in accounts if a]) > 1:
    bad.append("the sampled urls name more than one Drive account: %s"
               % sorted(a for a in accounts if a))
if bad:
    die("manifest is not servable as written:\n  " + "\n  ".join(bad[:10]))
print("manifest OK: every sampled part served its declared bytes and md5", flush=True)
