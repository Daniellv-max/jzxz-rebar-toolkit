# -*- coding: utf-8 -*-
"""check_rebar_enclosure.py —— 箍筋角部包覆闸门（通用规则 v2，2026-12-17）

【2026-12-18 已拆分为分构件脚本，本文件仅作**柱类兼容层**】
  分构件脚本（推荐，各自带适用性说明）：
    gate_column.py     柱（含普通层 / 屋面层两种工况）  ← 本文件等价物
    gate_beam.py       梁（KL/WKL/L/XL/JL/LL/TL，按梁轴自动选 YZ / XZ 截面平面）
    gate_wall.py       剪力墙（排数统计 + 边缘构件箍筋 + 拉筋）
    gate_slab.py       楼板（分布轴 + 覆盖完整性 + 根数清点）
    gate_foundation.py 独立基础/承台（底板网 + 减短10% + 柱插筋弯折）
    gate_stair.py      楼梯（梯板沿斜面 + 梯柱/梯梁）
  共用内核 rebar_gate_core.py：按「沿构件轴跨度」判纵筋/箍筋（不看曲线条数）、
  截面平面参数化（不再写死 XY）、纵筋半径逐根生效（混合直径安全）。
  本文件只在**柱（轴 Z、XY 平面）**下与 gate_column 等价；用于梁/墙/板/基础/楼梯
  会静默失效（梁箍筋 YZ 平面 → 退 needs_manual 仍返 ok=True），**不要跨构件套用**。

管什么
------
回答一句话：**箍筋有没有把纵筋「角对角」地包住**。
不依赖任何「期望几何」、不依赖柱截面尺寸、不依赖纵筋总根数、不依赖箍筋是否居中。

判据（逐宿主，全部在**绝对坐标**下判，不做「相对柱心对称」假设）
--------------------------------------------------------------
R1  每根纵筋必须被**至少一条**箍筋圈住：
    纵筋截面整个落在该箍筋中心线之内（xmin+r ≤ bx−rb 且 bx+rb ≤ xmax−r，y 同理；
    r = 该箍筋半径，rb = 该纵筋半径，容差 inside_tol 默认 0.5mm）。
R2  每条**矩形封闭箍**的**每一个转角**必须正好包住一根纵筋（核心规则）：
    转角处两根箍筋中心线（x=边、y=边）→ 该纵筋中心到两条边的距离均 =
    箍筋半径 + 纵筋半径（容差 tol，默认 2mm）。
    · 矩形箍 = 4 个转角 → **必须包住 4 根纵筋（角筋）**；
    · 4×4 复合箍的内箍同样是矩形 → 它的 4 个角也必须各有 1 根纵筋；
    · **与截面尺寸 / 总根数无关**：300×300 共 9 根、600×600 共 12 根、800×800 共 16 根，
      一律按「每个转角一根纵筋」判，不写死任何根数或坐标。
R3  **线性箍（拉筋 / 单支箍，一维尺寸退化）** 不适用 R2，改用：两个端头各需有一根纵筋
    （端头 = 中心线两端；容差 tol）。
R4  异形箍（取不到 2 竖边 + 2 横边，退回点集外包）标 `needs_manual`，不计 FAIL 但须人工复核。
R5  信息项：每根箍包住几根纵筋、每根纵筋被哪几条箍包住、各角偏差（便于定性）。

退出码 1 = 有 FAIL = 阻塞：不得进入检查视图 / 验收 / 交付；修后重跑至 PASS。

用法
----
    python check_rebar_enclosure.py 522391 522393 ...        # 直连 RevitCortex TCP 8081 逐宿主回读
    python check_rebar_enclosure.py --json spec.json          # 离线：
        {host: {"bars":[[x,y],...],
                "ties":[{"name":"t1","xmin":-264,"xmax":264,"ymin":-264,"ymax":264,"r":6}]}}
        兼容旧格式 {"name":"t1","a":264,"b":264}（按纵筋质心对称展开为 bbox）
    可选 --tol 2.0 --insideTol 0.5 --barR 11 --out out.json --minEdge 30

怎么取几何
----------
· 纵筋：get_rebar_geometry 的 3 曲线里「竖段直线」的 x,y；直径取 get_rebar_element_data 的 barDiameterMm。
· 箍筋：get_rebar_geometry 全部曲线；外包矩形取「轴对齐且长度 ≥ minEdge 的直线段」的极值坐标
  （135° 钩尾是斜线段，天然被排除，不会把外包撑大）；若找不到 2 条竖边 + 2 条横边
  → 退回「全部曲线点集外包」并标 method=points / needs_manual。
· 纵筋 / 箍筋的区分：曲线数 == 3 → 纵筋（直线+弧+直线）；曲线数 ≥ 4 → 箍筋。
"""
import sys, os, json, argparse
sys.stderr.write("[NOTE] check_rebar_enclosure.py 已拆分，请改用 gate_column / gate_beam / gate_wall / gate_slab / gate_foundation / gate_stair（本文件仅柱类兼容）\n")

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

BAR_R_DEFAULT = 11.0
TIE_R_DEFAULT = 6.0


# ---------------- 纯判据（可被别的脚本 import） ----------------
def tie_bbox_from_curves(curves, min_len=30.0, axis_tol=0.5):
    """返回 (xmin,xmax,ymin,ymax,method)。优先用轴对齐长直边，退回点集外包。"""
    xs, ys = [], []
    for c in curves:
        if c.get("type") != "line":
            continue
        s, e = c.get("start"), c.get("end")
        if not s or not e:
            continue
        dx = abs(e["x"] - s["x"]); dy = abs(e["y"] - s["y"])
        L = max(dx, dy)
        if L < min_len:
            continue
        if dx <= axis_tol and dy > axis_tol:      # 竖边
            xs.append((s["x"] + e["x"]) / 2.0)
        elif dy <= axis_tol and dx > axis_tol:    # 横边
            ys.append((s["y"] + e["y"]) / 2.0)
    if len(xs) >= 2 and len(ys) >= 2:
        return min(xs), max(xs), min(ys), max(ys), "edges"
    pts = [(c[k]["x"], c[k]["y"]) for c in curves for k in ("start", "mid", "end") if c.get(k)]
    if not pts:
        return None
    return (min(p[0] for p in pts), max(p[0] for p in pts),
            min(p[1] for p in pts), max(p[1] for p in pts), "points")


def _norm_ties(bars, ties):
    """统一成 [{name,xmin,xmax,ymin,ymax,r,method}]；兼容旧 {name,a,b}（按纵筋质心对称）。"""
    cx = sum(b[0] for b in bars) / len(bars) if bars else 0.0
    cy = sum(b[1] for b in bars) / len(bars) if bars else 0.0
    out = []
    for t in ties:
        if "xmin" in t:
            out.append({"name": t.get("name", "tie"), "xmin": t["xmin"], "xmax": t["xmax"],
                        "ymin": t["ymin"], "ymax": t["ymax"], "r": t.get("r", TIE_R_DEFAULT),
                        "method": t.get("method", "edges")})
        else:   # 旧格式 a/b（半宽半高）
            a, b = t["a"], t["b"]
            out.append({"name": t.get("name", "tie"), "xmin": cx - a, "xmax": cx + a,
                        "ymin": cy - b, "ymax": cy + b, "r": t.get("r", TIE_R_DEFAULT),
                        "method": "edges"})
    return out


def judge(bars, ties, bar_r=None, tol=2.0, inside_tol=0.5, min_edge=30.0):
    """bars: [[x,y],...] 绝对坐标；ties: 见 _norm_ties。返回 dict，ok=False 即 FAIL。"""
    rb = BAR_R_DEFAULT if bar_r is None else bar_r
    ties = _norm_ties(bars, ties)
    res = {"ok": True, "uncovered": [], "empty_corners": [], "loose_tie_ends": [],
           "needs_manual": [], "ties": [], "per_bar": []}

    # R1 每根纵筋必须被至少一条箍圈住
    for i, (bx, by) in enumerate(bars):
        ins = []
        for t in ties:
            r = t["r"]
            if (bx - rb >= t["xmin"] + r - inside_tol) and (bx + rb <= t["xmax"] - r + inside_tol) \
               and (by - rb >= t["ymin"] + r - inside_tol) and (by + rb <= t["ymax"] - r + inside_tol):
                ins.append(t["name"])
        if not ins:
            res["uncovered"].append({"i": i, "xy": [round(bx, 2), round(by, 2)]})
        res["per_bar"].append({"i": i, "xy": [round(bx, 2), round(by, 2)], "in": ins})

    # R2 / R3 / R4 逐箍分类判定
    for t in ties:
        r = t["r"]; s = r + rb
        w = t["xmax"] - t["xmin"]; h = t["ymax"] - t["ymin"]
        cnt = sum(1 for p in res["per_bar"] if t["name"] in p["in"])
        rec = {"name": t["name"], "bbox": [round(t["xmin"], 1), round(t["xmax"], 1),
                                           round(t["ymin"], 1), round(t["ymax"], 1)],
               "r": r, "method": t.get("method", "edges"), "n_bars": cnt, "kind": "rect"}

        if min(w, h) < min_edge:            # R3 拉筋 / 单支箍：一维退化
            rec["kind"] = "linear"
            ends = []
            if w >= h:      # 水平拉筋，两端 (xmin, cy) (xmax, cy)
                cy = (t["ymin"] + t["ymax"]) / 2.0
                pts = [(t["xmin"], cy), (t["xmax"], cy)]
            else:           # 竖向拉筋，两端 (cx, ymin) (cx, ymax)
                cx = (t["xmin"] + t["xmax"]) / 2.0
                pts = [(cx, t["ymin"]), (cx, t["ymax"])]
            for (ex, ey) in pts:
                best = None
                for bx, by in bars:
                    d = ((bx - ex) ** 2 + (by - ey) ** 2) ** 0.5
                    if best is None or d < best[0]:
                        best = (d, bx, by)
                okk = (best is not None) and (best[0] <= tol + s)
                ends.append({"end": [round(ex, 1), round(ey, 1)],
                             "bar": ([round(best[1], 2), round(best[2], 2)] if best else None),
                             "dev": (round(best[0], 2) if best else None), "ok": okk})
                if not okk:
                    res["loose_tie_ends"].append({"tie": t["name"], "end": [round(ex, 1), round(ey, 1)],
                                                  "dev": (round(best[0], 2) if best else None)})
            rec["ends"] = ends
            rec["n_ok_corners"] = sum(1 for e in ends if e["ok"])
            rec["corners"] = []
            res["ties"].append(rec)
            continue

        if t.get("method") == "points":      # R4 异形箍：不判 FAIL，标人工复核
            rec["kind"] = "irregular"
            rec["corners"] = []
            rec["n_ok_corners"] = None
            res["needs_manual"].append({"tie": t["name"], "bbox": rec["bbox"],
                                        "why": "取不到 2 竖边+2 横边（异形箍/斜放），角部判据不适用"})
            res["ties"].append(rec)
            continue

        # R2 矩形封闭箍：4 个转角各须有 1 根纵筋
        corners = []
        for sx, xe in ((1, t["xmax"]), (-1, t["xmin"])):
            for sy, ye in ((1, t["ymax"]), (-1, t["ymin"])):
                ex, ey = xe - sx * s, ye - sy * s
                best = None
                for bx, by in bars:
                    d = max(abs(bx - ex), abs(by - ey))
                    if best is None or d < best[0]:
                        best = (d, bx, by)
                okk = (best is not None) and (best[0] <= tol)
                corners.append({"corner": [round(xe, 2), round(ye, 2)],
                                "expect": [round(ex, 2), round(ey, 2)],
                                "bar": ([round(best[1], 2), round(best[2], 2)] if best else None),
                                "dev": (round(best[0], 2) if best else None), "ok": okk})
                if not okk:
                    res["empty_corners"].append({"tie": t["name"], "corner": [round(xe, 2), round(ye, 2)],
                                                 "expect": [round(ex, 2), round(ey, 2)],
                                                 "dev": (round(best[0], 2) if best else None)})
        rec["corners"] = corners
        rec["n_ok_corners"] = sum(1 for c in corners if c["ok"])
        res["ties"].append(rec)

    if res["uncovered"] or res["empty_corners"] or res["loose_tie_ends"]:
        res["ok"] = False
    return res


# ---------------- TCP 驱动 ----------------
def _unwrap(r):
    res = r.get("result") if isinstance(r, dict) else None
    if isinstance(res, dict) and "content" in res:
        txt = "\n".join(c.get("text", "") for c in res["content"] if c.get("type") == "text")
        try:
            res = json.loads(txt)
        except Exception:
            res = {}
    return res or {}


def _geom(rebar_id):
    from rc_call import call
    return _unwrap(call("get_rebar_geometry", {"rebarId": rebar_id}, timeout=120)).get("curves", []) or []


def _edata(rebar_id):
    from rc_call import call
    return _unwrap(call("get_rebar_element_data", {"rebarId": rebar_id}, timeout=120))


def _host_rebars(host_id):
    from rc_call import call
    return _unwrap(call("get_rebar_host_data", {"hostId": host_id}, timeout=180)).get("rebarIds", []) or []


def read_host(host_id, min_edge=30.0, verbose=True):
    """回读宿主全部钢筋 → (bars[[x,y]], ties[dict], meta)"""
    ids = _host_rebars(host_id)
    bars, ties = [], []
    rb_used = set(); rt_used = set()
    for rid in ids:
        cs = _geom(rid)
        if not cs:
            continue
        if len(cs) == 3:
            ed = _edata(rid)
            diam = float(ed.get("barDiameterMm") or 0.0)
            seg = max((c for c in cs if c.get("type") == "line"),
                      key=lambda c: abs(c["end"]["z"] - c["start"]["z"]))
            bars.append([seg["start"]["x"], seg["start"]["y"]])
            if diam > 0:
                rb_used.add(diam / 2.0)
        else:
            ed = _edata(rid)
            diam = float(ed.get("barDiameterMm") or 0.0)
            bb = tie_bbox_from_curves(cs, min_len=min_edge)
            if not bb:
                continue
            ties.append({"name": "tie%d" % rid, "xmin": bb[0], "xmax": bb[1],
                         "ymin": bb[2], "ymax": bb[3],
                         "r": (diam / 2.0 if diam > 0 else TIE_R_DEFAULT), "method": bb[4]})
            if diam > 0:
                rt_used.add(diam / 2.0)
    if verbose:
        print("   host %s: bars=%d ties=%d  barR=%s tieR=%s" %
              (host_id, len(bars), len(ties), sorted(rb_used) or "-", sorted(rt_used) or "-"))
    meta = {"barR": (sorted(rb_used)[0] if len(rb_used) == 1 else None),
            "tieR": (sorted(rt_used)[0] if len(rt_used) == 1 else None)}
    return bars, ties, meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("hosts", nargs="*", type=int)
    ap.add_argument("--json", help="离线 spec: {host:{bars:[[x,y]..],ties:[{name,xmin,xmax,ymin,ymax,r}]}}")
    ap.add_argument("--barR", type=float, default=None, help="纵筋半径（缺省取回读直径；离线缺省 11）")
    ap.add_argument("--tol", type=float, default=2.0, help="角部对位容差 mm")
    ap.add_argument("--insideTol", type=float, default=0.5, help="R1 内侧判定容差 mm")
    ap.add_argument("--minEdge", type=float, default=30.0, help="判定为箍筋长边的最小直线段长度 mm")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    report = {}
    allok = True

    def emit(tag, key, r, nbars, nties):
        print(("[PASS] " if r["ok"] else "[FAIL] ") + str(key) +
              "  bars=%d ties=%d uncovered=%d empty_corners=%d loose_ends=%d manual=%d" %
              (nbars, nties, len(r["uncovered"]), len(r["empty_corners"]),
               len(r["loose_tie_ends"]), len(r["needs_manual"])))
        for t in r["ties"]:
            k = t["kind"]
            if k == "linear":
                print("      %-12s 拉筋 bbox=%s  两端 %d/2 有纵筋" % (t["name"], t["bbox"], t["n_ok_corners"]))
            elif k == "irregular":
                print("      %-12s 异形箍 bbox=%s  需人工复核" % (t["name"], t["bbox"]))
            else:
                print("      %-12s 矩形箍 bbox=%s r=%s 包住 %d 根  角 4 中 %d 个有纵筋" %
                      (t["name"], t["bbox"], t["r"], t["n_bars"], t["n_ok_corners"]))
        for u in r["uncovered"]:
            print("      !! 未被任何箍圈住 纵筋#%d %s" % (u["i"], u["xy"]))
        for e in r["empty_corners"]:
            print("      !! 空角 %s 角%s 期望纵筋在 %s（最近偏差 %s）" %
                  (e["tie"], e["corner"], e["expect"], e["dev"]))
        for e in r["loose_tie_ends"]:
            print("      !! 拉筋端头悬空 %s 端%s（最近纵筋偏差 %s）" % (e["tie"], e["end"], e["dev"]))
        for e in r["needs_manual"]:
            print("      ?? 需人工复核 %s bbox=%s ：%s" % (e["tie"], e["bbox"], e["why"]))

    if a.json:
        spec = json.load(open(a.json, encoding="utf-8"))
        for hk, v in spec.items():
            r = judge(v["bars"], v["ties"], a.barR, a.tol, a.insideTol, a.minEdge)
            report[hk] = r
            allok = allok and r["ok"]
            emit("json", hk, r, len(v["bars"]), len(v["ties"]))
    else:
        for h in a.hosts:
            bars, ties, meta = read_host(h, a.minEdge)
            r = judge(bars, ties, a.barR if a.barR is not None else meta["barR"],
                      a.tol, a.insideTol, a.minEdge)
            r["meta"] = meta
            report[str(h)] = r
            allok = allok and r["ok"]
            emit("host", h, r, len(bars), len(ties))
    if a.out:
        json.dump(report, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("ENCLOSURE GATE:", "PASS" if allok else "FAIL")
    sys.exit(0 if allok else 1)


if __name__ == "__main__":
    main()
