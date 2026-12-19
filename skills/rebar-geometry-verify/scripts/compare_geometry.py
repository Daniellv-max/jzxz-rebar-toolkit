# -*- coding: utf-8 -*-
"""几何集合比对（通用）：期望几何 vs 模型实测几何。

为什么需要它
------------
批量建筋后 elementId 的分配顺序与创建顺序不一定一致（多对象、多道布置、事务重排都会打乱），
按 id 逐根比对会得到大量假差异。正确做法是**按几何做集合一一匹配**：
遍历期望集，在实测集里找"曲线段数相同 + 逐点偏差 <= 容差"的那一根，命中即配对。

输入格式（自动识别，回填时原样保留外层结构）
--------------------------------------------
A) {"bars": [ {...}, ... ]}      <- 最常见（cfg 文件直接可用）
B) [ {...}, ... ]

每根 bar 至少要有 curves；id / dir 可选：
  {"rebarId":549578, "dir":"X",
   "curves":[{"type":"line","start":{"x":..,"y":..,"z":..},"end":{...}},
             {"type":"arc","start":{...},"mid":{...},"end":{...}}]}
点也接受 [x,y,z] 数组；type 省略按 line 处理。

用法
----
  python compare_geometry.py <expected.json> <actual.json> [选项]

选项
----
  --tol 1.0             容差 mm（默认 1.0）
  --no-dir              不按 dir 限定同方向配对（默认两侧 dir 都齐全时才限定）
  --no-reverse          不允许曲线反向匹配（默认允许：同一形状建反方向也算吻合）
  --detail              强制打印完整报告
  --json                stdout 追加 JSON 摘要
  --backfill OUT.json   把实测 id 回填到期望集（保留原外层结构）
  --report OUT.txt      把完整报告写文件

未匹配项的解释
--------------
每个未匹配期望筋给出"最近偏差 / 最近实测 id"以及"忽略方向后的最近偏差"，据此分辨：
  ① 只差几毫米       -> 查补偿量 / 取整口径
  ② 差几十~几百毫米  -> 查锚固长度口径 / 轴位
  ③ 差上千毫米       -> 少建 / 建错位置 / 曲线形状不同
  ④ 忽略方向后能对上 -> 方向标签不一致，试 --no-dir

退出码
------
  0 = 全匹配且最大偏差 <= tol    1 = 有未匹配或超容差    2 = 输入/参数错误
"""
from __future__ import annotations

import argparse
import json
import os
import sys


# ---------------------------------------------------------------- 规范化

def _pt(p):
    if p is None:
        return None
    if isinstance(p, (list, tuple)):
        if len(p) < 3:
            return (float(p[0]), float(p[1]), 0.0)
        return (float(p[0]), float(p[1]), float(p[2]))
    return (float(p.get('x', 0.0)), float(p.get('y', 0.0)), float(p.get('z', 0.0)))


def _norm_curve(c):
    t = str(c.get('type') or c.get('kind') or c.get('shape') or 'line').lower()
    return {
        'type': 'arc' if t.startswith('arc') else 'line',
        'start': _pt(c.get('start') if 'start' in c else c.get('p0')),
        'mid': _pt(c.get('mid') if 'mid' in c else c.get('pMid')),
        'end': _pt(c.get('end') if 'end' in c else c.get('p1')),
    }


def _bbox(curves):
    xs, ys, zs = [], [], []
    for c in curves:
        for k in ('start', 'mid', 'end'):
            p = c[k]
            if p is None:
                continue
            xs.append(p[0])
            ys.append(p[1])
            zs.append(p[2])
    if not xs:
        return None
    return (min(xs), min(ys), min(zs), max(xs), max(ys), max(zs))


def load_container(path):
    """返回 (bars 列表, 写回函数)。写回函数保留原外层结构。"""
    with open(path, encoding='utf-8') as f:
        data = json.load(f)

    key = None
    if isinstance(data, dict):
        for k in ('bars', 'rebar', 'rebars', 'items', 'data', 'elements'):
            if isinstance(data.get(k), list):
                key, bars = k, data[k]
                break
        else:
            raise SystemExit('输入文件 %s 里找不到 bars/[列表] 字段' % path)
    elif isinstance(data, list):
        bars = data
    else:
        raise SystemExit('输入文件 %s 结构无法识别' % path)

    out = []
    for i, b in enumerate(bars):
        if not isinstance(b, dict):
            raise SystemExit('bars[%d] 不是对象' % i)
        dirn = b.get('dir') or b.get('direction') or b.get('axis') or b.get('plane')
        cs = b.get('curves') or b.get('geometry') or b.get('centerline') or []
        nc = [_norm_curve(c) for c in cs]
        out.append({
            'id': b.get('rebarId', b.get('id', b.get('elementId', i))),
            'dir': (str(dirn) if dirn is not None else None),
            'curves': nc,
            'bbox': _bbox(nc),
            'raw': b,
        })

    def writer(dest, bars_list):
        payload = bars_list if key is None else dict(data, **{key: bars_list})
        with open(dest, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)

    return out, writer


# ---------------------------------------------------------------- 偏差

def _axis_dev(p1, p2):
    return max(abs(a - b) for a, b in zip(p1, p2))


def seg_dev(c1, c2):
    if c1['type'] != c2['type']:
        return None
    d = 0.0
    for k in ('start', 'mid', 'end'):
        p1, p2 = c1[k], c2[k]
        if (p1 is None) != (p2 is None):
            return None
        if p1 is None:
            continue
        d = max(d, _axis_dev(p1, p2))
    return d


def curves_dev(a, b):
    if len(a) != len(b):
        return None
    m = 0.0
    for c1, c2 in zip(a, b):
        d = seg_dev(c1, c2)
        if d is None:
            return None
        if d > m:
            m = d
    return m


def reverse_curves(curves):
    """整根反向：段序反转 + 每段 start/end 互换（mid 不变）。"""
    return [{'type': c['type'], 'start': c['end'], 'mid': c['mid'], 'end': c['start']}
            for c in reversed(curves)]


def best_dev(exp, act, allow_reverse):
    cands = [curves_dev(exp, act)]
    if allow_reverse:
        cands.append(curves_dev(exp, reverse_curves(act)))
    best = None
    for idx, d in enumerate(cands):
        if d is None:
            continue
        if best is None or d < best[0]:
            best = (d, idx == 1)
    return best


def bbox_ok(b1, b2, tol):
    """包围盒预筛：任一轴 min/max 之差都 > tol 则必不可能匹配。"""
    if b1 is None or b2 is None:
        return True
    return all(abs(b1[i] - b2[i]) <= tol for i in range(6))


# ---------------------------------------------------------------- 匹配

def _nearest(e, act_bars, dir_strict, allow_reverse):
    """该期望筋到实测集的最小偏差（不设上限），用于解释未匹配原因。"""
    best = None
    for a in act_bars:
        if dir_strict and e['dir'] != a['dir']:
            continue
        if len(e['curves']) != len(a['curves']):
            continue
        b = best_dev(e['curves'], a['curves'], allow_reverse)
        if b is None:
            continue
        if best is None or b[0] < best[0]:
            best = (b[0], a['id'], b[1])
    return best


def match(exp_bars, act_bars, tol, use_dir, allow_reverse):
    dir_strict = (bool(use_dir)
                  and all(b['dir'] for b in exp_bars)
                  and all(b['dir'] for b in act_bars))

    cand = []
    for i, e in enumerate(exp_bars):
        for j, a in enumerate(act_bars):
            if dir_strict and e['dir'] != a['dir']:
                continue
            if len(e['curves']) != len(a['curves']):
                continue
            if not bbox_ok(e['bbox'], a['bbox'], tol):
                continue
            b = best_dev(e['curves'], a['curves'], allow_reverse)
            if b is None:
                continue
            if b[0] <= tol:
                cand.append((b[0], i, j, b[1]))

    # 贪心：偏差小的优先锁定，保证一一配对
    cand.sort(key=lambda x: (x[0], x[1], x[2]))
    used_e, used_a = set(), set()
    pairs = []
    for d, i, j, revd in cand:
        if i in used_e or j in used_a:
            continue
        used_e.add(i)
        used_a.add(j)
        pairs.append({'expected_index': i, 'actual_index': j,
                      'expected_id': exp_bars[i]['id'], 'actual_id': act_bars[j]['id'],
                      'dir': exp_bars[i]['dir'] or act_bars[j]['dir'],
                      'segments': len(exp_bars[i]['curves']),
                      'max_dev': round(d, 4), 'reversed': revd})
    pairs.sort(key=lambda p: p['expected_index'])

    unmatched = []
    for i in range(len(exp_bars)):
        if i in used_e:
            continue
        e = exp_bars[i]
        nb = _nearest(e, act_bars, dir_strict, allow_reverse)
        nfree = _nearest(e, act_bars, False, allow_reverse) if dir_strict else None
        unmatched.append({
            'index': i, 'id': e['id'], 'dir': e['dir'],
            'segments': len(e['curves']),
            'nearestDev': None if nb is None else round(nb[0], 4),
            'nearestId': None if nb is None else nb[1],
            'nearestReversed': None if nb is None else nb[2],
            'nearestDevIgnoringDir': None if nfree is None else round(nfree[0], 4),
            'nearestIdIgnoringDir': None if nfree is None else nfree[1],
        })

    return {
        'dir_strict': dir_strict,
        'pairs': pairs,
        'unmatched_expected': unmatched,
        'unused_actual': [{'index': j, 'id': act_bars[j]['id'], 'dir': act_bars[j]['dir'],
                           'segments': len(act_bars[j]['curves'])}
                          for j in range(len(act_bars)) if j not in used_a],
    }


# ---------------------------------------------------------------- 输出

def _verdict(u, tol):
    nd, nfree = u['nearestDev'], u['nearestDevIgnoringDir']
    if nd is None:
        if nfree is not None:
            return '方向标签不一致（忽略方向只差 %.3f mm）-> 试 --no-dir' % nfree
        return '实测集里没有同段数同类型的曲线 -> 少建 / 曲线形状不同'
    if nd <= tol * 5:
        return '形状对、只差 %.3f mm -> 查补偿量 / 取整口径' % nd
    if nd <= tol * 200:
        return '差 %.1f mm -> 查锚固长度口径 / 轴位' % nd
    return '差 %.1f mm -> 少建 / 建错位置 / 曲线形状不同' % nd


def build_report(res, exp_n, act_n, tol, path_e, path_a):
    L = ['=' * 96, '几何集合比对报告', '=' * 96,
         '期望文件 : %s  (%d 根)' % (path_e, exp_n),
         '实测文件 : %s  (%d 根)' % (path_a, act_n),
         '容差     : %.3f mm     方向限定: %s' % (tol, '是' if res['dir_strict'] else '否'),
         '-' * 96]
    ok = (not res['unmatched_expected']) and len(res['pairs']) == exp_n
    maxd = max([p['max_dev'] for p in res['pairs']], default=0.0)
    L.append('匹配 %d / 期望 %d ；未匹配 %d ；实测未用 %d ；已匹配最大偏差 %.4f mm'
             % (len(res['pairs']), exp_n, len(res['unmatched_expected']),
                len(res['unused_actual']), maxd))
    L.append('结论：%s' % ('全部吻合（几何正确）' if ok else '存在未匹配项，见下方判断列'))
    L.append('-' * 96)
    L.append('%-5s %-16s %-16s %-6s %-5s %-11s %s'
             % ('#', '期望 id', '实测 id', '方向', '段数', '最大偏差', '备注'))
    for n, p in enumerate(res['pairs'], 1):
        L.append('%-5d %-16s %-16s %-6s %-5d %-11.4f %s'
                 % (n, p['expected_id'], p['actual_id'], p['dir'] or '-',
                    p['segments'], p['max_dev'], '曲线反向' if p['reversed'] else ''))

    if res['unmatched_expected']:
        L.append('-' * 96)
        L.append('未匹配的期望钢筋（看"最近偏差"与"判断"列定性）：')
        L.append('  %-5s %-16s %-6s %-5s %-12s %-14s %s'
                 % ('idx', '期望 id', '方向', '段数', '最近偏差', '最近实测 id', '判断'))
        for u in res['unmatched_expected']:
            nds = '-' if u['nearestDev'] is None else '%.4f' % u['nearestDev']
            nid = '-' if u['nearestId'] is None else str(u['nearestId'])
            L.append('  %-5d %-16s %-6s %-5d %-12s %-14s %s'
                     % (u['index'], u['id'], u['dir'] or '-', u['segments'],
                        nds, nid, _verdict(u, tol)))

    if res['unused_actual']:
        L.append('-' * 96)
        L.append('实测里多出来的钢筋（可能多建 / 重复实体 / 期望集不全）：')
        for u in res['unused_actual']:
            L.append('  idx=%-4d id=%-16s dir=%-6s 段数=%d'
                     % (u['index'], u['id'], u['dir'] or '-', u['segments']))
    L.append('=' * 96)
    return '\n'.join(L), ok, maxd


def backfill(res, exp_bars, writer, out_path):
    """把实测 id 回填到期望集：rebarId <- 实测 id；原期望 id 存 rebarIdExpected。"""
    for p in res['pairs']:
        bar = exp_bars[p['expected_index']]['raw']
        orig = bar.get('rebarId', bar.get('id'))
        if orig is not None:
            bar['rebarIdExpected'] = orig
        bar['rebarId'] = p['actual_id']
        bar['geomMaxDev'] = p['max_dev']
        if p['reversed']:
            bar['geomReversed'] = True
    writer(out_path, [b['raw'] for b in exp_bars])


# ---------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(description='几何集合比对：期望几何 vs 模型实测几何')
    ap.add_argument('expected')
    ap.add_argument('actual')
    ap.add_argument('--tol', type=float, default=1.0)
    ap.add_argument('--no-dir', action='store_true')
    ap.add_argument('--no-reverse', action='store_true')
    ap.add_argument('--detail', action='store_true')
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--backfill')
    ap.add_argument('--report')
    a = ap.parse_args(argv)

    if a.tol <= 0:
        print('容差必须为正数', file=sys.stderr)
        return 2
    for p in (a.expected, a.actual):
        if not os.path.isfile(p):
            print('文件不存在：%s' % p, file=sys.stderr)
            return 2

    exp_bars, writer = load_container(a.expected)
    act_bars, _ = load_container(a.actual)
    if not exp_bars or not act_bars:
        print('期望集或实测集为空', file=sys.stderr)
        return 2

    res = match(exp_bars, act_bars, a.tol, not a.no_dir, not a.no_reverse)
    text, ok, maxd = build_report(res, len(exp_bars), len(act_bars), a.tol,
                                  a.expected, a.actual)

    if a.detail or not a.json:
        print(text)
    else:
        print('匹配 %d/%d ；未匹配 %d ；已匹配最大偏差 %.4f mm ；%s'
              % (len(res['pairs']), len(exp_bars), len(res['unmatched_expected']),
                 maxd, 'PASS' if ok else 'FAIL'))

    if a.report:
        with open(a.report, 'w', encoding='utf-8') as f:
            f.write(text)
        print('报告已写入：%s' % a.report)

    if a.backfill:
        if len(res['pairs']) != len(exp_bars):
            print('存在未匹配项，已跳过回填（避免写入错误 id）', file=sys.stderr)
        else:
            backfill(res, exp_bars, writer, a.backfill)
            print('已回填实测 id：%s' % a.backfill)

    if a.json:
        print(json.dumps({
            'expectedFile': a.expected, 'actualFile': a.actual, 'tol': a.tol,
            'expectedCount': len(exp_bars), 'actualCount': len(act_bars),
            'matchedCount': len(res['pairs']),
            'unmatchedCount': len(res['unmatched_expected']),
            'unusedActualCount': len(res['unused_actual']),
            'maxDev': round(maxd, 4), 'dirStrict': res['dir_strict'], 'pass': bool(ok),
            'pairs': res['pairs'],
            'unmatchedExpected': res['unmatched_expected'],
            'unusedActual': res['unused_actual'],
        }, ensure_ascii=False, indent=1))

    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
