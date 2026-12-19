# -*- coding: utf-8 -*-
"""
gate_beam.py —— 梁类钢筋闸门（v3，2026-12-18）

==================== 适用性说明（先读这一段） ====================
【适用构件】
  · 框架梁 KL、屋面梁 WKL、非框架梁 L、悬挑梁 XL、基础梁 JL/JCL、连梁 LL/LLk、梯梁 TL
  · 截面：矩形（纵筋沿梁轴走，箍筋**躺在垂直于梁轴的截面平面里**）
    - 梁轴 = X → 箍筋在 YZ 平面（截面坐标 u=y, v=z）
    - 梁轴 = Y → 箍筋在 XZ 平面（截面坐标 u=x, v=z）
  · 纵筋：上/下部通长筋、支座附加筋、腰筋 N/G、拉筋、吊筋（吊筋会被判 other → 人工复核）

【为什么旧脚本对梁静默 PASS】
  旧 check_rebar_enclosure.py 坐标写死 XY：梁箍筋在 YZ 平面里 → tie_bbox 取不到「2 竖边 + 2 横边」
  → method=points → needs_manual，而 judge 仍返回 ok=True → **静默 PASS = 等于没判**。
  本脚本按梁轴自动选截面平面，梁箍筋照样走 R2 四转角判据。

【自动识别梁轴】
  不给 --axis 时：比较整组曲线 x / y 跨度，大者为梁轴（梁长 > 梁宽）。
  若两组都小（可能是短柱/短墙）或都大（斜梁/双向）→ 请显式 --axis 并人工确认。

【判据（截面平面内，逐根半径）】
  R1 每根纵筋必须被至少一条箍筋圈住（纵筋截面整体落在箍中心线内）
  R2 每条矩形封闭箍的 4 个转角各须正好包住 1 根纵筋（角筋）——外箍必包 4 根角筋
  R3 拉筋 / 单肢箍（一维退化）→ 两个端头各须有一根纵筋（梁腰筋/拉筋两端）
  R4 异形箍（取不到 2 竖边 + 2 横边）→ needs_manual，不判 FAIL 但须人工复核
  R5 信息项

【不适用 / 须人工复核】
  · 圆形/异形截面梁（如圆柱梁、T 形预制）、斜梁、弧形梁 → needs_manual 或 --axis 显式
  · 开口箍 / 焊接箍：R2 会报空角，须人工确认
  · 吊筋（斜段）、弯起筋 → 判 other，打印并标人工复核，**不得当作合格**
  · 梁端弯锚（支座处 90° 弯锚 15d）与梁纵筋沿轴连续：属 G1/G2 口径，本脚本只做包覆闸门；
    端部弯锚用 --bend 列实测尾段（方向改变角 / Δz / 水平投影）

【怎么用】
    python gate_beam.py 524000 524001                 # 直连 RevitCortex TCP（自动识别梁轴）
    python gate_beam.py 524000 --axis x --bend        # 指定梁轴 + 列弯折尾段
    python gate_beam.py --json spec.json              # 离线（spec 需给 axis）
    --tol 2.0 --insideTol 0.5 --minEdge 30 --out out.json

退出码：0 = 无 FAIL；1 = 有 FAIL（阻塞）；2 = 输入错
"""
import argparse
import json
import sys

import os as _os
import sys as _sys
_HERE = _os.path.dirname(_os.path.abspath(__file__))
if _HERE not in _sys.path:
    _sys.path.insert(0, _HERE)

import rebar_gate_core as core


APPLICABILITY = """gate_beam 适用性：
  · 适用：矩形截面梁（KL/WKL/L/XL/JL/LL/TL）；梁轴 X → 箍筋 YZ 平面，梁轴 Y → 箍筋 XZ 平面
  · 纵筋轴位取「沿梁轴最长直线段」中点 → 落在截面平面内（旧脚本取 z 跨度最大段会取到梁端，已修）
  · 不适用：圆形/异形截面、斜梁、弧形梁、开口箍 → needs_manual，不得判合格
  · 吊筋/弯起筋斜段 → 判 other，打印并标人工复核
"""


def detect_beam_axis(host_id):
    ids = core.host_rebar_ids(host_id)
    cs_all = []
    for rid in ids:
        cs = core.rebar_curves(rid)
        if cs:
            cs_all.append(cs)
    return core.detect_horizontal_axis(cs_all, "max")


def main():
    ap = argparse.ArgumentParser(
        description=APPLICABILITY,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("hosts", nargs="*", type=int)
    ap.add_argument("--json", help="离线 spec 文件（需含 axis 或 --axis）")
    ap.add_argument("--axis", default=None, help="梁轴 x|y（缺省自动识别）")
    ap.add_argument("--barR", type=float, default=None)
    ap.add_argument("--tol", type=float, default=2.0)
    ap.add_argument("--insideTol", type=float, default=0.5)
    ap.add_argument("--minEdge", type=float, default=30.0)
    ap.add_argument("--bend", action="store_true", help="附加：列纵筋弯折尾段（G1/G2）")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    if not a.json and not a.hosts:
        print(APPLICABILITY)
        sys.exit(2)

    report = {}
    allok = True

    if a.json:
        spec = json.load(open(a.json, encoding="utf-8"))
        for hk, v in spec.items():
            r = core.judge(v["bars"], v["ties"], v.get("barR") or a.barR,
                           a.tol, a.insideTol, a.minEdge)
            report[hk] = r
            core.emit_report("", hk, r, len(v["bars"]), len(v["ties"]))
            allok = allok and r["ok"]
    else:
        for h in a.hosts:
            ax = a.axis or detect_beam_axis(h)
            print("   梁轴识别: %s → 截面平面 %s" % (ax, core.PLANE_OF[ax]))
            r, nb, nt = core.judge_host(h, ax, a.tol, a.insideTol, a.minEdge)
            r["beam_axis"] = ax
            report[str(h)] = r
            core.emit_report("", h, r, nb, nt)
            allok = allok and r["ok"]
            if a.bend:
                ids = core.host_rebar_ids(h)
                for rid in ids:
                    cs = core.rebar_curves(rid)
                    if not cs:
                        continue
                    d = core.rebar_diam(rid)
                    if core.classify(cs, ax, d)["kind"] != "bar":
                        continue
                    for t in core.bend_tails(cs, ax):
                        print("      id=%s 尾段长=%.1f 角=%.2f° Δz=%.3f 水平投影=%.1f" %
                              (rid, t["len"], t["angle"], t["dz"], t["proj_h"]))

    if a.out:
        json.dump(report, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("BEAM ENCLOSURE GATE:", "PASS" if allok else "FAIL")
    sys.exit(0 if allok else 1)


if __name__ == "__main__":
    main()
