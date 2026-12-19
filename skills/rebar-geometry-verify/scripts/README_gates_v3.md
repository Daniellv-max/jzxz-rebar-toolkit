# 钢筋闸门脚本（v3.1，2026-12-19 通用性修复）

## 权威位置

脚本**只维护一份**，在：

```
E:\jzxz\Settings\IsolatedPython\AiScripts\
```

本目录里的 `check_rebar_enclosure.py` 是**柱类兼容副本**，仅为追溯旧台账，不承载新逻辑。
执行时请一律调用上面那个目录里的文件。

## 脚本清单与适用性

| 文件 | 构件 | 构件轴 → 截面平面 | 适用性要点 |
|---|---|---|---|
| `rebar_gate_core.py` | 共用内核 | — | 按「沿构件轴跨度」分类（不看曲线条数）；截面平面参数化；纵筋半径逐根；R1~R5；`bend_tails`（角/Δx/Δy/Δz/水平投影）+ `bend_tails_general`（最长段作参考方向，斜向构件用） |
| `gate_column.py` | 柱（KZ/芯柱/梁上柱/端柱/梯柱 TZ） | z → (x,y) | **普通层柱**：柱脚弯锚、柱顶不弯；**屋面层/顶层柱**：柱顶 90° 弯锚、纵筋 5 段 → 仍按沿 Z 跨度认纵筋。不适用：圆柱/异形柱/螺旋箍/斜柱/开口箍（needs_manual） |
| `gate_beam.py` | 梁（KL/WKL/L/XL/JL/LL/TL） | x → (y,z)；y → (x,z) | 梁轴自动识别；旧脚本写死 XY → 梁箍 YZ 退 needs_manual 且仍返 ok=True（静默 PASS）。吊筋/弯起筋 → other 人工复核 |
| `gate_wall.py` | 剪力墙墙身 + 边缘构件 | 墙轴 x/y（**缺省自动识别**） | **排数 = 墙厚方向**（垂直于墙轴的水平轴 `other`）竖向筋簇数（双排=2），与 `--rows` 比对；沿墙长轴位数另报 `axis_count`；水平筋按 z 聚类 → `layers`；`--edge` 按 **z 轴**走 R1~R5；`--bend` 列尾段 |
| `gate_slab.py` | 楼板/屋面板/板带/悬挑板/平台板 | 面法向 z | 板**无箍**，不走 R1~R5：分布轴（`verify_axis_family.py` 分族）+ 覆盖完整性（`check_slab_cover.py` 三维梁带）+ 根数清点（差数≠0 阻塞）；`--bend` 列尾段 |
| `gate_foundation.py` | 独立基础/承台底板 | 同上 | 底板网两道闸门 + 减短 10% 分组（整长/0.9 倍，四边最外侧不得减短；`--base-len <2500` → **NOT_APPLICABLE 不适用**；`--outer-ok` 缺省 → **UNDETERMINED 不可判定**）+ 柱插筋 0.6laE / 90° / Δz=0 / 15d；`--bend` 列尾段。桩顶嵌入等超出原文 → 人工判「不可判定」 |
| `gate_stair.py` | 梯板/平台板/梯梁 TL/梯柱 TZ | 梯板：斜面；TZ z；TL 按梁轴 | 梯板纵筋必须沿斜面平行（方向角≈0 即水平 → FAIL）；TZ 全高加密、允许非复合箍；TL 按梁平面；`--bend` 列尾段（梯板用 `bend_tails_general`） |
| `gate_column_top.py` | 柱顶收口（z 向 T1~T6） | z | T1 顶箍不悬空 / T2 纵筋顶面保护层 / T3 顶箍距柱顶 / T4 顶层弯折 90°+Δz=0 / T5 顶面标高一致 / T6 竖向投影+根数。**`--minCover` 缺省 None**：给 `--cover` → `minCover = cover + 该柱回读 tieD`（逐柱）；都不给 → T2 记「不可判定」且 **ok=False 阻塞** |
| `check_rebar_dist_axis.py` | 跨构件分布轴（旧通用版） | — | 筋径从 `barTypeName` 解析（`--dia` 兜底），不再硬编码 12.0；带弯折族请用 `verify_axis_family.py` |
| `verify_axis_family.py` | 分布轴分族复算 | — | 分布轴 = Z 才 FAIL；带弯折族豁免 zspan；筋径从 barTypeName 解析 |
| `check_slab_cover.py` | 覆盖完整性 | — | 三维梁带避让（六个数 bbox） |

## 判据 R1~R5（不变）

- **R1** 每根纵筋必须被至少一条箍筋圈住（纵筋截面整体落在箍中心线内，容差 0.5mm）
- **R2（核心）** 每条矩形封闭箍的**每个转角**必须正好包住一根纵筋（中心到两条箍中心线距离均 = 箍半径 + 该纵筋半径，容差 2mm）
- **R3** 拉筋 / 单支箍（一维退化，min(w,h) < 30mm）：两个端头各须有一根纵筋
- **R4** 异形箍 / 斜放箍（取不到 2 竖边 + 2 横边）→ `needs_manual`，不判 FAIL 但须人工复核
- **R5** 信息项：每箍包住几根、每根被哪几条箍包住、各角偏差

退出码：0 = 无 FAIL；1 = FAIL（阻塞：不得进入检查视图 / 验收 / 交付）；2 = 输入错。

## 2026-12-19 通用性修复（7 项，已回归）

1. `gate_wall --rows` 语义改为「墙厚方向簇数」，另报 `axis_count`；
2. `gate_wall --axis` 缺省自动识别；
3. `gate_wall --edge` 改传 `"z"`；
4. `gate_wall/gate_slab/gate_stair/gate_foundation` 均补 `--bend`（原 docstring 写了但 argparse 没有）；`gate_stair` docstring 的 `--rise/--run` 改 `--slope`；
5. `gate_foundation.check_len_groups` 增 `--base-len`（<2500 → NOT_APPLICABLE）、`--outer-ok` 缺省 None → UNDETERMINED；
6. `gate_column_top --minCover` 缺省 None，`--cover` 推导 `cover + tieD`，未给 → T2 不可判定且 ok=False；
7. `check_rebar_dist_axis` 筋径解析（`--dia` 兜底）；`core.bend_tails` 增 dx/dy + 新增 `core.bend_tails_general`。

## 回归测试

- `C:\Users\Administrator\Documents\jzxz_AIWorkSpace\柱钢筋重建_一层\test_rebar_gates_v3.py`
  （旧 9 例通用自测 + 本案 v2 一层柱 9 根离线复算 + 顶层柱 5 段 / 梁 YZ / 混合直径 / 墙排数 / 板根数 / 基础减短 / 梯板斜面 共 8 组新用例）→ ALL OK。
- `C:\Users\Administrator\Documents\jzxz_AIWorkSpace\闸门通用性体检\test_gates_generic_v4.py`
  （D1~D9：墙排数新语义 / `--edge` z / 墙轴自动识别 / 四脚本 `--bend` / `bend_tails` dx-dy 与斜向构件 / 减短分组不适用与不可判定 / minCover 口径 / 筋径解析）→ ALL OK。
- `…\闸门通用性体检\test_coltop_offline_v4.py`（`gate_column_top` 6 个反例用例 + `--cover` 推导口径）。
