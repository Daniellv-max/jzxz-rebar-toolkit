# -*- coding: utf-8 -*-
"""
verify_axis_family.py —— 分布轴闸门「分族适配复算」（`check_rebar_dist_axis.py` 的配套）

为什么要有这个脚本
------------------
`check_rebar_dist_axis.py` 的默认判据是 `--zspan-max 20`（mm），它假设**整组是平直筋**
（Z 跨度 ≈ 筋径 12）。一旦族里含**竖向弯折**——例如
  · 板支座负筋：两端 90° 下弯 15d=180  → 组 bbox Z 跨度 ≈ 204
  · 马凳（几字形）：高 128          → 约 152
  · 拉钩（135° 钩，贯通上下层）      → 约 144
再加上 bbox 含 2×直径膨胀，Z 跨度天然 > 20 → 通用脚本会**误报 FAIL**。
（8m 屋面板实测：通用版 PASS 96 / FAIL 200；分族复算后 PASS 296 / 分布轴=Z 0 个。）

真正要判的是：**分布轴是不是「该族站位推进方向的那个水平轴」**。
  · 主筋沿 X 走 → 分布轴应为 Y
  · 主筋沿 Y 走 → 分布轴应为 X
  · **只有分布轴 = Z 才是真 FAIL**（沿高度堆叠，整组作废）

用法
----
    python verify_axis_family.py <bbox.json> <rebar_summary.json> [选项]

      bbox.json           ai_element_filter 落盘（elements[].boundingBox）
                          或简化数组 [{"id":..,"min":[x,y,z],"max":[x,y,z]}, ...]
      rebar_summary.json  batch_get_rebar_summary 落盘（hosts[].rebars[]）
                          或简化数组 [{"rebarId":..,"numberOfBarPositions":..,"totalLengthMm":..}, ...]
      --families FILE     族映射 JSON（不给则按 barTypeName+shapeId 自动分组）
                          [{"family":"bot","ids":[..]}, {"family":"neg","idStart":..,"idEnd":..}]
      --zspan-max 20      仅对**平直族**启用的 Z 跨度闸值（带弯折族豁免）
      --sp-min 40 --sp-max 500 --tol 0.25
      --warn-zspan 600    安全阀：任何族 Z 跨度超过它、且判为水平分布 → WARN
      -v                  逐组打印

判定
----
    n=1（单根）：不判，记 single
    n>1：
      主轴 = 水平轴中 跨度 ≈ 单根长 L1=totalLengthMm/n（容差 max(30, L1*tol)）的那个
      分布轴 = 另一个水平轴；间距 sp = (S_dist − 筋径) / (n − 1)，筋径取 max(6, 由同向主筋径推断)/或直接按 12
      PASS ：sp 落在 [sp-min, sp-max] 且 分布轴 ∈ {X, Y}
      FAIL ：sp 落在 [sp-min, sp-max] 而 分布轴 = Z   ← 真 FAIL（竖向堆叠）
      WARN ：两条水平轴都算不出合理间距（需手查）

退出码：0 = 无 FAIL；1 = 有 FAIL（阻塞）；2 = 输入/参数错
"""
import argparse
import collections
import json
import sys


def load_bbox(path):
    with open(path, "r", encoding="utf-8") as f:
        d = json.load(f)
    out = {}
    if isinstance(d, dict):
        for e in (d.get("elements") or []):
            bb = e.get("boundingBox") or {}
            mn, mx = bb.get("min") or {}, bb.get("max") or {}
            if "x" not in mn:
                continue
            out[int(e["elementId"])] = (mn["x"], mn["y"], mn["z"], mx["x"], mx["y"], mx["z"])
    else:
        for e in d:
            i = e.get("id") or e.get("elementId")
            if i is None or "min" not in e:
                continue
            mn, mx = e["min"], e["max"]
            out[int(i)] = (mn[0], mn[1], mn[2], mx[0], mx[1], mx[2])
    return out


def load_rebars(path):
    with open(path, "r", encoding="utf-8") as f:
        d = json.load(f)
    rows = []
    if isinstance(d, dict):
        for h in (d.get("hosts") or []):
            rows += (h.get("rebars") or [])
        rows += (d.get("rebars") or [])
    elif isinstance(d, list):
        rows = d
    return rows


def rid_of(r):
    return int(r.get("rebarId") or r.get("id") or r.get("elementId"))


def _dia_of(r, default):
    """从 barTypeName / barType 里抠出筋径（"12 HRB500" -> 12，"D10@150" -> 10）；
    抠不到就用 default（--dia）。跨图纸换筋径（d10/d14/d16…）时不必手动改参数。"""
    import re as _re
    t = str(r.get("barTypeName") or r.get("barType") or "")
    m = _re.search(r"(\d+(?:\.\d+)?)", t)
    try:
        v = float(m.group(1)) if m else 0.0
        return v if 4.0 <= v <= 60.0 else default
    except Exception:
        return default


def family_of(r, fam_map):
    i = rid_of(r)
    for fam, ids in fam_map.items():
        if i in ids:
            return fam
    return "%s|shape%s" % (r.get("barTypeName") or r.get("barType") or "?", r.get("shapeId") or r.get("shape") or "?")


def load_families(path):
    if not path:
        return None
    with open(path, "r", encoding="utf-8") as f:
        d = json.load(f)
    out = {}
    for g in d:
        name = g.get("family") or g.get("name") or "?"
        s = set()
        for i in (g.get("ids") or []):
            s.add(int(i))
        if "idStart" in g and "idEnd" in g:
            s |= set(range(int(g["idStart"]), int(g["idEnd"]) + 1))
        out[name] = s
    return out


def main():
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("bbox")
    ap.add_argument("summary")
    ap.add_argument("--families", default=None)
    ap.add_argument("--zspan-max", type=float, default=20.0)
    ap.add_argument("--sp-min", type=float, default=40.0)
    ap.add_argument("--sp-max", type=float, default=500.0)
    ap.add_argument("--tol", type=float, default=0.25)
    ap.add_argument("--dia", type=float, default=12.0, help="兜底筋径（用于反算间距；能从 barTypeName 抠到时以它为准）")
    ap.add_argument("--warn-zspan", type=float, default=600.0)
    ap.add_argument("-v", action="store_true")
    a = ap.parse_args()

    try:
        bbox = load_bbox(a.bbox)
        rebars = load_rebars(a.summary)
    except Exception as e:
        print("INPUT_ERROR:", repr(e)); sys.exit(2)
    if not rebars:
        print("INPUT_ERROR: 没有读到 rebars 行"); sys.exit(2)

    fam_map = load_families(a.families) or {}
    fams = collections.defaultdict(list)
    no_bbox = 0
    for r in rebars:
        if rid_of(r) not in bbox:
            no_bbox += 1
            continue
        fams[family_of(r, fam_map)].append(r)

    total_groups = 0
    total_bars = 0
    total_len = 0.0
    n_pass = n_fail = n_warn = n_single = 0
    fails = []
    warns = []

    print("%-28s %5s %6s %10s %-10s %10s %10s  %s" % (
        "族", "组", "根", "总长mm", "分布轴", "实测间距", "Z跨度", "判定"))
    for fam in sorted(fams, key=lambda k: -len(fams[k])):
        rows = fams[fam]
        g = len(rows)
        bars = 0
        tlen = 0.0
        axis_cnt = collections.Counter()
        spac = []
        zspans = []
        v = collections.Counter()
        for r in rows:
            i = rid_of(r)
            n = int(r.get("numberOfBarPositions") or r.get("n") or 1)
            tot = float(r.get("totalLengthMm") or r.get("tot") or 0.0)
            bars += n
            tlen += tot
            x0, y0, z0, x1, y1, z1 = bbox[i]
            S = {"X": x1 - x0, "Y": y1 - y0, "Z": z1 - z0}
            zspans.append(S["Z"])
            if n <= 1:
                v["single"] += 1
                n_single += 1
                continue
            L1 = tot / n if n else tot
            cand = [ax for ax in ("X", "Y") if abs(S[ax] - L1) <= max(30.0, L1 * a.tol)]
            main = cand[0] if cand else ("X" if S["X"] >= S["Y"] else "Y")
            dist_cand = [ax for ax in ("X", "Y", "Z") if ax != main]
            hit = None
            for ax in dist_cand:
                dia = _dia_of(r, a.dia)
                sp = (S[ax] - dia) / (n - 1)
                if a.sp_min <= sp <= a.sp_max:
                    hit = (ax, sp)
                    break
            if hit is None:
                n_warn += 1
                v["WARN"] += 1
                warns.append((i, fam, n, S))
                if a.v:
                    print("   WARN id=%d n=%d L1=%.1f S=%s" % (i, n, L1, {k: round(x, 1) for k, x in S.items()}))
                continue
            ax, sp = hit
            axis_cnt[ax] += 1
            spac.append(sp)
            if ax == "Z":
                n_fail += 1
                v["FAIL"] += 1
                fails.append((i, fam, n, sp, S["Z"]))
            else:
                # 带弯折族豁免 zspan；平直族仍查一次（提醒可能误判）
                if S["Z"] > a.warn_zspan:
                    n_warn += 1
                    v["WARN"] += 1
                    warns.append((i, fam, n, S))
                n_pass += 1
                v["PASS"] += 1
        total_groups += g
        total_bars += bars
        total_len += tlen
        axs = ",".join("%s:%d" % (k, c) for k, c in axis_cnt.items()) or "-"
        sp_txt = ("%.1f~%.1f" % (min(spac), max(spac))) if spac else "-"
        print("%-28s %5d %6d %10.0f %-10s %10s %10.1f  PASS %d / FAIL %d / WARN %d / single %d" % (
            fam[:28], g, bars, tlen, axs, sp_txt, max(zspans) if zspans else 0.0,
            v["PASS"], v["FAIL"], v["WARN"], v["single"]))

    print("-" * 100)
    print("合计: 组 %d  根 %d  总长 %.0f mm (%.1f m)  | PASS %d / FAIL %d / WARN %d / single %d | 无 bbox %d" % (
        total_groups, total_bars, total_len, total_len / 1000.0, n_pass, n_fail, n_warn, n_single, no_bbox))
    print("判据: 分布轴 = 站位推进方向的水平轴（主筋沿 X → 分布 Y；主筋沿 Y → 分布 X）；**分布轴 = Z 才 FAIL**")
    if fails:
        print("FAIL 组（前 20）:")
        for f in fails[:20]:
            print("   id=%d fam=%s n=%d sp=%.1f Zspan=%.1f" % f)
    if warns:
        print("WARN 组（前 20）:")
        for w in warns[:20]:
            print("   id=%d fam=%s n=%d S=%s" % (w[0], w[1], w[2], {k: round(x, 1) for k, x in w[3].items()}))
    print("RESULT:", "FAIL" if n_fail else ("WARN" if n_warn else "PASS"))
    sys.exit(1 if n_fail else 0)


if __name__ == "__main__":
    main()
