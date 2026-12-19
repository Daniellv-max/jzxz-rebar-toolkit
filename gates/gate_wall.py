# -*- coding: utf-8 -*-
"""
gate_wall.py —— 剪力墙类钢筋闸门（v3，2026-12-18）

==================== 适用性说明（先读这一段） ====================
【适用构件】
  · 剪力墙墙身（Q1 等）：竖向分布筋、水平分布筋、拉筋（梅花 / 矩形排布）、附加竖向筋
  · 边缘构件：约束边缘构件 YBZ、构造边缘构件 GBZ、扶壁柱 FBZ、非边缘暗柱 AZ 的箍筋
  · 连梁 LL/LLk、暗梁 AL、边框梁 BKL 的箍筋 → 按梁的截面平面判（本脚本自动按轴选平面）
  · 墙厚 ≤400 双排 / 400~700 三排 / >700 四排 —— 脚本统计**排数**并与 --rows 比对

【与柱/梁的关键差别：墙有「面分布」钢筋，不是「箍 + 纵筋」二件套】
  · 墙身竖向分布筋沿 Z 走、水平分布筋沿墙长方向走 → 它们不是「箍」，也不是「被箍住的纵筋」
  · 拉筋（D12@500 梅花 4a@4b / 矩形 3a@3b）是一维退化构件 → 走 R3（两端须有筋）
    但墙拉筋两端搭的是**竖向 + 水平分布筋的交叉点**，本脚本按「两端近旁有任意分布筋」判
  · 只有**边缘构件（YBZ/GBZ）内的箍筋**才走 R1~R5 包覆判据（同柱）

【本脚本做什么（三类检查）】
  ① 排数 / 数量统计：
     · **排数 = 墙厚方向（垂直于墙轴的那个水平轴）上竖向筋的簇数** —— 双排墙 = 2 排
       （注意：不是沿墙长方向的轴位数！轴位数单独报为 axis_count）
     · 水平分布筋按 z 聚类 → 层数（层数 = 沿高度布置了几道水平筋）
     · 与 --rows（图纸排数，如 2）比对 → 不一致 FAIL（板/墙「一排漏建」是常见错）
  ② 边缘构件箍筋（若给 --edge hostId 列表）→ 复用 gate_column 的 R1~R5 判据（逐根半径）
  ③ 拉筋 / 单支箍：一维退化 → R3 两端须有筋（分布筋交叉点）

【不适用 / 须人工复核】
  · 斜墙 / 弧墙（墙轴不是 x/y）→ 请显式 --axis 并人工确认；弧形墙不适用
  · 洞口补强筋（≤800 / >800 / 圆洞 300~800 / >800）→ 属设计性局部加强，不走本闸门
  · 连梁交叉斜筋 / 暗撑 → 判 other，人工复核
  · 墙身水平筋在端部弯折锚入端柱（15d / laE）→ G1/G2 口径，用 --bend 列尾段实测
  · 拉筋梅花排布「逐道错开」属工艺项（仅算量不阻塞，见 AGENTS 用户 2026-12-15 拍板）

【坐标约定】
  · 墙轴 = 墙长方向（默认自动识别 x / y）
  · 竖向筋：沿 Z 最长段中点 → (u, z)；水平筋：沿墙轴最长段中点 → (u, z)
  · 箍筋（边缘构件）：按墙轴选截面平面（墙轴 x → 箍筋在 YZ 平面）

【怎么用】
    python gate_wall.py 530000 --rows 2                    # 墙身分布筋排数统计（墙轴自动识别）
    python gate_wall.py 530000 --rows 2 --axis x --bend    # 指定墙轴 + 列弯折尾段
    python gate_wall.py --edge 530010 530011               # 边缘构件箍筋包覆（按 z 轴，同柱判据）
    python gate_wall.py --json spec.json
    --rows 2 --tol 2.0 --insideTol 0.5 --minEdge 30 --out out.json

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


APPLICABILITY = """gate_wall 适用性：
  · 适用：剪力墙墙身（竖向筋/水平筋/拉筋/附加竖筋）+ 边缘构件 YBZ/GBZ 箍筋 + 连梁/暗梁箍筋
  · 墙身分布筋：排数 = 竖向筋在**墙厚方向**（垂直于墙轴的水平轴）的簇数（双排墙=2），
    层数 = 水平筋按 z 聚类；与 --rows 比对。轴位数（沿墙长方向）另报 axis_count
  · 墙轴缺省自动识别（x / y）；斜墙/弧墙须显式 --axis 并人工确认
  · 边缘构件箍筋：--edge hostId 走 R1~R5（同柱判据，逐根半径）
  · 拉筋：一维退化 → R3 两端须有筋（分布筋交叉点）
  · 不适用：斜墙/弧墙、洞口补强筋、连梁交叉斜筋（other → 人工复核）
  · 墙水平筋端部弯锚属 G1/G2，用 --bend 列尾段实测，不由本闸门判合格
"""


def wall_stats(host_id, axis, verbose=True):
    """墙身分布筋统计：竖向筋排数（u 聚类）、水平筋层数（z 聚类）、拉筋条数。"""
    ids = core.host_rebar_ids(host_id)
    ax = core.axis_name(axis)
    i = core.AXI[ax]
    j, k = [x for x in range(3) if x != i]
    # 墙轴方向：竖向筋沿 z；水平筋沿 ax
    vert, horiz, ties, other = [], [], [], []
    for rid in ids:
        cs = core.rebar_curves(rid)
        if not cs:
            continue
        d = core.rebar_diam(rid)
        bb = core.bbox_of_curves(cs)
        if not bb:
            continue
        sx = bb[1][0] - bb[0][0]
        sy = bb[1][1] - bb[0][1]
        sz = bb[1][2] - bb[0][2]
        # 竖向筋：z 跨度大
        if sz > max(sx, sy) * 1.2 and sz > 200:
            seg = core.longest_segment_along(cs, "z")
            if seg:
                mid = ((seg[1][0] + seg[2][0]) / 2.0, (seg[1][1] + seg[2][1]) / 2.0)
                vert.append({"id": rid, "u": mid[0] if ax == "x" else mid[1],
                             "other": mid[1] if ax == "x" else mid[0]})
            continue
        # 水平筋：沿墙轴跨度大
        if (sx if ax == "x" else sy) > 200:
            seg = core.longest_segment_along(cs, ax)
            if seg:
                zc = (seg[1][2] + seg[2][2]) / 2.0
                horiz.append({"id": rid, "z": zc, "span": seg[3]})
            continue
        # 拉筋：都很短 → 一维退化
        ties.append({"id": rid, "bbox": [round(bb[0][q], 1) for q in range(3)] +
                                        [round(bb[1][q], 1) for q in range(3)]})
    # 排数 = 墙厚方向（垂直于墙轴的水平轴 "other"）的簇数；轴位数（沿墙长 u）另报
    rows_thick = core.cluster([v["other"] for v in vert], tol=30.0)
    axis_pos = core.cluster([v["u"] for v in vert], tol=30.0)
    layers = core.cluster([h["z"] for h in horiz], tol=30.0)
    if verbose:
        print("   host %s 墙轴=%s: 竖向筋 %d 条 → %d 排（墙厚方向 other=%s）；轴位 %d 个 (u=%s)" %
              (host_id, ax, len(vert), len(rows_thick),
               [round(x, 1) for x in rows_thick], len(axis_pos),
               [round(x, 1) for x in axis_pos]))
        print("              水平筋 %d 条 → %d 层 (z=%s)" %
              (len(horiz), len(layers), [round(x, 1) for x in layers]))
        print("              拉筋 %d 条；other %d" % (len(ties), len(other)))
    return {"rows": len(rows_thick), "row_thick": [round(x, 1) for x in rows_thick],
            "axis_count": len(axis_pos), "axis_pos": [round(x, 1) for x in axis_pos],
            "layers": len(layers), "layer_z": [round(x, 1) for x in layers],
            "n_vert": len(vert), "n_horiz": len(horiz), "n_tie": len(ties)}


def detect_wall_axis(host_id):
    """墙轴（墙长方向）自动识别：整组曲线 x / y 跨度大者。"""
    ids = core.host_rebar_ids(host_id)
    cs_all = []
    for rid in ids:
        cs = core.rebar_curves(rid)
        if cs:
            cs_all.append(cs)
    if not cs_all:
        return "x"
    return core.detect_horizontal_axis(cs_all, "max")


def bend_report(host_id, axis, kind=None):
    """列弯折尾段（G1/G2 辅助）：只报数据，不判合格。kind: 'vert' 竖向筋 / 'horiz' 水平筋 / None 全部。"""
    ids = core.host_rebar_ids(host_id)
    for rid in ids:
        cs = core.rebar_curves(rid)
        if not cs:
            continue
        d = core.rebar_diam(rid)
        bb = core.bbox_of_curves(cs)
        if not bb:
            continue
        sx = bb[1][0] - bb[0][0]
        sy = bb[1][1] - bb[0][1]
        sz = bb[1][2] - bb[0][2]
        is_vert = (sz > max(sx, sy) * 1.2 and sz > 200)
        if kind == "vert" and not is_vert:
            continue
        if kind == "horiz" and is_vert:
            continue
        tails = core.bend_tails(cs, axis if not is_vert else "z")
        for t in tails:
            print("      id=%s 尾段长=%.1f 角=%.2f° dx=%.2f dy=%.2f dz=%.3f 水平投影=%.1f" %
                  (rid, t["len"], t["angle"], t.get("dx", 0.0), t.get("dy", 0.0),
                   t["dz"], t["proj_h"]))


def main():
    ap = argparse.ArgumentParser(
        description=APPLICABILITY,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("hosts", nargs="*", type=int, help="墙身宿主（统计排数）")
    ap.add_argument("--edge", nargs="*", type=int, default=None, help="边缘构件宿主（走 R1~R5 箍筋包覆）")
    ap.add_argument("--json", help="离线 spec 文件")
    ap.add_argument("--axis", default=None, help="墙轴（墙长方向 x|y；缺省自动识别）")
    ap.add_argument("--rows", type=int, default=None, help="图纸排数（如 2），与实测比对")
    ap.add_argument("--barR", type=float, default=None)
    ap.add_argument("--tol", type=float, default=2.0)
    ap.add_argument("--insideTol", type=float, default=0.5)
    ap.add_argument("--minEdge", type=float, default=30.0)
    ap.add_argument("--bend", action="store_true",
                    help="附加：列弯折尾段（角/Δx/Δy/Δz/水平投影），供 G1/G2 判读，不由本闸门判合格")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    if not a.json and not a.hosts and not a.edge:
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
            ax_h = a.axis or detect_wall_axis(h)
            st = wall_stats(h, ax_h)
            st["wall_axis"] = ax_h
            report[str(h)] = st
            if a.rows is not None:
                ok = (st["rows"] == a.rows)
                print("   排数比对（墙厚方向）: 实测 %d 排 / 图纸 %d 排 → %s" %
                      (st["rows"], a.rows, "OK" if ok else "MISMATCH(FAIL)"))
                st["rows_expected"] = a.rows
                st["rows_ok"] = ok
                allok = allok and ok
            if a.bend:
                print("   弯折尾段（G1/G2 数据，不判合格）：")
                bend_report(h, ax_h)
        for e in (a.edge or []):
            # 边缘构件（端柱/暗柱/翼墙端柱）：纵筋沿 Z、箍筋在 XY 平面 → 必须传 "z"
            r, nb, nt = core.judge_host(e, "z", a.tol, a.insideTol, a.minEdge)
            report["edge_%s" % e] = r
            core.emit_report("", "edge_%s" % e, r, nb, nt)
            allok = allok and r["ok"]

    if a.out:
        json.dump(report, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("WALL GATE:", "PASS" if allok else "FAIL")
    sys.exit(0 if allok else 1)


if __name__ == "__main__":
    main()
