# -*- coding: utf-8 -*-
"""
rebar_gate_core.py —— 分构件钢筋闸门共用内核（v3，2026-12-18）

为什么要有它
------------
旧版 check_rebar_enclosure.py（v2）只按「柱」的坐标约定写死，套到别的构件会在 4 处静默失效
（已用合成曲线实测，不是推测）：

  1. 用 len(curves)==3 认纵筋
       → 顶层柱 / 屋面柱（柱顶 90° 弯锚）纵筋是 5 段（直-弧-横-弧-直），被错判成箍筋
         → bars=0，假 FAIL。
  2. 坐标平面写死 XY
       → 梁（箍筋躺在 YZ 平面）tie_bbox 退化成 method=points → 标 needs_manual，
         但 judge 仍返回 ok=True → **静默 PASS，等于没判**。
  3. 纵筋轴位取「z 跨度最大的直线段」
       → 水平梁纵筋 dz=0，取到的是梁端坐标（如 (-4000,247)），不是截面位置 → XY 判据失效。
  4. 纵筋半径全局一个值
       → 混合直径（4D22+8D20）落回 BAR_R_DEFAULT=11.0，无提示。

本内核把「构件轴 axis / 截面平面 plane / 判据」全部参数化，由分构件脚本（gate_column /
gate_beam / gate_wall / gate_slab / gate_foundation / gate_stair）传入；构件类别改由
**几何特征**判定（不看曲线条数）；纵筋半径**逐根**取。

约定
----
· 构件轴 axis ∈ {"x","y","z"}：纵筋沿它走，箍筋垂直于它（躺在截面平面 plane 里）。
    axis="z" → plane=("x","y")   （柱、端柱、梯柱、墙竖向筋）
    axis="x" → plane=("y","z")   （X 向梁）
    axis="y" → plane=("x","z")   （Y 向梁）
· 截面坐标 (u, v) = plane 的两个轴，顺序见 PLANE_OF。
· 类别（classify）：
    span(axis) <= max(3*d, 60)      → "tie"   箍筋 / 拉筋（躺在截面平面内）
    否则                            → "bar"   纵筋
    纵筋里出现既不平行也不垂直于轴、长于 other_len(100mm) 的直线段 → "other"
                                              （吊筋 / 斜筋 / 斜爬弯锚），needs_manual，不静默 PASS
  注：箍筋的 135° 钩尾是斜段，但它已先被判成 tie，不会因斜段被改判（见 classify 实现顺序）。

判据 R1~R5（与 v2 完全一致，只是坐标换成 (u,v)、半径逐根）
--------------------------------------------------------
  R1 每根纵筋必须被至少一条箍筋圈住（纵筋截面整体落在该箍中心线内，容差 inside_tol 0.5mm）
  R2 每条矩形封闭箍的**每一个转角**必须正好包住一根纵筋：
     纵筋中心到两条箍筋中心线的距离均 = 箍筋半径 r + 该纵筋半径 rb（容差 tol 2mm）
  R3 拉筋 / 单支箍（一维退化，min(w,h) < min_edge 30mm）：两个端头各须有一根纵筋
  R4 异形箍 / 斜放箍（取不到 2 竖边 + 2 横边）→ needs_manual，不计 FAIL，须人工复核
  R5 信息项：每箍包住几根纵筋、每根纵筋被哪几条箍包住、各角偏差

退出码约定（各 gate 脚本）：0 = 无 FAIL；1 = 有 FAIL（阻塞）；2 = 输入/连接错误。
"""
from __future__ import annotations

import json
import math
import os
import sys

AXES = ("x", "y", "z")
AXI = {"x": 0, "y": 1, "z": 2}
PLANE_OF = {"z": ("x", "y"), "x": ("y", "z"), "y": ("x", "z")}
BAR_R_DEFAULT = 11.0
TIE_R_DEFAULT = 6.0


# ------------------------------------------------------------------ 基础工具
def axis_name(a):
    if isinstance(a, str):
        s = a.strip().lower()
        if s in AXI:
            return s
        raise ValueError("bad axis %r (want x|y|z)" % (a,))
    return AXES[int(a)]


def _pt(c, k):
    p = c.get(k)
    if not p:
        return None
    return (float(p["x"]), float(p["y"]), float(p["z"]))


def curve_pts(c):
    out = []
    for k in ("start", "mid", "end"):
        p = _pt(c, k)
        if p:
            out.append(p)
    return out


def bbox_of_curves(curves):
    """返回 (lo[3], hi[3])；无点时 None。"""
    pts = [p for c in curves for p in curve_pts(c)]
    if not pts:
        return None
    lo = [min(p[i] for p in pts) for i in range(3)]
    hi = [max(p[i] for p in pts) for i in range(3)]
    return lo, hi


def span(curves, ax):
    bb = bbox_of_curves(curves)
    if not bb:
        return 0.0
    i = AXI[axis_name(ax)]
    return bb[1][i] - bb[0][i]


def line_segments(curves):
    """只取 type=='line' 的直线段 → [(start(x,y,z), end(x,y,z), length)]"""
    out = []
    for c in curves:
        if str(c.get("type", "line")).strip().lower() != "line":
            continue
        s = _pt(c, "start")
        e = _pt(c, "end")
        if not s or not e:
            continue
        L = math.sqrt(sum((e[i] - s[i]) ** 2 for i in range(3)))
        if L <= 1e-9:
            continue
        out.append((s, e, L))
    return out


def longest_segment_along(curves, ax):
    """沿构件轴投影最长的直线段 → (delta, start, end, length) 或 None"""
    i = AXI[axis_name(ax)]
    best = None
    for s, e, L in line_segments(curves):
        d = abs(e[i] - s[i])
        if best is None or d > best[0]:
            best = (d, s, e, L)
    return best


def cluster(vals, tol=20.0):
    """一维聚类（用于排数 / 轴位去重）。返回各簇均值。"""
    s = sorted(float(v) for v in vals)
    groups = []
    for v in s:
        if groups and v - groups[-1][-1] <= tol:
            groups[-1].append(v)
        else:
            groups.append([v])
    return [sum(g) / len(g) for g in groups]


# ------------------------------------------------------------------ 几何分类
def classify(curves, axis, diam, tie_factor=3.0, tie_min=60.0, other_len=100.0):
    """按几何判「纵筋 / 箍筋 / 其它」，不看曲线条数。

    返回 dict：kind ∈ {"bar","tie","other","empty"}, axis_span, tie_tol, diag_len
    """
    ax = axis_name(axis)
    i = AXI[ax]
    bb = bbox_of_curves(curves)
    if not bb:
        return {"kind": "empty", "axis_span": 0.0, "tie_tol": 0.0, "diag_len": 0.0}
    sp = bb[1][i] - bb[0][i]
    tie_tol = max(tie_factor * float(diam or 0.0), float(tie_min))

    diag = 0.0
    for s, e, L in line_segments(curves):
        if L < other_len:
            continue
        v = [e[k] - s[k] for k in range(3)]
        L2 = math.sqrt(sum(x * x for x in v)) or 1.0
        c = abs(v[i]) / L2
        if 0.02 < c < 0.98:          # 与构件轴夹角 1° ~ 89° 的斜段
            diag = max(diag, L)

    if sp <= tie_tol:
        kind = "tie"                  # 躺在截面平面里 → 箍筋 / 拉筋
    else:
        kind = "bar"                  # 沿构件轴延伸 → 纵筋
        if diag > 0.0:
            kind = "other"            # 纵筋带大斜段 → 吊筋 / 斜筋 → 人工复核
    return {"kind": kind, "axis_span": sp, "tie_tol": tie_tol, "diag_len": diag}


def bar_pos(curves, axis):
    """纵筋在截面平面内的轴位 (u, v)：取沿构件轴最长直线段的中点。"""
    ax = axis_name(axis)
    i = AXI[ax]
    j, k = [x for x in range(3) if x != i]
    seg = longest_segment_along(curves, ax)
    if not seg:
        return None
    _, s, e, L = seg
    return ((s[j] + e[j]) / 2.0, (s[k] + e[k]) / 2.0)


def tie_bbox_from_curves(curves, plane=("x", "y"), min_len=30.0, axis_tol=0.5):
    """箍筋在截面平面内的外包矩形 → (u_min, u_max, v_min, v_max, method)。

    优先用「轴对齐且长度 ≥ min_len 的直线段」的极值（135° 钩尾是斜线段，天然被排除）；
    取不到 2 条 u 向边 + 2 条 v 向边 → 退回全部曲线点集外包，method='points'（异形箍）。
    """
    j = AXI[axis_name(plane[0])]
    k = AXI[axis_name(plane[1])]
    us, vs = [], []
    for s, e, L in line_segments(curves):
        du = abs(e[j] - s[j])
        dv = abs(e[k] - s[k])
        if max(du, dv) < min_len:
            continue
        if du <= axis_tol and dv > axis_tol:        # 沿 v 的边（u 恒定）
            us.append((s[j] + e[j]) / 2.0)
        elif dv <= axis_tol and du > axis_tol:      # 沿 u 的边（v 恒定）
            vs.append((s[k] + e[k]) / 2.0)
    if len(us) >= 2 and len(vs) >= 2:
        return (min(us), max(us), min(vs), max(vs), "edges")
    pts = [p for c in curves for p in curve_pts(c)]
    if not pts:
        return None
    return (min(p[j] for p in pts), max(p[j] for p in pts),
            min(p[k] for p in pts), max(p[k] for p in pts), "points")


def detect_horizontal_axis(curves_list, which="max"):
    """在一组曲线里挑水平轴（x / y）——用于梁、墙「沿哪个方向走」的自动识别。"""
    sx = sy = 0.0
    for cs in curves_list:
        bb = bbox_of_curves(cs)
        if not bb:
            continue
        sx = max(sx, bb[1][0] - bb[0][0])
        sy = max(sy, bb[1][1] - bb[0][1])
    return "x" if (sx >= sy) == (which == "max") else "y"


# ------------------------------------------------------------------ 弯折（G1/G2 辅助）
def bend_tails(curves, axis, min_len=20.0, min_angle=2.0):
    """找出与构件轴不平行（即发生方向改变）的直线尾段。

    返回 [{len, angle, dz, proj_h, proj_v, start, end}]
      angle  = 该尾段方向与「沿轴主段方向」的夹角（0~180°）；90° 即直角弯
      dz     = 尾段两端 z 差（水平段应为 0）
      proj_h = 尾段水平投影长；proj_v = |dz|
    """
    ax = axis_name(axis)
    i = AXI[ax]
    main = longest_segment_along(curves, ax)
    if not main:
        return []
    _, ms, me, mL = main
    mv = [me[k] - ms[k] for k in range(3)]
    mn = math.sqrt(sum(x * x for x in mv)) or 1.0
    mv = [x / mn for x in mv]
    out = []
    for s, e, L in line_segments(curves):
        if L < min_len:
            continue
        if s == ms and e == me:
            continue
        v = [e[k] - s[k] for k in range(3)]
        vn = math.sqrt(sum(x * x for x in v)) or 1.0
        cosv = sum(v[k] * mv[k] for k in range(3)) / vn
        cosv = max(-1.0, min(1.0, cosv))
        ang = math.degrees(math.acos(cosv))
        if ang < min_angle or ang > 180.0 - min_angle:
            continue
        dz = e[2] - s[2]
        proj_h = math.sqrt((e[0] - s[0]) ** 2 + (e[1] - s[1]) ** 2)
        out.append({"len": round(L, 2), "angle": round(ang, 3),
                    "dx": round(e[0] - s[0], 3), "dy": round(e[1] - s[1], 3),
                    "dz": round(dz, 3), "proj_h": round(proj_h, 2),
                    "proj_v": round(abs(dz), 3),
                    "start": [round(x, 2) for x in s], "end": [round(x, 2) for x in e]})
    return out


def bend_tails_general(curves, min_len=20.0, min_angle=2.0):
    """以「最长直线段」为参考方向找弯折尾段 —— 用于**斜向构件**（梯板沿斜面）或轴向未知的筋。

    与 bend_tails 的差别：bend_tails 的参考方向是「沿某坐标轴的最长段」（构件轴已知时用）；
    本函数不假设构件轴，参考方向 = 整根筋最长直线段的方向（梯板纵筋即斜面方向）。
    返回字段同 bend_tails（len / angle / dx / dy / dz / proj_h / proj_v / start / end）。
    """
    md = main_direction(curves)
    if not md:
        return []
    mv, mL, ms, me = md
    out = []
    for s, e, L in line_segments(curves):
        if L < min_len:
            continue
        if s == ms and e == me:
            continue
        v = [e[k] - s[k] for k in range(3)]
        vn = math.sqrt(sum(x * x for x in v)) or 1.0
        cosv = sum(v[k] * mv[k] for k in range(3)) / vn
        cosv = max(-1.0, min(1.0, cosv))
        ang = math.degrees(math.acos(cosv))
        if ang < min_angle or ang > 180.0 - min_angle:
            continue
        dz = e[2] - s[2]
        proj_h = math.sqrt((e[0] - s[0]) ** 2 + (e[1] - s[1]) ** 2)
        out.append({"len": round(L, 2), "angle": round(ang, 3),
                    "dx": round(e[0] - s[0], 3), "dy": round(e[1] - s[1], 3),
                    "dz": round(dz, 3), "proj_h": round(proj_h, 2),
                    "proj_v": round(abs(dz), 3),
                    "start": [round(x, 2) for x in s], "end": [round(x, 2) for x in e]})
    return out


def main_direction(curves):
    """最长直线段的方向向量（单位），用于梯段斜面判读。"""
    segs = line_segments(curves)
    if not segs:
        return None
    s, e, L = max(segs, key=lambda t: t[2])
    v = [e[k] - s[k] for k in range(3)]
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v], L, s, e


# ------------------------------------------------------------------ 判据 R1~R5
def _norm_bars(bars, bar_r=None):
    out = []
    for i, b in enumerate(bars):
        if isinstance(b, dict):
            uv = b.get("uv") or b.get("xy") or b.get("p")
            r = b.get("r")
        else:
            uv = b
            r = None
        if r is None:
            if isinstance(bar_r, (list, tuple)):
                r = float(bar_r[i])
            elif bar_r is None:
                r = BAR_R_DEFAULT
            else:
                r = float(bar_r)
        out.append({"i": i, "uv": (float(uv[0]), float(uv[1])), "r": float(r)})
    return out


def _norm_ties(bars, ties):
    """统一成 [{name,xmin,xmax,ymin,ymax,r,method}]；兼容旧 {name,a,b}（按纵筋质心对称）。"""
    cx = sum(b["uv"][0] for b in bars) / len(bars) if bars else 0.0
    cy = sum(b["uv"][1] for b in bars) / len(bars) if bars else 0.0
    out = []
    for t in ties:
        if "xmin" in t:
            out.append({"name": t.get("name", "tie"), "xmin": t["xmin"], "xmax": t["xmax"],
                        "ymin": t["ymin"], "ymax": t["ymax"],
                        "r": t.get("r", TIE_R_DEFAULT), "method": t.get("method", "edges")})
        else:
            a, b = t["a"], t["b"]
            out.append({"name": t.get("name", "tie"), "xmin": cx - a, "xmax": cx + a,
                        "ymin": cy - b, "ymax": cy + b,
                        "r": t.get("r", TIE_R_DEFAULT), "method": "edges"})
    return out


def judge(bars, ties, bar_r=None, tol=2.0, inside_tol=0.5, min_edge=30.0):
    """bars: [[u,v],...] 或 [{uv:[u,v], r:rb},...]；ties: 见 _norm_ties。
    返回 dict，ok=False 即 FAIL。纵筋半径逐根生效（混合直径不再落默认值）。"""
    B = _norm_bars(bars, bar_r)
    ties = _norm_ties(B, ties)
    res = {"ok": True, "uncovered": [], "empty_corners": [], "loose_tie_ends": [],
           "needs_manual": [], "ties": [], "per_bar": []}

    # R1 每根纵筋必须被至少一条箍圈住
    for b in B:
        bx, by = b["uv"]
        rb = b["r"]
        ins = []
        for t in ties:
            r = t["r"]
            if (bx - rb >= t["xmin"] + r - inside_tol) and (bx + rb <= t["xmax"] - r + inside_tol) \
               and (by - rb >= t["ymin"] + r - inside_tol) and (by + rb <= t["ymax"] - r + inside_tol):
                ins.append(t["name"])
        if not ins:
            res["uncovered"].append({"i": b["i"], "xy": [round(bx, 2), round(by, 2)],
                                     "r": rb})
        res["per_bar"].append({"i": b["i"], "xy": [round(bx, 2), round(by, 2)],
                               "r": rb, "in": ins})

    # R2 / R3 / R4 逐箍分类判定
    for t in ties:
        r = t["r"]
        w = t["xmax"] - t["xmin"]
        h = t["ymax"] - t["ymin"]
        cnt = sum(1 for p in res["per_bar"] if t["name"] in p["in"])
        rec = {"name": t["name"], "bbox": [round(t["xmin"], 1), round(t["xmax"], 1),
                                           round(t["ymin"], 1), round(t["ymax"], 1)],
               "r": r, "method": t.get("method", "edges"), "n_bars": cnt, "kind": "rect"}

        if min(w, h) < min_edge:                     # R3 拉筋 / 单支箍（一维退化）
            rec["kind"] = "linear"
            if w >= h:
                cy = (t["ymin"] + t["ymax"]) / 2.0
                pts = [(t["xmin"], cy), (t["xmax"], cy)]
            else:
                cx = (t["xmin"] + t["xmax"]) / 2.0
                pts = [(cx, t["ymin"]), (cx, t["ymax"])]
            ends = []
            for (ex, ey) in pts:
                best = None
                for b in B:
                    bx, by = b["uv"]
                    d = math.hypot(bx - ex, by - ey)
                    dev = abs(d - (r + b["r"]))       # 与理想接触距离的偏差
                    if best is None or dev < best[0]:
                        best = (dev, d, bx, by)
                okk = (best is not None) and (best[0] <= tol)
                ends.append({"end": [round(ex, 1), round(ey, 1)],
                             "bar": ([round(best[2], 2), round(best[3], 2)] if best else None),
                             "dev": (round(best[0], 2) if best else None), "ok": okk})
                if not okk:
                    res["loose_tie_ends"].append({"tie": t["name"],
                                                  "end": [round(ex, 1), round(ey, 1)],
                                                  "dev": (round(best[0], 2) if best else None)})
            rec["ends"] = ends
            rec["n_ok_corners"] = sum(1 for e in ends if e["ok"])
            rec["corners"] = []
            res["ties"].append(rec)
            continue

        if t.get("method") == "points":              # R4 异形箍
            rec["kind"] = "irregular"
            rec["corners"] = []
            rec["n_ok_corners"] = None
            res["needs_manual"].append({"tie": t["name"], "bbox": rec["bbox"],
                                        "why": "取不到 2 竖边+2 横边（异形箍/斜放），角部判据不适用"})
            res["ties"].append(rec)
            continue

        # R2 矩形封闭箍：4 个转角各须有 1 根纵筋（按该纵筋自身半径算期望位置）
        corners = []
        for sx, xe in ((1, t["xmax"]), (-1, t["xmin"])):
            for sy, ye in ((1, t["ymax"]), (-1, t["ymin"])):
                best = None
                for b in B:
                    bx, by = b["uv"]
                    req = r + b["r"]
                    dx = (xe - bx) * sx
                    dy = (ye - by) * sy
                    dev = max(abs(dx - req), abs(dy - req))
                    if best is None or dev < best[0]:
                        best = (dev, bx, by, req)
                okk = (best is not None) and (best[0] <= tol)
                exp = ([round(xe - sx * best[3], 2), round(ye - sy * best[3], 2)]
                       if best else None)
                corners.append({"corner": [round(xe, 2), round(ye, 2)],
                                "expect": exp,
                                "bar": ([round(best[1], 2), round(best[2], 2)] if best else None),
                                "dev": (round(best[0], 2) if best else None), "ok": okk})
                if not okk:
                    res["empty_corners"].append({"tie": t["name"],
                                                 "corner": [round(xe, 2), round(ye, 2)],
                                                 "expect": exp,
                                                 "dev": (round(best[0], 2) if best else None)})
        rec["corners"] = corners
        rec["n_ok_corners"] = sum(1 for c in corners if c["ok"])
        res["ties"].append(rec)

    if res["uncovered"] or res["empty_corners"] or res["loose_tie_ends"]:
        res["ok"] = False
    return res


def emit_report(tag, key, r, nbars, nties):
    """统一打印（各 gate 脚本共用）。"""
    print(("[PASS] " if r["ok"] else "[FAIL] ") + str(key) +
          "  bars=%d ties=%d uncovered=%d empty_corners=%d loose_ends=%d manual=%d" %
          (nbars, nties, len(r["uncovered"]), len(r["empty_corners"]),
           len(r["loose_tie_ends"]), len(r["needs_manual"])))
    for t in r["ties"]:
        k = t["kind"]
        if k == "linear":
            print("      %-14s 拉筋 bbox=%s  两端 %d/2 有纵筋" %
                  (t["name"], t["bbox"], t["n_ok_corners"]))
        elif k == "irregular":
            print("      %-14s 异形箍 bbox=%s  需人工复核" % (t["name"], t["bbox"]))
        else:
            print("      %-14s 矩形箍 bbox=%s r=%s 包住 %d 根  角 4 中 %d 个有纵筋" %
                  (t["name"], t["bbox"], t["r"], t["n_bars"], t["n_ok_corners"]))
    for u in r["uncovered"]:
        print("      !! 未被任何箍圈住 纵筋#%d %s r=%s" % (u["i"], u["xy"], u.get("r")))
    for e in r["empty_corners"]:
        print("      !! 空角 %s 角%s 期望纵筋在 %s（最近偏差 %s）" %
              (e["tie"], e["corner"], e["expect"], e["dev"]))
    for e in r["loose_tie_ends"]:
        print("      !! 拉筋端头悬空 %s 端%s（偏差 %s）" % (e["tie"], e["end"], e["dev"]))
    for e in r["needs_manual"]:
        print("      ?? 需人工复核 %s bbox=%s ：%s" % (e["tie"], e["bbox"], e["why"]))


# ------------------------------------------------------------------ TCP 回读
def _unwrap(r):
    res = r.get("result") if isinstance(r, dict) else None
    if isinstance(res, dict) and "content" in res:
        txt = "\n".join(c.get("text", "") for c in res["content"] if c.get("type") == "text")
        try:
            res = json.loads(txt)
        except Exception:
            res = {}
    return res or {}


def tcp(method, params=None, timeout=180):
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    from rc_call import call
    return _unwrap(call(method, params or {}, timeout=timeout))


def host_rebar_ids(host_id):
    return tcp("get_rebar_host_data", {"hostId": host_id}, timeout=180).get("rebarIds", []) or []


def rebar_curves(rid):
    return tcp("get_rebar_geometry", {"rebarId": rid}, timeout=120).get("curves", []) or []


def rebar_diam(rid):
    d = tcp("get_rebar_element_data", {"rebarId": rid}, timeout=120)
    v = d.get("barDiameterMm")
    try:
        return float(v) if v else 0.0
    except Exception:
        return 0.0


def read_host(host_id, axis="z", min_edge=30.0, tie_factor=3.0, tie_min=60.0,
              other_len=100.0, verbose=True):
    """回读宿主全部钢筋 → (bars, ties, meta)

    bars: [{"uv":[u,v], "r":rb, "id":rid}]   （r 可能为 None：回读不到直径）
    ties: [{"name","xmin","xmax","ymin","ymax","r","method","id"}]
    meta: {"n","others":[id...], "warn":[...]}
    """
    ax = axis_name(axis)
    plane = PLANE_OF[ax]
    ids = host_rebar_ids(host_id)
    bars, ties, others, warn = [], [], [], []
    for rid in ids:
        cs = rebar_curves(rid)
        if not cs:
            warn.append("rebar %s 无曲线，跳过" % rid)
            continue
        d = rebar_diam(rid)
        cls = classify(cs, ax, d, tie_factor, tie_min, other_len)
        if cls["kind"] == "bar":
            uv = bar_pos(cs, ax)
            if uv is None:
                warn.append("rebar %s 取不到轴位，跳过" % rid)
                continue
            if d <= 0:
                warn.append("rebar %s 回读不到 barDiameterMm，按默认 %.1fmm" % (rid, BAR_R_DEFAULT))
            bars.append({"uv": [uv[0], uv[1]], "r": (d / 2.0 if d > 0 else None), "id": rid})
        elif cls["kind"] == "tie":
            bb = tie_bbox_from_curves(cs, plane, min_len=min_edge)
            if not bb:
                warn.append("rebar %s 箍筋无几何，跳过" % rid)
                continue
            ties.append({"name": "tie%d" % rid, "xmin": bb[0], "xmax": bb[1],
                         "ymin": bb[2], "ymax": bb[3],
                         "r": (d / 2.0 if d > 0 else TIE_R_DEFAULT),
                         "method": bb[4], "id": rid})
        elif cls["kind"] == "other":
            others.append({"id": rid, "diag_len": round(cls["diag_len"], 1),
                           "axis_span": round(cls["axis_span"], 1)})
        else:
            warn.append("rebar %s 曲线为空" % rid)
    meta = {"n": len(ids), "axis": ax, "plane": list(plane),
            "others": others, "warn": warn,
            "barR": sorted({round(b["r"], 2) for b in bars if b["r"]}),
            "tieR": sorted({round(t["r"], 2) for t in ties})}
    if verbose:
        print("   host %s axis=%s: bars=%d ties=%d other=%d barR=%s tieR=%s" %
              (host_id, ax, len(bars), len(ties), len(others),
               meta["barR"] or "-", meta["tieR"] or "-"))
        for w in warn:
            print("   !! " + w)
        for o in others:
            print("   ?? rebar %s 判为 other（斜段 %.1fmm / 沿轴 %.1fmm）→ 需人工复核" %
                  (o["id"], o["diag_len"], o["axis_span"]))
    return bars, ties, meta


def judge_host(host_id, axis="z", tol=2.0, inside_tol=0.5, min_edge=30.0, verbose=True):
    bars, ties, meta = read_host(host_id, axis, min_edge=min_edge, verbose=verbose)
    r = judge(bars, ties, None, tol, inside_tol, min_edge)
    r["meta"] = meta
    if meta["others"]:
        # 有 other（吊筋/斜筋）→ 不是合格，标人工复核，但不改 ok（由各 gate 决定）
        r["others"] = meta["others"]
    return r, len(bars), len(ties)
