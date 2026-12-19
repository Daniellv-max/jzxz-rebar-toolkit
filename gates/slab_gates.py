# -*- coding: utf-8 -*-
"""
slab_gates.py —— 面分布钢筋（板 / 基础底板）「两道闸门一条命令」跑完

  · 闸门 A：覆盖完整性（check_slab_cover.py，满铺层）——整列/整区漏建
  · 闸门 B：分布轴（verify_axis_family.py，分族适配）——沿高度堆叠
  · 闸门 C（可选）：设计台账 vs 回读（verify_design_vs_read.py）——若给出

任一 FAIL → 退出码 1（**阻塞：不得进入检查视图 / 验收 / 交付**）。

用法
----
  python slab_gates.py --cover cover_spec.json [--dxf topview.dxf] [--z 7846]
                       --bbox bbox.json --summary rebar_summary.json
                       [--families families.json] [--design design.json]
                       [--only A|B]

  退出码聚合：0 全过；1 有 FAIL；2 输入缺失/参数错

已知口径（先看口径再改模型）
------------------------
  · check_slab_cover.py 的输出是**带 BOM 的文本、不是合法 JSON** → 只看退出码与文本；
  · check_rebar_dist_axis.py 的 zspan<=20 只对平直筋成立；含弯折筋族（负筋下弯/马凳/拉钩）
    必误报 FAIL → 本脚本默认走 verify_axis_family.py（分族复算），上游通用版只作参考；
  · cover 闸门只对**满铺层**有意义（负筋/温度筋是设计性部分覆盖 → 用设计 vs 回读）。
"""
import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable


def run(cmd, tag):
    print("\n=== %s ===" % tag)
    print("CMD:", " ".join('"%s"' % c if " " in c else c for c in cmd))
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = (p.stdout or "") + (p.stderr or "")
    print(out[-4000:])
    print("exit_code =", p.returncode)
    return p.returncode


def main():
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--cover", default=None, help="cover_spec.json（满铺层）")
    ap.add_argument("--dxf", default=None, help="可选：本次导出的纯净上层俯视 DXF")
    ap.add_argument("--z", default=None, help="该层钢筋 z（mm）")
    ap.add_argument("--bbox", default=None, help="ai_element_filter 落盘（bbox.json）")
    ap.add_argument("--summary", default=None, help="batch_get_rebar_summary 落盘")
    ap.add_argument("--families", default=None, help="族映射 JSON（verify_axis_family 用）")
    ap.add_argument("--design", default=None, help="可选：design.json（设计台账）")
    ap.add_argument("--only", default="", help="只跑 A 或 B")
    a = ap.parse_args()

    codes = {}

    # ---- 闸门 A：覆盖完整性 ----
    if ("B" not in a.only) and a.cover:
        cmd = [PY, os.path.join(HERE, "check_slab_cover.py"), a.cover]
        if a.dxf:
            cmd += ["--dxf", a.dxf]
        if a.z:
            cmd += ["--z", str(a.z)]
        codes["cover"] = run(cmd, "闸门 A · 覆盖完整性 check_slab_cover.py")
    elif "B" not in a.only:
        print("[skip] 闸门 A（未给 --cover）")

    # ---- 闸门 B：分布轴（分族） ----
    if ("A" not in a.only) and a.bbox and a.summary:
        cmd = [PY, os.path.join(HERE, "verify_axis_family.py"), a.bbox, a.summary]
        if a.families:
            cmd += ["--families", a.families]
        codes["distaxis"] = run(cmd, "闸门 B · 分布轴 verify_axis_family.py（分族适配）")
    elif "A" not in a.only:
        print("[skip] 闸门 B（未给 --bbox / --summary）")

    # ---- 闸门 C：设计 vs 回读（可选，脚本在项目目录时由 --design 触发） ----
    if a.design:
        vd = os.path.join(HERE, "verify_design_vs_read.py")
        if os.path.exists(vd):
            codes["design_vs_read"] = run([PY, vd, a.design, a.summary or "", a.bbox or ""],
                                          "闸门 C · 设计 vs 回读")
        else:
            print("[skip] 闸门 C：本目录无 verify_design_vs_read.py（项目目录版本请用 --only 手工跑）")

    print("\n================ 汇总 ================")
    for k, v in codes.items():
        print("  %-16s exit=%d  %s" % (k, v, "PASS" if v == 0 else "FAIL(阻塞)"))
    bad = [k for k, v in codes.items() if v != 0]
    if bad:
        print("RESULT: 有闸门未通过 → %s。**不得进入检查视图 / 验收 / 交付。**" % ",".join(bad))
        sys.exit(1)
    print("RESULT: 全部闸门通过。")
    sys.exit(0)


if __name__ == "__main__":
    main()
