# -*- coding: utf-8 -*-
"""
gate_column.py —— 柱类钢筋闸门（v3，2026-12-18）

==================== 适用性说明（先读这一段） ====================
【适用构件】
  · 框架柱 KZ、芯柱、梁上柱 LZ、端柱（剪力墙约束/构造边缘构件，柱截面范围内）、梯柱 TZ
  · 截面：矩形 / 方形（钢筋沿 Z 走，箍筋躺在 XY 平面）
  · 纵筋：直筋、底部带弯锚、顶部带弯锚、上下双端弯锚（5 段折线）一律按几何判定，不看曲线条数

【两种工况必须区分——判据相同、需要额外核的项不同】
  ① 普通层柱（柱脚有基础插筋弯折、柱顶是机械连接/搭接，柱顶**不弯**）
     · 纵筋 3 段（直-弧-直）或纯直筋
     · 包覆闸门（R1~R5）→ 必须 PASS
     · 柱脚弯折：方向改变角 90°(±1°)、弯折后那段 Δz = 0、水平投影 = 15d
       （脚本 --bend 会列出每根纵筋的弯折尾段实测值）
     · 柱顶：本层柱顶无弯折 → 不要拿「无弯折」判不合格（不适用）
  ② 屋面层 / 顶层柱（柱顶为 90° 弯锚，柱脚仍有插筋弯折）
     · 纵筋是 **5 段**（直-弧-横-弧-直）——旧脚本按「曲线数==3 认纵筋」会把它错判成箍筋
       → bars=0、假 FAIL。本脚本按「沿 Z 跨度」判定，5 段照样认纵筋
     · 柱顶弯锚（G1/G2）：方向改变角 90°(±1°)、弯折后那段 Δz = 0（严格水平）、
       水平段长 = 12d（中柱）/ 顶层边角柱外侧 1.5labE（**不得超出梁宽/柱宽**）
     · 顶层角柱外侧纵筋的 1.5labE 在 600×600 柱 + 600 宽梁上往往超出梁宽 → 必须按规范
       另行处理，脚本只报实测值，超限由人判
     · 柱顶弯折后水平段会**伸出柱截面**，所以 R1（被箍圈住）只看**截面内的竖段轴位**
       —— 本脚本 bar_pos 取「沿 Z 最长直线段」的中点，天然落在截面内，不受弯折段影响

【不适用 / 须人工复核】
  · 圆柱、异形柱（L/T/十字）、螺旋箍、斜放箍、斜柱（轴不是 Z）
      → 箍筋 bbox 取不到 2 竖边 + 2 横边 → 标 needs_manual，**不得据此判合格**
  · 斜柱 / 折线柱：axis 不是 z，用 --axis 传实际轴；若构件轴是斜的 → 本脚本不适用
  · 纵筋带吊筋式大斜段（判为 other）→ 脚本打印并标人工复核
  · 箍筋搭接焊 / 开口箍：R2 的 4 转角判据会报空角 → 须人工确认是否开口（开口箍本来就没有闭合转角）

【坐标约定】
  · 截面平面 = (x, y)；纵筋轴位取沿 Z 最长直线段中点
  · 箍筋外包取「轴对齐且长度 ≥ minEdge(30mm) 的直线段」极值；135° 钩尾斜段被排除

【怎么用】
    python gate_column.py 522391 522393 ...                 # 直连 RevitCortex TCP
    python gate_column.py --json spec.json                  # 离线：
        {"host": {"bars":[{"uv":[x,y],"r":11} | [x,y], ...],
                  "ties":[{"name","xmin","xmax","ymin","ymax","r"}]}}
    python gate_column.py 522398 --bend --top 330 --topd 22  # 加弯折尾段实测（G1/G2）
    --tol 2.0 --insideTol 0.5 --minEdge 30 --out out.json

退出码：0 = 无 FAIL；1 = 有 FAIL（阻塞：不得进入检查视图 / 验收 / 交付）；2 = 输入错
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


APPLICABILITY = """gate_column 适用性：
  · 适用：矩形/方形柱（KZ、芯柱、梁上柱、端柱、梯柱 TZ），纵筋沿 Z、箍筋在 XY 平面
  · 普通层柱：柱脚弯锚 90°/Δz=0/水平 15d；柱顶不弯（无弯折属正常，不判不合格）
  · 屋面层/顶层柱：柱顶 90° 弯锚，纵筋 5 段（直-弧-横-弧-直）——按沿 Z 跨度认纵筋，不按曲线条数
  · 不适用：圆柱/异形柱/螺旋箍/斜柱/开口箍 → 标 needs_manual，不得判合格
  · 判据 R1~R5 与截面尺寸、纵筋根数、柱心对称性无关；纵筋半径逐根生效（混合直径安全）
"""


def bend_report(host_id, axis="z", top_len=None, top_d=None, verbose=True):
    """列出每根纵筋的弯折尾段（方向改变角 / Δz / 水平投影），供 G1/G2 判读。"""
    ids = core.host_rebar_ids(host_id)
    rows = []
    for rid in ids:
        cs = core.rebar_curves(rid)
        if not cs:
            continue
        d = core.rebar_diam(rid)
        cls = core.classify(cs, axis, d)
        if cls["kind"] != "bar":
            continue
        tails = core.bend_tails(cs, axis)
        if not tails:
            rows.append({"id": rid, "n_tail": 0, "tails": []})
            continue
        rows.append({"id": rid, "n_tail": len(tails), "tails": tails})
    n_bent = sum(1 for r in rows if r["n_tail"] > 0)
    if verbose:
        print("   弯折尾段实测：纵筋 %d 根，其中带弯折 %d 根" % (len(rows), n_bent))
        for r in rows[:40]:
            for t in r["tails"]:
                print("      id=%s 尾段长=%.1f 方向改变角=%.2f° Δz=%.3f 水平投影=%.1f" %
                      (r["id"], t["len"], t["angle"], t["dz"], t["proj_h"]))
        if len(rows) > 40:
            print("      ...（共 %d 根，已截断）" % len(rows))
    return rows


def main():
    ap = argparse.ArgumentParser(
        description=APPLICABILITY,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("hosts", nargs="*", type=int)
    ap.add_argument("--json", help="离线 spec 文件")
    ap.add_argument("--axis", default="z", help="构件轴（柱默认 z）")
    ap.add_argument("--barR", type=float, default=None, help="离线纵筋半径（缺省用 spec 内 r 或 11）")
    ap.add_argument("--tol", type=float, default=2.0, help="R2 角部对位容差 mm")
    ap.add_argument("--insideTol", type=float, default=0.5, help="R1 内侧判定容差 mm")
    ap.add_argument("--minEdge", type=float, default=30.0, help="箍筋长边最小直线段长度 mm")
    ap.add_argument("--bend", action="store_true", help="附加：列每根纵筋弯折尾段实测（G1/G2）")
    ap.add_argument("--top", type=float, default=None, help="顶层柱柱顶锚固水平段期望长（如 12d）")
    ap.add_argument("--topd", type=float, default=None, help="顶层柱纵筋直径（用于 --top 未给时算 12d）")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    if not a.json and not a.hosts:
        print(APPLICABILITY)
        sys.exit(2)

    report = {}
    allok = True

    def run_one(key, bars, ties, bar_r=None):
        r = core.judge(bars, ties, bar_r if bar_r is not None else a.barR,
                       a.tol, a.insideTol, a.minEdge)
        report[str(key)] = r
        core.emit_report("", key, r, len(bars), len(ties))
        return r["ok"]

    if a.json:
        spec = json.load(open(a.json, encoding="utf-8"))
        for hk, v in spec.items():
            ok = run_one(hk, v["bars"], v["ties"], v.get("barR"))
            allok = allok and ok
    else:
        for h in a.hosts:
            r, nb, nt = core.judge_host(h, a.axis, a.tol, a.insideTol, a.minEdge)
            report[str(h)] = r
            core.emit_report("", h, r, nb, nt)
            allok = allok and r["ok"]
            if a.bend:
                br = bend_report(h, a.axis)
                report[str(h)]["bend"] = br
                if a.top is None and a.topd:
                    print("   顶层柱柱顶锚固水平段期望 = 12d = %.1f mm（按 --topd）" % (12 * a.topd))
                elif a.top is not None:
                    print("   顶层柱柱顶锚固水平段期望 = %.1f mm" % a.top)
                for row in br:
                    for t in row["tails"]:
                        ang_ok = abs(t["angle"] - 90.0) <= 1.0
                        dz_ok = abs(t["dz"]) <= 1.0
                        print("      G1 角%s  G2 Δz%s  （id=%s）" %
                              ("OK" if ang_ok else "NG", "OK" if dz_ok else "NG", row["id"]))

    if a.out:
        json.dump(report, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("COLUMN ENCLOSURE GATE:", "PASS" if allok else "FAIL")
    sys.exit(0 if allok else 1)


if __name__ == "__main__":
    main()
