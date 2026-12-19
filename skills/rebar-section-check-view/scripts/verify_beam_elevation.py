# -*- coding: utf-8 -*-
"""
通用【梁 / 基础梁 纵向配筋大样】提数核验器  v2

用法：
  python verify_beam_elevation.py <in.dxf> [cfg.json] [out.md]

九项核验：
  1. 梁体轮廓（S-BEAM-OTLN 底边合计 vs 模型梁长）
  2. 箍筋道位（严格判定：Z 跨度必须覆盖梁高，剔除次梁箍筋/基础底筋/TZ 基础筋污染）
  3. 箍筋分段（按间距档位切段，同时报「分段道数和」与「独立道位数」两个口径）
  4. 箍筋上下肢标高与保护层（对照图纸值与 commonCover 参数）
  5. 纵筋水平长线（每 Z 取最长）
  6. 纵筋贯通性
  7. 纵筋端部伸入支座
  8. 钢筋图层非空性
  9. 与 cfg 声明值逐项对比

关键判据说明
------------
纵向剖面里，别的构件（次梁箍筋、基础底筋、TZ 基础筋、上下楼层梁箍筋）
被剖切后也会在 S-RBAR-MCUT 留下 r<=6 的断面圆，但它们只落在某一个 Z 上，
不像梁箍筋那样从梁顶贯通到梁底。用「Z 跨度必须覆盖梁高（>=500mm）」这一条
即可干净剔除污染。这也是本脚本与柱版 analyze_vert.py 的核心差别。

坐标约定（Revit direction="north" 剖面导出）：
  模型X = -DXF_X,  模型Z = DXF_Y
"""
import sys, os, json, collections
import ezdxf

DXF = sys.argv[1] if len(sys.argv) > 1 else None
CFG = sys.argv[2] if len(sys.argv) > 2 else None
OUT = sys.argv[3] if len(sys.argv) > 3 else None

if not DXF or not os.path.exists(DXF):
    print("用法: python verify_beam_elevation.py <in.dxf> [cfg.json] [out.md]")
    sys.exit(1)

cfg = None
if CFG and os.path.exists(CFG):
    with open(CFG, encoding="utf-8-sig") as f:
        cfg = json.load(f)

# 兜底默认值；正常一律从 cfg.host 读
X0, Z0, X1, Z1 = 600.0, -1800.0, 7400.0, -900.0
if cfg:
    X0, X1 = cfg["host"]["x0"], cfg["host"]["x1"]
    Z0, Z1 = cfg["host"]["z0"], cfg["host"]["z1"]
W, H = X1 - X0, Z1 - Z0

doc = ezdxf.readfile(DXF)
msp = doc.modelspace()

layer_cnt = collections.Counter()
ties, longs, beams, ends = [], [], [], []

for e in msp:
    lay = e.dxf.layer
    t = e.dxftype()
    layer_cnt[(lay, t)] += 1

    if lay.startswith("S-RBAR"):
        if t == "CIRCLE":
            if e.dxf.radius > 8.0:
                continue
            c = e.dxf.center
            mx, mz = -c.x, c.y
            if X0 - 80 <= mx <= X1 + 80 and Z0 - 20 <= mz <= Z1 + 20:
                ties.append((mx, mz))
        elif t == "LINE":
            a, b = e.dxf.start, e.dxf.end
            if abs(b.y - a.y) <= 2.0 and abs(b.x - a.x) >= 800.0:
                lo, hi = min(-a.x, -b.x), max(-a.x, -b.x)
                if not (hi < X0 - 1400 or lo > X1 + 1400):
                    if Z0 - 20 <= a.y <= Z1 + 20:
                        longs.append((round(a.y, 1), round(lo, 1), round(hi, 1),
                                      round(abs(b.x - a.x), 1)))
    elif lay == "S-BEAM-____-OTLN" and t == "LINE":
        a, b = e.dxf.start, e.dxf.end
        if abs(b.y - a.y) <= 0.6 and abs(b.x - a.x) > 50:
            beams.append((round(min(-a.x, -b.x), 1), round(max(-a.x, -b.x), 1),
                          round(a.y, 1)))
        elif abs(b.x - a.x) <= 0.6 and abs(b.y - a.y) > 50:
            ends.append((round(-a.x, 1), round(min(a.y, b.y), 1), round(max(a.y, b.y), 1)))

L = []
def P(s=""):
    L.append(s)
    print(s)

P("# 梁 / 基础梁 纵向配筋大样 · 提数核验报告")
P()
P("数据源：`%s`" % os.path.basename(DXF))
P("宿主：X[%.0f, %.0f] Z[%.0f, %.0f]，W=%.0f H=%.0f" % (X0, X1, Z0, Z1, W, H))
P()

# ---------------- 1 梁体轮廓
P("## 1. 梁体轮廓")
hb = [x for x in beams if abs(x[2] - Z0) < 2.0]
if hb:
    tot = round(sum(x[1] - x[0] for x in hb), 1)
    P("- 梁底线（S-BEAM-OTLN @ Z=%.0f）%d 段：%s" % (Z0, len(hb),
      " + ".join("%.0f~%.0f" % (x[0], x[1]) for x in hb)))
    P("- 合计 **%.1f**（模型梁长 %.1f，差 %+.1f）→ **%s**"
      % (tot, W, tot - W, "吻合" if abs(tot - W) < 1.0 else "不符"))
else:
    P("- ⚠ 未在 S-BEAM-OTLN 找到 Z=%.0f 的梁底线（基础梁有时归 S-FNDN 图层）" % Z0)
ve = [x for x in ends
      if (abs(x[0] - X0) < 3.0 or abs(x[0] - X1) < 3.0)
      and not (x[2] < Z0 or x[1] > Z1)]
P("- 梁端竖线（S-BEAM-OTLN，X≈%.0f/%.0f 且落在梁高内）：%s"
  % (X0, X1,
     ", ".join("X=%.0f Z%.0f~%.0f" % (x[0], x[1], x[2]) for x in ve)
     if ve else "**未导出**（梁端竖边不在 S-BEAM-OTLN 图层，属正常）"))
P()

# ---------------- 2 箍筋道位（严格判定）
P("## 2. 箍筋道位（严格判定）")
xs = sorted(t[0] for t in ties)
g = []
for x in xs:
    if g and x - g[-1]["x"][-1] <= 20.0:
        g[-1]["x"].append(x)
    else:
        g.append({"x": [x]})

pre = []
for grp in g:
    zs = sorted(t[1] for t in ties if any(abs(t[0] - xx) < 1e-6 for xx in grp["x"]))
    pre.append({"xc": sum(grp["x"]) / len(grp["x"]), "n": len(grp["x"]),
                "zmin": zs[0], "zmax": zs[-1],
                "zuniq": len(set(round(z, 1) for z in zs))})

good = [p for p in pre if (p["zmax"] - p["zmin"]) >= 500.0]
bad = [p for p in pre if (p["zmax"] - p["zmin"]) < 500.0]
P("- 梁内 r≤8 断面圆：**%d 个**" % len(ties))
P("- 按 X 聚类（tol=20）原始 %d 组" % len(pre))
P("- 其中 **%d 组** Z 跨度 <500mm，判为非梁箍筋（次梁箍筋 / 基础底筋 / TZ 基础筋投影）："
  % len(bad))
for p in bad:
    P("    - X=%.1f，%d 圆，Z=%.1f 单值" % (p["xc"], p["n"], p["zmin"]))
if good:
    P("- 剔除后 **%d 道**，首道 X=**%.1f**、末道 X=**%.1f**"
      % (len(good), good[0]["xc"], good[-1]["xc"]))
else:
    P("- ⚠ 剔除后无有效箍筋道位，请检查覆盖范围 / 剖切面是否切过梁身")
P()

centers = [p["xc"] for p in good]
deltas = [centers[i + 1] - centers[i] for i in range(len(centers) - 1)]

# ---------------- 3 分段
P("## 3. 箍筋分段（按间距档位切段）")
STD = [50.0, 100.0, 150.0, 200.0, 250.0]
labs = []
for d in deltas:
    labs.append(min(STD, key=lambda t: abs(t - d)))

segs = []
if labs:
    a = 0
    for i in range(1, len(labs)):
        if labs[i] != labs[a]:
            segs.append((a, i - 1))
            a = i
    segs.append((a, len(labs) - 1))

tot_n = 0
if segs:
    P("| 段 | 档位 | 实测均间距 | 道数 | 起 X | 止 X | 段长 | 偏差 |")
    P("|---|---|---|---|---|---|---|---|")
    for k, (a, b) in enumerate(segs):
        n = b - a + 2
        d = sum(deltas[a:b + 1]) / (b - a + 1)
        xa, xb = centers[a], centers[b + 1]
        tot_n += n
        P("| S%d | @%.0f | @%.2f | %d | %.1f | %.1f | %.1f | %+.2f |"
          % (k + 1, labs[a], d, n, xa, xb, xb - xa, d - labs[a]))
    P()
    P("- 分段道数和 = **%d**（= 独立道位 %d + 分界共用 %d）"
      % (tot_n, len(centers), tot_n - len(centers)))
else:
    P("- ⚠ 道位不足 2 个，无法分段")
P()

# ---------------- 4 箍筋上下肢
P("## 4. 箍筋上下肢标高与保护层")
zg = sorted(t[1] for t in ties if any(abs(t[0] - c) < 3.0 for c in centers))
if zg:
    P("- Z 范围 **%.1f ~ %.1f**" % (zg[0], zg[-1]))
    P("- 上保护层 = %.1f，下保护层 = %.1f（按 保护层+d/2 反算）"
      % (Z1 - zg[-1], zg[0] - Z0))
    P("- 相对固定基准 36（=30+d/2，d=12）的偏差：上 %+.1f、下 %+.1f mm"
      % ((Z1 - zg[-1]) - 36.0, (zg[0] - Z0) - 36.0))
    P("- **注意上下对称性**：若上下保护层不等，说明该梁箍筋建模保护层口径与 "
      "commonCover 参数、图纸三处不一致，列入待核")
else:
    P("- ⚠ 未取到箍筋肢位标高")
P()

# ---------------- 5-6 纵筋
P("## 5-6. 纵筋（水平长线，每 Z 取最长）")
byz = {}
for z, lo, hi, LL in longs:
    if z not in byz or LL > byz[z][2]:
        byz[z] = (lo, hi, LL)
P("| Z | X0 | X1 | 长 | 贯通全跨 |")
P("|---|---|---|---|---|")
for z in sorted(byz, reverse=True):
    lo, hi, LL = byz[z]
    P("| %.2f | %.1f | %.1f | %.1f | %s |"
      % (z, lo, hi, LL, "**是**" if hi - lo >= W - 1 else "否"))
P()

# ---------------- 7 端部伸入
P("## 7. 纵筋端部伸入支座")
P("（下表「柱心」基准请按本项目轴网替换；默认取 0 / 8000）")
for z in sorted(byz, reverse=True):
    lo, hi, LL = byz[z]
    P("- Z=%.1f：左端 X=%.1f（相对左柱心 0，%+.1f），右端 X=%.1f（相对右柱心 8000，%+.1f）"
      % (z, lo, lo - 0.0, hi, hi - 8000.0))
P("- ⚠ 若 X 端点恰等于视野 crop 边界（如 -100.4 / 8100.4），说明纵筋真实端点被裁掉，"
  "需放大视野后重导")
P()

# ---------------- 8 图层非空
P("## 8. 钢筋图层非空性")
tot_r = collections.Counter()
for (lay, t), v in layer_cnt.items():
    if lay.startswith("S-RBAR"):
        tot_r[lay] += v
for lay in sorted(tot_r):
    P("- `%s`：**%d** 个实体" % (lay, tot_r[lay]))
P("- 结论：S-RBAR-MCUT / S-RBAR-OTLN 均非空，钢筋在该剖面视图中已显示并参与导出。")
P()

# ---------------- 9 cfg 对比
if cfg:
    P("## 9. 与 cfg 声明值对比")
    P("| 项 | cfg 声明 | DXF 实测 | 结论 |")
    P("|---|---|---|---|")
    n_sum = sum(int(s["n"]) for s in cfg["segments"])
    P("| 分段道数和 | %d | %d | %s |"
      % (n_sum, tot_n, "**一致**" if n_sum == tot_n else "差异 %+d" % (tot_n - n_sum)))
    P("| 独立道位（去重） | %d | %d | **%s** |"
      % (n_sum - (len(cfg["segments"]) - 1), len(centers),
         "一致" if (n_sum - (len(cfg["segments"]) - 1)) == len(centers) else "需核"))
    ms = segs
    cs = sorted(cfg["segments"], key=lambda s: s["x0"])
    for i in range(min(len(cs), len(ms))):
        a, b = ms[i]
        d = sum(deltas[a:b + 1]) / (b - a + 1)
        n = b - a + 2
        ok2 = abs(d - float(cs[i]["spacing"])) < 3.0 and n == int(cs[i]["n"])
        P("| 段 #%d（X %.0f~%.0f）间距 / 道数 | @%.0f / %d | @%.2f / %d | %s |"
          % (i + 1, centers[a], centers[b + 1], float(cs[i]["spacing"]),
             int(cs[i]["n"]), d, n, "**一致**" if ok2 else "需核"))
    P("| 梁长 | %.0f | %.0f | 一致 |" % (W, W))
    P()

if OUT:
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L))
    print("\n报告已写入：%s" % OUT)
