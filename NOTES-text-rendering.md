# Text rendering: read this before you typeset a line by hand

The card, the strip and the closing bar are drawn with Pillow, not with HTML or Chrome.

- Card headline: `design.py` -> `fit_headline()` -> `T.wrap(d, text, KB, T.DJB, size, maxw)`, drawn with textkit's `draw_center`.
- Bottom strip: `build_video.py`, the "ticker strip" section, `T.draw_left`.
- Both go through the same `textkit.py` run splitter, so both fail the same way at a script boundary.

## What actually goes wrong

The display face is Arabic (DJB). A Latin word or a digit next to an Arabic letter breaks the run, and the Arabic letter is drawn in its isolated form. It has happened twice:

- 13 Dec: a waw flush against a Latin letter. Fixed by rewriting `textkit.py` as `textkit_bidi.py` and adding a rule to `gate.py`.
- 14 Dec: a waw flush against a digit. The string `ساعة و47 دقيقة` drew the isolated waw and read as a stray `g`. The fix was rewording the string and extending the gate rule to any Arabic letter abutting a digit.

So the renderer is not clean. What keeps the output clean is the gate rule plus rewording, not font fallback.

## The rule

Never typeset "just this one line" by hand. Paste the PNG the graphics side rendered. A paste cannot reintroduce the fault.

One more thing in the same function: `fit_headline` caps a headline at two lines on purpose. The facts block and the source block sit at fixed y positions, so a third headline line runs into them.
