# -*- coding: utf-8 -*-
"""
render_rebar_elevation.py  —  柱/梁/基础梁 纵向配筋大样渲染器（通用）

输入：Revit 导出的纵向剖面（Section）DXF，坐标系 (模型X 或 模型Y, 模型Z)
输出：加密区标注 + 箍筋分段表 + 纵筋锚固标注 的纵向配筋大样 PNG

核心设计（对应 SKILL.md 第十三四节）：
  * 宿主轮廓只取「目标构件」图层（COLS/BEAM 优先；cfg.host.bbox 可显式指定，最稳）
  * 箍筋断面圆严格限定在宿主宽度内 —— 这是排除"穿透剖切面的别家钢筋"的关键
  * 箍筋按 Z 聚类成"道"，不是一圆一道（4×4 复合箍一道会有 7 个断面圆）
  * 分段表可由 cfg.segments 覆盖（图纸/台账口径），否则按实测自动聚类
  * 纵筋中心由 cfg.bars.centersX 显式给出（推荐，避免自动配对误判）

用法:
  python render_rebar_elevation.py <in.dxf> <out.png> --config cfg.json
         [--title 标题] [--sub 副标题] [--note 说明(可重复)] [--dpi 300] [--no-dims]
"""
import sys, os, io, json, math, collections
import ezdxf

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
from matplotlib.font_manager import FontProperties, fontManager

# ============================ 命令行 ============================
args = sys.argv[1:]
if len(args) < 2:
    print(__doc__); sys.exit(1)
IN_DXF, OUT_PNG = args[0], args[1]

opt = {"title": None, "sub": None, "notes": [], "dpi": 300, "dims": True, "cfg": {}}
i = 2
while i < len(args):
    a = args[i]
    if a == "--config":
        i += 1; opt["cfg"] = json.load(io.open(args[i], encoding="utf-8"))
    elif a == "--title":
        i += 1; opt["title"] = args[i]
    elif a == "--sub":
        i += 1; opt["sub"] = args[i]
    elif a == "--note":
        i += 1; opt["notes"].append(args[i])
    elif a == "--dpi":
        i += 1; opt["dpi"] = int(float(args[i]))
    elif a == "--no-dims":
        opt["dims"] = False
    i += 1
cfg = opt["cfg"]

def cget(path, default=None):
    cur = cfg
    for k in path.split("."):
        if not isinstance(cur, dict) or k not in cur:
            return default
        cur = cur[k]
    return cur

# ============================ 字体 ============================
def pick_font(bold=False):
    cands = ([r"C:\Windows\Fonts\msyhbd.ttc"] if bold else []) + [
        r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\simsun.ttc"]
    for p in cands:
        if os.path.exists(p):
            try:
                fontManager.addfont(p); return FontProperties(fname=p)
            except Exception:
                pass
    return FontProperties()

FPR, FPB = pick_font(False), pick_font(True)

# ============================ 读 DXF ============================
doc = ezdxf.readfile(IN_DXF)
msp = doc.modelspace()

def is_rbar(ln):
    u = ln.upper(); return ("RBAR" in u) or ("REBAR" in u) or ("钢筋" in ln)
def is_grid(ln):
    u = ln.upper(); return ("GRID" in u) or ("轴网" in ln)

lines_rbar, circles_rbar = [], []
for e in msp:
    ln = e.dxf.layer
    if is_grid(ln):
        continue
    if e.dxftype() == "LINE":
        if is_rbar(ln):
            lines_rbar.append((e.dxf.start.x, e.dxf.start.y, e.dxf.end.x, e.dxf.end.y))
    elif e.dxftype() == "CIRCLE" and is_rbar(ln):
        circles_rbar.append((e.dxf.center.x, e.dxf.center.y, e.dxf.radius))

# ---- 宿主轮廓：只取目标构件图层 ----
def layer_lines(pred):
    out = []
    for e in msp:
        if e.dxftype() != "LINE":
            continue
        ln = e.dxf.layer
        if is_grid(ln) or is_rbar(ln):
            continue
        if pred(ln.upper(), ln):
            out.append((e.dxf.start.x, e.dxf.start.y, e.dxf.end.x, e.dxf.end.y))
    return out

def bbox(recs):
    if not recs:
        return None
    xs = [v for r in recs for v in (r[0], r[2])]
    zs = [v for r in recs for v in (r[1], r[3])]
    return min(xs), min(zs), max(xs), max(zs)

host_kw = cget("host.keywords", ["COLS", "柱", "BEAM", "梁"])
bb = bbox(layer_lines(lambda u, l: any(k.upper() in u or k in l for k in host_kw)))
if bb is None:
    bb = bbox([(e.dxf.start.x, e.dxf.start.y, e.dxf.end.x, e.dxf.end.y)
               for e in msp if e.dxftype() == "LINE"
               and not is_grid(e.dxf.layer) and not is_rbar(e.dxf.layer)])

ov = cget("host.bbox")          # 最稳：直接给 [xmin, zmin, xmax, zmax]
X0, Z0, X1, Z1 = [float(v) for v in ov] if ov else bb
W, H = X1 - X0, Z1 - Z0
CX = (X0 + X1) / 2.0
HALF = W / 2.0

fnd_bb = bbox(layer_lines(lambda u, l: ("FNDN" in u) or ("基础" in l)))

# ============================ 箍筋道 ============================
rads = collections.Counter(round(c[2], 2) for c in circles_rbar)
if not rads:
    raise SystemExit("未找到钢筋断面圆")
r_tie = min(rads)                       # 最小半径档 = 箍筋
TOLX = float(cget("tie.tolX", 6.0))
tie_circ = [c for c in circles_rbar
            if abs(c[2] - r_tie) < 0.35 and abs(c[0] - CX) <= HALF + TOLX]
if not tie_circ:
    raise SystemExit("宿主宽度范围内无箍筋断面圆")

tie_span = max(abs(c[0] - CX) for c in tie_circ)     # 外箍半宽
tz = sorted(c[1] for c in tie_circ)
tie_z = []
for z in tz:
    if tie_z and abs(z - tie_z[-1]) <= float(cget("tie.tolZ", 6.5)):
        tie_z[-1] = (tie_z[-1] + z) / 2.0
    else:
        tie_z.append(z)
print("箍筋断面圆 %d 个，肢位 X=%s"
      % (len(tie_circ), sorted(set(round(c[0] - CX, 1) for c in tie_circ))))

def segments_of(zs, tol_abs=3.0, tol_rel=0.055):
    if len(zs) < 2:
        return []
    gaps = [zs[k + 1] - zs[k] for k in range(len(zs) - 1)]
    out, k = [], 0
    while k < len(gaps):
        g = gaps[k]; j = k
        while j + 1 < len(gaps) and abs(gaps[j + 1] - g) <= max(tol_abs, g * tol_rel):
            j += 1
        out.append(dict(name=chr(ord("A") + len(out)),
                        spacing=sum(gaps[k:j + 1]) / (j - k + 1),
                        count=j - k + 2, z0=zs[k], z1=zs[j + 1], note=""))
        k = j + 1
    return out

auto_segs = segments_of(tie_z)

# ============================ 纵筋 ============================
d_bar = float(cget("bars.d", (max(rads) * 2.0) if len(rads) > 1 else 24.0))

def detect_pairs(recs, cx, half, db, min_cov=0.40, min_n=3):
    """同一根纵筋在纵向剖面里是左右两条竖直轮廓线，相距 ≈ d_bar"""
    vv = [(r[0], min(r[1], r[3]), max(r[1], r[3]))
          for r in recs if abs(r[2] - r[0]) <= 2.0 and abs(r[0] - cx) <= half + 8]
    byx = collections.defaultdict(list)
    for x, z0, z1 in vv:
        byx[round(x, 2)].append((z0, z1))
    cand = {}
    for x, s in byx.items():
        if len(s) < min_n:
            continue
        span = max(b[1] for b in s) - min(b[0] for b in s)
        if span <= 1:
            continue
        if sum(b[1] - b[0] for b in s) / span >= min_cov:
            cand[x] = (min(b[0] for b in s), max(b[1] for b in s))
    xs, out, used = sorted(cand), [], set()
    for a in xs:
        if a in used:
            continue
        for b in xs:
            if b <= a or b in used:
                continue
            if abs((b - a) - db) <= max(3.0, db * 0.25):
                used.add(a); used.add(b)
                out.append(dict(x=(a + b) / 2.0, x0=a, x1=b,
                                z0=min(cand[a][0], cand[b][0]),
                                z1=max(cand[a][1], cand[b][1])))
                break
    return sorted(out, key=lambda t: t["x"])

expl = cget("bars.centersX")
if expl:
    auto = {round(b["x"], 1): b for b in detect_pairs(lines_rbar, CX, HALF, d_bar)}
    bars = []
    for x in expl:
        x = float(x)
        a = auto.get(round(x, 1))
        bars.append(dict(x=x, x0=x - d_bar / 2.0, x1=x + d_bar / 2.0,
                         z0=(a["z0"] if a else None), z1=(a["z1"] if a else None)))
else:
    bars = detect_pairs(lines_rbar, CX, HALF, d_bar)

if cget("bars.zBot") is not None:
    for b in bars: b["z0"] = float(cget("bars.zBot"))
if cget("bars.zTop") is not None:
    for b in bars: b["z1"] = float(cget("bars.zTop"))

# ============================ 版式 ============================
XDIM1 = X0 - 270.0        # 分段间距链（贴柱）
XDIM2 = X0 - 1180.0       # 总高尺寸
XLVL = X0 - 1620.0        # 标高（最外）
XZONE = X1 + 60.0         # 加密区括号（柱右侧）

PADX = float(cget("padX", 620.0)); PADZ = float(cget("padZ", 620.0))
xs_all = [X0, X1] + [b["x0"] for b in bars] + [b["x1"] for b in bars]
zs_all = [Z0, Z1] + [b["z0"] for b in bars if b["z0"] is not None] \
                   + [b["z1"] for b in bars if b["z1"] is not None]
if fnd_bb:
    xs_all += [fnd_bb[0], fnd_bb[2]]; zs_all += [fnd_bb[1], fnd_bb[3]]
xmin = min(min(xs_all) - PADX, XLVL - 960.0)
xmax = max(max(max(xs_all) + PADX, XZONE + 1250.0), XZONE + 1250.0)
zmin = min(zs_all) - PADZ
zmax = max(zs_all) + PADZ

figW = float(cget("figW", 10.2)); figH = float(cget("figH", 13.4))
fig = plt.figure(figsize=(figW, figH), dpi=opt["dpi"])
fig.patch.set_facecolor("white")
ax = fig.add_axes([0.010, 0.016, 0.455, 0.958]); ax.set_aspect("equal", adjustable="box")
ax.axis("off"); ax.set_xlim(xmin, xmax); ax.set_ylim(zmin, zmax)
tx = fig.add_axes([0.478, 0.016, 0.514, 0.958]); tx.axis("off")
tx.set_xlim(0, 1); tx.set_ylim(0, 1)
fig.add_artist(Rectangle((0.005, 0.007), 0.990, 0.986, transform=fig.transFigure,
                         fill=False, edgecolor="#1b2631", linewidth=1.8))

# ============================ 绘图 ============================
C_E, C_F = "#233140", "#edf0f2"
C_TIE, C_BAR = "#a93226", "#1a5276"
C_DEN = "#fbe4e1"

if fnd_bb:
    ax.add_patch(Rectangle((fnd_bb[0], fnd_bb[1]), fnd_bb[2] - fnd_bb[0],
                           fnd_bb[3] - fnd_bb[1], facecolor="#dde1e4",
                           edgecolor=C_E, linewidth=1.3, zorder=1))
ax.add_patch(Rectangle((X0, Z0), W, H, facecolor=C_F, edgecolor=C_E,
                       linewidth=1.9, zorder=2))

zones = cget("zones", [])
for zn in zones:
    if zn.get("kind") == "dense":
        ax.add_patch(Rectangle((X0, zn["z0"]), W, zn["z1"] - zn["z0"],
                               facecolor=C_DEN, edgecolor="none", zorder=2.2))
ax.add_patch(Rectangle((X0, Z0), W, H, facecolor="none", edgecolor=C_E,
                       linewidth=1.9, zorder=3))

for z in tie_z:
    ax.plot([CX - tie_span, CX + tie_span], [z, z], color=C_TIE, linewidth=0.85,
            solid_capstyle="butt", zorder=4)

bot, top = cget("bars.bottom"), cget("bars.top")
for b in bars:
    x0, x1 = b["x0"], b["x1"]
    zb = b["z0"] if b["z0"] is not None else Z0
    zt = b["z1"] if b["z1"] is not None else Z1
    ax.add_patch(Rectangle((x0, zb), x1 - x0, zt - zb, facecolor=C_BAR,
                           edgecolor=C_BAR, linewidth=0.3, zorder=5))
    if bot:      # 柱脚：一律朝柱外
        so = (1.0 if (b["x"] - CX) >= 0 else -1.0) * bot.get("sign_out", 1)
        ax.plot([b["x"], b["x"] + so * bot["dx1"], b["x"] + so * bot["dx2"]],
                [zb, zb + bot["dz1"], zb + bot["dz2"]], color=C_BAR,
                linewidth=1.4, solid_capstyle="round", zorder=5)
    if top:      # 柱顶：一律朝柱内
        si = -1.0 if (b["x"] - CX) >= 0 else 1.0
        ax.plot([b["x"], b["x"] + si * abs(top["dx1"]), b["x"] + si * abs(top["dx2"])],
                [zt, zt + top["dz1"], zt + top["dz2"]], color=C_BAR,
                linewidth=1.4, solid_capstyle="round", zorder=5)

for lv in cget("levels", []):
    z, t = lv["z"], lv["txt"]
    ax.plot([XLVL + 55, X1 + 15], [z, z], linestyle=(0, (7, 4)),
            color="#7f8c8d", linewidth=0.8, zorder=3.6)
    ax.text(XLVL, z, t, fontsize=7.3, va="center", ha="right",
            color="#2c3e50", fontproperties=FPR, zorder=8)
    ax.plot([XLVL + 55, XLVL + 55], [z - 40, z + 40], color="#7f8c8d",
            linewidth=1.0, zorder=3.6)
    ax.plot([XLVL, XLVL + 55], [z, z], color="#7f8c8d", linewidth=0.8, zorder=3.6)

for zn in zones:
    z0, z1 = zn["z0"], zn["z1"]
    col = C_TIE if zn.get("kind") == "dense" else "#5d6d7e"
    ax.annotate("", xy=(XZONE, z0), xytext=(XZONE, z1),
                arrowprops=dict(arrowstyle="|-|,widthA=0.32,widthB=0.32",
                                color=col, lw=1.05), zorder=7)
    ax.plot([X1 + 8, XZONE], [z0, z0], color=col, linewidth=0.6, zorder=6.5)
    ax.plot([X1 + 8, XZONE], [z1, z1], color=col, linewidth=0.6, zorder=6.5)
    lbl = zn.get("label", "")
    if zn.get("sub"):
        lbl += "\n" + zn["sub"]
    ax.text(XZONE + 50, (z0 + z1) / 2.0, lbl, fontsize=7.5, va="center", ha="left",
            color=col, fontproperties=FPR, zorder=8, linespacing=1.5)

if opt["dims"]:
    def vdim(x, za, zb, txt, fs=7.2):
        ax.annotate("", xy=(x, za), xytext=(x, zb),
                    arrowprops=dict(arrowstyle="<|-|>,widthA=0.26,widthB=0.26",
                                    color="#34495e", lw=0.8, shrinkA=0, shrinkB=0), zorder=7)
        ax.text(x - 52, (za + zb) / 2.0, txt, fontsize=fs, va="center", ha="right",
                color="#1b2631", fontproperties=FPR, zorder=8)
    for sg in (cget("segments") or auto_segs):
        vdim(XDIM1, sg["z0"], sg["z1"], "@%.0f  %d道" % (sg["spacing"], sg["count"]))
    vdim(XDIM2, Z0, Z1, "柱高 %.0f" % H)

# ============================ 右侧文字 ============================
y = 0.985
def put(s, size=8.8, dy=0.0288, color="#111111", bold=False):
    global y
    tx.text(0, y, s, fontsize=size, va="top", ha="left", color=color,
            fontproperties=(FPB if bold else FPR), linespacing=1.55)
    y -= dy

put(opt["title"] or cget("title", "纵向配筋大样"), 14.6, 0.040, bold=True)
if opt["sub"] or cget("sub"):
    put(opt["sub"] or cget("sub"), 9.0, 0.036, color="#3d566e")
y -= 0.005

segs = cget("segments") or auto_segs
put("【箍筋分段】", 10.8, 0.031, color="#8e2f22", bold=True)
put("段    间距    道数     起标高      止标高     段长    说明", 7.6, 0.0255, color="#566573")
for sg in segs:
    put("%-3s  @%-5.0f %4d  %9.1f  %9.1f  %7.1f   %s"
        % (sg.get("name", ""), sg["spacing"], sg["count"], sg["z0"], sg["z1"],
           sg["z1"] - sg["z0"], sg.get("note", "")), size=8.0, dy=0.0248)
tot = sum(sg["count"] for sg in segs)
put("合计 %d 道，箍筋布置范围 %.0f ~ %.0f（%.0f mm）"
    % (tot, segs[0]["z0"], segs[-1]["z1"], segs[-1]["z1"] - segs[0]["z0"]),
    8.6, 0.029, bold=True)
put("实测独立道位 %d 个（相邻段共用点已合并）" % len(tie_z), 7.9, 0.0265, color="#566573")
y -= 0.005

if bars:
    put("【纵筋】", 10.8, 0.031, color=C_BAR, bold=True)
    span = max([(b["z1"] - b["z0"]) for b in bars
                if b["z0"] is not None and b["z1"] is not None] or [0])
    put("D%.0f × %d 根（每边 4 根均匀）   柱身竖直段 %.0f mm"
        % (d_bar, int(cget("bars.total", len(bars) * 3)), span), size=8.5, dy=0.0262)
    if bot:
        put("柱脚：竖直段 %.0f → 90° 弯 → 水平 %.0f（%s），锚入基础"
            % (bot.get("lenLabel", 0), bot.get("horiz", 0), bot.get("dl", "")),
            size=8.1, dy=0.0252)
    if top:
        put("柱顶：竖直段至 %.0f → 弯折，水平投影 %.0f（%s）"
            % (bars[0]["z1"] if bars[0]["z1"] else 0, top.get("horiz", 0), top.get("dl", "")),
            size=8.1, dy=0.0252)
    y -= 0.005

if cget("rule"):
    put("【加密区划分依据  22G101-1】", 10.8, 0.031, color="#1e6a4b", bold=True)
    for s in cget("rule"):
        put(s, size=7.9, dy=0.0242)
    y -= 0.005

notes = opt["notes"] or cget("notes", [])
if notes:
    put("【说明】", 10.8, 0.031, color="#333333", bold=True)
    for s in notes:
        for ln in str(s).split("\n"):
            put(ln, size=7.8, dy=0.0240, color="#333333")

put("【图例】", 9.2, 0.028, color="#333333", bold=True)
lx = 0.012
tx.plot([lx, lx + 0.050], [y + 0.004, y + 0.004], color=C_TIE, linewidth=1.6,
        transform=tx.transAxes, clip_on=False)
tx.text(lx + 0.062, y + 0.004, "箍筋（每道一根，位置为实测值）", fontsize=7.6,
        va="center", color="#333333", fontproperties=FPR, transform=tx.transAxes)
tx.add_patch(Rectangle((lx + 0.019, y - 0.013), 0.011, 0.010, color=C_BAR,
                       transform=tx.transAxes, clip_on=False))
tx.text(lx + 0.062, y - 0.008, "纵筋 D%.0f（双线轮廓 + 上下锚固弯折）" % d_bar,
        fontsize=7.6, va="center", color="#333333", fontproperties=FPR,
        transform=tx.transAxes)
tx.add_patch(Rectangle((lx + 0.019, y - 0.030), 0.011, 0.010, facecolor=C_DEN,
                       edgecolor="#c8b9b7", transform=tx.transAxes, clip_on=False))
tx.text(lx + 0.062, y - 0.025, "加密区（@100）；白底为非加密区（@200）", fontsize=7.6,
        va="center", color="#333333", fontproperties=FPR, transform=tx.transAxes)

# ============================ 输出 ============================
os.makedirs(os.path.dirname(os.path.abspath(OUT_PNG)), exist_ok=True)
fig.savefig(OUT_PNG, dpi=opt["dpi"], facecolor="white")
print("宿主轮廓 W=%.1f H=%.1f  X[%.1f,%.1f] Z[%.1f,%.1f]  CX=%.1f"
      % (W, H, X0, X1, Z0, Z1, CX))
print("箍筋圆 %d（宿主宽内） r_tie=%.1f 外箍半宽=%.1f 独立道位=%d"
      % (len(tie_circ), r_tie, tie_span, len(tie_z)))
print("实测分段: " + " | ".join("@%.0f×%d[%.0f,%.0f]"
                              % (s["spacing"], s["count"], s["z0"], s["z1"]) for s in auto_segs))
print("纵筋 %d 根: %s" % (len(bars), [(round(b["x"], 1), b["z0"], b["z1"]) for b in bars]))
print("saved %s (%.0f x %.0f px)" % (OUT_PNG, figW * opt["dpi"], figH * opt["dpi"]))
