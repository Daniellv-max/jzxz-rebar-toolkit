# -*- coding: utf-8 -*-
"""
gate_column_top.py —— 柱顶收口闸门（z 向：顶箍 ↔ 纵筋顶面 接触判据）

为什么必须有这一道闸门（2026-12-18 二层柱事故的机制）
------------------------------------------------------
gate_column.py 的 R1~R5 **只按 x/y 截面平面**判「纵筋是否被箍圈住」，**完全不看 z**。
于是「顶箍悬在纵筋上方 33mm、纵筋根本没到顶」这种错，包覆闸门全绿、几何集合比对也全绿
（期望几何由同一套建模参数反推，同源 → 证明不了参数对）。
现场表现：屋面柱顶最后一道箍（z 中心 7950，底面 7944）与纵筋顶面（7911）之间 33mm 悬空。

判据（全部在绝对坐标下、不写死截面尺寸与根数）
-----------------------------------------------
  T1 顶箍不得悬空：gap = (z_topTie − d_tie/2) − (z_barTop + d_bar/2) ≤ tol
     gap > tol  → FAIL「顶箍脱离纵筋」；gap ≤ 0 表示箍包住纵筋（中间层贯通时正常）
  T2 纵筋顶面保护层：colTop − (z_barTop + d_bar/2) ≥ minCover
     minCover 口径 = 设计保护层 + 该柱顶箍直径（纵筋在箍内侧）→ 活体模式用 --cover 给保护层，
     脚本按**逐柱回读的 tieD** 推导（不写死 42）；也可 --minCover 显式给。
     **两个都不给 → T2 记「不可判定」并在输出 warn，不得当合格**
  T3 顶箍距柱顶：|colTop − z_topTie − tieTopOffset| ≤ 2（条目 16 首末道箍距柱边 50）
  T4 顶层柱弯折（有弯折尾段时判）：方向改变角 90°±1、Δz ≤ 0.5（G1/G2）
     无弯折尾段（中间层柱）→ G1/G2 不适用，打印说明，不判不合格
  T5 顶层组纵筋顶面标高一致（极差 ≤ 1mm）
  T6 可选：竖向投影 ≥ minVProj（如 0.5labE）；顶层根数 = expectTopBars

取数（全部走回读，不看建模输入）
--------------------------------
  纵筋：get_rebar_geometry 全部曲线 → z 最大点即弯折水平段中心线 z（z_bend）；
        竖段 = 沿 Z 最长直线段（rebar_gate_core.longest_segment_along）
  箍筋：get_rebar_element_data.numberOfBarPositions + 参数 REBAR_ELEM_BAR_SPACING(ft→mm)
        → 顶道 z = z0 + (npos − 1) × spacing（get_rebar_geometry 只返第 0 根，不能只取首根）
  顶箍 = 所有箍筋元素里 z_top 最大者

用法
----
  python gate_column_top.py 522391 522393 ... --colTop 8000 --beamBot 7100 --out out.json
  python gate_column_top.py --json spec.json          # 离线回归（见 --json 文件格式）
  --tol 1.0  --cover 30  --minCover 42  --tieTopOffset 50  --tieOffTol 2  --minVProj 616  --expectTopBars 12

退出码：0 = PASS；1 = FAIL（阻塞：不得进入检查视图 / 验收 / 交付）；2 = 输入错
"""
from __future__ import annotations

import argparse
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import rebar_gate_core as core

FT2MM = 304.8

APPLICABILITY = """gate_column_top 适用性：
  · 适用：矩形/方形柱（KZ、芯柱、梁上柱、端柱、梯柱 TZ），纵筋沿 Z、箍筋在 XY 平面
  · 只判「柱顶收口」这一段：顶箍与纵筋顶面的 z 向接触 / 纵筋顶面保护层 / 顶箍距柱顶 / 顶层弯折角
  · 与 gate_column.py（R1~R5 截面平面包覆）互补，两道都要跑；本闸门不能替代包覆闸门
  · 不适用：圆柱/异形柱/斜柱 → 由 gate_column 标 needs_manual；本闸门仍按 z 回读报数
"""


# ------------------------------------------------------------------ 取数
def _spacing_mm(rid):
    """读 REBAR_ELEM_BAR_SPACING（Revit 内部单位 ft）→ mm；读不到返回 None。"""
    p = core.tcp("get_element_parameters", {"elementIds": [rid], "includeTypeParameters": False},
                 timeout=120)
    for e in p.get("elements", []) or []:
        for q in e.get("parameters", []) or []:
            if q.get("builtInParameter") == "REBAR_ELEM_BAR_SPACING":
                v = q.get("value")
                try:
                    return float(v) * FT2MM
                except Exception:
                    return None
    return None


def _tie_top_z(rid, cs, verbose=False):
    """箍筋元素 → (z0, z_top, npos, sp, d)。get_rebar_geometry 只给第 0 根，顶道要按 npos+spacing 推。"""
    d = core.tcp("get_rebar_element_data", {"rebarId": rid}, timeout=120)
    npos = d.get("numberOfBarPositions") or 1
    dm = d.get("barDiameterMm") or 0.0
    zs = []
    for c in cs:
        for k in ("start", "end", "mid"):
            p = c.get(k)
            if p:
                zs.append(float(p["z"]))
    if not zs:
        return None
    z0 = min(zs)
    sp = _spacing_mm(rid) if npos > 1 else 0.0
    if npos > 1 and (sp is None or sp <= 0):
        if verbose:
            print("   !! rebar %s 读不到间距，按 npos=1 处理（顶道 z 会偏小）" % rid)
        npos = 1
        sp = 0.0
    z_top = z0 + (npos - 1) * (sp or 0.0)
    return {"id": rid, "z0": z0, "z_top": z_top, "npos": npos, "sp": sp or 0.0,
            "d": float(dm or 0.0)}


def read_host_top(host_id, verbose=True):
    """回读宿主 → 顶层组纵筋与顶箍的 z 数据。"""
    ids = core.host_rebar_ids(host_id)
    bars, ties = [], []
    for rid in ids:
        cs = core.rebar_curves(rid)
        if not cs:
            continue
        d = core.rebar_diam(rid)
        cls = core.classify(cs, "z", d)
        if cls["kind"] == "bar":
            zmax = max((float(p["z"]) for c in cs for p in
                        (c.get("start"), c.get("end"), c.get("mid")) if p), default=None)
            seg = core.longest_segment_along(cs, "z")
            vtop = None
            if seg:
                _, s, e, L = seg
                vtop = max(float(s[2]), float(e[2]))
            tails = core.bend_tails(cs, "z")
            top_tail = None
            if tails:
                # 取 z 最高的尾段（柱顶那一段）
                top_tail = max(tails, key=lambda t: max(t["start"][2], t["end"][2]))
            bars.append({"id": rid, "d": float(d or 0.0), "z_center": float(zmax),
                         "vseg_top": (float(vtop) if vtop is not None else None),
                         "tail": top_tail})
        elif cls["kind"] == "tie":
            t = _tie_top_z(rid, cs, verbose=verbose)
            if t:
                ties.append(t)
        else:
            if verbose:
                print("   ?? rebar %s 判为 %s，本闸门跳过" % (rid, cls["kind"]))
    if not bars or not ties:
        return None
    zmax = max(b["z_center"] for b in bars)
    # 顶层组：与最高纵筋同簇（极差 ≤ 100mm）
    top_group = [b for b in bars if b["z_center"] >= zmax - 100.0]
    t_top = max(ties, key=lambda t: t["z_top"])
    tails = [b["tail"] for b in top_group if b["tail"]]
    bend = None
    if tails:
        bend = {"angleMin": min(t["angle"] for t in tails),
                "angleMax": max(t["angle"] for t in tails),
                "dzMax": max(abs(t["dz"]) for t in tails),
                "projHMin": min(t["proj_h"] for t in tails),
                "projHMax": max(t["proj_h"] for t in tails),
                "n": len(tails)}
    rec = {
        "host": host_id,
        "barTopCenter": round(zmax, 3),
        "barD": round(top_group[0]["d"], 2),
        "tieTopCenter": round(t_top["z_top"], 3),
        "tieD": round(t_top["d"], 2),
        "tieId": t_top["id"], "tieNpos": t_top["npos"], "tieSp": round(t_top["sp"], 3),
        "nTopBars": len(top_group),
        "spreadTop": round(max(b["z_center"] for b in top_group) -
                           min(b["z_center"] for b in top_group), 3),
        "vsegTop": round(top_group[0]["vseg_top"], 3) if top_group[0]["vseg_top"] is not None else None,
        "bend": bend,
        "nBarsAll": len(bars), "nTiesAll": len(ties),
    }
    if verbose:
        print("   host %s: 纵筋 %d 根（顶层组 %d）、箍筋元素 %d 个；barTopCenter=%.2f  tieTopCenter=%.2f"
              " (id=%s npos=%d sp=%.1f)  vsegTop=%s" %
              (host_id, len(bars), len(top_group), len(ties), rec["barTopCenter"],
               rec["tieTopCenter"], t_top["id"], t_top["npos"], t_top["sp"], rec["vsegTop"]))
        if bend:
            print("   顶层组弯折：n=%d 角 %.2f~%.2f°  Δzmax=%.3f  水平投影 %.1f~%.1f" %
                  (bend["n"], bend["angleMin"], bend["angleMax"], bend["dzMax"],
                   bend["projHMin"], bend["projHMax"]))
        else:
            print("   顶层组无弯折尾段 → 中间层柱（G1/G2 不适用，不判不合格）")
    return rec


# ------------------------------------------------------------------ 判据
def judge_case(name, rec, tol=1.0, min_cover=None, tie_top_offset=50.0, tie_off_tol=2.0,
               min_vproj=None, beam_bot=None, expect_top_bars=None, spread_tol=1.0):
    fails, warns = [], []
    r = {"name": name, "ok": True, "fails": fails, "warns": warns, "rec": rec}
    if rec is None:
        fails.append("回读失败：无纵筋或无箍筋")
        r["ok"] = False
        return r

    bar_top_face = rec["barTopCenter"] + rec["barD"] / 2.0
    tie_bot_face = rec["tieTopCenter"] - rec["tieD"] / 2.0
    gap = tie_bot_face - bar_top_face
    cover = rec["colTop"] - bar_top_face
    tie_off = rec["colTop"] - rec["tieTopCenter"]
    # 纵筋穿出柱顶（bar_top_face > colTop）→ 中间层柱（柱顶为楼层标高、纵筋贯通），
    # T2/T3/T4 不适用，只判 T1（顶箍不得悬空于纵筋之上）
    through = bar_top_face > rec["colTop"] + 1.0

    r["values"] = {"barTopFace": round(bar_top_face, 3), "tieBotFace": round(tie_bot_face, 3),
                   "gap": round(gap, 3), "barCover": round(cover, 3),
                   "tieTopOffset": round(tie_off, 3), "throughColumn": through,
                   "vProj": (round(rec["barTopCenter"] - beam_bot, 2) if beam_bot is not None else None)}

    if gap > tol:
        fails.append("T1 顶箍悬空：顶箍底面 %.2f − 纵筋顶面 %.2f = gap %.2f > %.2f mm"
                     % (tie_bot_face, bar_top_face, gap, tol))
    if through:
        warns.append("纵筋穿出柱顶（%.2f > %.2f）→ 中间层柱，T2/T3/T4 不适用（只判 T1）"
                     % (bar_top_face, rec["colTop"]))
    else:
        if min_cover is None:
            warns.append("T2 不可判定：未给 --cover / --minCover，纵筋顶面保护层 %.2f mm 无判据"
                         "（不得当合格）" % cover)
            r["undetermined"] = list(r.get("undetermined", [])) + ["T2"]
        elif cover < min_cover - 1e-6:
            fails.append("T2 纵筋顶面保护层 %.2f < %.1f mm" % (cover, min_cover))
        if abs(tie_off - tie_top_offset) > tie_off_tol:
            fails.append("T3 顶箍距柱顶 %.2f ≠ %.1f ±%.1f mm" % (tie_off, tie_top_offset, tie_off_tol))
    if rec.get("spreadTop", 0.0) > spread_tol:
        fails.append("T5 顶层组纵筋顶面标高极差 %.2f > %.1f mm" % (rec["spreadTop"], spread_tol))
    bend = rec.get("bend")
    if bend and not through:
        if abs(bend["angleMin"] - 90.0) > 1.0 or abs(bend["angleMax"] - 90.0) > 1.0:
            fails.append("T4 G1 柱顶弯折方向改变角 %.2f~%.2f° ≠ 90°±1°"
                         % (bend["angleMin"], bend["angleMax"]))
        if bend["dzMax"] > 0.5:
            fails.append("T4 G2 弯折后水平段 Δz = %.3f > 0.5 mm（不严格水平）" % bend["dzMax"])
    if min_vproj is not None and beam_bot is not None and not through:
        vp = rec["barTopCenter"] - beam_bot
        if vp < min_vproj - 1e-6:
            fails.append("T6 竖向投影 %.2f < %.1f mm" % (vp, min_vproj))
    if expect_top_bars is not None and rec.get("nTopBars") != expect_top_bars:
        fails.append("T6 顶层组纵筋根数 %s ≠ %s" % (rec.get("nTopBars"), expect_top_bars))

    # 不可判定不得默认合格：有 undetermined 项 → ok=False（fails 仍空，退出码 1 阻塞）
    r["ok"] = (len(fails) == 0) and not r.get("undetermined")
    return r


def _fmt(r):
    tag = "[PASS] " if r["ok"] else "[FAIL] "
    v = r.get("values", {})
    print("%s%s  gap=%.2f mm  cover=%.2f mm  tieOffset=%.2f mm" %
          (tag, r["name"], v.get("gap", float("nan")), v.get("barCover", float("nan")),
           v.get("tieTopOffset", float("nan"))))
    for f in r["fails"]:
        print("      !! " + f)
    for w in r["warns"]:
        print("      ?? " + w)
    if r.get("undetermined"):
        print("      ** 不可判定项：%s → 不得当合格（退出码 1 阻塞）" % ",".join(r["undetermined"]))


def main():
    ap = argparse.ArgumentParser(description=APPLICABILITY,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("hosts", nargs="*", type=int)
    ap.add_argument("--json", help="离线 spec 文件（cases 或 顶层键=用例名）")
    ap.add_argument("--colTop", type=float, default=None, help="柱顶绝对标高 mm（必给，活体模式）")
    ap.add_argument("--beamBot", type=float, default=None, help="梁底绝对标高 mm（算竖向投影用）")
    ap.add_argument("--tol", type=float, default=1.0, help="T1 gap 容差 mm（默认 1.0）")
    ap.add_argument("--cover", type=float, default=None,
                    help="设计保护层 mm（活体/离线）。给了它 → minCover = cover + 该柱回读 tieD")
    ap.add_argument("--minCover", type=float, default=None,
                    help="T2 纵筋顶面最小保护层 mm；**不给且未给 --cover → T2 记不可判定**")
    ap.add_argument("--tieTopOffset", type=float, default=50.0, help="T3 顶箍距柱顶期望 mm（默认 50）")
    ap.add_argument("--tieOffTol", type=float, default=2.0, help="T3 容差 mm")
    ap.add_argument("--minVProj", type=float, default=None, help="T6 竖向投影下限（如 0.5labE=616）")
    ap.add_argument("--expectTopBars", type=int, default=None, help="T6 顶层组纵筋根数期望")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    if not a.json and not a.hosts:
        print(APPLICABILITY)
        sys.exit(2)

    report, allok = {}, True

    if a.json:
        spec = json.load(open(a.json, encoding="utf-8-sig"))
        cases = spec.get("cases", spec)
        for k, rec in cases.items():
            if not isinstance(rec, dict):
                continue
            rec = dict(rec)
            rec.setdefault("host", k)
            col_top = rec.get("colTop")
            if col_top is None:
                print("  !! 用例 %s 缺 colTop" % k)
                allok = False
                continue
            rec["colTop"] = float(col_top)
            mc = a.minCover
            if mc is None and a.cover is not None:
                mc = float(a.cover) + float(rec.get("tieD") or 0.0)
            r = judge_case(k, rec, a.tol, mc, a.tieTopOffset, a.tieOffTol,
                           a.minVProj, a.beamBot if a.beamBot is not None else rec.get("beamBot"),
                           a.expectTopBars, rec.get("spreadTop", 0.0))
            report[k] = r
            _fmt(r)
            allok = allok and r["ok"]
    else:
        if a.colTop is None:
            print("  !! 活体模式必须给 --colTop（柱顶绝对标高 mm）")
            sys.exit(2)
        for h in a.hosts:
            print("== host %s ==" % h)
            rec = read_host_top(h)
            if rec is not None:
                rec["colTop"] = float(a.colTop)
            mc = a.minCover
            if mc is None and a.cover is not None and rec is not None:
                mc = float(a.cover) + float(rec.get("tieD") or 0.0)
                print("   minCover = cover %.1f + tieD %.1f = %.1f mm" %
                      (a.cover, rec.get("tieD") or 0.0, mc))
            r = judge_case(str(h), rec, a.tol, mc, a.tieTopOffset, a.tieOffTol,
                           a.minVProj, a.beamBot, a.expectTopBars, 1.0)
            report[str(h)] = r
            _fmt(r)
            allok = allok and r["ok"]

    if a.out:
        json.dump(report, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("COLUMN TOP GATE:", "PASS" if allok else "FAIL")
    sys.exit(0 if allok else 1)


if __name__ == "__main__":
    main()
