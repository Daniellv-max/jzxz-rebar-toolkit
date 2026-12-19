# -*- coding: utf-8 -*-
"""
通用【梁 / 基础梁 纵向配筋大样】渲染器  v5

用法：
  python render_beam_elevation.py <in.dxf> <out.png> --config cfg.json
         [--dpi 300] [--title 标题] [--sub 副标题]

v5 修正（相对 v4）：
  1. 折行改为「不切 ASCII / 数字串」的按词折行，不再出现 DXF→DX|F、1652→165|2
  2. 纵筋行若标题过长自动折行，规格不再溢出文字区右边界
  3. 加密区底色提到梁身之上（zorder 1.6），粉色加密区真正可见
  4. 标高文字左对齐到视野最左侧留白，不再压住支座示意框
  5. 梁高 h 标注移到梁左下角、避开首道箍筋标注引线

坐标约定（Revit direction="north" 剖面导出）：
  模型X = -DXF_X,  模型Z = DXF_Y
  纵筋伸入柱内的部分按 cfg.bars 的 x0/x1 原样绘制

梁纵向 vs 柱纵向：
  - 柱：箍筋道位是水平双线、纵筋竖直；分段按 Z
  - 梁：箍筋道位是竖线束（X 方向错开约 d）、纵筋水平长线；分段按 X
"""
import sys, json, os, argparse
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
import ezdxf

matplotlib.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "SimSun"]
matplotlib.rcParams["axes.unicode_minus"] = False


def load_cfg(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


# ---------------------------------------------------------------- DXF 抽取
def extract(path, host):
    """模型X = -DXF_X,  模型Z = DXF_Y"""
    x0, z0, x1, z1 = host["x0"], host["z0"], host["x1"], host["z1"]
    doc = ezdxf.readfile(path)
    msp = doc.modelspace()

    ties, longs = [], []
    x_min_long, x_max_long = x0 - 1400.0, x1 + 1400.0
    zmin, zmax = z0 - 20.0, z1 + 20.0

    for e in msp:
        if not e.dxf.layer.startswith("S-RBAR"):
            continue
        t = e.dxftype()
        if t == "CIRCLE":
            if e.dxf.radius > 8.0:
                continue
            c = e.dxf.center
            mx, mz = -c.x, c.y
            if x0 - 80.0 <= mx <= x1 + 80.0 and zmin <= mz <= zmax:
                ties.append((mx, mz))
        elif t == "LINE":
            a, b = e.dxf.start, e.dxf.end
            if abs(b.y - a.y) > 2.0:
                continue
            if abs(b.x - a.x) < 800.0:
                continue
            lo, hi = min(-a.x, -b.x), max(-a.x, -b.x)
            if hi < x_min_long or lo > x_max_long:
                continue
            if not (zmin <= a.y <= zmax):
                continue
            longs.append((round(a.y, 1), lo, hi, abs(b.x - a.x)))
    return ties, longs


def tie_clusters(ties, tol=20.0):
    if not ties:
        return []
    xs = sorted(t[0] for t in ties)
    groups = []
    for x in xs:
        if groups and x - groups[-1]["xmax"] <= tol:
            groups[-1]["xmax"] = x
            groups[-1]["xs"].append(x)
        else:
            groups.append({"xmin": x, "xmax": x, "xs": [x]})
    return [sum(g["xs"]) / len(g["xs"]) for g in groups]


def longest_per_z(longs):
    byz = {}
    for z, lo, hi, L in longs:
        if z not in byz or L > byz[z][2]:
            byz[z] = (lo, hi, L)
    return [(z, v[0], v[1], v[2]) for z, v in sorted(byz.items(), reverse=True)]


def seg_ties(segs):
    out = []
    for k, s in enumerate(segs):
        n = int(s["n"])
        xa, xb = float(s["x0"]), float(s["x1"])
        if n <= 1:
            out.append((xa, k))
            continue
        step = (xb - xa) / (n - 1)
        for i in range(n):
            out.append((xa + i * step, k))
    return out


# ------------------------------------------------- 按词折行（不切 ASCII 串）
_ASCII_RUN = set("abcdefghijklmnopqrstuvwxyz"
                 "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
                 "0123456789"
                 ".-+~@/()[]{}<>=%#:_|·")


def tokenize(s):
    """把字符串切成 token：连续 ASCII 串算一个 token，中文每字一个 token"""
    toks, buf = [], ""
    for ch in s:
        if ord(ch) > 255:
            if buf:
                toks.append(buf)
                buf = ""
            toks.append(ch)
        elif ch in _ASCII_RUN:
            buf += ch
        else:                       # 空格 / 中文标点等
            if buf:
                toks.append(buf)
                buf = ""
            toks.append(ch)
    if buf:
        toks.append(buf)
    return toks


def wrap_cjk(s, half_width):
    """half_width：一行最多容纳的半角字符宽度（全角算 2）"""
    toks = tokenize(s)
    lines, cur, cw = [], "", 0
    for tk in toks:
        w = 0
        for ch in tk:
            w += 2 if ord(ch) > 255 else 1
        # 单个 token 就超宽（极长数字串）：硬切
        if w > half_width:
            if cur:
                lines.append(cur)
                cur, cw = "", 0
            while w > half_width:
                cut, acc = "", 0
                for ch in tk:
                    cwid = 2 if ord(ch) > 255 else 1
                    if acc + cwid > half_width:
                        break
                    cut += ch
                    acc += cwid
                lines.append(cut)
                tk = tk[len(cut):]
                w = sum(2 if ord(c) > 255 else 1 for c in tk)
            cur, cw = tk, w
            continue
        if cw + w > half_width and cur:
            lines.append(cur.rstrip())
            cur, cw = tk, w
        else:
            cur += tk
            cw += w
    if cur.strip():
        lines.append(cur.rstrip())
    return [ln for ln in lines if ln != ""] or [""]


# ---------------------------------------------------------------- 主绘制
def render(dxf, png, cfg, dpi=300):
    host = cfg["host"]
    X0, Z0, X1, Z1 = host["x0"], host["z0"], host["x1"], host["z1"]
    W, H = X1 - X0, Z1 - Z0

    ties, longs = extract(dxf, host)
    longs = longest_per_z(longs)
    clusters = tie_clusters(ties)
    segs = cfg["segments"]
    tie_list = seg_ties(segs)

    n_sum = sum(int(s["n"]) for s in segs)
    uniq = len(set(round(x, 1) for x, _ in tie_list))
    print("宿主: X[%.1f,%.1f] Z[%.1f,%.1f]  W=%.1f H=%.1f" % (X0, X1, Z0, Z1, W, H))
    print("DXF 箍筋圆(r<=8, 梁内): %d   自动聚类: %d 道（含柱/基础污染，仅作核验）"
          % (len(ties), len(clusters)))
    if clusters:
        print("  聚类首 %.2f  末 %.2f" % (clusters[0], clusters[-1]))
    print("cfg 箍筋道位: 分段道数和 %d，去重后 %d" % (n_sum, uniq))
    for s in segs:
        print("  @%-6.0f %3d 道  X[%8.1f,%9.1f] 长%7.1f"
              % (s["spacing"], s["n"], s["x0"], s["x1"], s["x1"] - s["x0"]))
    print("DXF 纵筋水平长线(每 Z 取最长): %d" % len(longs))
    for z, lo, hi, L in longs:
        print("  Z=%9.2f  X[%8.1f,%9.1f]  L=%8.1f" % (z, lo, hi, L))

    # ================================================ 视野横向范围
    xs_all = [X0, X1]
    for b in cfg.get("bars", []):
        xs_all += [float(b["x0"]), float(b["x1"])]
        if b.get("bendX0") is not None:
            xs_all.append(float(b["bendX0"]))
    for k in ("left", "right"):
        s = cfg.get("support", {}).get(k)
        if s:
            xs_all += [float(s["x0"]), float(s["x1"])]
    gx0, gx1 = min(xs_all), max(xs_all)
    padx = (gx1 - gx0) * 0.030
    xlim = (gx0 - padx, gx1 + padx)

    # ================================================ 版面
    figW, figH = 16.0, 9.0
    fig = plt.figure(figsize=(figW, figH), dpi=dpi)
    fig.patch.set_facecolor("white")

    AX_L, AX_B, AX_W_F, AX_H_F = 0.058, 0.055, 0.548, 0.865
    ax = fig.add_axes([AX_L, AX_B, AX_W_F, AX_H_F])
    axt = fig.add_axes([0.622, 0.030, 0.360, 0.940])
    axt.axis("off")

    topR = float(cfg.get("topRatio", 1.05))
    botR = float(cfg.get("botRatio", 1.15))
    ylim = (Z0 - H * botR, Z1 + H * topR)

    ax.set_xlim(*xlim)
    ax.set_ylim(*ylim)
    ax.axis("off")
    Hv = ylim[1] - ylim[0]

    ax_w_in, ax_h_in = figW * AX_W_F, figH * AX_H_F
    sc_x = ax_w_in / (xlim[1] - xlim[0])
    sc_z = ax_h_in / Hv
    zoomZ = sc_z / sc_x
    print("纵向放大倍数 = %.2f×（topRatio=%.2f botRatio=%.2f）" % (zoomZ, topR, botR))

    # ---- 梁身（z=1）
    ax.add_patch(Rectangle((X0, Z0), W, H, facecolor="#F1F1F1",
                           edgecolor="black", linewidth=2.2, zorder=1))

    # ---- 加密区底色（z=1.6，盖在梁身上，裁剪到梁内）
    for s in segs:
        if abs(float(s["spacing"]) - 100.0) < 6.0:
            a = max(X0, float(s["x0"]) - float(s["spacing"]) / 2)
            b = min(X1, float(s["x1"]) + float(s["spacing"]) / 2)
            if b > a:
                ax.add_patch(Rectangle((a, Z0), b - a, H,
                                       facecolor="#FBE3E3", edgecolor="none",
                                       alpha=0.85, zorder=1.6))

    # ---- 支座（柱）示意（z=1.8）
    sup = cfg.get("support", {})
    for key in ("left", "right"):
        if key not in sup:
            continue
        s = sup[key]
        sx0, sx1 = sorted([float(s["x0"]), float(s["x1"])])
        dx0, dx1 = max(sx0, xlim[0]), min(sx1, xlim[1])
        ax.add_patch(Rectangle((dx0, ylim[0] + Hv * 0.008), dx1 - dx0,
                               Z0 - ylim[0] - Hv * 0.008,
                               facecolor="none", edgecolor="#777777",
                               linewidth=0.9, linestyle=(0, (7, 4)), zorder=1.8))
        ax.text((dx0 + dx1) / 2, ylim[0] + Hv * 0.030, s.get("label", ""),
                ha="center", va="bottom", fontsize=7.6, color="#555555")

    # ---- 标高线（z=2，画在梁身上但只是虚线）
    for lv in cfg.get("levels", []):
        z = float(lv["z"])
        ax.plot([xlim[0] + W * 0.002, X1 + W * 0.010], [z, z],
                color="#999999", lw=0.7, ls=(0, (9, 4)), zorder=2)
        ax.plot([xlim[0] + W * 0.002, xlim[0] + W * 0.014], [z, z],
                color="#999999", lw=3.4, zorder=2, solid_capstyle="butt")
        ax.text(xlim[0] + W * 0.017, z + Hv * 0.008, lv["label"],
                ha="left", va="bottom", fontsize=8.2, color="#333333", zorder=6)

    # ---- 每道箍筋（z=3）
    d_tie = float(cfg.get("tie", {}).get("d", 12.0))
    zt = float(cfg.get("tie", {}).get("zTop", Z1 - 30 - d_tie / 2))
    zb = float(cfg.get("tie", {}).get("zBot", Z0 + 30 + d_tie / 2))
    for x, _k in tie_list:
        ax.plot([x, x], [zb, zt], color="#1A4C8B", linewidth=1.15, zorder=3,
                solid_capstyle="butt")
        for zz in (zb, zt):
            ax.add_patch(Rectangle((x - d_tie / 2, zz - d_tie / 2), d_tie, d_tie,
                                   facecolor="#1A4C8B", edgecolor="none", zorder=3))

    # ---- 纵筋（z=4）
    for b in cfg.get("bars", []):
        col = "#B22222" if b.get("role") == "top" else (
            "#0E7C3A" if b.get("role") == "bot" else "#8A5A00")
        ls = (0, (6, 3)) if b.get("dashed") else "solid"
        z = float(b["z"])
        ax.plot([b["x0"], b["x1"]], [z, z], color=col, linewidth=2.1,
                linestyle=ls, zorder=4)
        if b.get("bendZ") is not None:
            ax.plot([float(b["bendX0"]), float(b["bendX0"])],
                    [float(b["bendZ"]), z], color=col, linewidth=2.1, zorder=4)

    # ---- 梁高 h 标注（梁左下角，避开首道引线）
    ax.text(X0 + W * 0.20, Z0 + H * 0.16, "h = %.0f" % H,
            ha="left", va="bottom", fontsize=8.6, color="#222222", zorder=6,
            bbox=dict(boxstyle="round,pad=0.20", facecolor="white",
                      edgecolor="#CCCCCC", linewidth=0.5, alpha=0.90))

    # ---- 箍筋分段尺寸链（梁下）
    ydim = Z0 - H * 0.46
    for s in segs:
        xa, xb = float(s["x0"]), float(s["x1"])
        ax.annotate("", xy=(xa, ydim), xytext=(xb, ydim),
                    arrowprops=dict(arrowstyle="<->", color="#333333", lw=0.85,
                                    shrinkA=0, shrinkB=0))
        for xx in (xa, xb):
            ax.plot([xx, xx], [Z0 - H * 0.03, ydim + Hv * 0.012], color="#333333",
                    lw=0.5, ls=":")
        ax.text((xa + xb) / 2, ydim + Hv * 0.016,
                "@%.0f  %d道" % (float(s["spacing"]), int(s["n"])),
                ha="center", va="bottom", fontsize=9.0, color="#333333")
        ax.text((xa + xb) / 2, ydim - Hv * 0.018,
                "%.0f" % (xb - xa), ha="center", va="top", fontsize=8.4, color="#333333")

    # ---- 首末道标注（梁顶上方）
    if tie_list:
        xs_sorted = sorted(set(round(x, 1) for x, _ in tie_list))
        for gx, tag in ((xs_sorted[0], "首道"), (xs_sorted[-1], "末道")):
            ax.plot([gx, gx], [Z1, Z1 + Hv * 0.030], color="#AAAAAA", lw=0.6, ls=":")
            ax.text(gx, Z1 + Hv * 0.036, "%s X=%.0f" % (tag, gx),
                    ha="center", va="bottom", fontsize=7.6, color="#666666")

    # ---- 标题
    ax.text(xlim[0] + W * 0.004, ylim[1] - Hv * 0.014,
            cfg.get("title", "梁纵向配筋大样"),
            ha="left", va="top", fontsize=17.5, fontweight="bold", color="#111111")
    ax.text(xlim[0] + W * 0.004, ylim[1] - Hv * 0.062,
            cfg.get("subtitle", ""), ha="left", va="top", fontsize=10.2, color="#444444")
    ax.text(xlim[0] + W * 0.004, ylim[1] - Hv * 0.095,
            "出图：横向约 1:%.0f · 纵向放大 %.2f×（示意图，长度以标注为准）"
            % (cfg.get("scaleDenom", 25), zoomZ),
            ha="left", va="top", fontsize=8.2, color="#777777")

    # ================================================ 右侧文字区
    rows = []
    AX_PT = 0.360 * figW * 72.0

    def R(txt, size=8.6, color="#111111", bold=False, w=1.0):
        if not txt:
            rows.append(("", size, color, bold, w))
            return
        hw = max(20, int(2.0 * (AX_PT / size) * 0.955))
        for i, ln in enumerate(wrap_cjk(txt, hw)):
            rows.append((ln, size, color, bold, w if i == 0 else w * 0.93))

    def GAP(w=0.5):
        rows.append(("", 8.0, "#FFFFFF", False, w))

    R("【箍筋分段】", 10.6, "#1A4C8B", True, 1.15)
    R("%-3s %-8s %4s  %8s %8s %7s" % ("段", "间距", "道数", "起X", "止X", "段长"),
      7.8, "#666666", False, 1.05)
    tags = ["S1", "S2", "S3", "S4", "S5"]
    for i, s in enumerate(segs):
        R("%-3s @%-7.0f %4d  %8.1f %8.1f %7.1f"
          % (tags[i] if i < len(tags) else "S%d" % (i + 1), float(s["spacing"]),
             int(s["n"]), float(s["x0"]), float(s["x1"]),
             float(s["x1"]) - float(s["x0"])), 8.2)
    R("合计 %d 道 · 独立道位 %d 个（分界共用 %d）"
      % (n_sum, uniq, n_sum - uniq), 8.8, "#B22222", True, 1.1)
    GAP()

    R("【纵筋】", 10.6, "#1A4C8B", True, 1.15)
    for b in cfg.get("bars", []):
        col = "#B22222" if b.get("role") == "top" else (
            "#0E7C3A" if b.get("role") == "bot" else "#8A5A00")
        R("%s   D%.0f×%d" % (b.get("label", b["key"]), float(b["d"]), int(b.get("n", 1))),
          8.8, col, True, 1.0)
        if b.get("bendZ") is not None:
            R("中心 Z=%.1f · X %.0f~%.0f · 左端下弯至 Z=%.0f"
              % (float(b["z"]), float(b["x0"]), float(b["x1"]), float(b["bendZ"])),
              7.9, "#333333", False, 0.95)
        else:
            R("中心 Z=%.1f · X %.0f~%.0f（长 %.0f）"
              % (float(b["z"]), float(b["x0"]), float(b["x1"]),
                 float(b["x1"]) - float(b["x0"])), 7.9, "#333333", False, 0.95)
    GAP()

    R("【说明】", 10.6, "#1A4C8B", True, 1.15)
    for i, n in enumerate(cfg.get("notes", []), 1):
        R("%d. %s" % (i, n), 7.9, "#222222", False, 1.0)
    GAP()

    R("【核验】", 10.6, "#1A4C8B", True, 1.15)
    for c in cfg.get("checks", []):
        R("√ " + c, 7.9, "#0E7C3A", False, 1.0)
    GAP(0.3)

    R("【待核 / 不一致】", 10.6, "#B22222", True, 1.15)
    for c in cfg.get("issues", []):
        R("! " + c, 7.9, "#B22222", False, 1.0)

    base = 0.0232
    weave = sum(r[4] for r in rows) or 1.0
    dy = min(base, 0.972 / weave)

    y = 1.0
    for txt, size, color, bold, w in rows:
        if txt:
            axt.text(0.0, y, txt, ha="left", va="top", fontsize=size, color=color,
                     fontweight="bold" if bold else "normal", transform=axt.transAxes)
        y -= dy * w

    axt.text(0.0, -0.008, cfg.get("footer", "仅供工程量计算 · 非施工依据"),
             ha="left", va="top", fontsize=7.8, color="#777777",
             transform=axt.transAxes)

    fig.savefig(png, dpi=dpi, facecolor="white")
    plt.close(fig)
    print("saved %s" % png)
    try:
        from PIL import Image
        im = Image.open(png)
        print("  尺寸 %d x %d px" % im.size)
    except Exception:
        pass


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("dxf")
    ap.add_argument("png")
    ap.add_argument("--config", required=True)
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--title")
    ap.add_argument("--sub")
    a = ap.parse_args()

    cfg = load_cfg(a.config)
    if a.title:
        cfg["title"] = a.title
    if a.sub:
        cfg["subtitle"] = a.sub
    if not os.path.exists(a.dxf):
        print("找不到 DXF: %s" % a.dxf)
        sys.exit(1)
    render(a.dxf, a.png, cfg, dpi=a.dpi)
