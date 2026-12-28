#!/usr/bin/env python3
"""
Live overlay for the daily-show stream: YouTube live chat + subscriber counter.

One process renders ONE transparent RGBA region (560x830) at a fixed frame rate
and writes the raw frames into one FIFO. ffmpeg reads that FIFO as a second
input, composites it onto the master and pushes to YouTube.

Design rules
------------
* The render loop NEVER waits on the network. Network work lives in daemon
  threads with hard timeouts; when the API is down the content goes stale, the
  badge says so, and frames keep flowing at the fixed fps.
* ffmpeg's overlay defaults to eof_action=repeat, so if this process dies the
  last frame is held and the stream keeps going.
* No credentials are used. Live chat is read from the same public endpoint the
  youtube.com watch page uses; the subscriber number is the public number the
  channel page shows, and the card says how old it is.
* Two fonts, chosen per word: DejaVu Sans for Latin/digits/arrows, Noto Naskh
  Arabic for Arabic. A word is never split across the two.

Usage
-----
  python3 live_overlay.py --pipe /tmp/overlay.pipe --channel @3brrhman --fps 10

  # proof/demo helpers
  --sim-subs "6:396,11:397,16:396,22:399"   # scripted counter changes
  --duration 30                             # exit after N seconds
  --video-id ID                             # skip channel->live resolution
  --pipe none --dump-dir DIR                # no FIFO, write PNG frames instead
"""

import argparse
import datetime
import email.utils
import json
import os
import re
import sys
import threading
import time
from collections import deque

from PIL import Image, ImageDraw, ImageFont

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")

W, H = 560, 830          # overlay region, composited at 1340:60 on 1080p
SUBS_H = 150
CHAT_Y = 140

LATIN = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
]
LATIN_B = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
]
ARABIC = [
    "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]
ARABIC_B = [
    "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]

# Emoji have no glyph in either font; drop them so text stays clean.
EMOJI = re.compile("[\U0001F000-\U0001FAFF\U00002600-\U000027BF"
                   "\U0001F1E6-\U0001F1FF\uFE0F\u200D]+")
BAD_WORDS = {"fuck", "shit", "bitch", "cunt", "nigger", "nigga", "faggot",
             "rape", "kys"}
AR_RE = re.compile("[\u0600-\u06FF]")


def log(**kw):
    kw["t"] = round(time.time(), 3)
    print(json.dumps(kw, ensure_ascii=False), file=sys.stderr, flush=True)


def load_font(paths, size):
    for p in paths:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    return ImageFont.load_default()


try:
    from zoneinfo import ZoneInfo
    CAIRO = ZoneInfo("Africa/Cairo")
except Exception:                      # no tzdata on the box: Cairo is +02:00
    CAIRO = datetime.timezone(datetime.timedelta(hours=2))

AR_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")

# Noto Naskh Arabic has no Latin punctuation at all: it draws a box for ? ; ( ) - /
# and for the ellipsis. A word that is Arabic is set in that font, so those
# characters are mapped to their Arabic forms before the word is measured.
AR_FIX = {"?": "؟", ";": "؛", "%": "٪", "(": "", ")": "",
          "-": " ", "/": " ", "…": ".", "▲": "", "▼": ""}


def ar_digits(s):
    """Latin digits -> the Arabic-Indic digits the programme's own cards use."""
    return s.translate(AR_DIGITS)


def fix_arabic_words(s):
    out = []
    for w in s.split(" "):
        if AR_RE.search(w):
            for a, b in AR_FIX.items():
                w = w.replace(a, b)
            w = w.strip()
        if w:
            out.append(w)
    return " ".join(out)


# --- a character the drawing face cannot draw is a box on air -------------- #
# Noto Naskh has no Latin punctuation (U+2014 and friends). A chat message can
# glue any character to an Arabic word, and that routes the whole word to that
# face, which then draws a box. Nothing else in this file draws unbounded text,
# so the fix lives in clean_text alone: a character the face that will draw its
# word has no glyph for becomes a space. A glyph is "missing" when it renders
# exactly like the font's own notdef box (U+E000, which neither face maps).
_NOTDEF = "\ue000"
_GLYPH_OK = {}


def face_table(arabic, bold=True):
    return (ARABIC_B if bold else ARABIC) if arabic else (LATIN_B if bold else LATIN)


def _draws(path, ch, size=21):
    # True when this face draws something of its own for ch. Compares the
    # character's bitmap with the same face's notdef box, rendered the same way.
    # getmask() returns a bare ImagingCore on current Pillow, so the comparison
    # goes through a real image and works on any Pillow version.
    key = (path, ch)
    if key not in _GLYPH_OK:
        try:
            f = load_font([path], size)

            def render(c):
                im = Image.new("L", (size * 4, size * 4), 0)
                ImageDraw.Draw(im).text((0, 0), c, font=f, fill=255)
                return im.tobytes()

            _GLYPH_OK[key] = (render(ch) != render(_NOTDEF)) or not ch.strip()
        except Exception as e:
            # fail open (keep the character) but say so, so a box on air can be
            # traced to a broken check rather than to nothing at all
            log(event="glyph_check_failed", path=path, char="U+%04X" % ord(ch), error=str(e)[:120])
            _GLYPH_OK[key] = True
    return _GLYPH_OK[key]


def sanitise_words(s):
    out = []
    for w in s.split(" "):
        if not w:
            continue
        f = load_font(face_table(bool(AR_RE.search(w))), 21)
        path = getattr(f, "path", None)
        if path is None or all(_draws(path, c) for c in w):
            out.append(w)
            continue
        w2 = "".join(c if _draws(path, c) else " " for c in w).strip()
        if w2:
            out.append(w2)
    return " ".join(out)


def clock_text(now, digits="arabic"):
    # The programme clock: true Cairo wall time, HH:MM. Drawn from the wall clock
    # at the moment of drawing, never from a frame count and never from the
    # master's position: a reconnect restarts the master from its first frame, so
    # both of those rewind while the night does not. Past midnight it reads 00:0x,
    # which is the truth; a position clock reading 20:00 at half past midnight
    # would be a lie on screen.
    t = datetime.datetime.fromtimestamp(now, CAIRO).strftime("%H:%M")
    return ar_digits(t) if digits == "arabic" else t


def cairo_now():
    return datetime.datetime.now(CAIRO)


def clean_text(s, limit=180):
    s = EMOJI.sub("", s or "").replace("\u200b", "")
    s = re.sub(r"https?://\S+", "[link]", s)
    s = re.sub(r"\s+", " ", s).strip()
    s = fix_arabic_words(s)
    s = sanitise_words(s)
    if len(s) > limit:
        s = s[: limit - 2] + ".."
    return s


def is_clean(s):
    low = s.lower()
    return not any(w in low for w in BAD_WORDS)


def http_get(url, timeout=12):
    import urllib.request
    req = urllib.request.Request(url, headers={
        "user-agent": UA, "accept-language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.geturl(), r.read().decode("utf-8", "replace")


def http_post_json(url, payload, timeout=12):
    import urllib.request
    data = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, headers={
        "user-agent": UA, "content-type": "application/json",
        "origin": "https://www.youtube.com",
        "accept-language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


# --------------------------------------------------------------------------- #
# state shared by the network threads and the render loop
# --------------------------------------------------------------------------- #
class State:
    def __init__(self, channel):
        self.lock = threading.Lock()
        self.channel = channel
        self.messages = deque(maxlen=40)     # (seq, author, text, ts)
        self.seq = 0
        self.subs = None
        self.subs_delta = 0
        self.subs_changed_at = 0.0
        self.chat_ok_at = 0.0
        self.chat_error = "starting"
        self.subs_ok_at = 0.0
        self.video_id = None
        self.seen = deque(maxlen=400)

    def add_message(self, author, text):
        with self.lock:
            if text in self.seen:
                return
            self.seen.append(text)
            self.seq += 1
            self.messages.append((self.seq, author, text, time.time()))
            self.chat_ok_at = time.time()
            self.chat_error = None

    def set_subs(self, value):
        with self.lock:
            now = time.time()
            if self.subs is None:
                self.subs = value
            elif value != self.subs:
                self.subs_delta = 1 if value > self.subs else -1
                self.subs = value
                self.subs_changed_at = now
            self.subs_ok_at = now

    def snapshot(self):
        with self.lock:
            return (list(self.messages), self.subs, self.subs_delta,
                    self.subs_changed_at, self.chat_ok_at, self.chat_error,
                    self.subs_ok_at)


# --------------------------------------------------------------------------- #
# live chat (public endpoint, no OAuth)
# --------------------------------------------------------------------------- #
def pick_chat_token(html):
    """Continuation for the video's live chat.

    The watch page carries the initial continuation that the endpoint accepts.
    The mode-switch ("Top chat" / "Live chat") reload tokens in ytInitialData
    are rejected with HTTP 400, so they are not used.
    """
    m = (re.search(r'"invalidationContinuationData":\{"continuation":"([^"]+)"', html)
         or re.search(r'"continuation":"([^"]{40,})"', html))
    return m.group(1) if m else None


def resolve_video_id(state, forced=None):
    if forced:
        state.video_id = forced
        return forced
    url = f"https://www.youtube.com/{state.channel}/live"
    try:
        final, html = http_get(url)
    except Exception as e:
        log(event="resolve_fail", error=str(e)[:160])
        return None
    m = re.search(r"[?&]v=([A-Za-z0-9_-]{11})", final)
    if m:
        state.video_id = m.group(1)
        log(event="resolved", video_id=state.video_id, via="redirect")
        return state.video_id
    # Only trust a video id from the page when that page says it is live now;
    # otherwise the channel page would hand us an ordinary upload.
    if '"isLiveNow":true' in html or '"isLive":true' in html:
        m = re.search(r'"videoId":"([A-Za-z0-9_-]{11})"', html)
        if m:
            state.video_id = m.group(1)
            log(event="resolved", video_id=state.video_id, via="page")
            return state.video_id
    log(event="resolve_none", final_url=final[:120])
    return None


def chat_thread(state, forced_video):
    import urllib.error
    backoff = 2
    while True:
        try:
            vid = state.video_id or resolve_video_id(state, forced_video)
            if not vid:
                with state.lock:
                    state.chat_error = "channel is not live"
                time.sleep(15)
                continue
            _, html = http_get(f"https://www.youtube.com/watch?v={vid}")
            key = (re.search(r'"INNERTUBE_API_KEY":"([^"]+)"', html) or [None, ""])[1]
            ver = (re.search(r'"INNERTUBE_CLIENT_VERSION":"([^"]+)"', html) or [None, ""])[1]
            token = pick_chat_token(html)
            if not token:
                with state.lock:
                    state.chat_error = "no live chat on this video"
                state.video_id = None
                time.sleep(15)
                continue
            log(event="chat_open", video_id=vid)
            ctx = {"client": {"clientName": "WEB",
                              "clientVersion": ver or "2.20240101.00.00",
                              "hl": "en", "gl": "US"}}
            while True:
                url = ("https://www.youtube.com/youtubei/v1/live_chat/get_live_chat"
                       f"?key={key}&prettyPrint=false")
                j = http_post_json(url, {"context": ctx, "continuation": token})
                cont = (j.get("continuationContents") or {}).get("liveChatContinuation") or {}
                acts = cont.get("actions") or []
                added = 0
                for act in acts:
                    item = (act.get("addChatItemAction") or {}).get("item") or {}
                    r = (item.get("liveChatTextMessageRenderer")
                         or item.get("liveChatPaidMessageRenderer")
                         or item.get("liveChatMembershipItemRenderer"))
                    if not r:
                        continue
                    author = (r.get("authorName") or {}).get("simpleText") or ""
                    runs = (r.get("message") or {}).get("runs") or []
                    raw = "".join(x.get("text", "") for x in runs) or \
                        (r.get("message") or {}).get("simpleText", "")
                    text = clean_text(raw)
                    if text and is_clean(text):
                        state.add_message(author.lstrip("@")[:24], text)
                        added += 1
                log(event="poll", actions=len(acts), added=added,
                    queued=len(state.messages))
                nxt, wait = None, 2.0
                for c in cont.get("continuations") or []:
                    icd = c.get("invalidationContinuationData") or {}
                    tcd = c.get("timedContinuationData") or {}
                    nxt = icd.get("continuation") or tcd.get("continuation") or nxt
                    wait = 2.0          # fixed cadence: the server's advice is 10s+
                if not nxt:
                    raise RuntimeError("chat continuation ended")
                token = nxt
                backoff = 2
                time.sleep(wait)
        except (urllib.error.URLError, urllib.error.HTTPError, OSError) as e:
            with state.lock:
                state.chat_error = f"network: {type(e).__name__}"
            log(event="chat_error", error=str(e)[:160])
            time.sleep(backoff)
            backoff = min(30, backoff * 2)
        except Exception as e:
            with state.lock:
                state.chat_error = f"{type(e).__name__}"
            log(event="chat_error", error=str(e)[:160])
            time.sleep(3)


# --------------------------------------------------------------------------- #
# subscriber count (public number on the channel page)
# --------------------------------------------------------------------------- #
# YouTube moved the count: the channel page no longer carries subscriberCountText,
# it carries an accessibilityLabel like "407 subscribers, 341 videos". Keep both.
SUBS_RE = re.compile(r'"accessibilityLabel":"([\d][\d.,]*)\s*([KMB]?)\s*subscribers?')
SUBS_RE_LEGACY = re.compile(r'"([\d][\d.,]*)\s*([KMB]?)\s*subscribers?"')


def parse_count(num, suffix):
    return int(round(float(num.replace(",", "")) *
                     {"": 1, "K": 1e3, "M": 1e6, "B": 1e9}[suffix]))


def subs_thread(state, interval):
    while True:
        try:
            _, html = http_get(f"https://www.youtube.com/{state.channel}?hl=en")
            m = SUBS_RE.search(html) or SUBS_RE_LEGACY.search(html)
            if m:
                state.set_subs(parse_count(m.group(1), m.group(2)))
                log(event="subs", value=state.subs)
            else:
                with state.lock:
                    state.subs_ok_at = 0.0
                log(event="subs_none")
        except Exception as e:
            with state.lock:
                state.subs_ok_at = 0.0
            log(event="subs_error", error=str(e)[:160])
        time.sleep(interval)


# --------------------------------------------------------------------------- #
# rendering: per-word font choice, RTL for Arabic lines
# --------------------------------------------------------------------------- #
class Renderer:
    def __init__(self):
        self.cache = {}
        self.fonts = {}
        self._clock_txt = None
        self._clock_font = None
        self._clock_w = 0.0

    def f(self, size, arabic, bold=True):
        key = (size, arabic, bold)
        if key not in self.fonts:
            self.fonts[key] = load_font(face_table(arabic, bold), size)
        return self.fonts[key]

    def word_font(self, word, size, bold=True):
        return self.f(size, bool(AR_RE.search(word)), bold)

    def wrap(self, words, max_w, size, bold=True):
        """Split words into lines; return [(line_words, is_rtl)]."""
        lines, cur, cur_w = [], [], 0.0
        space = self.f(size, False, bold).getlength(" ")
        for w in words:
            ww = self.word_font(w, size, bold).getlength(w)
            add = ww + (space if cur else 0)
            if cur and cur_w + add > max_w:
                lines.append(cur)
                cur, cur_w = [w], ww
            else:
                cur.append(w)
                cur_w += add
        if cur:
            lines.append(cur)
        out = []
        for ln in lines:
            rtl = bool(AR_RE.search(ln[0])) if ln else False
            out.append((ln, rtl))
        return out

    def draw_line(self, d, words, rtl, y, size, fill, x_left, x_right, bold=True):
        space = self.f(size, False, bold).getlength(" ")
        if rtl:
            x = x_right
            for w in words:
                fnt = self.word_font(w, size, bold)
                ww = fnt.getlength(w)
                x -= ww
                d.text((x, y), w, font=fnt, fill=fill)
                x -= space
        else:
            x = x_left
            for w in words:
                fnt = self.word_font(w, size, bold)
                d.text((x, y), w, font=fnt, fill=fill)
                x += fnt.getlength(w) + space

    def bubble(self, author, text):
        key = (author, text)
        if key in self.cache:
            return self.cache[key]
        BW = W - 24
        inner = BW - 24
        lines = self.wrap(text.split(" "), inner, 21)[:3]
        bh = 30 + 26 * len(lines) + 12
        img = Image.new("RGBA", (BW, bh), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([0, 0, BW - 1, bh - 1], radius=12,
                            fill=(12, 14, 20, 210), outline=(70, 80, 100, 150), width=1)
        alines = self.wrap(author.split(" "), inner, 17)
        if alines:
            self.draw_line(d, alines[0][0], alines[0][1], 6, 17,
                           (120, 200, 255, 255), 12, BW - 12)
        y = 29
        for words, rtl in lines:
            self.draw_line(d, words, rtl, y, 21, (240, 242, 246, 255), 12, BW - 12)
            y += 26
        self.cache[key] = img
        if len(self.cache) > 300:
            self.cache.clear()
        return img

    def frame(self, state, now, hide_chat=False):
        msgs, subs, delta, changed, ok_at, err, subs_ok = state.snapshot()
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)

        # ---- live badge and subscriber count (top strip) -------------------- #
        # One مباشر badge for the whole picture, and it lives here. The chat
        # panel below carries the words and the connection state, nothing else.
        # No clock on the picture on purpose. The overlay used to burn real
        # Cairo time here, which counts from when the push starts, so on 27 Dec
        # it sat about a minute behind the programme's own clock all night and
        # looked like two clocks disagreeing. The programme's clock is the only
        # time on screen. One clock cannot disagree with itself.
        STRIP = CHAT_Y - 24
        d.rounded_rectangle([0, 0, W - 1, STRIP], radius=18,
                            fill=(6, 8, 12, 190), outline=(90, 100, 120, 120), width=2)
        d.rounded_rectangle([14, 12, 92, 40], radius=8, fill=(220, 30, 45, 235))
        pw = self.wrap("مباشر".split(" "), 70, 15)[0]
        self.draw_line(d, pw[0], pw[1], 17, 15, (255, 255, 255, 255), 26, 88)
        # The programme clock sits beside the badge, one unit with it, and the
        # subscriber count keeps the top right. True Cairo wall time, recomputed
        # every frame, so a slow tick or a stalled network call cannot make it
        # drift or freeze: the next frame simply draws the right time again.
        ctxt = clock_text(now, CLOCK_DIGITS) if CLOCK_ON else None
        if ctxt != self._clock_txt:
            self._clock_txt = ctxt
            self._clock_font = self.f(CLOCK_SIZE, False, True)
            self._clock_w = self._clock_font.getlength(ctxt) if ctxt else 0.0
        if CLOCK_ON and self._clock_font is not None:
            d.text((104, 17), ctxt, font=self._clock_font, fill=(235, 238, 244, 255))
        # Subscriber count, top right where the clock used to be. Nothing on
        # the picture that is not true: no placeholder dash while the first
        # count is still in flight, the line simply appears with the number.
        if subs is not None:
            sline = ("المشتركون "
                     + ar_digits(str(subs)))
            scol = (235, 238, 244, 255) if (subs_ok and (now - subs_ok) < 180) else (150, 165, 185, 255)
            sw = self.wrap(sline.split(" "), 200, 17)[0]
            self.draw_line(d, sw[0], sw[1], 54, 17, scol, W - 218, W - 18)
        if delta and changed and (now - changed) < 600:
            dtxt = ("+ " if delta > 0 else "- ") + ar_digits(str(abs(delta)))
            dcol = (70, 220, 120, 255) if delta > 0 else (255, 120, 110, 255)
            d.text((W - 262, 56), dtxt, font=self.f(15, False, True), fill=dcol)

        # ---- chat panel (dropped on the end card) -------------------------- #
        if not hide_chat:
            # ---- chat panel --------------------------------------------------- #
            top = CHAT_Y
            d.rounded_rectangle([0, top, W - 1, H - 1], radius=18,
                                fill=(6, 8, 12, 170), outline=(90, 100, 120, 120), width=2)
            hw = self.wrap("الشات الحي".split(" "), 200, 15)[0]
            self.draw_line(d, hw[0], hw[1], top + 17, 15, (215, 222, 232, 255), 16, 220)
            stale = (now - ok_at) > 20 if ok_at else True
            if stale:
                blink = int(now * 2) % 2 == 0
                col2 = (255, 190, 60, 255) if blink else (140, 110, 40, 255)
                d.ellipse([W - 178, top + 20, W - 166, top + 32], fill=col2)
                sw = self.wrap("بنحاول نوصل تاني".split(" "), 150, 15)[0]
                self.draw_line(d, sw[0], sw[1], top + 17, 15, col2, W - 158, W - 16)
            else:
                d.ellipse([W - 100, top + 20, W - 88, top + 32], fill=(70, 220, 120, 255))
                cw = self.wrap("متصل".split(" "), 70, 15)[0]
                self.draw_line(d, cw[0], cw[1], top + 17, 15, (150, 200, 170, 255), W - 80, W - 16)

            y = H - 16
            shown = 0
            for seq, author, text, ts in reversed(msgs):
                b = self.bubble(author, text)
                y -= b.height
                if y < top + 54:
                    break
                x, alpha = 12, 255
                a = now - ts
                if a < 0.35:                       # slide-in from the right
                    k = a / 0.35
                    x = 12 + int(46 * (1 - k) ** 2)
                    alpha = int(255 * (0.25 + 0.75 * k))
                if alpha < 255:
                    b = b.copy()
                    b.putalpha(b.split()[3].point(lambda v: v * alpha // 255))
                img.alpha_composite(b, (x, y))
                y -= 8
                shown += 1
                if shown >= 7:
                    break
            if not msgs:
                ew = self.wrap("مستنيين أول رسالة".split(" "), W - 60, 16)[0]
                self.draw_line(d, ew[0], ew[1], H - 70, 16, (150, 160, 180, 255), 20, W - 20)
        return img


def open_pipe(path):
    if not os.path.exists(path):
        os.mkfifo(path)
        log(event="fifo_created", path=path)
    f = open(path, "wb", buffering=0)
    log(event="pipe_open", path=path)
    return f


CLOCK_DIGITS = "arabic"
CLOCK_ON = True
CLOCK_SIZE = 18


def clock_skew_check(timeout=5.0):
    # Compare the box clock with an HTTP Date header once, log it, never correct
    # it. A runner is NTP-disciplined, so this should be a second or two. If it is
    # not, the clock on screen is wrong and the honest response is to say so in the
    # log, not to quietly add an offset that nobody can see.
    import urllib.request
    try:
        req = urllib.request.Request("https://www.youtube.com/", method="HEAD",
                                     headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            date = r.headers.get("Date")
        if not date:
            log(event="clock_skew", ok=False, reason="no Date header")
            return None
        remote = email.utils.parsedate_to_datetime(date).timestamp()
        skew = time.time() - remote
        log(event="clock_skew", seconds=round(skew, 2), ok=abs(skew) <= 5.0)
        if abs(skew) > 5.0:
            print("::warning::the box clock is %.1fs from the HTTP Date header - the on-screen clock will be wrong by that much" % skew, flush=True)
        return skew
    except Exception as e:
        log(event="clock_skew", ok=False, error=str(e)[:120])
        return None


def clock_self_test(digits="arabic"):
    # Prove the clock before a build is dispatched. Returns 0 or 1. Checks the
    # boundaries a night crosses: the minute before air, the hour, the last minute
    # of the night, midnight, and that a minute later reads a minute later. Also
    # checks the drawn width is non-zero: a clock drawing nothing is a silent
    # failure rather than a visible one.
    def at(y, mo, d, h, mi, s):
        return datetime.datetime(y, mo, d, h, mi, s, tzinfo=CAIRO).timestamp()

    cases = [
        ("minute before air", at(2026, 12, 28, 19, 59, 59), "19:59"),
        ("air", at(2026, 12, 28, 20, 0, 0), "20:00"),
        ("end of hour one", at(2026, 12, 28, 20, 59, 59), "20:59"),
        ("half past ten", at(2026, 12, 28, 22, 30, 3), "22:30"),
        ("last minute", at(2026, 12, 28, 23, 59, 59), "23:59"),
        ("past midnight", at(2026, 12, 29, 0, 0, 1), "00:00"),
        ("late start", at(2026, 12, 28, 20, 3, 12), "20:03"),
    ]
    bad = 0
    for name, ts, want in cases:
        got = clock_text(ts, digits)
        latin = clock_text(ts, "latin")
        ok = (latin == want) and (len(got) == len(want))
        print(("ok   " if ok else "FAIL ") + "%s: %s (latin %s, want %s)" % (name, got, latin, want), flush=True)
        bad += 0 if ok else 1
    a = clock_text(at(2026, 12, 28, 20, 0, 0), digits)
    b = clock_text(at(2026, 12, 28, 20, 1, 0), digits)
    ok = a != b
    print(("ok   " if ok else "FAIL ") + "advances after a minute: %s -> %s" % (a, b), flush=True)
    bad += 0 if ok else 1
    f = load_font(LATIN_B, CLOCK_SIZE)
    w = f.getlength(clock_text(at(2026, 12, 28, 20, 0, 0), digits))
    ok = w > 10
    print(("ok   " if ok else "FAIL ") + "draws a non-empty clock (width %.1f px)" % w, flush=True)
    bad += 0 if ok else 1
    print("clock self-test: %s" % ("PASS" if bad == 0 else "%d FAILURES" % bad), flush=True)
    return 0 if bad == 0 else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pipe", default="none")
    ap.add_argument("--channel", default="@3brrhman")
    ap.add_argument("--video-id", default=None)
    ap.add_argument("--fps", type=float, default=10.0)
    ap.add_argument("--subs-interval", type=float, default=30.0)
    ap.add_argument("--duration", type=float, default=0, help="0 = run forever")
    ap.add_argument("--sim-subs", default="", help="t:value,t:value, seconds from start")
    ap.add_argument("--dump-dir", default="")
    ap.add_argument("--clock", default="on", choices=("on", "off"),
                    help="off airs with no clock at all, the agreed fallback when the clock cannot be proven")
    ap.add_argument("--clock-digits", default="arabic", choices=("arabic", "latin"),
                    help="arabic (default) draws the Arabic-Indic digits the cards use")
    ap.add_argument("--self-test", action="store_true",
                    help="check the clock arithmetic and exit; non-zero on any failure")
    ap.add_argument("--hide-chat-after", type=float, default=0.0,
                    help="seconds from start after which the chat panel is not drawn (0 = never)")
    ap.add_argument("--dump-every", type=float, default=1.0, help="seconds between dumps")
    args = ap.parse_args()
    global CLOCK_DIGITS, CLOCK_ON
    CLOCK_DIGITS = args.clock_digits
    CLOCK_ON = (args.clock == "on")
    if args.self_test:
        sys.exit(clock_self_test(args.clock_digits))

    state = State(args.channel)
    renderer = Renderer()
    sim = []
    for part in filter(None, args.sim_subs.split(",")):
        t, v = part.split(":")
        sim.append((float(t), int(v)))

    pipe = None
    if args.pipe and args.pipe != "none":
        pipe = open_pipe(args.pipe)          # open first so ffmpeg finds a writer
    if args.dump_dir:
        os.makedirs(args.dump_dir, exist_ok=True)

    if CLOCK_ON:
        threading.Thread(target=clock_skew_check, daemon=True).start()
    threading.Thread(target=chat_thread, args=(state, args.video_id), daemon=True).start()
    threading.Thread(target=subs_thread, args=(state, args.subs_interval), daemon=True).start()

    period = 1.0 / args.fps
    start = time.monotonic()
    next_t = start
    last_dump = -99
    frames = 0
    hidden = False
    while True:
        elapsed = time.monotonic() - start
        if args.duration and elapsed >= args.duration:
            break
        while sim and elapsed >= sim[0][0]:
            _, v = sim.pop(0)
            state.set_subs(v)
            log(event="sim_subs", value=v)
        now = time.time()
        hide_chat = bool(args.hide_chat_after) and elapsed >= args.hide_chat_after
        if hide_chat and not hidden:
            hidden = True
            log(event="chat_hidden", at=round(elapsed, 1))
        frame = renderer.frame(state, now, hide_chat=hide_chat)
        if args.dump_dir and elapsed - last_dump >= args.dump_every:
            last_dump = elapsed
            frame.save(os.path.join(args.dump_dir, f"f_{elapsed:05.1f}.png"))
        if pipe is not None:
            try:
                pipe.write(frame.tobytes())
            except (BrokenPipeError, OSError) as e:
                log(event="pipe_closed", error=str(e)[:120])
                time.sleep(0.5)
                pipe = open_pipe(args.pipe)
                continue
        frames += 1
        next_t += period
        sleep = next_t - time.monotonic()
        if sleep > 0:
            time.sleep(sleep)
        else:
            next_t = time.monotonic()      # behind: drop the backlog
    log(event="done", frames=frames, seconds=round(time.monotonic() - start, 1))


if __name__ == "__main__":
    main()
