# -*- coding: utf-8 -*-
"""
gate_slab.py —— 楼板类钢筋闸门（v3，2026-12-18）

==================== 适用性说明（先读这一段） ====================
【适用构件】
  · 楼面板 LB、屋面板 WB、柱上/跨中板带、悬挑板 XB、平台板 PTB
  · 钢筋族：底筋（双向满铺）、面筋/负筋（支座负筋，端部下弯 15d）、温度筋/分布筋、
    马凳（几字形）、拉钩、洞口加强筋

【板**不走**「箍筋包覆 R1~R5」——板没有箍】
  板的面分布钢筋要跑的是**另外两道闸门**（AGENTS「分布轴闸门」「覆盖完整性闸门」）：
    闸门 A · 分布轴：Layout 多站位组的 normal 是「分布方向」；**分布轴 = Z 才是 FAIL**（竖向堆叠）
        → 由 verify_axis_family.py 分族复算（带弯折族豁免 zspan，否则负筋/马凳/拉钩必假 FAIL）
    闸门 B · 覆盖完整性：逐板区 × 逐轴位扣掉梁的三维 bbox 占位后，剩余区段是否都被实测覆盖
        → 由 check_slab_cover.py（三维梁带避让，禁止按「某梁全跨/全高」一刀切）
  本脚本是这两道闸门的**统一入口 + 层位/根数清点**，判据完全复用上述两个脚本，不复制逻辑。

【层位口径（8m 实测硬闸门 第 1 条）】
  · 一张平面视图只切一个 z 层 → 每层各建一张平面视图
  · **根数清点前置**：每层进图像判读前必须先给「应有根数 / 实测根数 / 差数」三数，差数≠0 = 阻塞
  · 各层根数之和 + 竖向连接件（马凳/拉钩）根数 = 构件总根数；对不上 = 有层被截掉

【不适用 / 须人工复核】
  · 弧形板、斜板（面法向不是 Z）、坡屋面板 → 平面投影的轴位判据不适用，须人工
  · 洞口加强筋、悬挑板放射筋 → 属设计性局部，不走满铺覆盖闸门
  · 负筋下弯 15d、马凳、拉钩的弯折角（G1/G2）→ 用 --bend 列尾段实测；弯折段 Δz=0 只对水平段成立
  · 板厚 ≤ 板筋双层净距 / 密集处局部穿插 → 仅算量可留（成果须注明非施工非下料）

【怎么用】
    python gate_slab.py --cover cover_spec.json --dxf topview.dxf --z 7846 \
                        --bbox bbox.json --summary rebar_summary.json [--families fam.json]
    python gate_slab.py --layer-count "底筋=214" --read-count "底筋=206"   # 根数清点
    python gate_slab.py --design design.json --read read.json              # 设计 vs 回读
    --only A|B

退出码：0 = 无 FAIL；1 = 有 FAIL（阻塞）；2 = 输入错
"""
import argparse
import json
import os
import subprocess
import sys

import os as _os
import sys as _sys
_HERE = _os.path.dirname(_os.path.abspath(__file__))
if _HERE not in _sys.path:
    _sys.path.insert(0, _HERE)

import rebar_gate_core as core

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable

APPLICABILITY = """gate_slab 适用性：
  · 适用：楼面板/屋面板/板带/悬挑板/平台板；底筋、面筋/负筋、温度筋、马凳、拉钩
  · 闸门 A 分布轴（verify_axis_family.py 分族）——分布轴 = Z 才 FAIL
  · 闸门 B 覆盖完整性（check_slab_cover.py 三维梁带避让）
  · 根数清点：应有 / 实测 / 差数（差数≠0 = 阻塞，先于任何图像判读）
  · 不适用：弧形板、斜板、坡屋面板（面法向非 Z）；洞口加强筋/放射筋不走满铺覆盖闸门
"""


def run(cmd, tag):
    print("\n=== %s ===" % tag)
    print("CMD:", " ".join('"%s"' % c if " " in c else c for c in cmd))
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = (p.stdout or "") + (p.stderr or "")
    print(out[-4000:])
    print("exit_code =", p.returncode)
    return p.returncode


def parse_counts(s):
    """'底筋=214,面筋=96' → {'底筋':214,...}"""
    out = {}
    for item in (s or "").split(","):
        item = item.strip()
        if not item:
            continue
        if "=" in item:
            k, v = item.split("=", 1)
            out[k.strip()] = int(float(v))
        else:
            out[item] = out.get(item, 0) + 1
    return out


def layer_count(expect_s, read_s):
    exp = parse_counts(expect_s)
    got = parse_counts(read_s)
    allok = True
    print("\n=== 根数清点（应有 / 实测 / 差数）===")
    print("%-16s %8s %8s %8s  %s" % ("族", "应有", "实测", "差数", "判定"))
    for k in sorted(set(exp) | set(got)):
        e = exp.get(k, 0)
        g = got.get(k, 0)
        d = g - e
        ok = (d == 0)
        allok = allok and ok
        print("%-16s %8d %8d %8d  %s" % (k, e, g, d, "OK" if ok else "FAIL(阻塞)"))
    return allok


def bend_report(host_id):
    """列弯折尾段（G1/G2 辅助数据，不判合格）：负筋下弯 15d / 马凳 / 拉钩 / 洞口加强筋。
    板筋多为单根带弯钩，参考方向取「最长直线段」（bend_tails_general），不假设构件轴。"""
    ids = core.host_rebar_ids(host_id)
    n = 0
    for rid in ids:
        cs = core.rebar_curves(rid)
        if not cs:
            continue
        for t in core.bend_tails_general(cs):
            n += 1
            print("      id=%s 尾段长=%.1f 角=%.2f° dx=%.2f dy=%.2f dz=%.3f 水平投影=%.1f" %
                  (rid, t["len"], t["angle"], t.get("dx", 0.0), t.get("dy", 0.0),
                   t["dz"], t["proj_h"]))
    print("      共 %d 条尾段（host %s，%d 根筋）" % (n, host_id, len(ids)))


def main():
    ap = argparse.ArgumentParser(
        description=APPLICABILITY,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cover", default=None, help="cover_spec.json（满铺层）")
    ap.add_argument("--dxf", default=None)
    ap.add_argument("--z", default=None)
    ap.add_argument("--bbox", default=None, help="ai_element_filter 落盘")
    ap.add_argument("--summary", default=None, help="batch_get_rebar_summary 落盘")
    ap.add_argument("--families", default=None)
    ap.add_argument("--design", default=None)
    ap.add_argument("--only", default="", help="只跑 A 或 B")
    ap.add_argument("--layer-count", default=None, help="应有根数 '底筋=214,面筋=96'")
    ap.add_argument("--read-count", default=None, help="实测根数")
    ap.add_argument("--bend", nargs="*", type=int, default=None,
                    help="附加：对给定宿主列弯折尾段（角/Δx/Δy/Δz/水平投影），供 G1/G2 判读")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    if not any([a.cover, a.bbox, a.layer_count, a.design, a.bend]):
        print(APPLICABILITY)
        sys.exit(2)

    codes = {}

    if a.layer_count:
        ok = layer_count(a.layer_count, a.read_count or "")
        codes["layer_count"] = 0 if ok else 1

    for bh in (a.bend or []):
        print("\n=== 弯折尾段（G1/G2 数据，不判合格）host %s ===" % bh)
        bend_report(bh)

    if ("B" not in a.only) and a.cover:
        cmd = [PY, os.path.join(HERE, "check_slab_cover.py"), a.cover]
        if a.dxf:
            cmd += ["--dxf", a.dxf]
        if a.z:
            cmd += ["--z", str(a.z)]
        codes["cover"] = run(cmd, "闸门 A · 覆盖完整性 check_slab_cover.py")
    elif "B" not in a.only:
        print("[skip] 闸门 A（未给 --cover）")

    if ("A" not in a.only) and a.bbox and a.summary:
        cmd = [PY, os.path.join(HERE, "verify_axis_family.py"), a.bbox, a.summary]
        if a.families:
            cmd += ["--families", a.families]
        codes["distaxis"] = run(cmd, "闸门 B · 分布轴 verify_axis_family.py（分族适配）")
    elif "A" not in a.only:
        print("[skip] 闸门 B（未给 --bbox / --summary）")

    if a.design:
        vd = os.path.join(HERE, "verify_design_vs_read.py")
        if os.path.exists(vd):
            codes["design_vs_read"] = run([PY, vd, a.design, a.summary or "", a.bbox or ""],
                                          "闸门 C · 设计 vs 回读")
        else:
            print("[skip] 闸门 C：本目录无 verify_design_vs_read.py")

    print("\n================ 汇总 ================")
    for k, v in codes.items():
        print("  %-16s exit=%d  %s" % (k, v, "PASS" if v == 0 else "FAIL(阻塞)"))
    bad = [k for k, v in codes.items() if v != 0]
    if a.out:
        json.dump({"codes": codes}, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if bad:
        print("SLAB GATE: 有闸门未通过 → %s。**不得进入检查视图 / 验收 / 交付。**" % ",".join(bad))
        sys.exit(1)
    print("SLAB GATE: 全部闸门通过。")
    sys.exit(0)


if __name__ == "__main__":
    main()
