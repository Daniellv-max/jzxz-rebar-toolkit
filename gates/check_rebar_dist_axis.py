# -*- coding: utf-8 -*-
"""
check_rebar_dist_axis.py —— 钢筋「分布轴」闸门检查（跨构件通用，板/墙/基础必跑）

用途
----
批量建完钢筋（尤其用 Layout 多站位组）后，**立刻**核对每个组的「分布轴」到底是哪个轴，
拦截「板筋被沿 Z 向堆叠（竖向分布）」这类静默失败。

为什么需要它
------------
`create_rebar_from_curves` / `batch_create_rebar` 的 `normal` 参数有两层语义：
  · 单根筋（n=1）   → normal = 钢筋曲线所在平面的**法向**
  · 多站位 Layout 组 → normal 同时被当成**阵列推进方向（分布方向）**
板是水平构件，于是很容易想当然地写 normal={0,0,1}（"板面法向就是 Z"），
结果 206 根底筋被沿高度 @150 叠到板外，而工具返回 success:true、不报任何错。
第 0 根几何还完全正确 → 逐轴核对也看不出问题。

判据（已在 4m 楼板 591 元素 / 786 根上验证：恰好抓出 11 组 / 206 根）
--------------------------------------------------------------
  n    = numberOfBarPositions            （站位根数）
  L1   = totalLengthMm / n               （单根长度）
  S*   = bbox 三轴跨度（X/Y/Z，mm）
  · 主筋方向轴 = 水平轴中跨度≈L1 的那个
  · 分布轴     = 另一个轴，其跨度 ≈ (n-1)*间距 + 筋径
  · 【FAIL】多站位组 分布轴 = Z          → 沿高度堆叠，整组作废
  · 【FAIL】多站位组 Z 跨度 > 闸值        → Z 向散开
  · 【WARN】多站位组分布轴找不到（跨度与 (n-1)*sp 不符）→ 手查
  · 单根筋（n=1）不参与 Z 跨度判据 —— 带 15d 弯钩/几字形的单根筋本来就有 ~180mm 的 Z 跨度

用法
----
  python check_rebar_dist_axis.py <bbox.json> <rebar_summary.json>
        [--zspan-max 20] [--sp-min 40] [--sp-max 500] [--tol 0.25] [-v]

  bbox.json           ai_element_filter 的落盘结果（含 elements[].boundingBox），
                      或简化数组 [{"id":..,"min":[x,y,z],"max":[x,y,z]}, ...]
  rebar_summary.json  batch_get_rebar_summary 的落盘结果（含 hosts[].rebars[]），
                      或简化数组 [{"rebarId":..,"numberOfBarPositions":..,"totalLengthMm":..}, ...]

退出码：0 = 全部 PASS；1 = 有 FAIL（**不得进入后续验收步骤**）；2 = 输入/参数错误
"""
import json
import os
import sys
import collections

DEFAULT_ZSPAN_MAX = 20.0   # 板用：直筋组 Z 跨度应 = 筋径(12)，留到 20 已是宽容值
DEFAULT_DIA = 12.0         # 筋径兜底（优先从 barTypeName 解析；解析不到才用它）


def _dia_of(r, default=DEFAULT_DIA):
    """从 barTypeName / barType 抠筋径（"12 HRB500"→12、"D10@150"→10）；抠不到用 default。"""
    import re as _re
    t = str(r.get("barTypeName") or r.get("barType") or "")
    m = _re.search(r"(\d+(?:\.\d+)?)", t)
    try:
        v = float(m.group(1)) if m else 0.0
        return v if 4.0 <= v <= 60.0 else default
    except Exception:
        return default


def _load_bbox(path):
    with open(path, "r", encoding="utf-8") as f:
        d = json.load(f)
    out = {}
    if isinstance(d, dict):
        for e in d.get("elements", []) or []:
            bb = e.get("boundingBox") or {}
            if not bb:
                continue
            mn, mx = bb.get("min") or {}, bb.get("max") or {}
            if "x" not in mn:
                continue
            out[int(e["elementId"])] = (mn["x"], mn["y"], mn["z"], mx["x"], mx["y"], mx["z"])
    for e in (d if isinstance(d, list) else []):
        i = e.get("id") or e.get("elementId")
        if i is None or not isinstance(e, dict) or "min" not in e:
            continue
        mn, mx = e["min"], e["max"]
        out[int(i)] = (mn[0], mn[1], mn[2], mx[0], mx[1], mx[2])
    return out


def _load_rebars(path):
    with open(path, "r", encoding="utf-8") as f:
        d = json.load(f)
    rows = []
    if isinstance(d, dict):
        for h in d.get("hosts", []) or []:
            rows += (h.get("rebars") or [])
    if isinstance(d, list):
        rows += d
    return rows


def analyze(bbox, rebars, zspan_max, sp_min, sp_max, tol, dia_default=DEFAULT_DIA):
    groups = []
    for r in rebars:
        eid = int(r.get("rebarId") or r.get("id") or r.get("elementId"))
        n = int(r.get("numberOfBarPositions") or r.get("n") or 1)
        tot = float(r.get("totalLengthMm") or r.get("tot") or 0.0)
        b = bbox.get(eid)
        if b is None:
            continue
        x0, y0, z0, x1, y1, z1 = b
        S = {"X": x1 - x0, "Y": y1 - y0, "Z": z1 - z0}
        L1 = (tot / n) if n else tot
        g = dict(id=eid, n=n, L1=L1, SX=S["X"], SY=S["Y"], SZ=S["Z"],
                 z0=z0, z1=z1, shape=str(r.get("shapeId")), bt=r.get("barTypeName"),
                 main=None, axis=None, spacing=None, verdict="PASS", note="")

        if n <= 1:
            still = 0
            g["axis"] = "single"
            g["main"] = "X" if S["X"] >= S["Y"] else "Y"
            # 单根筋不参与 Z 跨度判据（带 15d 弯钩/几字形本来就有 ~180 的 Z 跨度）
        else:
            cand = [a for a in ("X", "Y") if abs(S[a] - L1) <= max(30.0, L1 * tol)]
            g["main"] = cand[0] if cand else ("X" if S["X"] >= S["Y"] else "Y")
            found = None
            dia = _dia_of(r, dia_default)
            for a in ("X", "Y", "Z"):
                if a == g["main"]:
                    continue
                sp = (S[a] - dia) / (n - 1)
                if sp_min <= sp <= sp_max and S[a] > 100:
                    found = (a, sp)
                    break
            g["dia"] = dia
            if found:
                g["axis"], g["spacing"] = found
            else:
                g["axis"] = "unknown"
                g["verdict"] = "WARN"
                g["note"] = "跨度不符合 (n-1)*sp+筋径(%.1f)，需手查" % dia

            # 硬判据（只对多站位组）
            if g["axis"] == "Z":
                g["verdict"] = "FAIL"
                g["note"] = "★ 分布轴=Z：沿高度堆叠（板筋竖向分布的同一类错误）"
            elif g["SZ"] > zspan_max:
                g["verdict"] = "FAIL"
                g["note"] = "★ 整组 Z 向跨度 %.1f > 闸值 %.1f：竖向散开" % (g["SZ"], zspan_max)
        groups.append(g)
    return groups


def main():
    argv = sys.argv[1:]
    a = [x for x in argv if not x.startswith("--")]
    opt = dict(zs=DEFAULT_ZSPAN_MAX, sp_min=40.0, sp_max=500.0, tol=0.25, verbose=False,
               dia=DEFAULT_DIA)
    for i, t in enumerate(argv):
        if t == "--zspan-max" and i + 1 < len(argv):
            opt["zs"] = float(argv[i + 1])
        if t == "--sp-min" and i + 1 < len(argv):
            opt["sp_min"] = float(argv[i + 1])
        if t == "--sp-max" and i + 1 < len(argv):
            opt["sp_max"] = float(argv[i + 1])
        if t == "--tol" and i + 1 < len(argv):
            opt["tol"] = float(argv[i + 1])
        if t == "--dia" and i + 1 < len(argv):
            opt["dia"] = float(argv[i + 1])
        if t in ("-v", "--verbose"):
            opt["verbose"] = True
    if len(a) < 2:
        print(__doc__)
        return 2
    if not os.path.exists(a[0]) or not os.path.exists(a[1]):
        print("找不到输入文件"); return 2

    bbox = _load_bbox(a[0])
    rebars = _load_rebars(a[1])
    if not bbox or not rebars:
        print("输入为空：bbox=%d rebars=%d" % (len(bbox), len(rebars))); return 2

    groups = analyze(bbox, rebars, opt["zs"], opt["sp_min"], opt["sp_max"], opt["tol"],
                     dia_default=opt["dia"])
    cnt = collections.Counter(g["verdict"] for g in groups)

    print("元素 %d（其中多站位组 %d）  根数合计 %d"
          % (len(groups), sum(1 for g in groups if g["n"] > 1), sum(g["n"] for g in groups)))
    print("闸值（仅多站位组）：Z 向跨度 ≤ %.1f mm；间距窗口 %.0f~%.0f mm\n"
          % (opt["zs"], opt["sp_min"], opt["sp_max"]))

    print("== 分布轴统计 ==")
    agg = collections.defaultdict(lambda: [0, 0, 0.0])
    for g in groups:
        v = agg[g["axis"]]; v[0] += 1; v[1] += g["n"]; v[2] += g["L1"] * g["n"]
    for k, v in sorted(agg.items(), key=lambda kv: -kv[1][1]):
        print("   分布轴=%-7s 元素 %4d  根数 %5d  总长 %9.1f m" % (str(k), v[0], v[1], v[2] / 1000))

    bad = [g for g in groups if g["verdict"] == "FAIL"]
    warn = [g for g in groups if g["verdict"] == "WARN"]
    if bad:
        print("\n== FAIL 明细（%d 个组 / %d 根）==" % (len(bad), sum(g["n"] for g in bad)))
        print("   %9s %6s %8s %6s %8s %8s %8s  %s"
              % ("id", "根数", "间距mm", "主筋", "L1mm", "z0", "z1", "问题"))
        for g in sorted(bad, key=lambda x: -x["n"]):
            print("   %9d %6d %8.0f %6s %8.0f %8.0f %8.0f  %s"
                  % (g["id"], g["n"], g["spacing"] or 0, g["main"], g["L1"],
                     g["z0"], g["z1"], g["note"]))
    if warn:
        print("\n== WARN 明细（%d）==" % len(warn))
        for g in warn[:25]:
            print("   id=%d n=%d S=(%.0f,%.0f,%.0f) %s" % (g["id"], g["n"], g["SX"], g["SY"], g["SZ"], g["note"]))

    if opt["verbose"]:
        print("\n== 多站位组全表 ==")
        for g in groups:
            if g["n"] <= 1:
                continue
            print("   id=%d n=%d 分布轴=%s 间距=%.1f 主筋=%s L1=%.0f Z[%.0f,%.0f] %s"
                  % (g["id"], g["n"], g["axis"], g["spacing"] or 0, g["main"], g["L1"],
                     g["z0"], g["z1"], g["verdict"]))

    print("\n判定：PASS %d / WARN %d / FAIL %d" % (cnt["PASS"], cnt["WARN"], cnt["FAIL"]))
    if cnt["FAIL"]:
        print("★ 闸门未通过 —— 分布方向错误，禁止进入验收/交付；"
              "按 normal=分布方向 删组重建后重跑本脚本。")
        return 1
    print("闸门通过。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
