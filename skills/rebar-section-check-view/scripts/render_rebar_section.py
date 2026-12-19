# -*- coding: utf-8 -*-
"""
render_rebar_section.py —— 通用「梁/柱/基础梁 箍筋检查大样」渲染器

用途
----
把 Revit 导出的 DXF（平面视图或剖面视图）重建为一张干净的、带尺寸链与标注的
配筋大样 PNG。自动剥离轴网、梁纵筋穿越线等"假钢筋"。

为什么需要它
------------
RevitCortex MCP 没有可改 VG 类别可见性的工具，平面/剖面视图直接导出必然带着
轴网、轴线符号、梁线、文字。而 Revit 导出的 DXF 图层划分极其干净，按图层过滤
比任何视图内隐藏都彻底。

适用对象
--------
柱（水平剖面）、梁（横剖面/纵剖面）、基础梁、连梁、墙（水平/竖向剖面）——
任何"用剖切面切断构件、看箍筋与纵筋排布"的检查图。

用法
----
  python render_rebar_section.py <in.dxf> <out.png> [options]

选项
----
  --config cfg.json        标注配置（见下）
  --title  "标题"          图名（默认取 DXF 文件名）
  --sub    "副标题"
  --note   "说明"          可重复，追加说明行
  --scale  3.0             每毫米像素数（默认 3.0，约 300dpi）
  --tol    2.0             宿主轮廓判定容差 mm（默认 2.0）
  --no-dims                不画自动尺寸链
  --no-notes               不画自动统计说明

cfg.json 结构（全部可选）
------------------------
{
  "title":     "柱截面配筋大样  KZ1",
  "subtitle":  "1 轴 × A 轴   剖切标高 +2.600   比例 1:20",
  "notes":     ["纵筋 12D22（HRB500）", "箍筋 D12@100/200"],
  "callouts":  [{"tip":[264,264], "text":"外箍 D12@100/200", "y":340, "x":400}],
  "footer":    "※ 仅供工程量计算，非施工依据"
}

图层识别规则（通用，不依赖具体项目图层名）
------------------------------------------
  GRID / 轴网 : 丢弃
  RBAR / REBAR / 钢筋 : 钢筋
  其它        : 视为宿主（柱/梁）轮廓与填充，取其外包矩形作截面范围

钢筋分类（通用）
----------------
  CIRCLE          -> 被剖切面切断的纵筋断面
  LINE / ARC      -> 箍筋双线轮廓（含 135° 弯钩平直段）
  超出截面范围+tol -> 判定为穿越构件的其它构件纵筋（梁纵筋等），剔除
"""
import sys, os, json, math, argparse
import ezdxf
from PIL import Image, ImageDraw, ImageFont

# ================================================================ 参数
ap = argparse.ArgumentParser(add_help=True)
ap.add_argument("dxf")
ap.add_argument("out")
ap.add_argument("--config", default=None)
ap.add_argument("--title", default=None)
ap.add_argument("--sub", default=None)
ap.add_argument("--note", action="append", default=None)
ap.add_argument("--scale", type=float, default=3.0)
ap.add_argument("--tol", type=float, default=2.0)
ap.add_argument("--no-dims", action="store_true")
ap.add_argument("--no-notes", action="store_true")
A = ap.parse_args()

CFG = {}
if A.config and os.path.exists(A.config):
    with open(A.config, "r", encoding="utf-8") as f:
        CFG = json.load(f)

SS = A.scale
TOL = A.tol
BLACK = (0, 0, 0)

# ================================================================ 字体
def _pick(cands):
    for p in cands:
        if os.path.exists(p):
            return p
    return None


_FP_N = _pick(["C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf",
               "C:/Windows/Fonts/simsun.ttc"])
_FP_B = _pick(["C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/simhei.ttf",
               "C:/Windows/Fonts/simsun.ttc"])


def F(mm, bold=False):
    p = _FP_B if bold else _FP_N
    if not p:
        return ImageFont.load_default()
    return ImageFont.truetype(p, max(8, int(round(mm * SS))), index=0)


def measure(s, mm, bold=False):
    """返回文字宽度（mm）"""
    f = F(mm, bold)
    bb = f.getbbox(s)
    return (bb[2] - bb[0]) / SS


# ================================================================ 读 DXF
doc = ezdxf.readfile(A.dxf)
msp = doc.modelspace()

grid_ents, rebar_ents, host_ents = [], [], []
for e in msp:
    ln = e.dxf.layer.upper()
    if "GRID" in ln or "轴网" in ln:
        grid_ents.append(e)
    elif "RBAR" in ln or "REBAR" in ln or "钢筋" in ln:
        rebar_ents.append(e)
    else:
        host_ents.append(e)

print(f"图层分组: 轴网 {len(grid_ents)}  钢筋 {len(rebar_ents)}  宿主 {len(host_ents)}")


def ent_pts(e):
    t = e.dxftype()
    try:
        if t == "LINE":
            return [(e.dxf.start.x, e.dxf.start.y), (e.dxf.end.x, e.dxf.end.y)]
        if t in ("CIRCLE", "ARC"):
            c, r = e.dxf.center, e.dxf.radius
            return [(c.x - r, c.y - r), (c.x + r, c.y + r), (c.x, c.y)]
        if t == "LWPOLYLINE":
            return [(p[0], p[1]) for p in e.get_points("xy")]
        if t == "POLYLINE":
            return [(v.dxf.location.x, v.dxf.location.y) for v in e.vertices]
        if t == "HATCH":
            out = []
            for path in e.paths:
                for v in getattr(path, "vertices", []):
                    out.append((v[0], v[1]))
            return out
        if t == "INSERT":
            return [(e.dxf.insert.x, e.dxf.insert.y)]
    except Exception:
        return []
    return []


def bbox_of(ents):
    xs, ys = [], []
    for e in ents:
        for x, y in ent_pts(e):
            xs.append(x); ys.append(y)
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


hb = bbox_of(host_ents) or bbox_of(rebar_ents)
if not hb:
    print("ERROR: DXF 中找不到任何几何"); sys.exit(1)
HX0, HY0, HX1, HY1 = hb
W_MM, H_MM = HX1 - HX0, HY1 - HY0
print(f"宿主截面: {W_MM:.1f} × {H_MM:.1f} mm")

# ================================================================ 提取
def inside(x, y, pad=TOL):
    return HX0 - pad <= x <= HX1 + pad and HY0 - pad <= y <= HY1 + pad


host_lines, host_polys = [], []
for e in host_ents:
    t = e.dxftype()
    if t == "LINE":
        p0 = (e.dxf.start.x, e.dxf.start.y); p1 = (e.dxf.end.x, e.dxf.end.y)
        if inside(*p0) and inside(*p1):
            host_lines.append((p0, p1))
    elif t == "LWPOLYLINE":
        pts = [(p[0], p[1]) for p in e.get_points("xy")]
        if pts and all(inside(*p) for p in pts):
            host_polys.append(pts)

tie_lines, tie_arcs, tie_polys, bars = [], [], [], []
dropped = 0
for e in rebar_ents:
    t = e.dxftype()
    if t == "CIRCLE":
        c = (e.dxf.center.x, e.dxf.center.y)
        (bars if inside(*c) else []).append((c, e.dxf.radius)) if inside(*c) else None
        if not inside(*c):
            dropped += 1
    elif t == "LINE":
        p0 = (e.dxf.start.x, e.dxf.start.y); p1 = (e.dxf.end.x, e.dxf.end.y)
        if inside(*p0) and inside(*p1):
            tie_lines.append((p0, p1))
        else:
            dropped += 1
    elif t == "ARC":
        c = (e.dxf.center.x, e.dxf.center.y)
        if inside(*c):
            tie_arcs.append((c, e.dxf.radius, e.dxf.start_angle, e.dxf.end_angle))
        else:
            dropped += 1
    elif t == "LWPOLYLINE":
        pts = [(p[0], p[1]) for p in e.get_points("xy")]
        if pts and all(inside(*p) for p in pts):
            tie_polys.append(pts)
        else:
            dropped += 1

print(f"宿主线 {len(host_lines)}  箍筋线 {len(tie_lines)}  箍筋弧 {len(tie_arcs)}  "
      f"纵筋圆 {len(bars)}  剔除越界 {dropped}")

# 135° 弯钩平直段长度（取斜段中的最大值簇）
slant = []
for p0, p1 in tie_lines:
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    if abs(dx) > 1 and abs(dy) > 1:
        slant.append(math.hypot(dx, dy))
hook_len = 0.0
hook_n = 0
if slant:
    mx = max(slant)
    cluster = [v for v in slant if abs(v - mx) <= mx * 0.03]
    hook_len = sum(cluster) / len(cluster)
    hook_n = len(cluster)
    print(f"135°弯钩平直段: {hook_len:.1f} mm × {hook_n} 段（斜段共 {len(slant)} 段）")

# ================================================================ 文字方案（先量后排）
def gf(ratio, lo):
    return max(lo, min(W_MM, H_MM) * ratio)


T_TITLE = gf(0.075, 26)
T_SUB = gf(0.044, 16)
T_NOTE = gf(0.042, 15)
T_CALL = gf(0.040, 14)
T_FOOT = gf(0.038, 14)
T_DIM = gf(0.032, 11)

title = CFG.get("title") or A.title or os.path.splitext(os.path.basename(A.dxf))[0]
sub = CFG.get("subtitle") or A.sub
notes = CFG.get("notes")
if notes is None:
    notes = A.note or []
if A.no_notes:
    notes = []
if not notes:
    auto = [f"截面 {W_MM:.0f} × {H_MM:.0f}"]
    if bars:
        dias = sorted({round(2 * r, 1) for _, r in bars})
        auto.append(f"纵筋 {len(bars)} 根  " + "/".join(f"φ{d:g}" for d in dias))
    if hook_len:
        auto.append(f"箍筋弯钩平直段 {hook_len:.0f} mm")
    notes = auto
footer = CFG.get("footer")

# 文本块宽度
text_w = max([measure(title, T_TITLE, True)]
             + ([measure(sub, T_SUB)] if sub else [])
             + [measure(n, T_NOTE) for n in notes]
             + ([measure(footer, T_FOOT, True)] if footer else []))

callouts = CFG.get("callouts") or []
call_w = max([measure(c.get("text", ""), T_CALL) + 60 for c in callouts], default=0)

# ================================================================ 画布
PAD = max(100.0, max(W_MM, H_MM) * 0.20)          # 图形四周留白（放尺寸链）
LEFT_EXTRA = max(200.0, max(W_MM, H_MM) * 0.38)   # 左侧尺寸链空间
RIGHT_EXTRA = max(120.0, call_w + 80)

title_h = T_TITLE * 1.5 + (T_SUB * 1.7 if sub else 0) + len(notes) * T_NOTE * 1.7 + 60
foot_h = (T_FOOT * 2.2) if footer else 0

X0 = HX0 - LEFT_EXTRA - PAD
X1 = HX1 + PAD + RIGHT_EXTRA
X1 = max(X1, X0 + text_w + 80)
Y0 = HY0 - PAD * 1.75 - foot_h - 30
Y1 = HY1 + PAD + title_h + 30

Wpx = int((X1 - X0) * SS)
Hpx = int((Y1 - Y0) * SS)
if Wpx * Hpx > 80e6:                              # 保护：超大画布自动降采样
    k = math.sqrt(80e6 / (Wpx * Hpx))
    SS *= k
    Wpx = int((X1 - X0) * SS)
    Hpx = int((Y1 - Y0) * SS)


def PX(x, y):
    return ((x - X0) * SS, (Y1 - y) * SS)


img = Image.new("RGB", (Wpx, Hpx), "white")
dr = ImageDraw.Draw(img)


def T(x, y, s, mm, bold=False):
    dr.text(PX(x, y), s, font=F(mm, bold), fill=BLACK)


# 混凝土浅底
if host_polys:
    for pts in host_polys:
        dr.polygon([PX(*p) for p in pts], fill=(248, 248, 248))
else:
    dr.rectangle([PX(HX0, HY1), PX(HX1, HY0)], fill=(248, 248, 248))

# 中心线
CL = (170, 170, 170)
cxm, cym = (HX0 + HX1) / 2, (HY0 + HY1) / 2
span = max(W_MM, H_MM) * 0.66


def dash(p0, p1, dl=44, gp=16):
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    L = math.hypot(dx, dy)
    if L < 1:
        return
    for i in range(int(L / (dl + gp)) + 1):
        s = i * (dl + gp)
        if s >= L:
            break
        e = min(s + dl, L)
        dr.line([PX(p0[0] + dx * s / L, p0[1] + dy * s / L),
                 PX(p0[0] + dx * e / L, p0[1] + dy * e / L)], fill=CL, width=1)


dash((cxm - span, cym), (cxm + span, cym))
dash((cxm, cym - span), (cxm, cym + span))

# 宿主轮廓
LW_HOST = max(2, int(round(2.4 * SS)))
for p0, p1 in host_lines:
    dr.line([PX(*p0), PX(*p1)], fill=BLACK, width=LW_HOST)
for pts in host_polys:
    dr.line([PX(*p) for p in pts], fill=BLACK, width=LW_HOST, joint="curve")

# 箍筋
LW_TIE = max(2, int(round(1.0 * SS)))
for p0, p1 in tie_lines:
    dr.line([PX(*p0), PX(*p1)], fill=BLACK, width=LW_TIE)
for pts in tie_polys:
    dr.line([PX(*p) for p in pts], fill=BLACK, width=LW_TIE, joint="curve")
for (cxx, cyy), r, a0, a1 in tie_arcs:
    if a1 < a0:
        a1 += 360.0
    steps = max(8, int((a1 - a0) / 5))
    pts = [PX(cxx + r * math.cos(math.radians(a0 + (a1 - a0) * i / steps)),
              cyy + r * math.sin(math.radians(a0 + (a1 - a0) * i / steps)))
           for i in range(steps + 1)]
    dr.line(pts, fill=BLACK, width=LW_TIE, joint="curve")

# 纵筋
for (cxx, cyy), r in bars:
    px, py = PX(cxx, cyy); rr = r * SS
    dr.ellipse([px - rr, py - rr, px + rr, py + rr], fill=BLACK)

# ================================================================ 尺寸链
def tick(x, y, ln=9):
    a = math.radians(45)
    dr.line([PX(x - ln * math.cos(a), y - ln * math.sin(a)),
             PX(x + ln * math.cos(a), y + ln * math.sin(a))], fill=BLACK, width=2)


def fmt(v):
    return f"{v:.0f}" if abs(v - round(v)) < 0.6 else f"{v:.1f}"


def hdim(x0, x1, y, txt, th):
    dr.line([PX(x0, y), PX(x1, y)], fill=BLACK, width=2)
    tick(x0, y); tick(x1, y)
    dr.line([PX(x0, y - 13), PX(x0, y + 13)], fill=BLACK, width=1)
    dr.line([PX(x1, y - 13), PX(x1, y + 13)], fill=BLACK, width=1)
    f = F(th); bb = f.getbbox(txt); tw = bb[2] - bb[0]
    d = PX((x0 + x1) / 2, y)
    dr.text((d[0] - tw / 2, d[1] + 5 * SS), txt, font=f, fill=BLACK)


def vdim(y0, y1, x, txt, th):
    dr.line([PX(x, y0), PX(x, y1)], fill=BLACK, width=2)
    tick(x, y0); tick(x, y1)
    dr.line([PX(x - 13, y0), PX(x + 13, y0)], fill=BLACK, width=1)
    dr.line([PX(x - 13, y1), PX(x + 13, y1)], fill=BLACK, width=1)
    f = F(th); bb = f.getbbox(txt); tw = bb[2] - bb[0]
    d = PX(x, (y0 + y1) / 2)
    dr.text((d[0] - tw - 6 * SS, d[1] - (bb[3] - bb[1]) / 2 - bb[1]), txt, font=f, fill=BLACK)


if not A.no_dims and bars:
    ux = sorted({round(c[0], 1) for c, _ in bars})
    uy = sorted({round(c[1], 1) for c, _ in bars})
    if len(ux) <= 12:
        ch = [HX0] + ux + [HX1]
        for i in range(len(ch) - 1):
            hdim(ch[i], ch[i + 1], HY0 - PAD * 0.35, fmt(abs(ch[i + 1] - ch[i])), T_DIM)
        hdim(HX0, HX1, HY0 - PAD * 1.30, fmt(W_MM), T_DIM * 1.45)
    if len(uy) <= 12:
        ch = [HY0] + uy + [HY1]
        for i in range(len(ch) - 1):
            vdim(ch[i], ch[i + 1], HX0 - PAD * 0.35, fmt(abs(ch[i + 1] - ch[i])), T_DIM)
        vdim(HY0, HY1, HX0 - PAD * 1.30, fmt(H_MM), T_DIM * 1.45)

# ================================================================ 引线标注
def leader(tip, y_text, txt, th, ex):
    f = F(th); bb = f.getbbox(txt); tw, thh = bb[2] - bb[0], bb[3] - bb[1]
    dr.line([PX(*tip), PX(ex, y_text)], fill=BLACK, width=2)
    dr.line([PX(ex, y_text), PX(ex + tw / SS + 12, y_text)], fill=BLACK, width=2)
    p = PX(ex + 4, y_text)
    dr.text((p[0], p[1] - thh - bb[1] - 3 * SS), txt, font=f, fill=BLACK)
    px, py = PX(*tip)
    dr.ellipse([px - 4.5, py - 4.5, px + 4.5, py + 4.5], fill=BLACK)


for co in callouts:
    leader(tuple(co["tip"]), co.get("y", (HY0 + HY1) / 2), co.get("text", ""),
           T_CALL, co.get("x", HX1 + PAD * 0.35))

# ================================================================ 文字块
ty = Y1 - 40
T(X0 + 20, ty, title, T_TITLE, True)
dr.line([PX(X0 + 20, ty - T_TITLE * 1.15),
         PX(X0 + 20 + measure(title, T_TITLE, True), ty - T_TITLE * 1.15)], fill=BLACK, width=3)

if sub:
    ty -= T_TITLE * 1.55
    T(X0 + 20, ty, sub, T_SUB)

for n in notes:
    ty -= T_NOTE * 1.7
    T(X0 + 20, ty, n, T_NOTE)

if footer:
    fy = Y0 + foot_h * 0.55
    dr.line([PX(X0 + 20, fy + T_FOOT * 1.1), PX(X0 + 20, fy - T_FOOT * 0.3)],
            fill=BLACK, width=2)
    T(X0 + 30, fy, footer, T_FOOT, True)

img.save(A.out)
print("saved", A.out, img.size)
