# -*- coding: utf-8 -*-
"""
check_slab_cover.py —— 板筋「平面覆盖完整性」闸门（跨任务通用 / 板、基础底板等面分布钢筋）

为什么需要它
------------
本项目两个静默缺陷都躲过了当时的所有检查：
  ① 板筋分布轴=Z（206 根沿高度 @150 堆叠）—— 见 check_rebar_dist_axis.py
  ② 板跨中整列 Y 向筋缺失（x=2925 / 3075 在 y>4000 三个板区全缺，顶底都缺）
②的根因：生成脚本按「L3 是全长梁」把 2794≤x≤3094 整条带在**全高**排除，
  而 L3 边梁其实只存在于 y 0~4000；y>4000 处 x 2794~3094 是纯板区。

本闸门做的事
------------
给定「板区矩形 + 梁的三维 bbox + 实测（或设计）钢筋轴位」，
逐板区 × 逐网格轴位算「这条轴位上应当有筋的区段」，
再用实测轴位逐段核对「有没有覆盖」——没覆盖的报缺口，退出码 1（阻塞）。

★ 指挥棒：本脚本自己的「梁带避让」是**三维**的
  —— 只有「(x,y) 落在梁的 x/y 范围」**且「该层钢筋 z 落在梁的 z 范围」**才判为被梁占。
  所以任何按 2D / 全高一刀切生成的漏建，都会被它抓出来。
  反过来，如果它输出「0 缺口」，就说明该层筋在「该有筋的地方」全都覆盖到了。

用法
----
  python check_slab_cover.py <cover_spec.json> [--dxf <纯净上层俯视.dxf>] [--z 3962]
                              [--layer S-RBAR-____-OTLN] [--tol 15] [--cover 60]
                              [--min-gap 200] [--step 25] [-v] [--out gaps.json] [--json]

cover_spec.json 结构（示例见本文件 --example）
  {
    "name": "4m 楼板 顶筋层",
    "z": 3962,                                    # 该层钢筋 z（用于三维梁带避让）
    "scale": 1.0,                                 # 连续区内每个轴位应有几根（默认 1）
    "grid": {"x":[375, 15525, 150], "y":[375, 15525, 150]},
                                            # [起, 止, 步距]，每个板区沿轴位取网格
    "zones": [ {"name":"loop13","x0":300,"y0":4150,"x1":3850,"y1":7700}, ... ],
    "beams": [ {"name":"L3","x0":2794,"x1":3094,"y0":0,"y1":4000,"z0":3550,"z1":4000}, ... ],
    "bars":  [ {"axis":"Y","pos":2925,"a":4150,"b":7700}, ... ]   # 可选；有 --dxf 时可省
  }

  · beams 必须给六个数（x0/x1/y0/y1/z0/z1）——缺 z 直接报错，不接受 2D 梁带
  · bars 的 axis：'X' = 沿 X 延伸的筋（pos 是 y）；'Y' = 沿 Y 延伸的筋（pos 是 x）
    a/b 是该筋在延伸方向上的两端（mm）

  --dxf 给一份「已隐藏非板筋的上层俯视 DXF」时，会从 S-RBAR 层自动聚类轴位
        （逐根创建的顶筋 DXF 完整；layout 多站位组 DXF 只导第 1 根 → 用 bars 直接传回读值）

退出码：0 = 无缺口（PASS）；1 = 有缺口（**阻塞**，不得进入验收/交付）；2 = 输入错误
"""
import json
import math
import os
import sys
import collections

DEF_TOL = 15.0      # 轴位匹配容差 mm
DEF_COVER = 60.0    # 端头覆盖容差 mm
DEF_MIN_GAP = 200.0 # 连续空段短于此值并入相邻梁带，不报
DEF_STEP = 25.0     # 沿轴采样步距


def _fail(msg):
    print("ERROR:", msg)
    sys.exit(2)


# ---------------------------------------------------------------- 输入
def load_spec(path):
    try:
        s = json.load(open(path, "r", encoding="utf-8"))
    except Exception as e:
        _fail("读 %s 失败：%s" % (path, e))
    for k in ("zones", "beams", "grid"):
        if k not in s:
            _fail("spec 缺字段 %s" % k)
    for z in s["zones"]:
        for k in ("name", "x0", "y0", "x1", "y1"):
            if k not in z:
                _fail("zone 缺 %s：%s" % (k, z))
    for b in s["beams"]:
        for k in ("x0", "x1", "y0", "y1", "z0", "z1"):
            if k not in b:
                _fail("beam「%s」缺 %s —— beams 必须给三维 bbox（x0/x1/y0/y1/z0/z1）"
                      "；不接受 2D 梁带（本项目漏筋的根因就是按 2D 全高一刀切）"
                      % (b.get("name", "?"), k))
    return s


def extract_from_dxf(path, layer):
    """从 DXF 的钢筋层聚出轴位 → {轴位:[[a,b],...]} 两个方向"""
    import ezdxf
    doc = ezdxf.readfile(path)
    v, h = {}, {}
    for e in doc.modelspace():
        if e.dxftype() != "LINE" or e.dxf.layer != layer:
            continue
        a, b = e.dxf.start, e.dxf.end
        dx, dy = b.x - a.x, b.y - a.y
        L = math.hypot(dx, dy)
        if L < 1000:
            continue
        if abs(dx) < 1.0:
            v.setdefault(round(a.x, 1), []).append((min(a.y, b.y), max(a.y, b.y)))
        elif abs(dy) < 1.0:
            h.setdefault(round(a.y, 1), []).append((min(a.x, b.x), max(a.x, b.x)))
    return _merge(v), _merge(h)


def _merge(d, tol=6.5):
    ks = sorted(d)
    out = []
    for k in ks:
        if out and k - out[-1][0] <= tol:
            out[-1][1].extend(d[k])
        else:
            out.append([k, list(d[k])])
    return out


# ---------------------------------------------------------------- 几何
def in_beam(x, y, z, beams):
    """三维判定：只有 (x,y) 在梁平面范围内 **且** z 在梁高范围内，才算被梁占"""
    for b in beams:
        if (b["x0"] <= x <= b["x1"] and b["y0"] <= y <= b["y1"]
                and b["z0"] <= z <= b["z1"]):
            return b.get("name", "?")
    return None


def free_segments(zone, fixed, direction, z, beams, step, min_gap):
    """zone 内、沿 direction 方向、固定另一轴 = fixed 的位置，
    连续「不被梁占」的区段列表 [[a,b], ...]（长度 < min_gap 的不报）"""
    if direction == "Y":     # 沿 Y 走，固定 x
        lo, hi = zone["y0"], zone["y1"]
        probe = lambda t: in_beam(fixed, t, z, beams)
    else:                    # 沿 X 走，固定 y
        lo, hi = zone["x0"], zone["x1"]
        probe = lambda t: in_beam(t, fixed, z, beams)

    segs, cur = [], lo
    t = lo
    while t <= hi:
        if probe(t):
            if t - cur >= min_gap:
                segs.append([cur, t])
            cur = t + step
        t += step
    if hi - cur >= min_gap:
        segs.append([cur, hi])
    return segs


def covered(axes, pos, a, b, tol_axis, tol_cover):
    """axes=[ [pos,[[s0,s1],...]], ... ]；位置 pos 处是否有线段覆盖 [a,b]"""
    for p, segs in axes:
        if abs(p - pos) > tol_axis:
            continue
        for s0, s1 in segs:
            if s0 <= a + tol_cover and s1 >= b - tol_cover:
                return True
    return False


def grid_positions(spec_axis, lo, hi):
    g0, g1, st = spec_axis
    out = []
    k = 0
    # 网格从 g0 起按 st 步进，落在 (lo, hi) 内的才取
    t = g0
    while t < g1 + 1e-9:
        if lo + 5 < t < hi - 5:
            out.append(round(t, 1))
        t += st
    return out


# ---------------------------------------------------------------- 主逻辑
def main():
    argv = sys.argv[1:]
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    if argv[0] == "--example":
        print(EXAMPLE)
        return 0

    spec_path = argv[0]
    opt = dict(dxf=None, z=None, layer="S-RBAR-____-OTLN", tol=DEF_TOL, cover=DEF_COVER,
               min_gap=DEF_MIN_GAP, step=DEF_STEP, verbose=False, out=None, as_json=False)
    i = 1
    while i < len(argv):
        t = argv[i]
        if t == "--dxf":
            opt["dxf"] = argv[i + 1]; i += 2
        elif t == "--z":
            opt["z"] = float(argv[i + 1]); i += 2
        elif t == "--layer":
            opt["layer"] = argv[i + 1]; i += 2
        elif t == "--tol":
            opt["tol"] = float(argv[i + 1]); i += 2
        elif t == "--cover":
            opt["cover"] = float(argv[i + 1]); i += 2
        elif t == "--min-gap":
            opt["min_gap"] = float(argv[i + 1]); i += 2
        elif t == "--step":
            opt["step"] = float(argv[i + 1]); i += 2
        elif t == "--out":
            opt["out"] = argv[i + 1]; i += 2
        elif t == "--json":
            opt["as_json"] = True; i += 1
        elif t in ("-v", "--verbose"):
            opt["verbose"] = True; i += 1
        else:
            i += 1

    spec = load_spec(spec_path)
    z = opt["z"] if opt["z"] is not None else spec.get("z")
    if z is None:
        _fail("没给该层钢筋 z：spec 里写 \"z\"，或命令行 --z <mm>")

    # ---------- 钢筋轴位来源 ----------
    if opt["dxf"]:
        v, h = extract_from_dxf(opt["dxf"], opt["layer"])
        bars_x, bars_y = h, v            # 沿 X 走的筋 = 水平线（轴位=y）；沿 Y 走的筋 = 竖线（轴位=x）
    else:
        v = h = None
        bx, by = collections.defaultdict(list), collections.defaultdict(list)
        for b in spec.get("bars") or []:
            ax = str(b.get("axis", "")).upper()
            p = float(b["pos"]); a = float(b["a"]); c = float(b["b"])
            if ax == "Y":
                by[p].append((min(a, c), max(a, c)))
            elif ax == "X":
                bx[p].append((min(a, c), max(a, c)))
            else:
                _fail("bars[].axis 只能是 X / Y：%s" % b)
        bars_x, bars_y = _merge(bx), _merge(by)
        if not bars_x and not bars_y:
            _fail("既没给 --dxf，spec 里也没 bars —— 没有任何实测钢筋可核")

    # 若给了 --dxf 又给了 bars，用 DXF 为主（bars 作补充）
    if opt["dxf"] and spec.get("bars"):
        bx, by = collections.defaultdict(list), collections.defaultdict(list)
        for b in spec["bars"]:
            ax = str(b.get("axis", "")).upper()
            p = float(b["pos"]); a = float(b["a"]); c = float(b["b"])
            (by if ax == "Y" else bx)[p].append((min(a, c), max(a, c)))
        bars_y = _merge(collections.defaultdict(list, {**{p: s for p, s in bars_y}, **by}))
        bars_x = _merge(collections.defaultdict(list, {**{p: s for p, s in bars_x}, **bx}))

    print("=== 板筋覆盖完整性闸门 ===")
    print("spec: %s" % spec_path)
    print("该层 z = %.1f mm   板区 %d 个   梁 %d 根（三维）"
          % (z, len(spec["zones"]), len(spec["beams"])))
    print("实测轴位：Y 向（沿 Y 走）%d 列；X 向（沿 X 走）%d 行\n" % (len(bars_y), len(bars_x)))

    gaps = []
    for zone in spec["zones"]:
        nm = zone["name"]
        # ---- Y 向筋（沿 Y 走，固定 x）：轴位取 grid.x ----
        for x in grid_positions(spec["grid"]["x"], zone["x0"], zone["x1"]):
            for s0, s1 in free_segments(zone, x, "Y", z, spec["beams"], opt["step"], opt["min_gap"]):
                if not covered(bars_y, x, s0, s1, opt["tol"], opt["cover"]):
                    gaps.append(dict(zone=nm, axis="Y", pos=x, a=s0, b=s1, length=s1 - s0))
        # ---- X 向筋（沿 X 走，固定 y）：轴位取 grid.y ----
        for y in grid_positions(spec["grid"]["y"], zone["y0"], zone["y1"]):
            for s0, s1 in free_segments(zone, y, "X", z, spec["beams"], opt["step"], opt["min_gap"]):
                if not covered(bars_x, y, s0, s1, opt["tol"], opt["cover"]):
                    gaps.append(dict(zone=nm, axis="X", pos=y, a=s0, b=s1, length=s1 - s0))

    # ---------- 按轴位归并（保留各自区间，不把梁带宽算进缺口长度） ----------
    def group(axis, key):
        rows = [g for g in gaps if g["axis"] == axis]
        rows.sort(key=lambda g: (g["pos"], g["a"], g["b"]))
        out = []
        seen = set()
        for g in rows:
            sig = (round(g["pos"], 1), round(g["a"], 1), round(g["b"], 1))
            if sig in seen:            # 同一区间被两个重叠板区重复计 → 去重
                continue
            seen.add(sig)
            if out and abs(out[-1]["pos"] - g["pos"]) < 1:
                out[-1]["iv"].append([g["a"], g["b"], g["zone"]])
                out[-1]["length"] += g["length"]
                out[-1]["zones"].append(g["zone"])
            else:
                out.append(dict(pos=g["pos"], iv=[[g["a"], g["b"], g["zone"]]],
                                length=g["length"], zones=[g["zone"]], key=key))
        return out

    gy = group("Y", "列"); gx = group("X", "行")

    def dump(title, rows, poslabel):
        tot = sum(r["length"] for r in rows)
        print("=" * 92)
        print("%s  %d 处（按轴位）  总长 %.1f m" % (title, len(rows), tot / 1000.0))
        print("=" * 92)
        if not rows:
            print("   无\n")
            return
        print("   %10s %5s %9s   %s" % (poslabel, "段数", "合计mm", "区间（起~止 / 板区）"))
        for r in rows:
            ivs = " | ".join("%.0f~%.0f(%s)" % (a, b, z) for a, b, z in
                             sorted(r["iv"], key=lambda t: t[0]))
            print("   %10.1f %5d %9.0f   %s"
                  % (r["pos"], len(r["iv"]), r["length"], ivs))
        print()

    dump("【Y 向筋（沿 Y 走，竖直那族）缺口】", gy, "x")
    dump("【X 向筋（沿 X 走，水平那族）缺口】", gx, "y")

    # ---------- 「整列/整行缺失」诊断：疑避让一刀切 ----------
    def blanket(rows):
        if not rows:
            return
        hit = [r for r in rows if len(r["iv"]) >= 2]
        if not hit:
            print("—— 整列缺失疑似：无（没有哪个轴位在多个板区连续缺）——\n")
            return
        print("—— 整列缺失疑似（同轴位在多个板区都缺 → 疑避让按全高一刀切）——")
        for r in sorted(hit, key=lambda x: -len(x["iv"])):
            print("   轴位 %.1f  在 %d 个板区都缺（%s）→ 查生成脚本对该轴位的排除判据是否缺 y/z 作用域"
                  % (r["pos"], len(r["iv"]), ",".join(sorted(set(r["zones"])))))
        print()

    blanket(gy)
    blanket(gx)

    total = sum(r["length"] for r in gy) + sum(r["length"] for r in gx)
    print("缺口合计：%d 列(Y) + %d 行(X) = %d 处，总长 %.1f m"
          % (len(gy), len(gx), len(gy) + len(gx), total / 1000.0))

    if opt["out"]:
        json.dump(dict(z=z, gaps_y=gy, gaps_x=gx, total_len_mm=total),
                  open(opt["out"], "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("明细已写：%s" % opt["out"])

    if total > 0:
        print("\n★ 闸门未通过 —— 有缺口，不得进入验收/交付。"
              "\n  处置：① 先确认该轴位在缺口段的梁占位（查 beams 三维 bbox）；"
              "\n        ② 确认不是梁本就该空 → 补建；③ 重跑本脚本至 0 处。")
        return 1
    print("\n闸门通过：该层筋在「该有筋的地方」全部覆盖到。")
    return 0


EXAMPLE = r'''{
 "name": "4m 楼板 顶筋层",
 "z": 3962,
 "grid": {"x": [375, 15525, 150], "y": [375, 15525, 150]},
 "zones": [
   {"name": "loop13", "x0": 300, "y0": 4150, "x1": 3850, "y1": 7700},
   {"name": "loop11", "x0": 300, "y0": 8300, "x1": 3850, "y1": 11850}
 ],
 "beams": [
   {"name": "L3", "x0": 2794, "x1": 3094, "y0": 0,    "y1": 4000,  "z0": 3550, "z1": 4000},
   {"name": "KL1", "x0": -300, "x1": 16300, "y0": -300, "y1": 300, "z0": 3100, "z1": 4000},
   {"name": "LB", "x0": 2944, "x1": 8000, "y0": 3000, "y1": 3300, "z0": 3350, "z1": 4000}
 ],
 "bars": [
   {"axis": "Y", "pos": 2925, "a": 4150, "b": 7700}
 ]
}'''


if __name__ == "__main__":
    sys.exit(main())
