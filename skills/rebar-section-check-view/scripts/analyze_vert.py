# -*- coding: utf-8 -*-
"""analyze_vert.py — 纵向剖面 DXF 严格提数（核验用，不画图）

纵向剖面里混着三类"假钢筋"，必须靠坐标过滤：
  1) 穿透剖切面的别家纵筋（横向坐标超出宿主半宽）
  2) 被剖切面切断的梁箍筋（Z 落在宿主范围外）
  3) 宿主上下的其它构件（基础、楼板）

用法: python analyze_vert.py <dxf> [out.txt]
输出：宿主轮廓 / 箍筋肢位 / 逐道间距 / 分段汇总 / 纵筋竖线 / 锚固弯折
"""
import sys, io, math, collections
import ezdxf

inp = sys.argv[1]
out = sys.argv[2] if len(sys.argv) > 2 else inp + ".vt.txt"
buf = []
def P(s=""):
    buf.append(str(s))

doc = ezdxf.readfile(inp)
msp = doc.modelspace()

def bbox_of(key):
    xs, ys = [], []
    for e in msp:
        if key not in e.dxf.layer.upper() or e.dxftype() != "LINE":
            continue
        xs += [e.dxf.start.x, e.dxf.end.x]
        ys += [e.dxf.start.y, e.dxf.end.y]
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None

col = bbox_of("COLS")
if col is None:
    raise SystemExit("未找到宿主(COLS/BEAM)轮廓")
X0, Z0, X1, Z1 = col
W, H = X1 - X0, Z1 - Z0
CX, HALF = (X0 + X1) / 2.0, W / 2.0
P("宿主轮廓: W=%.2f H=%.2f  X[%.2f,%.2f] Z[%.2f,%.2f]  CX=%.2f"
  % (W, H, X0, X1, Z0, Z1, CX))

fnd = bbox_of("FNDN")
if fnd:
    P("基础轮廓: X[%.2f,%.2f] Z[%.2f,%.2f]" % (fnd[0], fnd[2], fnd[1], fnd[3]))

# ---- 箍筋断面圆 ----
circles = [(e.dxf.center.x, e.dxf.center.y, e.dxf.radius)
           for e in msp
           if e.dxftype() == "CIRCLE" and "RBAR" in e.dxf.layer.upper()]
rads = collections.Counter(round(c[2], 2) for c in circles)
P("\n钢筋圆半径分布: %s" % dict(rads))
r_tie = min(rads)

tie_all = [c for c in circles if abs(c[2] - r_tie) < 0.35]
tie = [c for c in tie_all if abs(c[0] - CX) <= HALF + 6]
P("箍筋断面圆（宿主宽内）: %d 个（全图 %d 个，剔除 %d 个假钢筋）"
  % (len(tie), len(tie_all), len(tie_all) - len(tie)))
P("箍筋肢位 X（相对柱心）: %s" % sorted(set(round(c[0] - CX, 1) for c in tie)))

zs = sorted(c[1] for c in tie)
tie_z = []
for z in zs:
    if tie_z and abs(z - tie_z[-1]) <= 6.5:
        tie_z[-1] = (tie_z[-1] + z) / 2.0
    else:
        tie_z.append(z)
P("箍筋道数（Z 聚类去重）: %d   首道 %.1f  末道 %.1f" % (len(tie_z), tie_z[0], tie_z[-1]))
P("  注意：一道 4×4 复合箍会切到 6~7 个断面圆，必须按 Z 聚类，不能一圆一道")

P("\n--- 逐道间距 ---")
for k in range(1, len(tie_z)):
    P("  %2d  Z=%9.2f  Δ=%7.2f" % (k, tie_z[k], tie_z[k] - tie_z[k - 1]))

def segs(zs, ta=3.0, tr=0.055):
    if len(zs) < 2:
        return []
    gaps = [zs[k + 1] - zs[k] for k in range(len(zs) - 1)]
    out, k = [], 0
    while k < len(gaps):
        g = gaps[k]; j = k
        while j + 1 < len(gaps) and abs(gaps[j + 1] - g) <= max(ta, g * tr):
            j += 1
        out.append((sum(gaps[k:j + 1]) / (j - k + 1), j - k + 2, zs[k], zs[j + 1]))
        k = j + 1
    return out

P("\n--- 箍筋分段 ---")
tot = 0
for sp, n, za, zb in segs(tie_z):
    P("  @%-7.2f  %2d 道  Z[%9.2f, %9.2f]  段长 %8.2f" % (sp, n, za, zb, zb - za))
    tot += n
P("  分段道数合计 %d（相邻段共用分界点会导致比独立道位 %d 多）" % (tot, len(tie_z)))

# ---- 纵筋竖线 ----
P("\n--- 纵筋竖线（|x-CX|<=半宽, L>=200）---")
vx = collections.defaultdict(list)
for e in msp:
    if e.dxftype() != "LINE" or "RBAR" not in e.dxf.layer.upper():
        continue
    x0, z0, x1, z1 = e.dxf.start.x, e.dxf.start.y, e.dxf.end.x, e.dxf.end.y
    if abs(x1 - x0) <= 2.0 and abs(x0 - CX) <= HALF + 8 and abs(z1 - z0) >= 200:
        vx[round(x0 - CX, 1)].append((min(z0, z1), max(z0, z1)))
for x in sorted(vx):
    ss = vx[x]
    P("  X=%9.2f  n=%3d  总长=%9.2f  Z[%.2f,%.2f]"
      % (x, len(ss), sum(b - a for a, b in ss), min(a for a, b in ss), max(b for a, b in ss)))
P("  （成对出现且相距≈纵筋直径的，才是同一根纵筋的左右轮廓）")

# ---- 锚固弯折 ----
P("\n--- 非竖直段（两端 |x-CX| <= 半宽+350, L>=30），按长度降序 ---")
bends = []
for e in msp:
    if e.dxftype() != "LINE" or "RBAR" not in e.dxf.layer.upper():
        continue
    x0, z0, x1, z1 = e.dxf.start.x, e.dxf.start.y, e.dxf.end.x, e.dxf.end.y
    if abs(x1 - x0) <= 2.0:
        continue
    L = math.hypot(x1 - x0, z1 - z0)
    if L < 30 or max(abs(x0 - CX), abs(x1 - CX)) > HALF + 350:
        continue
    bends.append((L, abs(x1 - x0), x0, z0, x1, z1))
bends.sort(key=lambda t: -t[0])
for L, proj, x0, z0, x1, z1 in bends[:40]:
    P("  L=%8.2f 水平投影=%8.2f  (%.1f,%.1f)->(%.1f,%.1f)" % (L, proj, x0, z0, x1, z1))
P("  （共 %d 条）" % len(bends))
P("  （水平投影 ≈ 10d~15d 的那几条才是锚固弯折；长度＞宿主宽的跨视图长线是别家钢筋，不是弯折）")

with io.open(out, "w", encoding="utf-8") as f:
    f.write("\n".join(buf))
print("\n".join(buf))
print("\n>>> %s" % out)
