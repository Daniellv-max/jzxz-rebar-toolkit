# 柱顶 z 向收口闸门（gate_column_top.py）— 补齐 R1~R5 不看 z 的漏洞

## 为什么单独立这道闸门
- `gate_column.py` 的 R1~R5 **只在 x/y 截面平面判**「纵筋是否被箍圈住」，不查 z。
- `compare_geometry` 的期望几何由建模参数反推（同源）→ 只能证明「建得和参数一致」，
  **不能证明参数对**（与「箍筋包覆闸门」条同源认知）。
- 实测事故：柱顶 `z_bend` 取 7900 → 纵筋顶面 7911，顶箍（中心 7950，底面 7944）
  悬空 **33mm**，而包覆闸门 9/9 PASS、几何比对 108/108 PASS。

## 派生式（顶箍优先）
```
z_bend = 柱顶 − 50 − d_tie/2 − d_bar/2      （D22+D12, 8000: 7933）
```
不要用保护层直算（7947 → 与顶箍底面 7944 冲突）。

## 用法
```
python E:\jzxz\Settings\IsolatedPython\AiScripts\gate_column_top.py 522391 522393 ... \
    --colTop 8000 --beamBot 7100 --minVProj 616 --expectTopBars 12 --out gate_top.json
python gate_column_top.py --json spec.json     # 离线回归
```
退出码 1 = FAIL = 阻塞。

判据 T1~T6 见 `column-rebar-spec/references/top-tie-contact-gate.md`。

## 取数坑
- 纵筋 z 取 `get_rebar_geometry` 全部曲线的最大 z（= 弯折水平段中心线 z）。
- 箍筋顶道 z：`z0 + (numberOfBarPositions − 1) × REBAR_ELEM_BAR_SPACING(ft×304.8)`
  —— `get_rebar_geometry` 只返第 0 根。
- `get_element_solid_geometry` 对 rebar 无实体（solidCount 0）。
- 中间层柱：纵筋顶面 > 柱顶 → T2/T3/T4 不适用，只判 T1。
