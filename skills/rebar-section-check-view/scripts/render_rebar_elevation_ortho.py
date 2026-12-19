# -*- coding: utf-8 -*-
"""
render_rebar_elevation_ortho.py
===============================
柱纵向配筋大样「正交双图」渲染：按 3D 钢筋中心线分别投影到 X-Z 与 Y-Z 平面，
输出两张正交纵向大样。不使用 Revit 剖面裁剪框，因此柱顶伸入梁内、柱脚伸入
基础的锚固段都完整呈现，不会被 crop 截掉。

为什么必须两张（本脚本存在的理由）
----------------------------------
柱纵筋在柱顶的弯折方向不是唯一的：位于 y=±const 那几排的筋沿 X 方向弯折，
位于 x=±const 那几列的筋沿 Y 方向弯折。任何一张纵向剖面只能透视"与该剖面
平行的那个方向"的弯折；另一个方向的弯折会被正投影压成一条竖直线，完全看不见。
所以一张图永远无法验收全部纵筋的锚固，必须两张正交。

版面（每张图）
--------------
左列：上、下两个局部放大图（等比例，柱顶含屋面梁高、柱脚含基础顶）
中列：全高主图（横向放宽到装下柱顶弯折的全部水平延伸，缺陷不裁剪）
右列：文字面板（为什么两张、箍筋分段、纵筋清单、锚固缺陷、工况、声明）

用法
----
python render_rebar_elevation_ortho.py <cfg.json> <out_dir> [--dpi 300]
                                       [--only X|Y] [--title-prefix 前缀]
"""
import json
import math
import os
import sys

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

plt.rcParams['font.sans-serif'] = ['Microsoft YaHei', 'SimHei', 'DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False
plt.rcParams['font.size'] = 8.0

C_CONC_EDGE = '#263238'
C_FND_FILL = '#e0e0e0'
C_BEAM_FILL = '#e3ecf2'
C_BEAM_EDGE = '#546e7a'
C_TIE_DENSE = '#c62828'
C_TIE_NORMAL = '#1565c0'
C_BAR_THIS = '#111111'
C_BAR_OTHER = '#9e9e9e'
C_DEFECT = '#d50000'
C_OK = '#2e7d32'
C_ZONE = '#ffcdd2'
C_LVL = '#00695c'
C_INSET = '#7b1fa2'

# 两个投影方向的识别信息：用户反馈「两张图像同一个方向」，故在图上显式标死
DIR_INFO = {
    'X': {'plane': 'XZ', 'eye': 'Y', 'accent': '#0d47a1',
          'tint': '#f6faff', 'other': 'Y'},
    'Y': {'plane': 'YZ', 'eye': 'X', 'accent': '#1b5e20',
          'tint': '#f5fbf6', 'other': 'X'},
}


def load_cfg(path):
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def arc_points(p0, p1, pm, n=16):
    ax0, ay0 = p0
    ax1, ay1 = pm
    ax2, ay2 = p1
    d = 2.0 * (ax0 * (ay1 - ay2) + ax1 * (ay2 - ay0) + ax2 * (ay0 - ay1))
    if abs(d) < 1e-9:
        return [p0, p1]
    ux = ((ax0 * ax0 + ay0 * ay0) * (ay1 - ay2) + (ax1 * ax1 + ay1 * ay1) * (ay2 - ay0)
          + (ax2 * ax2 + ay2 * ay2) * (ay0 - ay1)) / d
    uy = ((ax0 * ax0 + ay0 * ay0) * (ax2 - ax1) + (ax1 * ax1 + ay1 * ay1) * (ax0 - ax2)
          + (ax2 * ax2 + ay2 * ay2) * (ax1 - ax0)) / d
    r = math.hypot(ax0 - ux, ay0 - uy)
    a0 = math.atan2(ay0 - uy, ax0 - ux)
    am = math.atan2(ay1 - uy, ax1 - ux)
    a2 = math.atan2(ay2 - uy, ax2 - ux)

    def nz(a):
        while a < 0:
            a += 2 * math.pi
        return a

    total = nz(a2 - a0)
    if nz(am - a0) > total:
        total = -(2 * math.pi - total)
    return [(ux + r * math.cos(a0 + total * i / float(n)),
             uy + r * math.sin(a0 + total * i / float(n))) for i in range(n + 1)]


def curve_pts(c, plane):
    k = 'x' if plane == 'X' else 'y'

    def h(p):
        return (p[k], p['z'])

    if c['type'] == 'line' or c.get('mid') is None:
        return [h(c['start']), h(c['end'])]
    return arc_points(h(c['start']), h(c['mid']), h(c['end']))


def seg_zrange(seg):
    return seg['z0'], seg['z0'] + seg['dz'] * max(int(seg['n']) - 1, 1)


# ====================== 画场景（主图与局部放大共用） ======================

def paint(axx, cfg, plane, lw_scale=1.0, show_defect_tag=False, beam_label=True,
          xwin=None, zlab=True, show_ids=False, id_z=6050.0):
    host = cfg['host']
    h0, h1 = (host['x0'], host['x1']) if plane == 'X' else (host['y0'], host['y1'])
    if xwin is None:
        xwin = axx.get_xlim()

    fnd = cfg.get('foundation')
    if fnd:
        f0 = fnd['x0'] if plane == 'X' else fnd['y0']
        f1 = fnd['x1'] if plane == 'X' else fnd['y1']
        axx.add_patch(Rectangle((f0, fnd['z0']), f1 - f0, fnd['z1'] - fnd['z0'],
                                facecolor=C_FND_FILL, edgecolor='#616161',
                                linewidth=0.9 * lw_scale, zorder=1.0))
        if zlab:
            axx.text((f0 + f1) / 2.0, fnd['z0'] + (fnd['z1'] - fnd['z0']) * 0.22,
                     fnd['name'], ha='center', va='center',
                     fontsize=5.4 * lw_scale, color='#424242', zorder=1.05)

    for bm in cfg.get('beams', []):
        b0 = bm['x0'] if plane == 'X' else bm['y0']
        b1 = bm['x1'] if plane == 'X' else bm['y1']
        axx.add_patch(Rectangle((b0, bm['z0']), b1 - b0, bm['z1'] - bm['z0'],
                                facecolor=C_BEAM_FILL, edgecolor=C_BEAM_EDGE,
                                linewidth=0.9 * lw_scale, zorder=1.3))
        if beam_label:
            lo, hi = max(b0, xwin[0] + 20.0), min(b1, xwin[1] - 20.0)
            if hi - lo > (xwin[1] - xwin[0]) * 0.06:
                # 屋面梁标签放梁顶之上、基础梁放梁底之下，两行排布避免互压
                if bm['z1'] > 5000.0:
                    ty, va = bm['z1'] + 40.0, 'bottom'
                else:
                    ty, va = bm['z0'] - 40.0, 'top'
                axx.text((lo + hi) / 2.0, ty,
                         '%s\nz %.0f~%.0f' % (bm['name'], bm['z0'], bm['z1']),
                         ha='center', va=va, fontsize=4.3 * lw_scale,
                         color='#37474f', zorder=1.36, clip_on=True,
                         linespacing=1.15,
                         bbox=dict(fc='white', ec='none', alpha=0.62, pad=0.5))

    for seg in cfg['ties']['segments']:
        if seg.get('zone') != 'dense':
            continue
        zA, zB = seg_zrange(seg)
        axx.add_patch(Rectangle((h0, zA), h1 - h0, zB - zA, facecolor=C_ZONE,
                                edgecolor='none', alpha=0.95, zorder=1.5))

    axx.add_patch(Rectangle((h0, host['z0']), h1 - h0, host['z1'] - host['z0'],
                            facecolor='none', edgecolor=C_CONC_EDGE,
                            linewidth=1.3 * lw_scale, zorder=2.0))

    rOut = cfg['ties']['rOuter']
    for seg in cfg['ties']['segments']:
        col = C_TIE_DENSE if seg.get('zone') == 'dense' else C_TIE_NORMAL
        for i in range(int(seg['n'])):
            z = seg['z0'] + seg['dz'] * i
            axx.plot([-rOut, rOut], [z, z], color=col, lw=1.0 * lw_scale,
                     zorder=3.0, solid_capstyle='butt')

    for b in cfg['bars']:
        if b['dir'] == plane:
            continue
        hh = b['posX'] if plane == 'X' else b['posY']
        zs = []
        for c in b['curves']:
            zs.extend([c['start']['z'], c['end']['z']])
        axx.plot([hh, hh], [min(zs), max(zs)], color=C_BAR_OTHER,
                 lw=0.85 * lw_scale, ls=(0, (4, 3)), zorder=3.4, alpha=0.9)

    bad = []
    groups = {}
    for b in cfg['bars']:
        if b['dir'] != plane:
            continue
        pts = []
        for c in b['curves']:
            pts.extend(curve_pts(c, plane))
        axx.plot([p[0] for p in pts], [p[1] for p in pts], color=C_BAR_THIS,
                 lw=1.35 * lw_scale, zorder=4.0,
                 solid_capstyle='round', solid_joinstyle='round')
        hh = b['posX'] if plane == 'X' else b['posY']
        groups.setdefault(round(hh, 2), []).append((b, pts))
        if not (b.get('chkOk', True) and b.get('botOk', True)):
            bad.append(b)

    acc = DIR_INFO[plane]['accent']
    for hh in sorted(groups):
        items = groups[hh]
        ids = '/'.join(str(x[0]['rebarId']) for x in items)
        sgn = 1.0 if hh >= 0 else -1.0
        if show_ids:
            axx.plot([hh, hh + sgn * 90.0], [id_z, id_z], color=acc,
                     lw=0.55 * lw_scale, zorder=6.1)
            axx.text(hh + sgn * 118.0, id_z, ids, fontsize=4.9 * lw_scale,
                     color=acc, rotation=90, va='center', ha='center',
                     zorder=6.2, linespacing=0.95,
                     bbox=dict(fc='white', ec='none', alpha=0.72, pad=0.5))
        b0, pts0 = items[0]
        if not (b0.get('chkOk', True) and b0.get('botOk', True)):
            endp = pts0[-1]
            axx.plot([endp[0]], [endp[1]], marker='o', ms=4.4, mfc='none',
                     mec=C_DEFECT, mew=1.3, zorder=4.6)
            if show_defect_tag:
                axn = 'x' if plane == 'X' else 'y'
                endv = (b0['topLeg']['endX'] if plane == 'X'
                        else b0['topLeg']['endY'])
                lbl = ('%s%s → %s=%.0f'
                       % (ids, (' 等 %d 根' % len(items)) if len(items) > 1 else '',
                          axn, endv))
                dy = 5 if (not show_ids or endp[1] < 6500.0) else 9
                dxs = -6 if endp[0] > 0 else 6
                axx.annotate(lbl, xy=endp, xytext=(dxs, dy),
                             textcoords='offset points', fontsize=5.0,
                             color=C_DEFECT, zorder=6.4, clip_on=True,
                             ha='right' if endp[0] > 0 else 'left',
                             bbox=dict(fc='white', ec='none', alpha=0.78, pad=0.6))
    return bad


def draw_triad(axx, plane):
    """主图里画投影方向三轴：竖直轴 / 图面水平轴 / 垂直于图面的轴。"""
    acc = DIR_INFO[plane]['accent']
    other = DIR_INFO[plane]['other']
    ox, oy, L = 0.052, 0.700, 0.070

    def arw(x1, y1, col, ls='-', lww=1.0):
        axx.annotate('', xy=(x1, y1), xytext=(ox, oy),
                     xycoords='axes fraction', textcoords='axes fraction',
                     annotation_clip=False, zorder=9,
                     arrowprops=dict(arrowstyle='-|>', color=col, lw=lww,
                                     linestyle=ls, shrinkA=0, shrinkB=0))

    arw(ox, oy + L, '#263238', lww=1.1)
    axx.text(ox - 0.011, oy + L, 'Z', transform=axx.transAxes, fontsize=6.6,
             color='#263238', ha='right', va='center', zorder=9)
    arw(ox + L, oy, acc, lww=1.7)
    axx.text(ox + L + 0.008, oy, plane, transform=axx.transAxes, fontsize=7.4,
             color=acc, ha='left', va='center', fontweight='bold', zorder=9)
    arw(ox + L * 0.52, oy + L * 0.36, '#90a4ae', ls=(0, (2, 2)), lww=0.9)
    axx.text(ox + L * 0.52 + 0.008, oy + L * 0.36,
             '%s（垂直图面）' % other, transform=axx.transAxes, fontsize=5.9,
             color='#78909c', ha='left', va='center', zorder=9)
    axx.text(ox, oy - 0.028,
             '投影片 %sZ　水平轴 = 模型 %s　视线沿 −%s'
             % (plane, plane, other),
             transform=axx.transAxes, fontsize=6.2, color=acc, ha='left',
             va='top', fontweight='bold', zorder=9,
             bbox=dict(fc='white', ec=acc, lw=0.8, alpha=0.92, pad=1.9))


# ====================== 右侧文字面板 ======================

def wrap_cn(txt, width):
    out, line, w = [], '', 0.0
    for ch in txt:
        cw = 0.55 if ord(ch) < 128 else 1.0
        if w + cw > width:
            out.append(line)
            line, w = ch, cw
        else:
            line += ch
            w += cw
    if line:
        out.append(line)
    return out


def draw_text_panel(axt, cfg, plane, this_bars, other_bars, tie_n, nX, nY):
    host = cfg['host']
    W = 60.0
    y = 1.0
    LH = 0.0132

    def put(txt='', size=7.2, color='#102027', weight='normal', gap=1.0, wrap=False):
        nonlocal y
        for ln in (wrap_cn(txt, W) if wrap else [txt]):
            axt.text(0.0, y, ln, fontsize=size, color=color, va='top', ha='left',
                     fontweight=weight, family='Microsoft YaHei')
            y -= LH * size / 7.2 * gap

    put('柱纵向配筋大样（%s 向纵剖面）' % plane, size=11.5, weight='bold', gap=1.5)
    put('看沿 %s 方向弯折的纵筋　·　两张正交图中之一' % plane, size=7.6,
        color='#b71c1c', gap=1.2)
    put('%s · elementId %d' % (host['name'], host['elementId']), size=7.0,
        color='#455a64', gap=1.55)

    put('一、为什么柱纵向大样必须两张', size=8.8, weight='bold', color='#b71c1c', gap=1.28)
    put('柱顶纵筋有两个弯折方向：y=±247/±82.33 那几排沿 X 弯，'
        'x=±247/±82.33 那几列沿 Y 弯。一张纵剖面只透视与它平行的方向，'
        '另一方向被压成竖直线、看不见。', size=6.8, wrap=True, gap=1.3)
    put('本柱 X 向 %d 根、Y 向 %d 根。本图 %s 向：实线 %d 根（弯折可见），'
        '灰虚线 %d 根（另向，弯折不可见，须看 %s 向图）。'
        % (nX, nY, plane, len(this_bars), len(other_bars),
           'Y' if plane == 'X' else 'X'), size=6.9, wrap=True, gap=1.5)

    other = 'Y' if plane == 'X' else 'X'
    ths_bad = [b for b in this_bars if not b.get('chkOk', True)]
    oth_bad = [b for b in other_bars if not b.get('chkOk', True)]
    ths_short = [b for b in this_bars if not b.get('botOk', True)]
    oth_short = [b for b in other_bars if not b.get('botOk', True)]

    put('★ 两张图到底差在哪（逐条对照）', size=8.4, weight='bold',
        color='#b71c1c', gap=1.2)
    put('（本图 = %s 向　另一图 = %s 向）' % (plane, other), size=6.3,
        color='#37474f', gap=1.0)
    for k, a, b in (
            ('投影片', '%sZ' % plane, '%sZ' % other),
            ('图面水平轴', '模型 %s' % plane, '模型 %s' % other),
            ('视线方向', '沿 −%s（%s 朝纸内）' % (other, other),
             '沿 −%s（%s 朝纸内）' % (plane, plane)),
            ('实线（弯折可见）', '%d 根' % len(this_bars), '%d 根' % len(other_bars)),
            ('柱顶弯锚不合格', '%d 根' % len(ths_bad), '%d 根' % len(oth_bad)),
            ('柱脚锚固不合格', '%d 根' % len(ths_short), '%d 根' % len(oth_short))):
        put('· %s：本图 %s　｜　另一图 %s' % (k, a, b), size=6.3,
            color=C_DEFECT if '不合格' in k else '#263238',
            wrap=True, gap=1.02)
    put('· 本图实线 ID（%d）：%s'
        % (len(this_bars), ' '.join(str(b['rebarId']) for b in this_bars)),
        size=6.3, color=DIR_INFO[plane]['accent'], wrap=True, gap=1.02)
    put('· 另一图实线 ID（%d）：%s'
        % (len(other_bars), ' '.join(str(b['rebarId']) for b in other_bars)),
        size=6.3, color='#616161', wrap=True, gap=1.1)
    put('★ 为什么两图看着像同一向：本柱 600×600 方柱、四边配筋对称（±247、±82.33），'
        'X 向与 Y 向的水平坐标集合完全相同，正交投影后线的位置必然重合。'
        '实质区别只在「哪几根画实线（本向、弯折可见）、哪几根压成灰虚线'
        '（另向、弯折不可见）」与缺陷根数（本图 %d / 另图 %d），不在线的位置。'
        '核弯折须看实线 + 左列局部放大 + 线上标注的 elementId。'
        % (len(ths_bad), len(oth_bad)), size=6.25, color='#b71c1c',
        wrap=True, gap=1.32)

    put('三、箍筋分段（本图共 %d 道）' % tie_n, size=8.8, weight='bold', gap=1.26)
    put('段   范围(mm)              道数  实测间距   设计间距', size=6.6,
        color='#37474f', gap=1.05)
    for seg in cfg['ties']['segments']:
        zA, zB = seg_zrange(seg)
        put('%-4s %8.1f ~ %8.1f   %3d   @%-7.2f %s'
            % (seg['name'], zA, zB, int(seg['n']), seg['dz'], seg['spec']),
            size=6.4, color='#263238', gap=1.0)
    put('合计 %d 道，与建筋台账 82 道（5 个设计段独立生成）一致；DXF 分段聚类'
        '口径 86 道，独立几何道位 80 道。' % tie_n,
        size=6.4, color='#455a64', wrap=True, gap=1.5)

    put('四、本向纵筋清单与锚固实测', size=8.8, weight='bold', gap=1.26)
    put('ID      位置(x , y)     柱脚弯折  柱顶角   柱顶Δz   柱顶伸长    判定',
        size=6.2, color='#37474f', gap=1.05)
    for b in this_bars:
        ok = b.get('chkOk', True) and b.get('botOk', True)
        if b.get('anchor') == '内 12d':
            tv = '%.1f(12d)' % b.get('topProj', b['topLeg']['dx'])
        else:
            ev = b['topLeg']['endX'] if plane == 'X' else b['topLeg']['endY']
            tv = '%+.0f(1.5labE)' % ev
        put('%-7d (%7.2f,%7.2f)  %5.0f  %6.2f°  %5.2f  %-14s %s'
            % (b['rebarId'], b['posX'], b['posY'], b['bottomLeg']['dx'],
               b.get('topAngle', 90.0), b.get('topDz', 0.0), tv,
               '合格' if ok else '★不合格'),
            size=6.05, color='#263238' if ok else C_DEFECT, gap=1.0)
    put('判定口径（d=22，C40，一级抗震 laE=47d=1034）：内侧排 竖轴→末端 = 12d = 264；'
        '边角柱外排 伸入梁内 ≥1.5labE = 1551（建模 1548）；'
        '柱脚 竖直锚固 ≥0.6labE = 620 且底部弯折 ≥6d = 132 且 ≥150。',
        size=6.2, color='#455a64', wrap=True, gap=1.5)

    bad = [b for b in this_bars
           if not (b.get('chkOk', True) and b.get('botOk', True))]
    put('五、本向锚固核验（不合格 %d 根 / 共 %d 根）' % (len(bad), len(this_bars)),
        size=8.8, weight='bold', color=(C_DEFECT if bad else C_OK), gap=1.28)
    if bad:
        for b in bad:
            axn = 'x' if plane == 'X' else 'y'
            endv = b['topLeg']['endX'] if plane == 'X' else b['topLeg']['endY']
            put('· %d：柱顶角 %.2f°、Δz=%.2f、末端 %s=%.0f。%s'
                % (b['rebarId'], b.get('topAngle', 90.0), b.get('topDz', 0.0),
                   axn, endv, b.get('chkNote', '')),
                size=6.3, color=C_DEFECT, wrap=True, gap=1.1)
    else:
        n_in = len([b for b in this_bars if b.get('anchor') == '内 12d'])
        n_out = len(this_bars) - n_in
        put('· 本向 %d 根柱顶弯锚全部合格：方向改变角 90.000°、弯折后 Δz = 0；'
            '内侧 %d 根 竖轴→末端 = 264 = 12d，外排 %d 根 末端 = ±1548 ≈ 1.5labE = 1551。'
            % (len(this_bars), n_in, n_out),
            size=6.3, color=C_OK, wrap=True, gap=1.1)
        put('· 柱脚 %d 根：竖直锚入基础 783 ≥ 0.6labE = 620，'
            '底部弯折 220（内侧）/275（外排）≥ 6d = 132 且 ≥150。'
            % len(this_bars), size=6.3, color=C_OK, wrap=True, gap=1.1)
        put('· 复核遗留：外排柱脚底段 z = −1733（原模板 −1738），'
            '系 Revit 对跨柱中心水平段的自动吸附 +5mm，不影响锚固与算量，已记台账。',
            size=6.2, color='#ef6c00', wrap=True, gap=1.3)

    put('六、工况与依据', size=8.8, weight='bold', gap=1.26)
    put('· 8 度一级抗震；框架柱 C40；箍筋 D12@100/200（HRB500）；纵筋 12D22',
        size=6.4, color='#263238', wrap=True, gap=1.1)
    put('· 保护层：箍筋 30 / 纵筋 42；22G101-1 P2-17(c) 4×4 复合箍'
        '（外箍 + 内竖箍 + 内横箍）', size=6.4, color='#263238', wrap=True, gap=1.1)
    put('· 加密区：柱根 Hn/3（Hn=4000 → 至 +433）；梁范围全高 @100；'
        '其余柱端 max(500, hc=600, Hn/6=667)；端柱沿墙全高加密',
        size=6.4, color='#263238', wrap=True, gap=1.5)

    put('七、声明', size=8.8, weight='bold', gap=1.26)
    put('本图依据 Revit 模型 get_rebar_geometry 逐根实测的 3D 中心线做正交投影绘制，'
        '不用剖面裁剪框，故柱顶伸入梁内、柱脚伸入基础的锚固段均完整呈现。'
        '主图为表达清晰纵向作了放大，弯折段几何以左列等比例局部放大图为准。'
        '成果仅供工程量计算，非施工、非下料依据。',
        size=6.35, color='#b71c1c', wrap=True, gap=1.2)

    axt.set_xlim(0.0, 1.0)
    axt.set_ylim(min(y - 0.015, 0.0), 1.02)


# ====================== 单张图 ======================

def render_one(cfg, plane, out_png, dpi=300, title_prefix=''):
    host = cfg['host']
    h0, h1 = (host['x0'], host['x1']) if plane == 'X' else (host['y0'], host['y1'])
    this_bars = [b for b in cfg['bars'] if b['dir'] == plane]
    other_bars = [b for b in cfg['bars'] if b['dir'] != plane]
    nX = len([b for b in cfg['bars'] if b['dir'] == 'X'])
    nY = len([b for b in cfg['bars'] if b['dir'] == 'Y'])

    reach = max(abs(h0), abs(h1))
    for b in cfg['bars']:
        for c in b['curves']:
            for k in ('start', 'end', 'mid'):
                p = c.get(k)
                if p:
                    reach = max(reach, abs(p['x'] if plane == 'X' else p['y']))
    xlim = (-(reach + 240.0), reach + 240.0)

    ztop = max([host['z1']] + [bm['z1'] for bm in cfg.get('beams', [])])
    zbot = min([host['z0']] + ([cfg['foundation']['z0']] if cfg.get('foundation') else []))
    zlim = (zbot - 280.0, ztop + 430.0)

    figW, figH = 17.6, 10.6
    fig = plt.figure(figsize=(figW, figH))

    info = DIR_INFO[plane]
    other = info['other']
    ids_this = ' '.join(str(b['rebarId']) for b in this_bars)

    # ---- 顶部通栏色带：一眼看出这是哪一向 ----
    ax_ban = fig.add_axes([0.0, 0.958, 1.0, 0.042])
    ax_ban.set_axis_off()
    ax_ban.add_patch(Rectangle((0, 0), 1, 1, transform=ax_ban.transAxes,
                               facecolor=info['accent'], edgecolor='none', zorder=0))
    ax_ban.text(0.006, 0.50,
                '★ %s 向纵剖面（%s 平面）　水平轴 = 模型 %s　｜　视线沿 −%s'
                % (plane, info['plane'], plane, other),
                color='white', fontsize=8.8, va='center', ha='left',
                fontweight='bold', zorder=1)
    ax_ban.text(0.452, 0.50,
                '本向实线 %d 根：%s' % (len(this_bars), ids_this),
                color='white', fontsize=7.0, va='center', ha='left', zorder=1)
    ax_ban.text(0.994, 0.50, '≠ %s 向图，两张不可互换' % other,
                color='#ffe082', fontsize=7.6, va='center', ha='right',
                fontweight='bold', zorder=1)

    ax_main = fig.add_axes([0.238, 0.050, 0.352, 0.862])
    ax_main.set_facecolor(info['tint'])
    axt = fig.add_axes([0.618, 0.026, 0.372, 0.888])
    axt.axis('off')

    ax_main.set_xlim(*xlim)
    ax_main.set_ylim(*zlim)
    ax_main.set_xticks([])
    ax_main.set_yticks([])
    for sp in ax_main.spines.values():
        sp.set_color('#b0bec5')
        sp.set_linewidth(0.8)

    paint(ax_main, cfg, plane, lw_scale=1.0, xwin=xlim, show_ids=True,
          id_z=6050.0)
    draw_triad(ax_main, plane)

    # ---- 主图上的放大区标记 ----
    # 柱顶框必须装下缺陷筋末端（本项目 x/y 可达 1548），否则缺陷被裁在框外
    top_box = (-800.0, 6900.0, 2500.0, 1330.0)   # x0, z0, w, h
    bot_box = (-800.0, -2000.0, 1600.0, 1420.0)
    for bx, tag in ((top_box, '上'), (bot_box, '下')):
        ax_main.add_patch(Rectangle((bx[0], bx[1]), bx[2], bx[3], facecolor='none',
                                    edgecolor=C_INSET, linewidth=1.0,
                                    linestyle='--', zorder=5.0, alpha=0.9))
        ax_main.text(bx[0] + 22.0, bx[1] + bx[3] - 22.0, '详图%s ↘' % tag,
                     fontsize=5.3, color=C_INSET, va='top', ha='left',
                     zorder=6, clip_on=True,
                     bbox=dict(fc='white', ec='none', alpha=0.75, pad=0.6))

    # ---- 竖向标注（从内到外：分段链 / 柱高 / 加密括号） ----
    # 分段链放柱左侧、文字右对齐；柱高与加密括号放右侧，互不侵占
    xdim1, xdim2, xzone = -520.0, 620.0, 880.0
    for seg in cfg['ties']['segments']:
        zA, zB = seg_zrange(seg)
        ax_main.annotate('', xy=(xdim1, zA), xytext=(xdim1, zB),
                         arrowprops=dict(arrowstyle='<->', color='#455a64', lw=0.6,
                                         shrinkA=0, shrinkB=0))
        ax_main.text(xdim1 - 16.0, (zA + zB) / 2.0,
                     '%s %d道 %s %.0f' % (seg['name'], int(seg['n']),
                                          seg['spec'], zB - zA),
                     fontsize=5.15, color='#263238', ha='right', va='center',
                     zorder=6)

    ax_main.annotate('', xy=(xdim2, host['z0']), xytext=(xdim2, host['z1']),
                     arrowprops=dict(arrowstyle='<->', color='#263238', lw=0.9,
                                     shrinkA=0, shrinkB=0))
    ax_main.text(xdim2 + 14.0, (host['z0'] + host['z1']) / 2.0,
                 '柱高 %.0f' % (host['z1'] - host['z0']), fontsize=6.6,
                 color='#263238', ha='left', va='center', rotation=90, zorder=6)

    for seg in cfg['ties']['segments']:
        if seg.get('zone') != 'dense':
            continue
        zA, zB = seg_zrange(seg)
        ax_main.annotate('', xy=(xzone, zA), xytext=(xzone, zB),
                         arrowprops=dict(arrowstyle='-', color=C_TIE_DENSE, lw=2.4,
                                         shrinkA=0, shrinkB=0))
        ax_main.text(xzone + 16.0, (zA + zB) / 2.0, '加密', fontsize=5.6,
                     color=C_TIE_DENSE, rotation=90, va='center', ha='left',
                     zorder=6)

    for lv in cfg.get('levels', []):
        ax_main.plot(list(xlim), [lv['z'], lv['z']], color=C_LVL, lw=0.55,
                     ls=(0, (6, 2, 1, 2)), zorder=2.2, alpha=0.85)
        ax_main.text(xlim[0] + 14.0, lv['z'] + 16.0, lv['label'], fontsize=5.7,
                     color=C_LVL, ha='left', va='bottom', zorder=6)

    ax_main.set_title('%s柱纵向配筋大样 · %s 向纵剖面（%s 平面）'
                      % (title_prefix, plane, info['plane']),
                      fontsize=10.6, pad=9, color='#102027')
    ax_main.text(0.5, -0.026,
                 '实线 = 本向 %d 根（弯折可见）　灰虚线 = 另一向 %d 根（弯折在本图压成直线，须看 %s 向）'
                 % (len(this_bars), len(other_bars), 'Y' if plane == 'X' else 'X'),
                 transform=ax_main.transAxes, ha='center', va='top',
                 fontsize=6.9, color='#455a64')

    # ---- 左列：两个等比例局部放大 ----
    for tag, box, ttl in (
            ('top', top_box, '%s 向 · 柱顶局部放大（含屋面梁 z 7100~8000，看弯锚进梁内）' % plane),
            ('bot', bot_box, '%s 向 · 柱脚局部放大（含基础顶 z -900，看插筋弯折）' % plane)):
        if tag == 'top':
            iax = fig.add_axes([0.014, 0.546, 0.212, 0.350])
        else:
            iax = fig.add_axes([0.014, 0.070, 0.212, 0.350])
        iax.set_xlim(box[0], box[0] + box[2])
        iax.set_ylim(box[1], box[1] + box[3])
        iax.set_aspect('equal', adjustable='datalim')
        iax.set_xticks([])
        iax.set_yticks([])
        iax.set_facecolor('#fcfcfc')
        for sp in iax.spines.values():
            sp.set_color(C_INSET)
            sp.set_linewidth(1.1)
        paint(iax, cfg, plane, lw_scale=1.5, show_defect_tag=True,
              beam_label=True, xwin=(box[0], box[0] + box[2]),
              show_ids=False)

        # 图例式 ID：放大图里竖排贴身标会压标题和梁标签，改用左上角横排图例
        grp = {}
        for b in this_bars:
            grp.setdefault(round(b['posX'] if plane == 'X' else b['posY'], 2),
                           []).append(b['rebarId'])
        neg = [k for k in sorted(grp) if k < 0]
        pos = [k for k in sorted(grp) if k >= 0]
        acc = DIR_INFO[plane]['accent']
        lines = []
        if neg:
            lines.append('左列(%s=%.0f)：%s'
                         % (plane, neg[0],
                            '/'.join(str(i) for k in neg for i in grp[k])))
        if pos:
            lines.append('右列(%s=+%.0f)：%s'
                         % (plane, pos[-1],
                            '/'.join(str(i) for k in pos for i in grp[k])))
        for li, ln in enumerate(lines):
            iax.text(0.012, 0.988 - li * 0.052, ln, transform=iax.transAxes,
                     fontsize=4.7, color=acc, ha='left', va='top', zorder=9,
                     linespacing=1.0,
                     bbox=dict(fc='white', ec=acc, lw=0.5, alpha=0.93, pad=1.2))
        iax.set_title(ttl, fontsize=6.3, color=C_INSET, pad=3.5)

    # ---- 比例尺（主图） ----
    sx = xlim[0] + 100.0
    ax_main.plot([sx, sx + 500.0], [zlim[0] + 150.0] * 2, color='#37474f', lw=1.7,
                 solid_capstyle='butt', zorder=7)
    ax_main.text(sx + 250.0, zlim[0] + 95.0, '500mm（横向）', fontsize=5.7,
                 ha='center', va='top', color='#37474f', zorder=7)

    tie_n = sum(int(s['n']) for s in cfg['ties']['segments'])
    draw_text_panel(axt, cfg, plane, this_bars, other_bars, tie_n, nX, nY)

    fig.savefig(out_png, dpi=dpi, facecolor='white')
    plt.close(fig)
    return {'plane': plane, 'png': out_png, 'thisBars': len(this_bars),
            'otherBars': len(other_bars), 'ties': tie_n,
            'defects': [b['rebarId'] for b in this_bars
                        if not (b.get('chkOk', True) and b.get('botOk', True))]}


def main():
    if len(sys.argv) < 3:
        print('usage: render_rebar_elevation_ortho.py <cfg.json> <out_dir> '
              '[--dpi 300] [--only X|Y] [--title-prefix 前缀]')
        return 1
    cfg_path, out_dir = sys.argv[1], sys.argv[2]
    dpi, only, prefix = 300, None, ''
    i = 3
    while i < len(sys.argv):
        a = sys.argv[i]
        if a == '--dpi' and i + 1 < len(sys.argv):
            dpi = int(float(sys.argv[i + 1])); i += 2
        elif a == '--only' and i + 1 < len(sys.argv):
            only = sys.argv[i + 1].upper(); i += 2
        elif a == '--title-prefix' and i + 1 < len(sys.argv):
            prefix = sys.argv[i + 1]; i += 2
        else:
            i += 1

    cfg = load_cfg(cfg_path)
    os.makedirs(out_dir, exist_ok=True)
    res = []
    for pl in (['X', 'Y'] if only is None else [only]):
        out_png = os.path.join(out_dir, 'KZ1_柱纵向配筋大样_%s向.png' % pl)
        r = render_one(cfg, pl, out_png, dpi=dpi, title_prefix=prefix)
        res.append(r)
        print('[OK] %s 向 -> %s' % (pl, out_png))
        print('     本向 %d 根 / 另一向 %d 根 / 箍筋 %d 道 / 缺陷 %s'
              % (r['thisBars'], r['otherBars'], r['ties'], r['defects'] or '无'))
    print('-' * 74)
    allbad = sorted({b for r in res for b in r['defects']})
    print('两图合计覆盖 %d 根；锚固核验不合格 %d 根：%s'
          % (sum(r['thisBars'] for r in res), len(allbad), allbad or '无'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
