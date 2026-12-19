# -*- coding: utf-8 -*-
"""
gate_stair.py —— 楼梯类钢筋闸门（v3，2026-12-18）

==================== 适用性说明（先读这一段） ====================
【适用构件】
  · 梯板 AT/BT/CT/DT/ET/FT/GT、带滑动支座 ATa/ATb/ATc/BTb/CTa/CTb/DTb
  · 平台板 PTB、梯梁 TL、梯柱 TZ、楼梯基础
  · 梯板纵筋（沿斜面）、分布筋（垂直于梯段走向，沿踏步方向）、平台板双层双向、梯柱箍筋

【楼梯与楼板的关键差别】
  · **梯板纵筋必须沿斜面平行**（不得水平布置、不得随踏步轮廓折成锯齿）
    → 本脚本用 main_direction() 算纵筋主轴方向 → 与斜面对比（--slope 给斜面角，度）
    → 实测「方向向量 z 分量 ≈ 0」= 水平布置 → FAIL
  · 梯板分布筋沿梯段宽度方向（水平），用分布轴闸门核（分布轴 = Z 才 FAIL）
  · 梯柱 TZ：按柱判据 R1~R5（但**梯柱箍筋全高加密且允许非复合箍**，不得套框架柱复合箍要求）
  · 梯梁 TL：按梁判据（梯梁不是框架梁，抗震口径按图纸）
  · 平台板 PTB：按板（分布轴 + 覆盖）
  · 滑动支座端：梯板上端 15d 弯折（G1/G2）→ 用 --bend 实测尾段

【不适用 / 须人工复核】
  · 旋转楼梯、弧形梯段（梯段轴不是直线）→ 本脚本不适用
  · 踏步分布筋（每个踏步内的附加筋）、锯齿形轮廓 → 人工复核
  · 梯板上下端面层厚度不同（推高 / 最上踏步减高）→ 属构造，人工核
  · 梯柱非复合箍 / 箍筋全高加密 → 本脚本只判包覆，不判箍筋组合形式

【怎么用】
    python gate_stair.py --flight 530100 --slope 33.0        # 梯板纵筋沿斜面校核
    python gate_stair.py --tz 530200 --beam 530300          # 梯柱/梯梁包覆（自动选平面）
    python gate_stair.py --flight 530100 --bend             # 列弯折尾段（G1/G2 数据）
    python gate_stair.py --json spec.json
    --tol 2.0 --insideTol 0.5 --minEdge 30 --out out.json

退出码：0 = 无 FAIL；1 = 有 FAIL（阻塞）；2 = 输入错
"""
import argparse
import json
import math
import sys

import os as _os
import sys as _sys
_HERE = _os.path.dirname(_os.path.abspath(__file__))
if _HERE not in _sys.path:
    _sys.path.insert(0, _HERE)

import rebar_gate_core as core

APPLICABILITY = """gate_stair 适用性：
  · 适用：梯板（AT/BT/CT/DT/ET/FT/GT 及滑动支座变型）、平台板 PTB、梯梁 TL、梯柱 TZ
  · 梯板纵筋：必须沿斜面平行（方向向量 z 分量与斜面一致）；水平布置 / 锯齿 → FAIL
  · 梯柱 TZ：R1~R5 包覆（全高加密、允许非复合箍，不套框架柱复合箍要求）
  · 梯梁 TL：按梁截面平面判（梯梁非框架梁，抗震口径按图纸）
  · 不适用：旋转/弧形楼梯、踏步附加筋、上下端面层厚度差构造
"""


def flight_check(host_id, slope_deg=None, verbose=True):
    """梯板纵筋方向校核：主轴方向 vs 斜面角。

    slope_deg 给了 → 要求纵筋方向角与该值差 ≤ 2°；没给 → 只报实测角，
    并判「是否水平（|z 分量| < 0.05 且 |angle| < 2°）→ 若为水平则 FAIL（梯板纵筋不得水平）」
    """
    ids = core.host_rebar_ids(host_id)
    rows = []
    for rid in ids:
        cs = core.rebar_curves(rid)
        if not cs:
            continue
        md = core.main_direction(cs)
        if not md:
            continue
        v, L, s, e = md
        # 与水平面夹角
        ang = math.degrees(math.asin(max(-1.0, min(1.0, v[2]))))
        horiz = abs(ang) < 2.0
        rows.append({"id": rid, "len": round(L, 1), "angle_deg": round(ang, 2),
                     "horizontal": horiz,
                     "dir": [round(x, 4) for x in v]})
    bad_h = [r for r in rows if r["horizontal"]]
    if verbose:
        print("   梯板 %s: 纵筋 %d 根，实测方向角 %s" %
              (host_id, len(rows),
               sorted({r["angle_deg"] for r in rows})[:8]))
        if slope_deg is not None:
            for r in rows:
                if abs(r["angle_deg"] - slope_deg) > 2.0:
                    print("      !! id=%s 角=%.2f° 偏离斜面 %.1f°" %
                          (r["id"], r["angle_deg"], slope_deg))
        if bad_h:
            print("      !! %d 根纵筋方向接近水平（角≈0）→ 梯板纵筋必须沿斜面平行" % len(bad_h))
    ok = True
    if bad_h:
        ok = False
    if slope_deg is not None:
        if any(abs(r["angle_deg"] - slope_deg) > 2.0 for r in rows):
            ok = False
    return {"ok": ok, "n": len(rows), "rows": rows, "slope_deg": slope_deg,
            "n_horizontal": len(bad_h)}


def bend_report(host_id, axis=None, flight=False):
    """列弯折尾段（G1/G2 辅助数据，不判合格）。flight=True 用「最长段方向」作参考（斜向构件）。"""
    ids = core.host_rebar_ids(host_id)
    for rid in ids:
        cs = core.rebar_curves(rid)
        if not cs:
            continue
        tails = (core.bend_tails_general(cs) if flight else core.bend_tails(cs, axis or "z"))
        for t in tails:
            print("      id=%s 尾段长=%.1f 角=%.2f° dx=%.2f dy=%.2f dz=%.3f 水平投影=%.1f" %
                  (rid, t["len"], t["angle"], t.get("dx", 0.0), t.get("dy", 0.0),
                   t["dz"], t["proj_h"]))


def main():
    ap = argparse.ArgumentParser(
        description=APPLICABILITY,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--flight", nargs="*", type=int, default=None, help="梯板宿主（方向校核）")
    ap.add_argument("--tz", nargs="*", type=int, default=None, help="梯柱宿主（R1~R5，轴 z）")
    ap.add_argument("--beam", nargs="*", type=int, default=None, help="梯梁宿主（按梁轴）")
    ap.add_argument("--slope", type=float, default=None, help="梯板斜面角（度）")
    ap.add_argument("--json", help="离线 spec 文件")
    ap.add_argument("--axis", default=None, help="梯梁/梯柱轴（缺省自动）")
    ap.add_argument("--tol", type=float, default=2.0)
    ap.add_argument("--insideTol", type=float, default=0.5)
    ap.add_argument("--minEdge", type=float, default=30.0)
    ap.add_argument("--bend", action="store_true",
                    help="附加：列弯折尾段（角/Δx/Δy/Δz/水平投影），供 G1/G2 判读，不由本闸门判合格")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    if not any([a.flight, a.tz, a.beam, a.json]):
        print(APPLICABILITY)
        sys.exit(2)

    report = {}
    allok = True

    if a.json:
        spec = json.load(open(a.json, encoding="utf-8"))
        for hk, v in spec.items():
            r = core.judge(v["bars"], v["ties"], v.get("barR"), a.tol, a.insideTol, a.minEdge)
            report[hk] = r
            core.emit_report("", hk, r, len(v["bars"]), len(v["ties"]))
            allok = allok and r["ok"]

    for f in (a.flight or []):
        fc = flight_check(f, a.slope)
        report["flight_%s" % f] = fc
        allok = allok and fc["ok"]
        if a.bend:
            print("   梯板 %s 弯折尾段（G1/G2 数据，不判合格）：" % f)
            bend_report(f, flight=True)

    for t in (a.tz or []):
        ax = a.axis or "z"
        r, nb, nt = core.judge_host(t, ax, a.tol, a.insideTol, a.minEdge)
        report["tz_%s" % t] = r
        core.emit_report("", "tz_%s" % t, r, nb, nt)
        allok = allok and r["ok"]
        if a.bend:
            bend_report(t, axis=ax)

    for b in (a.beam or []):
        ax = a.axis
        if not ax:
            ids = core.host_rebar_ids(b)
            cs_all = [core.rebar_curves(i) for i in ids]
            cs_all = [c for c in cs_all if c]
            ax = core.detect_horizontal_axis(cs_all, "max")
        r, nb, nt = core.judge_host(b, ax, a.tol, a.insideTol, a.minEdge)
        report["beam_%s" % b] = r
        core.emit_report("", "beam_%s" % b, r, nb, nt)
        allok = allok and r["ok"]
        if a.bend:
            bend_report(b, axis=ax)

    if a.out:
        json.dump(report, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("STAIR GATE:", "PASS" if allok else "FAIL")
    sys.exit(0 if allok else 1)


if __name__ == "__main__":
    main()
