---
name: 剪力墙钢筋建模与验收规范（操作版）
description: 建筑学长（Revit）中剪力墙墙身、约束边缘构件（YBZ/GBZ/FBZ/AZ）、连梁 LL/LLk、暗梁 AL、边框梁 BKL、洞口补强钢筋的建模与模型验收操作手册。当任务涉及创建、修改或核对剪力墙水平/竖向分布筋、拉结筋（梅花/矩形）、墙下附加竖向筋、墙端弯折方向、端柱与暗柱处锚固、墙顶收头、洞口补强、或对已建剪力墙钢筋做验收时使用。**权威原文为 E:\建筑学长\建模和验收规范\剪力墙钢筋建模和验收规范.md（74 条 + G1~G5），开工前必须 FileIO_Read 原文，本技能只是可执行版，两者不一致以原文为准。** 内含 2026-12-19 剪力墙 Q1 四片墙实测踩坑：端柱处水平筋弯折必须在水平面内（22G101-1 2-20，向上 +Z 是错的）、腿长吸附 175~187→181、水平筋与拉筋同标高被静默推 12mm、上层直筋轴位 −12mm 不可补偿、拉筋 shape36 常量、HRB500 需 6d 弯弧、gate_wall --rows 口径（2026-12-19 已修为墙厚方向簇数）、check_rebar_enclosure 不得跨构件套用、墙类必须补平面检查视图。
metadata:
  origin: ai-generated
  updated: 2026-12-19
  spec_source: E:\建筑学长\建模和验收规范\剪力墙钢筋建模和验收规范.md
  reference: references/wall-rebar-pitfalls.md
---

# 剪力墙钢筋建模与验收规范（操作版）

**权威原文（判定依据）**：`E:\建筑学长\建模和验收规范\剪力墙钢筋建模和验收规范.md` —— **74 条 + G1~G5**。
本技能是**可执行版**：原文给「取什么值 + 依据（GB 50010 / GB 50666 / 22G101 页码）」，本技能给「怎么建、怎么核、坑在哪」。两者不一致**以原文为准**；图纸与规范/图集冲突**以图纸为准**。

**强制前置（每次任务，两次读）**：
- 第 1 次（预读，动手建模前）：`FileIO_Read(原文)` + `GetSkillKnowledge("rebar-geometry-verify")` + `GetSkillKnowledge("rebar-bend-angle-rule")`
- 第 2 次（复读，视图建完、填验收表前）：**重新** `FileIO_Read(原文)`，重核适用条目清单、逐条挂证据。
- 视图层：`GetSkillKnowledge("rebar-section-check-view")`。

---

## 阶段 0 · 开工前必须确认的工况（缺一项不得建模）

| 项 | 取值来源 | 影响 |
|---|---|---|
| 墙厚 bw | 图纸 / 墙 bbox | ≤400 双排；400~700 三排；>700 四排（条目 1） |
| 抗震等级 | 总说明 | 分布筋最小配筋率 0.25%/0.20%（条目 2、4）；连梁箍筋加密区 2.0hb / 1.5hb（条目 37） |
| 保护层 | 总说明 | 条目 66；同时核**模型 commonCover 参数**是否等于设计值（不一致记待核） |
| 水平/竖向分布筋 | 平法标注（如 `D12@200 双排`） | 层位、间距、排数；**@100/200 必须拆两段** |
| 拉筋 | 标注（如 `D12@500 梅花形`） | 排布方式（4a@4b 梅花 / 3a@3b 矩形）、钩 135°、平直段 max(10d,75) |
| 附加竖向筋 | 图纸文字 + 大样 | **文字与大样冲突时文字优先并记待设计确认** |
| 边缘构件类型 | 图纸（YBZ / GBZ / FBZ / AZ） | 条目 21~33；**非阴影区 lc 图纸未给 → 不可判定** |
| 端柱 | 是否框架柱兼作端柱 | 端柱构造同框架柱（条目 28）；箍筋全高加密按图纸范围判 |
| 连梁 / 暗梁 / 边框梁 | 模型是否有 LL/LLk/AL/BKL | 无则条目 34~49 不适用（须给出证据：framing 名称清单） |
| 洞口 | 墙的 volume / faceCount（=bbox 体积且 faceCount=6 → 无洞口） | 条目 50~55 |
| 墙的起止标高、与相邻梁/板关系 | 模型 bbox + 梁 bbox | 墙底生根、墙顶收头、上下墙分层处竖筋连续性 |
| 层位关系 | 图纸说明 | 「水平筋置于竖向筋外侧」→ 水平筋中心在竖向筋中心外 12 mm（D12+D12 半径和） |

## 阶段 1 · 建模（先方法层，再动手）

1. **读 `rebar-geometry-verify`**：列弯折平面族清单 → 拿宿主真实几何 → 单根代表单元 3 段折线法 + **两步标定**。
2. **弯折平面族（墙类必列全）**：
   - 水平分布筋端部弯折 → **在水平面（XY）内**（见下「坑 1」）
   - 竖向分布筋底部弯入基础/梁 → 在**竖直面**内（沿墙轴 X）
   - 附加竖向筋底部弯折 → 同上
   - 拉筋 135° 钩 → 在垂直于主线的平面
   → 一族至少一张图：立面（XZ）+ **平面（XY，每层一张）** + 横剖面（YZ）。
3. **水平分布筋（端柱处，22G101-1 2-20）**：4 点 3 段折线，`normal={0,0,1}`，单根 item：
   - 外排：`(hx0, y_out∓leg, z) → (hx0, y_out, z) → (hx1, y_out, z) → (hx1, y_out∓leg, z)`
   - 内排：反号（向墙内）
   - 回读应为 `line-arc-line-arc-line`（5 曲线）；弯折角 90.000°、Δx=0、Δz=0。
4. **竖向分布筋**：弯折在竖直面内，3 段折线 `(x+bx, y, z_bend) → (x, y, z_bend) → (x, y, z_top)`，`normal={0,1,0}`；直锚组不得加弯。
5. **拉筋**：`StirrupTie` + 双 135° 钩；layout `fixed_number`，`normal` 给分布方向（§2.4）；**不得给 `{0,0,1}`**。
6. **弯弧内径**：HRB500 分布筋要 **6d** → 新建独立钢筋类型（`12 HRB500-U3d` / `10 HRB500-U3d`，改 REBAR_STANDARD_BEND_DIAMETER 为 72 / 60 mm → R=42 / 35）；**不得改动共用默认 `12 HRB500` / `10 HRB500`**。

## 阶段 2 · 闸门（建完即跑，退出码 1 = 阻塞）

```bash
# 墙类闸门（--rows = 墙厚方向排数；墙轴缺省自动识别）
"E:\jzxz\Settings\IsolatedPython\python.exe" "E:\jzxz\Settings\IsolatedPython\AiScripts\gate_wall.py" <hostIds...> --rows 2
# 列弯折尾段（G1/G2 数据，不判合格）
"…\python.exe" "…\AiScripts\gate_wall.py" <hostIds...> --bend
# 边缘构件箍筋包覆（按 z 轴 R1~R5）
"…\python.exe" "…\AiScripts\gate_wall.py" --edge <hostId...>
# 分布轴（分族）
"…\python.exe" "…\AiScripts\verify_axis_family.py" bbox.json summary.json
# 根数清点 + 轴位/层位覆盖（自写脚本，给出 应有/实测/差数 三个数）
```
- **`--rows` 语义（2026-12-19 修复后）= 墙厚方向（垂直于墙轴的那个水平轴）上竖向筋的簇数**，双排墙 = 2。沿墙长方向的轴位数**另报**为 `axis_count`（Q1 实测：`rows=2`、`axis_count=73`、`layers=16`）。
  - 旧版按 u（沿墙长）聚类 → 把「主竖筋 37 + 附加竖筋 36 = 73 条轴位」当排数，必报 MISMATCH；该旧口径已作废。
- `--axis` 缺省自动识别（整组曲线 x/y 跨度大者）；斜墙/弧墙须显式 `--axis` 并人工确认。
- `--edge` 走 `z` 轴（边缘构件纵筋沿 Z、箍筋在 XY 平面），与柱同判据。
- `--bend` 只列数据（尾段长 / 角 / Δx / Δy / Δz / 水平投影），G1/G2 合格判定仍须回读值 + 局部放大图。
- `check_rebar_enclosure.py` 是**柱类兼容层**，对墙返回误导性 FAIL → **不得跨构件套用**。
- `verify_axis_family.py` 拉筋组 WARN ≠ FAIL（135° 钩主轴反解失败），用 bbox 反算间距确认。

## 阶段 3 · 检查视图

- 立面（section north，沿墙长）+ 横剖面（elevation south，YZ）+ 端部放大 + **平面（floorplan，cut 落在 H 筋层，每层一张）**。
- 平面视图：`cropMin/cropMax` 不生效、`VIEW_SCALE` 不能事后改 → 全模型平面 PDF + `pdf_clip_render.py` 高 DPI 局部裁剪，或创建时直接给 scale。
- 全部视图 `create_view_filter action=apply`（`isVisible=false` 需 TCP 直传）隐藏柱/梁/板/基础钢筋；横剖面/平面设 Wireframe。
- **G1/G2 最终判据是 `get_rebar_geometry` 数值回读**（方向改变角 + 跨向位移两个值），立面图上看不出 84.72° 与 90° 的差别。

## 阶段 4 · 复读验收（74 条 + G1~G5）

- 重读原文 → 重核条目清单（建模中发现新工况要补条目并写理由）→ 逐条「条目号 · 实测值 · 判定 · 证据」。
- 判定口径：合格 / 不适用（写理由）/ 不可判定（写原因）/ 不合格。**不得把不可判定写成合格。**
- 直锚成立者 G1~G5 记「不适用（直锚成立）」，**不得记合格**。
- 图纸-模型冲突一律单列「待设计确认」，不作为新建缺陷；按**图纸覆盖范围**判条目（如端柱箍筋全高加密按图纸范围判合格，超范围段记冲突）。

---

## 剪力墙实测踩坑（2026-12-19，Q1 四片墙；详版见 `references/wall-rebar-pitfalls.md`）

1. **★ 端柱处水平分布筋弯折必须在水平面内（22G101-1 2-20）**。做成向上 +Z 时所有长度条目合格但**方向错 = 废锚固**。弯后段沿 Y：`Δx=0`、`Δz=0`；外排向墙外、内排向墙内，紧贴角筋内侧。
2. **全高立面看不出角度** → 必须补平面视图（每层一张，cut 落 H 层）。
3. **腿长被吸附成整齐数**（实测 175~187 → 181；不传 → 180）：扫区间标定，取最小满足值，单列 +1 mm 偏差。
4. **水平筋与拉筋同标高被 Revit 静默推 12 mm**（删 T 后 H 不回位）→ 错开 ≥ 两筋半径和；定案：**H 保持设计层位，拉筋主线段下移 12 mm**，各报 `H_z_design_ok` / `T_z_ok`。
5. **上层直筋个别轴位 −12 mm 无法补偿**（扫描无解）→ 按轴位偏差单列，不得改图纸凑数。
6. **拉筋 shape 36 常量**：主线 x 偏 −12（bbox 中心准）、135° 钩 134.742°、R=30（4d 下限）→ 记工具常量合格。
7. **删/改后逐墙回读分族计数**（H/T/V/A），可能波及邻墙；分类用**最长直线段方向**（X=H、Y=T 主线、Z=V/A），不用曲线条数。
8. **图纸-模型冲突清单模板**（墙范围、墙底标高、附加竖筋长度文字 vs 大样、4m 梁处竖筋重叠 < laE、端柱箍筋全高加密、非阴影区 lc、拉筋对位、commonCover、0.6labE 两口径、水平弯折段与柱箍筋几何冲突）。
9. **闸门通用性（2026-12-19 修复）**：`gate_wall --rows` 已改为墙厚方向聚类（原 u 聚类把轴位当排数，已废）；`--axis` 自动识别；`--edge` 传 `z`；补 `--bend`（`core.bend_tails` 增 dx/dy、新增 `core.bend_tails_general`）。`gate_foundation --base-len <2500` 记不适用、`--outer-ok` 缺省为不可判定；`gate_column_top --minCover` 缺省 None（给 `--cover` 时 = cover + 回读 tieD，不给 → T2 不可判定且阻塞）；`check_rebar_dist_axis` 筋径从 barTypeName 解析（`--dia` 兜底）。

## 相关文件

- `E:\建筑学长\建模和验收规范\剪力墙钢筋建模和验收规范.md` — **权威原文 74 条 + G1~G5**
- `references/wall-rebar-pitfalls.md` — 踩坑详版（实测数据、脚本口径、冲突清单模板）
- 配套技能：`rebar-geometry-verify`（方法层）、`rebar-bend-angle-rule`（G1~G5）、`rebar-section-check-view`（视图层）
- 闸门脚本：`E:\jzxz\Settings\IsolatedPython\AiScripts\gate_wall.py`、`verify_axis_family.py`、`gate_column.py`、`gate_beam.py`、`gate_slab.py`、`gate_foundation.py`、`gate_stair.py`、`gate_column_top.py`
- 回归测试：`C:\Users\Administrator\Documents\jzxz_AIWorkSpace\柱钢筋重建_一层\test_rebar_gates_v3.py`（A/B/C 组）、`C:\Users\Administrator\Documents\jzxz_AIWorkSpace\闸门通用性体检\test_gates_generic_v4.py`（D1~D9）
