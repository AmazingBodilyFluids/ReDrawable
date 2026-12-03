"""Swipe typing: turn a finger's path across the tablet's keyboard into an English word.

The tablet sends the path in key units (x across in key widths from the keyboard's left edge, y down
in row heights from its top), so the PC knows the key geometry without knowing screen sizes. The
method follows shape writing as published by Kristensson and Zhai (SHARK2, 2004): every word has an
ideal path through its letters' key centres; the swiped path is compared with it on location
(where the finger went) and on shape (the same path moved and scaled to fit), and the word list's
commonness breaks ties. Only words that start near where the finger went down and end near where it
lifted are scored, which keeps each guess to a few thousand comparisons.

Words: SCOWL (licence in swipe/SCOWL-LICENSE.txt). Commonness: Google Books 1-gram counts (CC BY 3.0,
swipe/NGRAM-LICENSE.txt); a word missing there falls back to an estimate from its SCOWL size level.
Words the user picks get a boost (learned), so their own vocabulary rises over time.
"""
import math
import os

N = 32                 # points each path is resampled to
SIGMA_LOC = 0.45       # key widths: how far the finger may stray from the ideal path
SIGMA_SHAPE = 0.10     # of the path's size, after both are scaled to fit
PRIOR_W = 0.2          # weight of -log(frequency) against the two distance terms
LEVEL_COUNT = {10: 2e7, 20: 4e6, 35: 6e5, 40: 2e5, 50: 5e4}  # count assumed for a word Google lacks
CAPITAL_COST = 1.0     # a capitalised word (a name) loses to the same letters in lower case
LEARN_BONUS = 1.5      # prior bonus for a word the user picked before
TOP_COUNT = 1.1e11     # Google's count for "the"
END_RADIUS = 1.25      # key widths: a word's first / last key must be this near the path's ends
SIGMA_END = 0.6       # key widths: the finger usually lifts on the last letter (and lands on the first)

# Key centres in key units, matching the tablet's keyboard (companion_qml.cpp kbRows: row 1 starts
# after a 1.5-wide Tab, row 2 after a 1.75-wide Caps, row 3 after a 2.25-wide Shift).
ROWS = [("qwertyuiop", 1.5, 1), ("asdfghjkl", 1.75, 2), ("zxcvbnm", 2.25, 3)]
KEYS = {c: (x0 + i + 0.5, row + 0.5) for keys_, x0, row in ROWS for i, c in enumerate(keys_)}
KEYS["'"] = (1.75 + 10 + 0.5, 2.5)   # the ' key, right of ;


def resample(pts, n=N):
    """n points evenly spaced along the polyline pts."""
    if len(pts) == 1:
        return [pts[0]] * n
    seg = [math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
    total = sum(seg)
    if total == 0:
        return [pts[0]] * n
    out, step, i, acc = [pts[0]], total / (n - 1), 0, 0.0
    for k in range(1, n - 1):
        target = k * step
        while i < len(seg) - 1 and acc + seg[i] < target:
            acc += seg[i]
            i += 1
        t = (target - acc) / seg[i] if seg[i] else 0.0
        (x0, y0), (x1, y1) = pts[i], pts[i + 1]
        out.append((x0 + (x1 - x0) * t, y0 + (y1 - y0) * t))
    out.append(pts[-1])
    return out


def normalise(pts):
    """Moved to its centre and scaled so its larger side is 1 (a dot stays a dot)."""
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    cx, cy = sum(xs) / len(xs), sum(ys) / len(ys)
    s = max(max(xs) - min(xs), max(ys) - min(ys)) or 1.0
    return [((x - cx) / s, (y - cy) / s) for x, y in pts]


def mean_dist(a, b):
    return sum(math.dist(p, q) for p, q in zip(a, b)) / len(a)


def word_path(word):
    """Key centres of the word's letters; a doubled letter is one stop."""
    pts = []
    for c in word.lower():
        k = KEYS.get(c)
        if k is None:
            continue
        if not pts or pts[-1] != k:
            pts.append(k)
    return pts


class Decoder:
    def __init__(self, path=None):
        path = path or os.path.join(os.path.dirname(os.path.abspath(__file__)), "swipe", "words-en.txt")
        self.words = []           # (word, prior cost)
        self.learned = set()
        by_ends = {}
        with open(path, encoding="utf-8") as f:
            for line in f:
                if not line.strip() or line.startswith("#"):
                    continue
                w, lvl, count = line.rstrip("\n").split("\t")
                stops = word_path(w)
                if len(stops) < 2:
                    continue  # one-key words (a, I) are typed with a tap
                by_ends.setdefault((w[0].lower(), w.rstrip("'")[-1].lower()), []).append(len(self.words))
                count = int(count) or LEVEL_COUNT.get(int(lvl), 2e4)
                prior = PRIOR_W * math.log(TOP_COUNT / count) + (CAPITAL_COST if w[0].isupper() else 0.0)
                self.words.append((w, prior))
        self.by_ends = by_ends
        self.cache = {}           # word index -> (resampled, normalised)

    def template(self, i):
        t = self.cache.get(i)
        if t is None:
            r = resample(word_path(self.words[i][0]))
            t = self.cache[i] = (r, normalise(r))
        return t

    def near(self, p):
        return [c for c, k in KEYS.items() if c != "'" and math.dist(p, k) <= END_RADIUS]

    def decode(self, pts, n=4):
        """The n likeliest words for a swipe (list of (x, y) in key units), best first."""
        if len(pts) < 2:
            return []
        r = resample(pts)
        rn = normalise(r)
        scored = {}
        for a in self.near(pts[0]):
            for b in self.near(pts[-1]):
                for i in self.by_ends.get((a, b), ()):
                    t, tn = self.template(i)
                    loc = mean_dist(r, t)
                    if loc > 3 * SIGMA_LOC:
                        continue
                    shape = mean_dist(rn, tn)
                    w, prior = self.words[i]
                    lw = w.lower()
                    if lw in self.learned:
                        prior -= LEARN_BONUS
                    ends = math.dist(r[0], t[0]) ** 2 + math.dist(r[-1], t[-1]) ** 2
                    cost = (loc / SIGMA_LOC) ** 2 / 2 + (shape / SIGMA_SHAPE) ** 2 / 2 + ends / SIGMA_END ** 2 / 2 + prior
                    if lw not in scored or cost < scored[lw][0]:
                        scored[lw] = (cost, w)
        best = sorted(scored.values())[:n]
        return [w for _, w in best]

    def learn(self, word):
        self.learned.add(word.lower())


_decoder = None


def decoder():
    global _decoder
    if _decoder is None:
        _decoder = Decoder()
    return _decoder
