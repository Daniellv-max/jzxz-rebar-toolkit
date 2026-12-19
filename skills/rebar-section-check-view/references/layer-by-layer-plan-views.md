# 按层出图 · 一张平面视图只切一个 z 层（8m 屋面板实测，2026-12-17 定稿）

> 适用：楼板 / 基础底板 / 墙 这类「多 z 层叠放」的面分布钢筋，需要出检查视图逐层核查时。
> 配套：`revit-native-view-chain.md`（总链路）、`slab-plan-view-hide-non-slab-rebar.md`（隐藏非本构件筋）。
>
> **通用性定位**：本文件的**规则**（一楼平面只切一层 → 按层各建一张；过滤器只能 TCP 设 isVisible=false；Section 只能 TCP 传 width/height/depth；空图判据）对**任何板厚、任何筋径、任何板型**都成立。
> 文中「8 个层位 / 7846…7974 / 2828 根」只是 8m 屋面板那次的实例数字，不是常数。换工程时层数 = 该工程设计的层位数（例：板厚 120 的单层双向板通常只有 底筋层 + 负筋层 2~3 个可能进一步按 X/Y 方向拆）。

---

## 一、铁律：楼层平面只投影「剖切平面到该层之间」的钢筋

Revit 楼层平面把 cut 以上的钢筋**整个截掉**，不显示也不投影。所以：

- **一张平面视图只能看清楚一个 z 层的钢筋**。想让两层同时进一张图是做不到的（不是参数没调对，是机制）。
- 实况（8m 屋面板 8 个层位 z 7846~7974）：
  - 最初只建了 2 张平面（「下层俯视 cut=7846」「上层俯视 cut=7962」），DXF 计数发现
    **下层只有 botX 376 根（1504 条 OTLN 线）**、**上层只有 negY 470 根（940 条）**，其余 6 个层位「消失」。
  - 改成**按层各建一张**（cut 落在该层 z）后，每层根数全部对上：
    376+376+470+470+124+124+252+252 = 2444 根（平面视图能切出的 8 个层位）
    ＋ 马凳 256 ＋ 拉钩 128（竖向连接件，见 §五）＝ **2828 根 = 总根数 ✓**。

**判据（必须算，不许看图）**：Σ（各层平面图 DXF 的 `S-RBAR-OTLN` 单位根数）＋ 竖向件回读根数 == 构件总根数。对不上 = 仍有层被截掉 / 有遗漏，**不得进入验收**。

---

## 二、按层建平面视图的做法

1. 先有「层位表」：每层名称 / z / 主筋方向 / 根数（8m 实例见 `slab-rebar-spec/references/slab-layer-z-plan.md`）。
2. 在所在标高（level）下，对每个层位 `create_view(viewType="floorplan", levelId=<板所在标高>, name="<层名>_检查", scale=50, detailLevel="Fine")`。
3. 用 `batch_modify_view_range(viewIds=[v], topOffset=0, cutPlaneOffset=-(levelZ - z_层), bottomOffset=..., viewDepthOffset=...)` 把 **cut 平面调到该层 z**。
   - 四个偏移都是**相对该 level 标高**的 mm 值（levelZ=8000 时，层 z=7846 → `cutPlaneOffset = -154`）。
   - `topOffset=0`（最高可见面 = level）；`bottomOffset` / `viewDepthOffset` 给到比 cut 低 ~200mm 即可。
   - **回读确认**：`batch_modify_view_range` 返回里带 `cutPlaneOffset` 实际值，记进台账。
4. 每建一张新视图 → **必须单独再 apply 一遍过滤器**（见 §三，`isVisible` 不跨视图继承）。

---

## 三、隐藏非本构件钢筋：只能用原生过滤器 + TCP 直传 `isVisible=false`

| 项 | 事实 |
|---|---|
| 建过滤器 | `create_view_filter(action="create", filterName=..., categoryNames=["钢筋"], parameterName="主体类别", filterRule="equals", filterValue="3")` → 命中「宿主是梁」的钢筋（类 3=梁 / 2=柱 / 6=墙 / 5=板） |
| 让它真的隐藏 | **必须走本地 TCP JSON-RPC 直调**：`{"action":"apply","filterId":F,"viewId":V,"isVisible":false}`。**MCP 封装没有 `isVisible` 参数**，不传就只是 apply 而不生效（可见性保持默认 true） |
| 已 apply 过 | 返回 `Failed: Filter is already applied to the view`。**没有 toggle / remove 动作**，再 apply 无意义；状态保持上次的 false 即正确 |
| `activate_view` | 部署版**未注册**（MCP 与 TCP 都是 Tool not found）→ `operate_element(hide)` 只认 `doc.ActiveView`，**这条路走不通**，别在这上面耗时间 |
| 禁止 | 用 `override_graphics` 置白/透明代替隐藏（钢筋还在图里，会把缺口填平、把根数与间距搅乱）；`temphide`（不随视图保存） |
| 必须保留 | 混凝土轮廓（`S-BEAM/COLS/FLOOR-OTLN`、`-MCUT` 层）——过滤只打 rebar 的规则 |

**效果判据（不做图，看 DXF 数字）**：

- `S-RBAR-MCUT` 圆半径只出现本构件筋径（8m 板筋只有 r=6(D12)、r=4(D10)、r=4(D8)；**出现 r=10/11 = D20/D22 = 梁筋还在**）；
- 轮廓层数量前后不变（8m 实测 `S-BEAM-OTLN 102 / A-FLOR-OTLN 64 / S-COLS-OTLN 33` 过滤前后一致）；
- 本构件各层根数之和 = 总根数（§一）。

---

## 四、剖面（Section）建出空图时的唯一可靠路径

- **不要用 MCP 的 `cropMin/cropMax` 建 section**：走 `ApplyCropBox`，裁切被 clamp，实测两度出空图（PDF 5.4KB、`drawings=0`）。
- **正解**：本地 TCP 直调 `create_view`，传 MCP 未暴露的 **`width` / `height` / `depth`**（单位 mm，默认 10000/5000/5000）：
  ```json
  {"jsonrpc":"2.0","id":"1","method":"create_view","params":{
    "viewType":"section","name":"<名>","scale":25,"detailLevel":"Fine",
    "originX":6000,"originY":2000,"originZ":7900,"direction":"north",
    "width":3000,"height":400,"depth":800}}
  ```
  随后 `set_element_parameters`：`VIEWER_BOUND_FAR_CLIPPING="2"`、`VIEWER_BOUND_OFFSET_FAR="400 mm"`。
  （TCP 直调 `set_element_parameters` 时 `requests` 必须是 JSON **数组**，传字符串报 error 900 → 优先走 MCP 封装。）
- `direction="north"` 的坐标语义：right=+X、up=+Z、viewDir=−Y；`originZ` 给到目标层附近。
- **空图判据**：导出 PDF < 10KB 或 `get_drawings()==0` → 是空图，换参数重建。8m 成功那张：PDF 63.7KB、drawings=435、page 592×55pt。

---

## 五、竖向连接件（马凳 / 拉钩）不靠平面图

马凳、拉钩是竖向件（竖段 + 顶横 / 135° 钩），平面切不出 OTLN 线。判据来自：

- `batch_get_rebar_summary`：`numberOfBarPositions` / `totalLengthMm`（根数、总长回读）；
- `get_rebar_geometry` 单根坐标（形状、Δz、钩角）；
- 剖面图（554230 那张可见几字形 + 135° 钩）。

---

## 六、其他工具语义坑（踩过即记）

1. **`get_rebar_geometry` 忽略 `barPositionIndex`**，永远只返第 1 根 → 逐根位置/根数改用 `batch_get_rebar_summary` + bbox 反推，**长度以 `totalLengthMm` 为唯一可靠值**。
2. **DXF 里多站位 Layout 组只导第 1 根代表筋**（4m 实测 8 组/214 根 → DXF 8 条线）→ 平面 DXF 的 OTLN 根数**只在「逐根单根创建」的层位上**才等于根数；layout 组必须用回读的 `numberOfBarPositions`。
3. `batch_export` 的 PDF 文件名带中文前缀（`楼层平面-` / `建筑剖面-` / `建筑立面-`），按原名查找会 `FileNotFoundError`。
4. `delete_element` 删视图会 cascade 连带依赖（8m 删 2 张空剖面带走 18 个元素）→ 删前预估。
5. 一张图只放该层钢筋：**「图上看着布满」「图上没看到筋」都不是结论**，结论来自 DXF 计数 + 回读值。
