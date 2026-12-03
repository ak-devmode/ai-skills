# /// script
# requires-python = ">=3.10"
# dependencies = ["pymupdf==1.26.4"]
# ///
"""pdf-layout-diff.py — measure a produced PDF against the PDF it reproduces.

The faithful-port rule (verify/SKILL.md §4) needs a port read back from the destination
and diffed element by element. For a printed report or a form, that is this script.

Approach. Each page is read as text runs and painted shapes:
- a run is a stretch of text in one font, size and colour on one line (spans that touch
  are merged, so text laid out glyph by glyph reads as one run);
- a shape is a filled or stroked path (a box's fill, a border, a rule).
Runs are paired by their text, in reading order (difflib over the sequences); shapes by
colour and nearest position. Each pair is compared on font family, weight, size, colour,
left edge, baseline and width. Anything over tolerance, or unpaired, is a difference
unless the exceptions file lists it with a reason. Exit 0 = no unexcused difference,
1 = differences, 2 = bad input.

Usage:
  uv run pdf-layout-diff.py dump FILE [--redact]
  uv run pdf-layout-diff.py diff REF OUT [--exceptions FILE.json] [--redact]

Exceptions file (JSON):
  {"tolerance": {"pos_mm": 0.5, "size_pt": 0.15, "width_pct": 3},
   "ignore": [{"text": "<regex>", "side": "ref|out|both", "why": "..."}],
   "ignore_shapes": [{"color": "#rrggbb", "side": "ref|out|both", "why": "..."}],
   "attrs": [{"text": "<regex>", "attr": "weight|family|width|x|y|size|color", "why": "..."}],
   "rewrite": [{"side": "ref|out", "from": "<regex>", "to": "<text>", "why": "..."}],
   "labels": ["<regex>", ...]}   # with --redact, only text matching a label prints

--redact prints any other text as #<hash>, so a report on real patient data can be kept.
A rewrite changes a run's text on one side before pairing, for an approved difference in wording (a zone
after a time): the run is still paired and measured, and its width is then excused only by an attrs line.
"""

import argparse
import difflib
import hashlib
import json
import re
import sys

import pymupdf

PT_MM = 25.4 / 72


def family_weight(name):
    """Normalise a PDF font name: subset tag, gofpdf's utf8 prefix and B suffix, -Bold."""
    n = name.split("+", 1)[-1].lower()
    n = re.sub(r"^utf8", "", n)
    weight = "?"
    m = re.match(r"^(.*?)[-_ ]?(bold|semibold|black)$", n)
    if m:
        n, weight = m.group(1), "bold"
    elif re.search(r"-(regular|book|roman)$", n):
        n, weight = re.sub(r"-(regular|book|roman)$", "", n), "regular"
    if weight == "?" and re.match(r"^(notosans|lato|sourceserif4)b$", n):
        n, weight = n[:-1], "bold"
    elif weight == "?":
        weight = "regular"
    return re.sub(r"[^a-z0-9]", "", n), weight


def hexcolor(c):
    if c is None:
        return None
    if isinstance(c, int):
        return "#%06x" % c
    return "#" + "".join("%02x" % round(v * 255) for v in c[:3])


def runs(doc):
    """Every text run, in reading order: dicts with page, text, family, weight, size, color, x0, x1, y."""
    out = []
    for pno, page in enumerate(doc):
        spans = []
        for b in page.get_text("rawdict")["blocks"]:
            for line in b.get("lines", []):
                for s in line["spans"]:
                    # The box is the glyphs' own, spaces left out: MuPDF adds a space of its own where two
                    # runs leave a gap, and that space must not move a run's edge.
                    ink = [c for c in s["chars"] if c["c"].strip()]
                    if not ink:
                        continue
                    fam, w = family_weight(s["font"])
                    spans.append(dict(page=pno + 1, text="".join(c["c"] for c in s["chars"]), family=fam, weight=w,
                                      size=round(s["size"], 2), color=hexcolor(s["color"]),
                                      x0=ink[0]["bbox"][0] * PT_MM, x1=ink[-1]["bbox"][2] * PT_MM,
                                      y=ink[0]["origin"][1] * PT_MM))
        spans.sort(key=lambda s: (round(s["y"], 1), s["x0"]))
        merged = []
        for s in spans:
            p = merged[-1] if merged else None
            same = p and p["page"] == s["page"] and abs(p["y"] - s["y"]) < 0.3 and \
                (p["family"], p["weight"], p["size"], p["color"]) == (s["family"], s["weight"], s["size"], s["color"])
            gap = s["x0"] - p["x1"] if same else None
            if same and -0.3 < gap < 0.6 * s["size"] * PT_MM:
                p["text"] += (" " if gap > 0.2 * s["size"] * PT_MM else "") + s["text"]
                p["x1"] = s["x1"]
            else:
                merged.append(dict(s))
        for r in merged:
            r["text"] = re.sub(r"\s+", " ", r["text"]).strip()
        out.extend(merged)
    return out


def shapes(doc):
    out = []
    for pno, page in enumerate(doc):
        for d in page.get_drawings():
            r = d["rect"]
            for kind, col in (("fill", d.get("fill")), ("stroke", d.get("color"))):
                if col is None:
                    continue
                out.append(dict(page=pno + 1, kind=kind, color=hexcolor(col), x0=r.x0 * PT_MM, y0=r.y0 * PT_MM,
                                x1=r.x1 * PT_MM, y1=r.y1 * PT_MM, width=(d.get("width") or 0) * PT_MM))
    return out


class Rules:
    def __init__(self, path):
        cfg = json.load(open(path)) if path else {}
        t = cfg.get("tolerance", {})
        self.pos = float(t.get("pos_mm", 0.5))
        self.size = float(t.get("size_pt", 0.15))
        self.width = float(t.get("width_pct", 3))
        self.ignore = cfg.get("ignore", [])
        self.ignore_shapes = cfg.get("ignore_shapes", [])
        self.attrs = cfg.get("attrs", [])
        self.labels = [re.compile(x) for x in cfg.get("labels", [])]
        self.rewrites = cfg.get("rewrite", [])
        self.used = set()

    def rewrite(self, runs, side):
        for r in runs:
            for i, e in enumerate(self.rewrites):
                if e["side"] == side and re.search(e["from"], r["text"]):
                    self.used.add(("rewrites", i))
                    r["text"] = re.sub(e["from"], e["to"], r["text"])
        return runs

    def ignored(self, text, side):
        for i, e in enumerate(self.ignore):
            if e.get("side", "both") in (side, "both") and re.search(e["text"], text):
                self.used.add(("ignore", i))
                return e["why"]
        return None

    def shape_ignored(self, color, side):
        for i, e in enumerate(self.ignore_shapes):
            if e.get("side", "both") in (side, "both") and e["color"].lower() == color:
                self.used.add(("ignore_shapes", i))
                return e["why"]
        return None

    def attr_excused(self, text, attr):
        for i, e in enumerate(self.attrs):
            if e["attr"] == attr and re.search(e["text"], text):
                self.used.add(("attrs", i))
                return e["why"]
        return None


def shown(text, rules, redact):
    if not redact or any(p.search(text) for p in rules.labels):
        return text
    return "#" + hashlib.sha256(text.encode()).hexdigest()[:8]


def compare_runs(a, b, rules):
    """The attributes of b that differ from a beyond tolerance: [(attr, ref, out)]."""
    d = []
    if a["family"] != b["family"]:
        d.append(("family", a["family"], b["family"]))
    if a["weight"] != b["weight"]:
        d.append(("weight", a["weight"], b["weight"]))
    if abs(a["size"] - b["size"]) > rules.size:
        d.append(("size", "%.2fpt" % a["size"], "%.2fpt" % b["size"]))
    if a["color"] != b["color"]:
        d.append(("color", a["color"], b["color"]))
    if a["page"] != b["page"]:
        d.append(("page", a["page"], b["page"]))
    if abs(a["x0"] - b["x0"]) > rules.pos:
        d.append(("x", "%.2fmm" % a["x0"], "%.2fmm" % b["x0"]))
    if abs(a["y"] - b["y"]) > rules.pos:
        d.append(("y", "%.2fmm" % a["y"], "%.2fmm" % b["y"]))
    wa, wb = a["x1"] - a["x0"], b["x1"] - b["x0"]
    if wa > 0 and abs(wb - wa) / wa * 100 > rules.width:
        d.append(("width", "%.2fmm" % wa, "%.2fmm" % wb))
    return [x for x in d if not rules.attr_excused(a["text"], x[0])]


def diff(ref, out, rules, redact):
    lines, bad = [], 0
    ra, rb = rules.rewrite(runs(ref), "ref"), rules.rewrite(runs(out), "out")
    sm = difflib.SequenceMatcher(a=[r["text"] for r in ra], b=[r["text"] for r in rb], autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            for a, b in zip(ra[i1:i2], rb[j1:j2]):
                d = compare_runs(a, b, rules)
                t = shown(a["text"], rules, redact)
                if d:
                    bad += 1
                    lines.append("DIFF  p%d y%6.2f  %s  %s" % (a["page"], a["y"], t,
                                 "; ".join("%s %s -> %s" % x for x in d)))
                else:
                    lines.append("ok    p%d y%6.2f  %s  (%s %s %.2fpt; dx %+.2f dy %+.2f)" % (
                        a["page"], a["y"], t, a["family"], a["weight"], a["size"], b["x0"] - a["x0"], b["y"] - a["y"]))
            continue
        for side, items in (("ref", ra[i1:i2]), ("out", rb[j1:j2])):
            for r in items:
                why = rules.ignored(r["text"], side)
                t = shown(r["text"], rules, redact)
                if why:
                    lines.append("skip  p%d y%6.2f  only in %s: %s  (%s)" % (r["page"], r["y"], side, t, why))
                else:
                    bad += 1
                    lines.append("ONLY  p%d y%6.2f  only in %s: %s  (%s %s %.2fpt x %.2f)" % (
                        r["page"], r["y"], side, t, r["family"], r["weight"], r["size"], r["x0"]))
    sa, sb = shapes(ref), shapes(out)
    left = list(sb)
    for a in sa:
        cands = [b for b in left if b["kind"] == a["kind"] and b["color"] == a["color"] and b["page"] == a["page"]]
        best = min(cands, key=lambda b: abs(b["x0"] - a["x0"]) + abs(b["y0"] - a["y0"]) + abs(b["x1"] - a["x1"]) +
                   abs(b["y1"] - a["y1"]), default=None)
        tag = "%s %s p%d [%.1f,%.1f %.1f,%.1f]" % (a["kind"], a["color"], a["page"], a["x0"], a["y0"], a["x1"], a["y1"])
        if best is None:
            why = rules.shape_ignored(a["color"], "ref")
            if why:
                lines.append("skip  shape only in ref: %s  (%s)" % (tag, why))
            else:
                bad += 1
                lines.append("ONLY  shape only in ref: %s" % tag)
            continue
        left.remove(best)
        off = max(abs(best[k] - a[k]) for k in ("x0", "y0", "x1", "y1"))
        if off > rules.pos:
            bad += 1
            lines.append("DIFF  shape %s -> [%.1f,%.1f %.1f,%.1f] (off %.2fmm)" % (
                tag, best["x0"], best["y0"], best["x1"], best["y1"], off))
        else:
            lines.append("ok    shape %s (off %.2fmm)" % (tag, off))
    for b in left:
        tag = "%s %s p%d [%.1f,%.1f %.1f,%.1f]" % (b["kind"], b["color"], b["page"], b["x0"], b["y0"], b["x1"], b["y1"])
        why = rules.shape_ignored(b["color"], "out")
        if why:
            lines.append("skip  shape only in out: %s  (%s)" % (tag, why))
        else:
            bad += 1
            lines.append("ONLY  shape only in out: %s" % tag)
    unused = [("%s[%d]" % k) for k in [(n, i) for n in ("ignore", "ignore_shapes", "attrs", "rewrites")
                                         for i in range(len(getattr(rules, n)))] if k not in rules.used]
    return lines, bad, unused


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("dump")
    d.add_argument("file")
    d.add_argument("--redact", action="store_true")
    d.add_argument("--exceptions")
    c = sub.add_parser("diff")
    c.add_argument("ref")
    c.add_argument("out")
    c.add_argument("--exceptions")
    c.add_argument("--redact", action="store_true")
    a = ap.parse_args()
    try:
        rules = Rules(a.exceptions)
        if a.cmd == "dump":
            doc = pymupdf.open(a.file)
            for r in runs(doc):
                print("p%d y%6.2f x%6.2f-%6.2f  %-14s %-7s %5.2fpt %s  %s" % (
                    r["page"], r["y"], r["x0"], r["x1"], r["family"], r["weight"], r["size"], r["color"],
                    shown(r["text"], rules, a.redact)))
            for s in shapes(doc):
                print("p%d shape %-6s %s [%.2f,%.2f %.2f,%.2f] w%.2f" % (
                    s["page"], s["kind"], s["color"], s["x0"], s["y0"], s["x1"], s["y1"], s["width"]))
            return 0
        lines, bad, unused = diff(pymupdf.open(a.ref), pymupdf.open(a.out), rules, a.redact)
    except (OSError, ValueError, KeyError, RuntimeError) as e:
        print("pdf-layout-diff: %s" % e, file=sys.stderr)
        return 2
    print("\n".join(lines))
    print("---")
    print("tolerance: position %.2f mm, size %.2f pt, width %.1f%%" % (rules.pos, rules.size, rules.width))
    if unused:
        print("exceptions never used (stale?): %s" % ", ".join(unused))
    print("%s: %d unexcused difference(s)" % ("FAIL" if bad else "PASS", bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
