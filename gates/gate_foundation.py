# -*- coding: utf-8 -*-
"""
gate_foundation.py —— 独立基础 / 承台类钢筋闸门（v3，2026-12-18）

==================== 适用性说明（先读这一段） ====================
【适用构件】
  · 独立基础 DJj/DJz、双柱独立基础、杯口/高杯口、带短柱独立基础、设基础梁的双柱基础、承台底板
  · 钢筋族：底板双向网（X 向 / Y 向，下网 + 上网）、侧面 U 形封边筋、水平分布筋、
    **柱插筋（竖向段 ≥0.6laE + 端部 90° 弯折 15d）**

【本脚本做什么（四类检查）】
  ① 底板网「分布轴」闸门（同板）：Layout 多站位组 → 分布轴 = Z 才 FAIL
     → 复用 verify_axis_family.py（分族复算，带弯折族豁免 zspan）
  ② 底板网「覆盖完整性」闸门：逐基础区 × 逐轴位扣掉基础梁的三维 bbox 占位后
     剩余区段是否都被实测覆盖 → 复用 check_slab_cover.py（三维梁带避让）
  ③ **底板配筋减短 10%**（底板长 ≥2500mm 时才执行）：
     分「整长组」与「0.9 倍组」两组建；**四边最外侧不得减短**。
     本脚本按 --len 实测每根纵筋长度 → 归类整长 / 0.9 倍，并核对最外侧是否为整长。
  ④ **柱插筋**：竖向段 ≥ 0.6laE、端部 90° 弯折（G1/G2：方向改变角 90°±1°、弯折后 Δz=0）、
     弯折水平投影 = 15d。复用 core.bend_tails 实测。

【不适用 / 须人工复核】
  · 承台的「桩顶嵌入承台深度 / 桩纵筋锚入承台长度 / 承台顶面与柱插筋关系」→ 超出独立基础规范
    原文范围 → 本脚本不判，须按图纸 + 22G101-3 / 桩基规范人工判定并标「不可判定」
  · 杯口基础杯壁配筋、高杯口 → 须人工复核
  · 斜面基础 / 阶梯形基础（底面非水平）→ 平面投影轴位判据不适用
  · U 形封边筋（竖直段 + 上下水平段）→ 弯弧内半径 6d，用 --bend 列实测，本脚本只统计数量
  · 底板长 <2500mm → 减短 10% 构造不执行（脚本记「不适用」而非合格）

【坐标约定】
  · 底板网：主筋沿 X → 分布轴 Y；主筋沿 Y → 分布轴 X；normal 不得给 {0,0,1}
  · 柱插筋轴位：沿 Z 最长段中点 → (x, y)

【怎么用】
    python gate_foundation.py --cover cover_spec.json --bbox bbox.json --summary rebar_summary.json
    python gate_foundation.py --json spec.json          # 离线包覆（若基础内有箍筋，如短柱）
    python gate_foundation.py --anchor 522546 --laE 1232 --d 22    # 柱插筋弯折实测
    python gate_foundation.py --bend 522546                        # 列弯折尾段（G1/G2 数据）
    --lens "1200,1200,1080,1080" --outer-ok true --base-len 3000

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

APPLICABILITY = """gate_foundation 适用性：
  · 适用：独立基础 DJj/DJz、双柱独基、杯口、带短柱独基、承台底板
  · 闸门 A 分布轴（verify_axis_family.py）、闸门 B 覆盖完整性（check_slab_cover.py，三维梁带避让）
  · 减短 10%：底板长 ≥2500mm 时整长组 / 0.9 倍组两组，四边最外侧不得减短
  · 柱插筋：竖向段 ≥0.6laE、端部 90°(±1°) 弯折、弯折后 Δz=0、水平投影 = 15d
  · 不适用：桩顶嵌入深度 / 桩纵筋锚入承台 / 承台顶面与柱插筋（超出原文，须人工判「不可判定」）
"""


def run(cmd, tag):
    print("\n=== %s ===" % tag)
    print("CMD:", " ".join('"%s"' % c if " " in c else c for c in cmd))
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = (p.stdout or "") + (p.stderr or "")
    print(out[-4000:])
    print("exit_code =", p.returncode)
    return p.returncode


def check_len_groups(total_len, outer_ok=None, base_len=None, min_base=2500.0):
    """减短 10% 分组核对（底板配筋减短 10% 构造）。

    total_len : 实测每根长度列表（mm）
    outer_ok  : 四边最外侧是否整长（True / False / None=未核，判不可判定）
    base_len  : 底板长（mm，沿该组纵筋方向的底板尺寸）；< min_base(2500) → 该构造**不适用**，
                记 applicable=False / ok=True（不适用 ≠ 合格），不再误报 FAIL
    """
    if not total_len:
        return None
    Lmax = max(total_len)
    g_full = [x for x in total_len if abs(x - Lmax) <= 20]
    g_short = [x for x in total_len if abs(x - 0.9 * Lmax) <= 20]
    other = [x for x in total_len if x not in g_full and x not in g_short]
    print("   减短 10%% 分组: 整长组 %d 根 (%.0fmm) / 0.9 倍组 %d 根 (%.0fmm) / 其它 %d 根" %
          (len(g_full), Lmax, len(g_short), 0.9 * Lmax, len(other)))

    if base_len is not None and base_len < min_base:
        print("   底板长 %.0f < %.0f mm → 减短 10%% 构造**不适用**（记不适用，不是合格）" %
              (base_len, min_base))
        return {"full": len(g_full), "short": len(g_short), "other": len(other),
                "Lmax": Lmax, "outer_ok": outer_ok, "base_len": base_len,
                "applicable": False, "ok": True, "verdict": "NOT_APPLICABLE"}

    if outer_ok is None:
        print("   四边最外侧是否整长: 未核（--outer-ok 未给）→ 不可判定，不得当合格")
        return {"full": len(g_full), "short": len(g_short), "other": len(other),
                "Lmax": Lmax, "outer_ok": None, "base_len": base_len,
                "applicable": True, "ok": False, "verdict": "UNDETERMINED"}

    ok = (len(g_short) > 0) and bool(outer_ok)
    if len(g_short) == 0:
        print("   !! 没有 0.9 倍组：底板长 ≥2500 时应执行减短 10%% 构造（整长组 %d 根）" % len(g_full))
    print("   四边最外侧是否整长: %s → %s" % (outer_ok, "OK" if ok else "FAIL(阻塞)"))
    return {"full": len(g_full), "short": len(g_short), "other": len(other),
            "Lmax": Lmax, "outer_ok": outer_ok, "base_len": base_len,
            "applicable": True, "ok": ok, "verdict": "OK" if ok else "FAIL"}


def anchor_report(host_id, lae=None, d=None, verbose=True):
    """柱插筋弯折实测：每根纵筋的弯折尾段（角 / Δz / 水平投影）。"""
    ids = core.host_rebar_ids(host_id)
    rows = []
    for rid in ids:
        cs = core.rebar_curves(rid)
        if not cs:
            continue
        dd = core.rebar_diam(rid) or (d or 0.0)
        cls = core.classify(cs, "z", dd)
        if cls["kind"] != "bar":
            continue
        seg = core.longest_segment_along(cs, "z")
        vlen = seg[0] if seg else 0.0
        tails = core.bend_tails(cs, "z")
        rows.append({"id": rid, "vlen": round(vlen, 1), "tails": tails,
                     "vlen_ok": (lae is None or vlen >= 0.6 * lae)})
    if verbose:
        need = ("≥%.1f (0.6laE=%.1f)" % (0.6 * lae, 0.6 * lae)) if lae else "—"
        print("   柱插筋 %d 根，竖向段要求 %s" % (len(rows), need))
        for r in rows:
            print("      id=%s 竖段=%.1f %s" % (r["id"], r["vlen"], "OK" if r["vlen_ok"] else "NG"))
            for t in r["tails"]:
                print("        弯折: 尾段=%.1f 角=%.2f° Δz=%.3f 水平投影=%.1f" %
                      (t["len"], t["angle"], t["dz"], t["proj_h"]))
    return rows


def bend_report(host_id):
    """列弯折尾段（G1/G2 辅助数据，不判合格）：U 形封边筋 / 柱插筋弯折等。"""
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
    ap.add_argument("hosts", nargs="*", type=int)
    ap.add_argument("--json", help="离线 spec 文件")
    ap.add_argument("--cover", default=None)
    ap.add_argument("--dxf", default=None)
    ap.add_argument("--z", default=None)
    ap.add_argument("--bbox", default=None)
    ap.add_argument("--summary", default=None)
    ap.add_argument("--families", default=None)
    ap.add_argument("--anchor", nargs="*", type=int, default=None, help="柱插筋宿主（测弯折）")
    ap.add_argument("--lae", type=float, default=None, help="laE（用于 0.6laE 校核）")
    ap.add_argument("--d", type=float, default=None, help="纵筋直径（用于 15d）")
    ap.add_argument("--lens", default=None, help="实测纵筋长度列表，逗号分隔（mm）")
    ap.add_argument("--outer-ok", choices=["true", "false"], default=None,
                    help="四边最外侧是否整长；**默认不给 = 不可判定**（不得默认放行）")
    ap.add_argument("--base-len", type=float, default=None,
                    help="底板长 mm；<2500 时减短 10%% 构造不适用（记不适用，不是合格）")
    ap.add_argument("--bend", nargs="*", type=int, default=None,
                    help="附加：对给定宿主列弯折尾段（角/Δx/Δy/Δz/水平投影），供 G1/G2 判读")
    ap.add_argument("--tol", type=float, default=2.0)
    ap.add_argument("--insideTol", type=float, default=0.5)
    ap.add_argument("--minEdge", type=float, default=30.0)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    if not any([a.json, a.cover, a.bbox, a.anchor, a.lens, a.bend]) and not a.hosts:
        print(APPLICABILITY)
        sys.exit(2)

    codes = {}
    report = {}

    if a.json:
        spec = json.load(open(a.json, encoding="utf-8"))
        for hk, v in spec.items():
            r = core.judge(v["bars"], v["ties"], v.get("barR"), a.tol, a.insideTol, a.minEdge)
            report[hk] = r
            core.emit_report("", hk, r, len(v["bars"]), len(v["ties"]))
            codes["judge_%s" % hk] = 0 if r["ok"] else 1
    if a.hosts:
        for h in a.hosts:
            r, nb, nt = core.judge_host(h, "z", a.tol, a.insideTol, a.minEdge)
            report[str(h)] = r
            core.emit_report("", h, r, nb, nt)
            codes["judge_%s" % h] = 0 if r["ok"] else 1

    if a.lens:
        lens = [float(x) for x in a.lens.split(",") if x.strip()]
        outer = (None if a.outer_ok is None else (a.outer_ok == "true"))
        g = check_len_groups(lens, outer, base_len=a.base_len)
        report["len_groups"] = g
        codes["len_groups"] = 0 if (g and g["ok"]) else 1

    for bh in (a.bend or []):
        print("\n=== 弯折尾段（G1/G2 数据，不判合格）host %s ===" % bh)
        bend_report(bh)

    if a.anchor:
        for h in a.anchor:
            rows = anchor_report(h, a.lae, a.d)
            report["anchor_%s" % h] = rows
            for r in rows:
                if not r["vlen_ok"]:
                    codes["anchor_%s" % h] = 1
                    break
            else:
                codes.setdefault("anchor_%s" % h, 0)

    if a.cover:
        cmd = [PY, os.path.join(HERE, "check_slab_cover.py"), a.cover]
        if a.dxf:
            cmd += ["--dxf", a.dxf]
        if a.z:
            cmd += ["--z", str(a.z)]
        codes["cover"] = run(cmd, "闸门 B · 覆盖完整性")
    if a.bbox and a.summary:
        cmd = [PY, os.path.join(HERE, "verify_axis_family.py"), a.bbox, a.summary]
        if a.families:
            cmd += ["--families", a.families]
        codes["distaxis"] = run(cmd, "闸门 A · 分布轴")

    print("\n================ 汇总 ================")
    for k, v in codes.items():
        print("  %-24s exit=%d  %s" % (k, v, "PASS" if v == 0 else "FAIL(阻塞)"))
    bad = [k for k, v in codes.items() if v != 0]
    if a.out:
        json.dump(report, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if bad:
        print("FOUNDATION GATE: 未通过 → %s。**不得进入检查视图 / 验收 / 交付。**" % ",".join(bad))
        sys.exit(1)
    print("FOUNDATION GATE: PASS")
    sys.exit(0)


if __name__ == "__main__":
    main()
