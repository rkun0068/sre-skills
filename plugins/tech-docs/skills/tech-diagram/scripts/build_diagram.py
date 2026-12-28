#!/usr/bin/env python3
"""Build an editable Excalidraw scene plus an SVG (and optional PNG) preview from a JSON diagram spec.

Usage: build_diagram.py SPEC.json [-o OUT_PREFIX] [--png] [--check] [--force] [--format text|json]

Writes OUT_PREFIX.excalidraw and OUT_PREFIX.svg (default prefix: the spec path without .json).
Reports layout findings. Exit codes: 0 no errors, 1 layout errors (files are still written),
2 invalid spec, refused overwrite, or I/O problem (no scene or SVG is replaced).
Standard library only. PNG export uses a local rsvg-convert or Chrome/Chromium when one exists.
"""
import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from html import escape
from pathlib import Path

# name -> (stroke, node fill, band fill, text)
PALETTE = {
    "blue": ("#1971c2", "#ffffff", "#e7f1fd", "#0b4a86"),
    "green": ("#2f9e6e", "#ffffff", "#e6f7ef", "#14613f"),
    "orange": ("#d9480f", "#ffffff", "#fff1e6", "#8a2f0a"),
    "purple": ("#8e44ad", "#ffffff", "#f6ecfa", "#5e2a75"),
    "red": ("#c92a2a", "#ffffff", "#fdecec", "#861c1c"),
    "gray": ("#495057", "#ffffff", "#f1f3f5", "#212529"),
}
INK = "#1e1e2f"
MUTED = "#495057"
FONT_CSS = "Excalifont, Xiaolai, 'Comic Sans MS', 'PingFang SC', 'Noto Sans CJK SC', 'Microsoft YaHei', sans-serif"
LINE = 1.25
TITLE, SUBTITLE, NODE, SUB, LABEL = 28, 16, 20, 14, 15
SIDES = {"top": (0, -1), "bottom": (0, 1), "left": (-1, 0), "right": (1, 0)}
SHAPES = {"rect", "diamond", "ellipse", "text"}
STYLES = {"solid", "dashed"}
MAX_NODES, MAX_COLORS, MAX_LINE = 25, 4, 26
ARROW_GAP = 5
MIN_COL_STEP = 0.25
NOT_XML = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")

TOP_KEYS = {"title", "subtitle", "alt", "layout", "notes", "gap"}
GRID_KEYS = TOP_KEYS | {"rows", "nodes", "edges", "edge_style"}
SEQ_KEYS = TOP_KEYS | {"actors", "messages"}


class SpecError(Exception):
    pass


# ---------- text metrics ----------

def char_em(c):
    if unicodedata.combining(c):
        return 0
    if unicodedata.east_asian_width(c) in "WF":
        return 1.0
    if c in "iljI.,:;'|!()[] ":
        return 0.36
    if c in "mwMW@%":
        return 0.85
    return 0.66 if c.isupper() else 0.57


def text_w(s, size):
    return max((sum(map(char_em, ln)) for ln in s.split("\n")), default=0) * size


def text_h(s, size):
    return len(s.split("\n")) * size * LINE if s else 0


# ---------- spec validation ----------

def need(cond, msg):
    if not cond:
        raise SpecError(msg)


def check_obj(obj, where, required, optional):
    need(isinstance(obj, dict), f"{where}: must be an object")
    for k in required:
        need(k in obj, f"{where}: missing '{k}'")
    extra = set(obj) - set(required) - set(optional)
    need(not extra, f"{where}: unknown keys {sorted(extra)}")
    for k in ("id", "text", "sub", "label", "title", "subtitle", "alt", "row", "from", "to", "note"):
        if k in obj:
            need(isinstance(obj[k], str), f"{where}: '{k}' must be a string")
    for k in ("id", "text", "note"):
        need(not isinstance(obj.get(k), str) or obj[k].strip(), f"{where}: '{k}' must not be blank")
    if "color" in obj:
        need(isinstance(obj["color"], str) and obj["color"] in PALETTE,
             f"{where}: color must be one of {sorted(PALETTE)}")
    if "style" in obj:
        need(isinstance(obj["style"], str) and obj["style"] in STYLES, f"{where}: style must be one of {sorted(STYLES)}")


def number(v):
    # the range comes first: isfinite() overflows on huge integers
    return isinstance(v, (int, float)) and not isinstance(v, bool) and -1e6 < v < 1e6


def check_strings(v):
    if isinstance(v, str):
        need(not NOT_XML.search(v), f"text contains a character that SVG can't represent: {ascii(v)[:60]}")
    elif isinstance(v, list):
        for x in v:
            check_strings(x)
    elif isinstance(v, dict):
        for k, x in v.items():
            check_strings(k)
            check_strings(x)


def obj_list(spec, key, required=False):
    v = spec.get(key, [])
    need(isinstance(v, list), f"'{key}' must be a list")
    need(v or not required, f"'{key}' must not be empty")
    return v


def unique_ids(items, where):
    seen = set()
    for it in items:
        need(it["id"] not in seen, f"{where}: duplicate id '{it['id']}'")
        seen.add(it["id"])
    return seen


def validate(spec):
    need(isinstance(spec, dict), "the spec must be a JSON object")
    check_strings(spec)
    layout = spec.get("layout", "grid")
    need(layout in ("grid", "sequence"), "layout must be 'grid' or 'sequence'")
    check_obj(spec, "spec", ["title", "alt"], GRID_KEYS if layout == "grid" else SEQ_KEYS)
    need(spec["title"].strip() and spec["alt"].strip(), "title and alt must not be empty")
    need(all(isinstance(n, str) for n in obj_list(spec, "notes")), "notes must be strings")
    if "gap" in spec:
        need(number(spec["gap"]) and 20 <= spec["gap"] <= 400, "gap must be a number from 20 to 400")
    if layout == "sequence":
        actors = obj_list(spec, "actors", True)
        for i, a in enumerate(actors):
            check_obj(a, f"actors[{i}]", ["id", "text"], ["sub", "color"])
        ids = unique_ids(actors, "actors")
        for i, m in enumerate(obj_list(spec, "messages", True)):
            where = f"messages[{i}]"
            need(isinstance(m, dict), f"{where}: must be an object")
            if "note" in m:
                check_obj(m, where, ["note", "over"], ["color"])
                need(isinstance(m["over"], list) and m["over"] and
                     all(isinstance(o, str) and o in ids for o in m["over"]),
                     f"{where}: 'over' must list known actor ids")
            else:
                check_obj(m, where, ["from", "to", "text"], ["color", "style"])
                for k in ("from", "to"):
                    need(m[k] in ids, f"{where}: unknown actor '{m[k]}'")
        return layout
    rows = obj_list(spec, "rows", True)
    for i, r in enumerate(rows):
        check_obj(r, f"rows[{i}]", ["id"], ["label", "sub", "band", "color"])
        need(isinstance(r.get("band", False), bool), f"rows[{i}]: band must be true or false")
    row_ids = unique_ids(rows, "rows")
    nodes = obj_list(spec, "nodes", True)
    for i, n in enumerate(nodes):
        check_obj(n, f"nodes[{i}]", ["id", "row", "col", "text"], ["sub", "color", "shape", "style"])
        need(n["row"] in row_ids, f"nodes[{i}]: unknown row '{n['row']}'")
        need(number(n["col"]) and 0 <= n["col"] <= 100, f"nodes[{i}]: col must be a number from 0 to 100")
        need(isinstance(n.get("shape", "rect"), str) and n.get("shape", "rect") in SHAPES,
             f"nodes[{i}]: shape must be one of {sorted(SHAPES)}")
    ids = unique_ids(nodes, "nodes")
    for r in row_ids:
        line = sorted((n for n in nodes if n["row"] == r), key=lambda n: n["col"])
        for a, b in zip(line, line[1:]):
            need(b["col"] - a["col"] >= MIN_COL_STEP,
                 f"nodes '{a['id']}' and '{b['id']}' in row '{r}' need cols at least {MIN_COL_STEP} apart")
    need(spec.get("edge_style", "straight") in ("straight", "elbow"), "edge_style must be 'straight' or 'elbow'")
    for i, e in enumerate(obj_list(spec, "edges")):
        where = f"edges[{i}]"
        check_obj(e, where, ["from", "to"], ["label", "color", "style", "from_side", "to_side"])
        for k in ("from", "to"):
            need(e[k] in ids, f"{where}: unknown node '{e[k]}'")
        for k in ("from_side", "to_side"):
            if k in e:
                need(isinstance(e[k], str) and e[k] in SIDES, f"{where}: {k} must be one of {sorted(SIDES)}")
    return layout


# ---------- drawing primitives: one list rendered to both Excalidraw and SVG ----------

class Scene:
    def __init__(self):
        self.items = []
        self.findings = []

    def find(self, level, rule, msg):
        self.findings.append({"level": level, "rule": rule, "message": msg})

    def shape(self, kind, x, y, w, h, stroke, fill, dashed=False, group=None, width=2, sid=None, rough=1):
        it = dict(t=kind, id=sid or f"s{len(self.items)}", x=x, y=y, w=w, h=h, stroke=stroke, fill=fill,
                  dashed=dashed, group=group, sw=width, rough=rough)
        self.items.append(it)
        return it

    def text(self, s, x, y, size, color, align="left", group=None, container=None, bg=None):
        """x is the left edge for align=left and the center for align=center."""
        w, h = text_w(s, size), text_h(s, size)
        it = dict(t="text", id=f"t{len(self.items)}", s=s, x=x - (w / 2 if align == "center" else 0), y=y, w=w, h=h,
                  size=size, color=color, align=align, group=group, container=container, bg=bg)
        self.items.append(it)
        return it

    def path(self, pts, color, dashed=False, arrow=True, start=None, end=None, width=2):
        it = dict(t="path", id=f"p{len(self.items)}", pts=pts, color=color, dashed=dashed, arrow=arrow,
                  start=start, end=end, sw=width)
        self.items.append(it)
        return it

    def bounds(self):
        xs, ys = [], []
        for it in self.items:
            if it["t"] == "path":
                xs += [p[0] for p in it["pts"]]
                ys += [p[1] for p in it["pts"]]
            else:
                xs += [it["x"], it["x"] + it["w"]]
                ys += [it["y"], it["y"] + it["h"]]
        return min(xs), min(ys), max(xs), max(ys)


def header(sc, spec):
    sc.text(spec["title"], 0, 0, TITLE, INK)
    y = text_h(spec["title"], TITLE)
    if spec.get("subtitle"):
        sc.text(spec["subtitle"], 0, y + 4, SUBTITLE, MUTED)
        y += 4 + text_h(spec["subtitle"], SUBTITLE)
    return y + 24


def footer(sc, spec, y):
    for n in spec.get("notes", []):
        sc.text(n, 0, y, SUB, MUTED)
        y += text_h(n, SUB) + 4


# ---------- grid layout ----------

def node_size(n):
    tw = max(text_w(n["text"], NODE), text_w(n.get("sub", ""), SUB))
    th = text_h(n["text"], NODE) + (text_h(n["sub"], SUB) + 2 if n.get("sub") else 0)
    shape = n.get("shape", "rect")
    if shape == "diamond":
        return tw * 1.7 + 20, th * 2.5 + 16
    if shape == "ellipse":
        return tw * 1.42 + 20, th * 1.42 + 14
    if shape == "text":
        return tw + 8, th + 4
    return max(tw + 32, 90), th + 20


def default_sides(a, b):
    if a is b:
        return "right", "right"
    if a["ri"] == b["ri"]:
        return ("right", "left") if a["col"] < b["col"] else ("left", "right")
    return ("bottom", "top") if a["ri"] < b["ri"] else ("top", "bottom")


def grid(spec, sc):
    top = header(sc, spec)
    rows = spec["rows"]
    row_i = {r["id"]: i for i, r in enumerate(rows)}
    nodes = {}
    for n in spec["nodes"]:
        w, h = node_size(n)
        nodes[n["id"]] = dict(n, w=w, h=h, ri=row_i[n["row"]], shape=n.get("shape", "rect"))
    edges = []
    for e in spec.get("edges", []):
        a, b = nodes[e["from"]], nodes[e["to"]]
        fs, ts = default_sides(a, b)
        edges.append(dict(e, a=a, b=b, fs=e.get("from_side", fs), ts=e.get("to_side", ts)))

    # stacked labels on edges that share the left or right side of a node need a taller node
    for n in nodes.values():
        for side in ("left", "right"):
            hs = [text_h(e.get("label", ""), LABEL) for e in edges
                  for end, s in ((e["a"], e["fs"]), (e["b"], e["ts"])) if end is n and s == side]
            if len(hs) > 1 and max(hs) and n["shape"] in ("rect", "text"):
                n["h"] = max(n["h"], (max(hs) + 6) * len(hs) / 0.7)

    # column pitch: the smallest one that keeps every same-row neighbor pair apart
    base = spec.get("gap", 40)
    pitch = 0
    for i in range(len(rows)):
        line = sorted((n for n in nodes.values() if n["ri"] == i), key=lambda n: n["col"])
        for a, b in zip(line, line[1:]):
            gap = base
            for e in edges:
                if {e["from"], e["to"]} == {a["id"], b["id"]}:
                    gap = max(gap, 60, text_w(e.get("label", ""), LABEL) + 60)
            pitch = max(pitch, ((a["w"] + b["w"]) / 2 + gap) / (b["col"] - a["col"]))

    if not pitch:  # no row has two nodes, but columns still have to show
        pitch = max(n["w"] for n in nodes.values()) + base

    labeled = any(r.get("label") or r.get("sub") for r in rows)
    label_w = max([text_w(r.get("label", ""), 18) for r in rows] + [text_w(r.get("sub", ""), SUB) for r in rows])
    label_w = label_w + 48 if labeled else 24
    left = min(n["col"] * pitch - n["w"] / 2 for n in nodes.values())
    for n in nodes.values():
        n["cx"] = label_w + n["col"] * pitch - left
    right = max(n["cx"] + n["w"] / 2 for n in nodes.values()) + 24

    # rows
    y, row_box = top, []
    for i, r in enumerate(rows):
        inner = max([n["h"] for n in nodes.values() if n["ri"] == i] +
                    [text_h(r.get("label", ""), 18) + text_h(r.get("sub", ""), SUB)] + [30])
        pad = 18 if r.get("band") else 0
        if i:
            tall = max([text_h(e["label"], LABEL) for e in edges if e.get("label")
                        and min(e["a"]["ri"], e["b"]["ri"]) < i <= max(e["a"]["ri"], e["b"]["ri"])] + [0])
            y += max(54, tall + 56 if tall else 0)
        row_box.append((y, inner + 2 * pad))
        for n in nodes.values():
            if n["ri"] == i:
                n["cy"] = y + pad + inner / 2
                n["x"], n["y"] = n["cx"] - n["w"] / 2, n["cy"] - n["h"] / 2
        y += inner + 2 * pad
    bottom = y

    label_rects = []
    for (ry, rh), r in zip(row_box, rows):
        stroke, _, band, ink = PALETTE[r.get("color", "gray")]
        if r.get("band"):
            sc.shape("rect", 0, ry, right, rh, stroke, band, width=1, rough=0)
        if r.get("label") or r.get("sub"):
            head = r.get("label", "")
            h = text_h(head, 18) + text_h(r.get("sub", ""), SUB)
            ly = ry + (rh - h) / 2
            if head:
                sc.text(head, 14, ly, 18, ink)
            label_rects.append((r["id"], (14, ly, max(text_w(head, 18), text_w(r.get("sub", ""), SUB)), h)))
            if r.get("sub"):
                sc.text(r["sub"], 14, ly + text_h(head, 18), SUB, ink)

    for n in nodes.values():
        draw_node(sc, n)
    route(sc, spec, nodes, edges, label_rects, row_box, rows)
    bottom = max(bottom, sc.bounds()[3])
    footer(sc, spec, bottom + 22)
    lint_grid(sc, spec, nodes, edges)


def draw_node(sc, n):
    stroke, fill, _, ink = PALETTE[n.get("color", "gray")]
    n["sid"] = "n-" + n["id"]
    sub = n.get("sub", "")
    th = text_h(n["text"], NODE)
    if n["shape"] == "text":
        # borderless container so that arrows can still bind to it
        stroke = fill = "transparent"
    group = "g-" + n["id"] if sub else None
    sc.shape(n["shape"] if n["shape"] in ("diamond", "ellipse") else "rect", n["x"], n["y"], n["w"], n["h"],
             stroke, fill, dashed=n.get("style") == "dashed", group=group, sid=n["sid"])
    if sub:
        y = n["cy"] - (th + 2 + text_h(sub, SUB)) / 2
        sc.text(n["text"], n["cx"], y, NODE, ink, "center", group)
        sc.text(sub, n["cx"], y + th + 2, SUB, ink, "center", group)
    else:
        sc.text(n["text"], n["cx"], n["cy"] - th / 2, NODE, ink, "center", container=n["sid"])


def assign_ports(edges):
    """Spread the edges that share one side of a node, ordered by where they lead."""
    ends = {}
    for i, e in enumerate(edges):
        ends.setdefault((e["a"]["id"], e["fs"]), []).append((i, "p0", e["a"], e["b"]))
        ends.setdefault((e["b"]["id"], e["ts"]), []).append((i, "p1", e["b"], e["a"]))
    for (_, side), group in ends.items():
        dx, dy = SIDES[side]
        group.sort(key=lambda g: ((g[3]["cx"] if dy else g[3]["cy"]), g[0], g[1]))
        node = group[0][2]
        span = node["w"] if dy else node["h"]
        depth = (node["h"] if dy else node["w"]) / 2
        cap = max([36] + [text_h(edges[g[0]].get("label", ""), LABEL) + 6 for g in group])
        step = min(span * (0.7 if node["shape"] in ("rect", "text") else 0.5) / len(group), cap)
        for k, (i, end, _, _) in enumerate(group):
            off = (k - (len(group) - 1) / 2) * step
            t = abs(off) / (span / 2)
            # distance from the center to the outline at this offset
            out = depth * {"diamond": 1 - t, "ellipse": math.sqrt(1 - t * t)}.get(node["shape"], 1) + ARROW_GAP
            edges[i][end] = (node["cx"] + (off if dy else dx * out), node["cy"] + (off if dx else dy * out))


def edge_points(e, nodes, used, elbow):
    p, q = e["p0"], e["p1"]
    (ax, ay), (bx, by) = SIDES[e["fs"]], SIDES[e["ts"]]
    if e["fs"] == e["ts"]:  # leave and come back on the same side, outside every node in between
        k = used.get(e["fs"], 0)
        used[e["fs"]] = k + 1
        out = 28 + 22 * k
        if ax:
            out = max(out, text_w(e.get("label", ""), LABEL) / 2 + 14)  # the label is centered on the detour
            lo, hi = sorted((p[1], q[1]))
            near = [n for n in nodes.values() if n["y"] < hi + 1 and n["y"] + n["h"] > lo - 1]
            x = max(n["x"] + n["w"] for n in near) + out if ax > 0 else min(n["x"] for n in near) - out
            return [p, (x, p[1]), (x, q[1]), q], True
        lo, hi = sorted((p[0], q[0]))
        near = [n for n in nodes.values() if n["x"] < hi + 1 and n["x"] + n["w"] > lo - 1
                and min(e["a"]["ri"], e["b"]["ri"]) <= n["ri"] <= max(e["a"]["ri"], e["b"]["ri"])]
        y = max(n["y"] + n["h"] for n in near) + out if ay > 0 else min(n["y"] for n in near) - out
        return [p, (p[0], y), (q[0], y), q], True
    dx, dy = q[0] - p[0], q[1] - p[1]
    ok = dx * ax + dy * ay > 0 and dx * bx + dy * by < 0
    if ax * bx + ay * by == 0:
        return [p, (q[0], p[1]) if ax else (p[0], q[1]), q], ok
    if elbow and abs(dy if ax else dx) > 2:
        if ax:
            mid = (p[0] + q[0]) / 2
            return [p, (mid, p[1]), (mid, q[1]), q], ok
        mid = (p[1] + q[1]) / 2
        return [p, (p[0], mid), (q[0], mid), q], ok
    return [p, q], ok


def route(sc, spec, nodes, edges, label_rects, row_box, rows):
    assign_ports(edges)
    used = {}
    for e in edges:
        e["pts"], ok = edge_points(e, nodes, used, spec.get("edge_style") == "elbow")
        name = e["name"] = f"{e['from']} -> {e['to']}"
        if not ok:
            sc.find("error", "edge-direction", f"{name}: leaves '{e['fs']}' and enters '{e['ts']}', "
                    "but the target is not in that direction; change from_side/to_side")
        stroke, _, _, ink = PALETTE[e.get("color", "gray")]
        arrow = sc.path(e["pts"], stroke, e.get("style") == "dashed", start=e["a"], end=e["b"])
        if e.get("label"):
            k = len(e["pts"]) // 2
            if len(e["pts"]) % 2:
                mx, my = e["pts"][k]
            else:
                (x1, y1), (x2, y2) = e["pts"][k - 1], e["pts"][k]
                mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            h = text_h(e["label"], LABEL)
            bg = "#ffffff"
            for (ry, rh), r in zip(row_box, rows):
                if r.get("band") and ry <= my <= ry + rh:
                    bg = PALETTE[r.get("color", "gray")][2]
            t = sc.text(e["label"], mx, my - h / 2, LABEL, ink, "center", container=arrow["id"], bg=bg)
            e["lrect"] = (t["x"], t["y"], t["w"], t["h"])
    for e in edges:
        for rid, rect in label_rects:
            if path_hits(e["pts"], rect) or ("lrect" in e and rects_overlap(pad_rect(e["lrect"]), rect)):
                sc.find("error", "edge-over-label", f"{e['name']}: covers the label of row '{rid}'; "
                        "route it on the right")


# ---------- geometry checks ----------

def seg_hits_rect(p, q, r):
    """Liang-Barsky clip of segment pq against rect r=(x, y, w, h)."""
    t0, t1 = 0.0, 1.0
    dx, dy = q[0] - p[0], q[1] - p[1]
    for d, lo, hi in ((dx, r[0] - p[0], r[0] + r[2] - p[0]), (dy, r[1] - p[1], r[1] + r[3] - p[1])):
        if abs(d) < 1e-9:
            if lo > 0 or hi < 0:
                return False
            continue
        a, b = sorted((lo / d, hi / d))
        t0, t1 = max(t0, a), min(t1, b)
        if t0 > t1:
            return False
    return True


def path_hits(pts, rect):
    return any(seg_hits_rect(a, b, rect) for a, b in zip(pts, pts[1:]))


def pad_rect(r):
    """An edge label with the opaque padding that the SVG draws behind it."""
    return (r[0] - 4, r[1], r[2] + 8, r[3])


def node_covers(n, pts=None, rect=None):
    """True when a path or a rectangle touches the node's real outline, not only its bounding box."""
    box = (n["x"], n["y"], n["w"], n["h"])
    if n["shape"] not in ("diamond", "ellipse"):
        return path_hits(pts, box) if pts else rects_overlap(rect, box)
    norm = (lambda x, y: abs(x) + abs(y)) if n["shape"] == "diamond" else math.hypot

    def unit(p):
        return (p[0] - n["cx"]) / (n["w"] / 2), (p[1] - n["cy"]) / (n["h"] / 2)
    if rect:
        (x0, y0), (x1, y1) = unit(rect[:2]), unit((rect[0] + rect[2], rect[1] + rect[3]))
        return norm(min(max(0, x0), x1), min(max(0, y0), y1)) < 1
    for a, b in zip(pts, pts[1:]):
        (x0, y0), (x1, y1) = unit(a), unit(b)
        dx, dy = x1 - x0, y1 - y0
        # the closest point is an end, an axis crossing (diamond), or the foot of the perpendicular (ellipse)
        ts = [0, 1] + ([-x0 / dx] if dx else []) + ([-y0 / dy] if dy else [])
        if dx or dy:
            ts.append(-(x0 * dx + y0 * dy) / (dx * dx + dy * dy))
        if any(0 <= t <= 1 and norm(x0 + t * dx, y0 + t * dy) < 1 for t in ts):
            return True
    return False


def segs_overlap(a, b, c, d):
    """True when two segments lie on one line and share more than a few pixels."""
    n = math.hypot(b[0] - a[0], b[1] - a[1])
    if n < 1:
        return False
    ux, uy = (b[0] - a[0]) / n, (b[1] - a[1]) / n
    if any(abs((p[0] - a[0]) * uy - (p[1] - a[1]) * ux) > 1 for p in (c, d)):
        return False
    lo, hi = sorted((p[0] - a[0]) * ux + (p[1] - a[1]) * uy for p in (c, d))
    return min(hi, n) - max(lo, 0) > 3


def rects_overlap(a, b):
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def segs_cross(a, b, c, d):
    def side(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0


def lint_grid(sc, spec, nodes, edges):
    linked = {x for e in edges for x in (e["from"], e["to"])}
    for e in edges:
        for n in nodes.values():
            if node_covers(n, pts=e["pts"]):  # endpoints too: arrows stop ARROW_GAP outside them
                sc.find("error", "edge-through-node",
                        f"{e['name']}: passes through '{n['id']}'; move a column, or change from_side/to_side")
            if "lrect" in e and node_covers(n, rect=e["lrect"]):
                sc.find("error", "label-over-node", f"{e['name']}: label overlaps '{n['id']}'; shorten it or raise gap")
    crossings = 0
    for i, e in enumerate(edges):
        for j, f in enumerate(edges):
            if j > i:
                shared = e["from"] == f["from"] or e["to"] == f["to"]  # a common trunk is readable
                if not shared and any(segs_overlap(a, b, c, d) for a, b in zip(e["pts"], e["pts"][1:])
                                      for c, d in zip(f["pts"], f["pts"][1:])):
                    sc.find("error", "edge-overlap", f"{e['name']} and {f['name']} run on top of each other; "
                            "change columns or sides")
                if any(segs_cross(a, b, c, d) for a, b in zip(e["pts"], e["pts"][1:])
                       for c, d in zip(f["pts"], f["pts"][1:])):
                    crossings += 1
                if "lrect" in e and "lrect" in f and rects_overlap(e["lrect"], f["lrect"]):
                    sc.find("error", "label-overlap", f"labels of {e['name']} and {f['name']} overlap; "
                            "shorten them, or route one edge through other sides")
            if j != i and "lrect" in e and path_hits(f["pts"], e["lrect"]):
                sc.find("warn", "edge-over-edge-label", f"{f['name']} crosses the label of {e['name']}")
    if crossings:
        sc.find("warn", "edge-crossings", f"{crossings} edge crossings; reorder columns to reduce them")
    if edges:
        for nid in nodes:
            if nid not in linked:
                sc.find("warn", "orphan-node", f"'{nid}' has no edges; connect it, or move it to notes")
    if len(nodes) > MAX_NODES:
        sc.find("warn", "too-many-nodes", f"{len(nodes)} nodes (> {MAX_NODES}); split into overview and detail")


def lint_common(sc, spec):
    items = [x for k in ("rows", "nodes", "edges", "actors", "messages") for x in spec.get(k, [])]
    colors = {x["color"] for x in items if "color" in x} - {"gray"}
    if len(colors) > MAX_COLORS:
        sc.find("warn", "too-many-colors", f"{len(colors)} colors besides gray (> {MAX_COLORS}); color must carry meaning")
    named = [(f"'{x['id']}'", x["text"] + "\n" + x.get("sub", "")) for x in spec.get("nodes", []) + spec.get("actors", [])]
    named += [(f"messages[{i}]", m.get("note") or m["text"]) for i, m in enumerate(spec.get("messages", []))]
    for where, text in named:
        for ln in text.split("\n"):
            units = sum(map(char_em, ln)) / 0.57  # about one Latin letter
            if units > MAX_LINE * 1.3:
                sc.find("warn", "long-line", f"{where}: break the line '{ln}' with \\n")
    x0, y0, x1, y1 = sc.bounds()
    ratio = (x1 - x0) / max(y1 - y0, 1)
    if ratio > 3.2 or ratio < 0.3:
        sc.find("warn", "aspect-ratio", f"width/height is {ratio:.1f}; text will be tiny when embedded in a page")


# ---------- sequence layout ----------

def sequence(spec, sc):
    top = header(sc, spec)
    actors = [dict(a) for a in spec["actors"]]
    idx = {a["id"]: i for i, a in enumerate(actors)}
    for a in actors:
        a["w"], a["h"] = node_size(a)
    # x positions: widen only the spans that need it, left to right
    needs = [(i, i + 1, (a["w"] + b["w"]) / 2 + spec.get("gap", 40))
             for i, (a, b) in enumerate(zip(actors, actors[1:]))]
    for m in spec["messages"]:
        if "note" in m:
            continue
        i, j = sorted((idx[m["from"]], idx[m["to"]]))
        if i == j:
            if i + 1 < len(actors):
                needs.append((i, i + 1, text_w(m["text"], LABEL) + 70))
        else:
            needs.append((i, j, text_w(m["text"], LABEL) + 40))
    xs = [actors[0]["w"] / 2]
    for j in range(1, len(actors)):
        xs.append(max(xs[i] + need_w for i, k, need_w in needs if k == j))
    box_h = max(a["h"] for a in actors)

    y = top + box_h + 24
    draws = []
    for m in spec["messages"]:
        color = m.get("color", "gray")
        if "note" in m:
            on = [xs[idx[o]] for o in m["over"]]
            w = max(text_w(m["note"], LABEL) + 24, max(on) - min(on) + 60)
            h = text_h(m["note"], LABEL) + 14
            draws.append(("note", (min(on) + max(on)) / 2, y, w, h, m["note"], color))
            y += h + 18
            continue
        a, b = xs[idx[m["from"]]], xs[idx[m["to"]]]
        th = text_h(m["text"], LABEL)
        dashed = m.get("style") == "dashed"
        if a == b:
            h = max(th, 28)
            draws.append(("self", a, y, h, m["text"], color, dashed))
            y += h + 22
        else:
            draws.append(("msg", a, b, y, th, m["text"], color, dashed))
            y += th + 30
    end = y
    for a, x in zip(actors, xs):
        sc.path([(x, top + (box_h + a["h"]) / 2), (x, end)], "#868e96", True, arrow=False, width=1)
    for a, x in zip(actors, xs):
        a.update(cx=x, cy=top + box_h / 2, x=x - a["w"] / 2, y=top + (box_h - a["h"]) / 2, shape="rect")
        draw_node(sc, a)
    for d in draws:
        if d[0] == "note":
            _, cx, ny, w, h, s, color = d
            stroke, _, band, ink = PALETTE[color]
            box = sc.shape("rect", cx - w / 2, ny, w, h, stroke, band, width=1)
            sc.text(s, cx, ny + 7, LABEL, ink, "center", container=box["id"])
        elif d[0] == "self":
            _, x, sy, h, s, color, dashed = d
            stroke, _, _, ink = PALETTE[color]
            sc.path([(x, sy), (x + 34, sy), (x + 34, sy + h), (x + 3, sy + h)], stroke, dashed)
            sc.text(s, x + 44, sy + (h - text_h(s, LABEL)) / 2, LABEL, ink)
        else:
            _, a, b, my, th, s, color, dashed = d
            stroke, _, _, ink = PALETTE[color]
            step = 3 if b > a else -3
            w = text_w(s, LABEL)
            lo, hi = sorted((a, b))
            if any(lo + 1 < x < hi - 1 for x in xs):  # hide the lifelines behind the label
                sc.shape("rect", (a + b) / 2 - w / 2 - 4, my, w + 8, th, "transparent", "#ffffff", width=1, rough=0)
            sc.text(s, (a + b) / 2, my, LABEL, ink, "center")
            sc.path([(a + step, my + th + 6), (b - step, my + th + 6)], stroke, dashed)
    footer(sc, spec, end + 20)
    if len(spec["messages"]) > MAX_NODES:
        sc.find("warn", "too-many-messages", f"{len(spec['messages'])} messages (> {MAX_NODES}); split by phase")


# ---------- output ----------

def seed(s):
    return int(hashlib.sha256(s.encode()).hexdigest()[:7], 16) + 1


def r1(v):
    return round(v, 1)


def binding(node, pt):
    return {"elementId": node["sid"], "focus": 0, "gap": ARROW_GAP, "mode": "orbit",
            "fixedPoint": [round((pt[0] - node["x"]) / node["w"], 4), round((pt[1] - node["y"]) / node["h"], 4)]}


def to_excalidraw(sc):
    bound = {}
    for it in sc.items:
        if it["t"] == "text" and it["container"]:
            bound.setdefault(it["container"], []).append({"id": it["id"], "type": "text"})
        if it["t"] == "path":
            for sid in dict.fromkeys(n["sid"] for n in (it["start"], it["end"]) if n):
                bound.setdefault(sid, []).append({"id": it["id"], "type": "arrow"})
    out = []
    for it in sc.items:
        el = {"id": it["id"], "angle": 0, "strokeColor": INK, "backgroundColor": "transparent", "fillStyle": "solid",
              "strokeWidth": 1, "strokeStyle": "solid", "roughness": 1, "opacity": 100,
              "groupIds": [it["group"]] if it.get("group") else [], "frameId": None, "roundness": None,
              "seed": seed(it["id"]), "version": 1, "versionNonce": seed("v" + it["id"]), "isDeleted": False,
              "boundElements": bound.get(it["id"], []), "updated": 1, "link": None, "locked": False}
        if it["t"] == "text":
            el.update(type="text", x=r1(it["x"]), y=r1(it["y"]), width=r1(it["w"]), height=r1(it["h"]),
                      strokeColor=it["color"], text=it["s"], originalText=it["s"], fontSize=it["size"], fontFamily=5,
                      textAlign=it["align"], verticalAlign="middle" if it["container"] else "top",
                      containerId=it["container"], lineHeight=LINE, autoResize=True)
        elif it["t"] == "path":
            x0, y0 = it["pts"][0]
            pts = [[r1(x - x0), r1(y - y0)] for x, y in it["pts"]]
            el.update(type="arrow" if it["arrow"] else "line", x=r1(x0), y=r1(y0), points=pts,
                      width=r1(max(p[0] for p in pts) - min(p[0] for p in pts)),
                      height=r1(max(p[1] for p in pts) - min(p[1] for p in pts)),
                      strokeColor=it["color"], strokeWidth=it["sw"], strokeStyle="dashed" if it["dashed"] else "solid",
                      lastCommittedPoint=None, startArrowhead=None, endArrowhead="arrow" if it["arrow"] else None,
                      startBinding=binding(it["start"], it["pts"][0]) if it["start"] else None,
                      endBinding=binding(it["end"], it["pts"][-1]) if it["end"] else None)
            if it["arrow"]:
                el["elbowed"] = False
        else:
            el.update(type="rectangle" if it["t"] == "rect" else it["t"], x=r1(it["x"]), y=r1(it["y"]),
                      width=r1(it["w"]), height=r1(it["h"]), strokeColor=it["stroke"], backgroundColor=it["fill"],
                      strokeWidth=it["sw"], strokeStyle="dashed" if it["dashed"] else "solid", roughness=it["rough"],
                      roundness={"type": 3} if it["t"] == "rect" else None)
        out.append(el)
    return {"type": "excalidraw", "version": 2, "source": "tech-diagram", "elements": out,
            "appState": {"viewBackgroundColor": "#ffffff", "gridSize": None}, "files": {}}


def svg_text(it):
    anchor, x = ("middle", it["x"] + it["w"] / 2) if it["align"] == "center" else ("start", it["x"])
    out = []
    if it["bg"]:
        out.append(f'<rect x="{r1(it["x"] - 4)}" y="{r1(it["y"])}" width="{r1(it["w"] + 8)}" '
                   f'height="{r1(it["h"])}" fill="{it["bg"]}"/>')
    for i, ln in enumerate(it["s"].split("\n")):
        y = it["y"] + (i * LINE + 0.95) * it["size"]
        out.append(f'<text x="{r1(x)}" y="{r1(y)}" font-size="{it["size"]}" fill="{it["color"]}" '
                   f'text-anchor="{anchor}">{escape(ln)}</text>')
    return "\n".join(out)


def svg_path(it):
    dash = ' stroke-dasharray="7 6"' if it["dashed"] else ""
    d = "M" + " L".join(f"{r1(x)} {r1(y)}" for x, y in it["pts"])
    out = [f'<path d="{d}" fill="none" stroke="{it["color"]}" stroke-width="{it["sw"]}" '
           f'stroke-linejoin="round"{dash}/>']
    if it["arrow"]:
        (x1, y1), (x2, y2) = it["pts"][-2:]
        a = math.atan2(y2 - y1, x2 - x1)
        wing = [(x2 - 11 * math.cos(a + s), y2 - 11 * math.sin(a + s)) for s in (0.42, -0.42)]
        out.append(f'<path d="M{r1(wing[0][0])} {r1(wing[0][1])} L{r1(x2)} {r1(y2)} L{r1(wing[1][0])} '
                   f'{r1(wing[1][1])}" fill="none" stroke="{it["color"]}" stroke-width="{it["sw"]}" '
                   'stroke-linecap="round" stroke-linejoin="round"/>')
    return "\n".join(out)


def svg_shape(it):
    x, y, w, h = (r1(it[k]) for k in "xywh")
    attrs = f'fill="{it["fill"]}" stroke="{it["stroke"]}" stroke-width="{it["sw"]}"'
    if it["dashed"]:
        attrs += ' stroke-dasharray="7 6"'
    if it["t"] == "diamond":
        pts = f"{r1(x + w / 2)},{y} {r1(x + w)},{r1(y + h / 2)} {r1(x + w / 2)},{r1(y + h)} {x},{r1(y + h / 2)}"
        return f'<polygon points="{pts}" {attrs}/>'
    if it["t"] == "ellipse":
        return f'<ellipse cx="{r1(x + w / 2)}" cy="{r1(y + h / 2)}" rx="{r1(w / 2)}" ry="{r1(h / 2)}" {attrs}/>'
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" {attrs}/>'


def to_svg(sc, spec):
    x0, y0, x1, y1 = sc.bounds()
    x0, y0, w, h = x0 - 24, y0 - 24, math.ceil(x1 - x0 + 48), math.ceil(y1 - y0 + 48)
    draw = {"text": svg_text, "path": svg_path}
    body = "\n".join(draw.get(it["t"], svg_shape)(it) for it in sc.items)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="{r1(x0)} {r1(y0)} {w} {h}" '
           f'role="img" aria-labelledby="diagram-title diagram-desc" font-family="{FONT_CSS}">\n'
           f'<title id="diagram-title">{escape(spec["title"])}</title>\n'
           f'<desc id="diagram-desc">{escape(spec["alt"])}</desc>\n'
           f'<rect x="{r1(x0)}" y="{r1(y0)}" width="{w}" height="{h}" fill="#ffffff"/>\n{body}\n</svg>\n')
    return svg, w, h


def find_chrome():
    for c in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        if shutil.which(c):
            return shutil.which(c)
    for app in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                "/Applications/Chromium.app/Contents/MacOS/Chromium"):
        if os.path.exists(app):
            return app
    return None


def write_png(svg, png, w, h):
    """Return an error message, or None on success. An existing PNG is replaced only on success."""
    rsvg, chrome = shutil.which("rsvg-convert"), find_chrome()
    if not rsvg and not chrome:
        return "no rsvg-convert or Chrome/Chromium found; open the SVG in a browser instead"
    work = Path(tempfile.mkdtemp())
    shot, r = work / "out.png", None
    try:
        if rsvg:
            r = subprocess.run([rsvg, "-z", "2", "-o", str(shot), str(svg)], capture_output=True, text=True, timeout=60)
        else:
            r = subprocess.run([chrome, "--headless", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
                                f"--user-data-dir={work / 'profile'}", "--force-device-scale-factor=2",
                                f"--window-size={w},{h}", f"--screenshot={shot}", svg.resolve().as_uri()],
                               capture_output=True, text=True, timeout=60)
        if r.returncode:
            return f"PNG export failed (exit {r.returncode}): {r.stderr.strip()[-300:]}"
        data = shot.read_bytes()
        if not (data.startswith(b"\x89PNG") and b"IEND" in data[-12:]):
            return "PNG export failed: the renderer wrote an incomplete file"
        replace_all([(png, data)])
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"PNG export failed: {str(e)[:300]}"
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return None


def replace_all(outputs):
    """Stage every (path, bytes) next to its destination, then rename, so a failed write replaces nothing."""
    staged = []
    try:
        for path, data in outputs:
            if path.is_dir():
                raise SpecError(f"{path} is a directory")
            fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tech-diagram-")
            staged.append((tmp, path))
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.chmod(tmp, path.stat().st_mode & 0o777 if path.exists() else 0o644)
        for tmp, path in staged:
            os.replace(tmp, path)
    finally:
        for tmp, _ in staged:
            if os.path.exists(tmp):
                os.unlink(tmp)


def digest(scene):
    body = {k: v for k, v in scene.items() if k != "generated"}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def hand_edited(path):
    """True when an existing scene is not exactly what this script wrote. The app drops our digest on save."""
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
        return old["generated"]["sha256"] != digest(old)
    except (ValueError, KeyError, TypeError):
        return True


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("spec", type=Path)
    ap.add_argument("-o", "--out", type=Path, help="output path without extension")
    ap.add_argument("--png", action="store_true", help="also export a PNG for visual review")
    ap.add_argument("--check", action="store_true", help="validate and lint only; write nothing")
    ap.add_argument("--force", action="store_true", help="overwrite a scene that was edited by hand")
    ap.add_argument("--format", choices=("text", "json"), default="text")
    args = ap.parse_args()

    try:
        spec = json.loads(args.spec.read_text(encoding="utf-8"))
        layout = validate(spec)
        sc = Scene()
        (grid if layout == "grid" else sequence)(spec, sc)
        lint_common(sc, spec)
        files = []
        if not args.check:
            prefix = str(args.out or args.spec.with_suffix(""))
            exc, svg, png = (Path(prefix + ext) for ext in (".excalidraw", ".svg", ".png"))
            for out in (exc, svg, png):
                if out.exists() and out.samefile(args.spec):
                    raise SpecError(f"output {out} is the spec itself; choose another -o")
            if exc.exists() and hand_edited(exc) and not args.force:
                raise SpecError(f"{exc} was edited outside this script; choose another -o or pass --force")
            scene = to_excalidraw(sc)
            scene["generated"] = {"by": "tech-diagram", "sha256": digest(scene)}
            markup, w, h = to_svg(sc, spec)
            exc.parent.mkdir(parents=True, exist_ok=True)
            body = json.dumps(scene, ensure_ascii=False, indent=1, allow_nan=False) + "\n"
            replace_all([(exc, body.encode()), (svg, markup.encode())])
            files = [str(exc), str(svg)]
            if args.png:
                problem = write_png(svg, png, w, h)
                if problem:
                    sc.find("warn", "png-export", problem + ("; the existing PNG is stale" if png.exists() else ""))
                else:
                    files.append(str(png))
    except (OSError, ValueError, SpecError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    if args.format == "json":
        print(json.dumps({"files": files, "findings": sc.findings}, ensure_ascii=False, indent=2))
    else:
        for f in files:
            print(f"wrote {f}")
        for f in sc.findings:
            print(f"{f['level']}: [{f['rule']}] {f['message']}")
        if not sc.findings:
            print("no layout findings")
    return 1 if any(f["level"] == "error" for f in sc.findings) else 0


if __name__ == "__main__":
    sys.exit(main())
