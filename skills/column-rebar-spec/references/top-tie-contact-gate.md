# 柱顶收口闸门（z 向，2026-12-18 事故固化）

## 事故机制
`gate_column.py` 的 R1~R5 只按 x/y 截面平面判「纵筋是否被箍圈住」，**完全不看 z**。
compare_geometry 的期望几何由同一套建模参数反推（同源），也证明不了参数对。
v1 取 `z_bend = 7900` → 纵筋顶面 7911、顶箍中心 7950（底面 7944）→ **悬空 33mm**，
但包覆闸门 9/9 全绿、几何比对 108/108 全绿。

## 派生规则（顶箍优先，箍筋在外层）
```
z_bend = 柱顶 − 50（末道箍距柱顶） − d_tie/2 − d_bar/2
D22 + D12, 柱顶 8000:  8000 − 50 − 6 − 11 = 7933
```
- 弯折点 z = 弯折水平段中心线 z = 纵筋顶面中心。
- 纵筋顶面 `z_bend + d_bar/2` 与顶箍底面 `z_topTie − d_tie/2` 相切（gap ≤ 1mm）。
- **不得由保护层直算取 7947**（与顶箍底面 7944 冲突 3mm）。

## 输入≠输出铁律
`create_rebar_from_curves` 后必须逐根回读与输入/计划比对，`|Δz| > 0.5mm` 即判为
Revit 约束求解器静默改写（本项目实测 7947→7933、平面 ±12 共 62/108 根），
须标定补偿并把偏差表写进台账。**标定必须覆盖最终采用的边界值**（柱顶/柱脚、首末道箍），
不得只标中值——单点 7900 恰好通过正是漏检原因。

## 闸门
```
python E:\jzxz\Settings\IsolatedPython\AiScripts\gate_column_top.py <hostIds...> \
  --colTop 8000 --beamBot 7100 --minVProj 616 --expectTopBars 12 --out out.json
```
退出码 1 = FAIL = 阻塞（不得进入检查视图 / 验收 / 交付）。

| 判据 | 内容 |
|---|---|
| T1 | `gap = (z_topTie − d_tie/2) − (z_barTop + d_bar/2) ≤ 1.0` → gap > tol FAIL「顶箍脱离纵筋」 |
| T2 | `colTop − (z_barTop + d_bar/2) ≥ 42`（30 保护层 + D12） |
| T3 | `|colTop − z_topTie − 50| ≤ 2`（条目 16 首末道箍距柱边 50） |
| T4 | G1 方向改变角 90°±1°、G2 Δz ≤ 0.5mm（无弯折尾段 → 中间层柱，不适用） |
| T5 | 顶层组纵筋顶面标高极差 ≤ 1mm |
| T6 | 可选：竖向投影 ≥ minVProj、顶层组根数 = expectTopBars |

取数：
- 纵筋 z 取 `get_rebar_geometry` 全部曲线最大 z（弯折水平段中心）。
- 箍筋顶道 z = `z0 + (numberOfBarPositions − 1) × REBAR_ELEM_BAR_SPACING(ft→mm)`
  （`get_rebar_geometry` 只返第 0 根，不得只取首根）。
- `get_element_solid_geometry` 对 rebar 无实体（solidCount=0），不用。

与 `gate_column.py`（R1~R5 截面平面包覆）**互补，两道都要跑**。

## 离线回归
`gate_column_top.py --json spec.json`，cases 字段：
`colTop / barTopCenter / barD / tieTopCenter / tieD / nTopBars / spreadTop / bend`
已固化反例：
- z7900 → gap 33 FAIL
- 84.72° → T4 FAIL
- tieTop 7900 → T3 FAIL
- cover 29 → T2 FAIL
- 纵筋穿出柱顶（中间层）→ 只判 T1 PASS

## 视图层
柱顶等比例局部放大图必须能看见「顶箍 + 纵筋顶面」相切，不得只判长度；
角度以 `get_rebar_geometry` 回读为准。
