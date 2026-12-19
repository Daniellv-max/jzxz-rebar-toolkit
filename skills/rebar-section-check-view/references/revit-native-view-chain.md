# Revit 原生检查视图 + PDF 截图链路（2026-12-15 实测定稿）

> **本文件覆盖旧结论。** SKILL.md 正文里有三处已被实测推翻，一律以本文件为准：
> 1. ~~「Elevation 视图不可用：无剖切面、钢筋不显示」~~ → **错。Elevation 只要 `Wireframe` + 远剪裁，钢筋完整可见，而且是 Y 向纵剖的唯一可行解。**
> 2. ~~「`create_view(direction="east"/"west")` 本版 MCP 不支持、返回空消息」~~ → **错。能创建，只是产出的平面不是预期的（west 给 XZ、east 极稀疏），正确解是 `direction="south"`。**
> 3. ~~「Y 向剖面只能靠 3D 中心线投影渲染」~~ → **不必要。`Elevation south` + `originZ=0` + `crop 绝对标高` + 远剪裁直接出 YZ 平面。** 3D 投影只作为「等比例局部放大」的补充手段。
>
> 另外，出图产物口径已改：**检查视图本身就是交付物（建在 Revit 内、用户在项目浏览器双击可看），AI 用 Revit 原生 PDF 导出的高 DPI 截图判读。DXF→重建 PNG 不再是必需步骤。**
>
> **★ 2026-12-15 rev3 覆盖第 4 条（4m 层全程复盘后修订）**：
> 4. ~~「X 向梁纵向 = Section north，不传 crop，端部靠 PDF 后处理裁切」~~ → **这个说法过绝对，已订正**。**正解：Section 的 `crop.x` 是精确的（±20mm），必须用来「卡分段」；`crop.y` 才不可信（被放大 1.8~2.2×），只给足够大（±10000）。** 4m 层正是用「`crop.x` 卡段界」建了 **28 张分段视图**（`ELEVSEG_<梁>_S<n>.png`），端部弯折全部清晰可判；8m 层为省事只出 14 张全长图，端部立刻不可判、被迫全转数值回读。**同时：端部 600dpi 裁切只在「分段视图」的 PDF 上可行，在「全长视图」的 PDF 上必然 `vectors=0`（默认视图框已把梁端裁掉）。全过程见 `references/4m-layer-screenshot-journey.md`。**

---

## 一、踩坑全清单（按类别，每条都是本项目真实踩过的）

### A. 视图创建与参数（导致图空、图错、报错）

| # | 坑 | 现象 | 解法 |
|---|---|---|---|
| A1 | `viewType` 大小写 | `"Section"` 报错 | 必须小写：`"section"` / `"elevation"` / `"floorplan"` |
| A2 | `name` 参数对 Elevation 有时不生效 | 得到通用名「立面 1 - c」 | 建完 `batch_rename` 改名；或建完立刻 `ai_element_filter(OST_Views)` 核对实际名字 |
| A3 | `create_view` 偶发报错 | `An error occurred invoking 'create_view'`（无更多信息） | **等 3 秒重试，通常即成功**。不要改参数，不要换方案 |
| A4 | 并行建视图 | 触发 pending 冲突、部分失败 | **必须串行建**，一次一个 |
| A5 | `cropMin/cropMax` 写法 | JSON 内有空格 → 报错 | 字符串内**不留空格**：`{\"x\":-17000,\"y\":2950}`。对象写法 `{x:-17000,y:2950}` 也生效 |
| A6 | **Section 的 crop：x 精确、y 不可信** | 请求 1400mm 高度，实得被放大 1.8~2.2× | **正解是「`crop.x` 精确卡分段 + `crop.y` 只给足够大（±10000）」**，4m 层 28 张分段视图全用此法成功。**不要因为 A6 就完全不传 crop**——不传 crop 时视图框按模型全范围开，PDF 会到 6153×4157pt（见 A22）。旧结论「不传 crop、端部靠 PDF 后处理」已被 8m 层实测证否 |
| A7 | **Elevation 的 crop.y 基准随 `originZ` 漂移** | `originZ=3550` + `crop.y=-700~800` → 图里只有基础与 ±0.000 平台，看不到 4m 处的梁（本项目 551675 白折腾一整个视图） | **`originZ` 必须给 0**，此时 crop 的局部 V 轴基准 = ±0.000，crop.y 即绝对标高 |
| A8 | Elevation 的 crop.y 仍被放大约 2.66× | 请求 1400mm 实得 3725mm | **只把 crop.y 当「给足区间」用，不当精确分段用**。精确分段靠 PDF 后处理裁切 |
| A9 | Elevation 的 crop.x 是精确的 | 请求 ±17000 → page 1360mm，正好 34000mm / scale25 | crop.x 可放心用来控水平范围（含需要看全所有轴线时给足） |
| A10 | **Elevation 方向索引搞错** | 以为 east/west 能做 YZ，结果图全空/只有一两根柱 | 实测映射：`east=1`（极稀疏，157 vectors，不可用）／`south=2`（**YZ 平面，水平轴 = −Y**）／`west=3`（XZ 平面）／`north=0` |
| A11 | 以为「Elevation 无剖切面所以不显示钢筋」 | 早期导出的 Elevation 里没有任何 S-RBAR 图层 | **假的**。是没设 `Wireframe` + 没设远剪裁。两件都设上，钢筋完整可见 |
| A12 | 以为「`direction="east"/"west"` 报错」 | 早期记录为「不支持」 | **能创建**，只是产出平面不对/内容稀疏。真正该用的是 `south` |
| A13 | `modify_element(rotate)` 转视图 | 三次全部 `An error occurred invoking 'modify_element'` | **Revit 视图元素不支持 `ElementTransformUtils.RotateElement`，此路永久放弃**。不要因为某次返回 success 就以为可行（那次内容其实没变） |
| A14 | `copy_elements` 复制 Section 视图 | 返回 success，但 `offsetY` 不生效，副本内容与原件完全相同 | 视图不能靠 copy 平移。要别的方向就新建 |
| A15 | **单梁视图里混进隔壁梁** | 长立面里同时看到好几根梁的箍筋 | `VIEWER_BOUND_FAR_CLIPPING="2"` + `VIEWER_BOUND_OFFSET_FAR="400 mm"`，沿视线只保留 `originX±400`。**这是隔离单梁的唯一手段**，对 Section 与 Elevation 都有效 |
| A16 | Elevation 里钢筋被混凝土遮挡 | 只看到梁轮廓，没有钢筋 | `set_view_display_style(displayStyle="Wireframe")`。Section 在 HLR 下即可见，Elevation **必须 Wireframe** |
| A17 | `batch_modify_view_range` 用在 Section/Elevation | 返回 `modifiedCount=0` | 该工具只对平面视图有效。剖面/立面的范围靠 crop |
| A18 | **`scale=5~15` + crop 做端部放大视图** | `scale=5` 导出 `vectors=0` 纯空图（551844）；`scale=10` 视域漂到别的楼层或被混凝土填满；`scale=15` 不传 crop 时视图框巨大 | **禁用，5 条路径 4m/8m 两轮全废**。端部判读正解：① `get_rebar_geometry` 回读（首选）；② **在「分段视图」的 PDF 上** 600dpi 局部裁切（`ZK_KL2_L/R` 成功）；③ 柱用 `render_rebar_elevation_ortho.py` |
| A22 | **不传 crop 的 Section** | 视图框按模型全范围开，PDF 6153×4157 pt，栅格化后梁只占一角 | 要全长总览就传 `crop.x = ±17000`，不要真不传 |
| A23 | **在「全长」纵向 PDF 上裁端部** | `clip_pt.py` 试 6 组 pt 区间全部 `vectors=0` 或仅 2 图元 | **全长 PDF 里根本没有梁端图元**（默认视图框已裁）。裁端部必须用**分段视图**导出的 PDF |
| A24 | **低 DPI 全页图定位端部** | 全页 PNG 5162×31498 px，PIL 拒处理/内存爆 | 不要走这条路；用 `probe3.py` 探最长水平/垂直线段定位 |
| A19 | `detailLevel` 不是 Fine | 箍筋双线、135° 弯钩全部消失 | 建视图时显式 `detailLevel="Fine"` |
| A20 | 平面视图建错标高 | 基础类构件在视图里根本不存在 | 平面视图必须**建在构件所在标高**，不能沿用 ±0.000 |
| A21 | 平面视图 cut 没切到箍筋 | 图全空 | `batch_modify_view_range` 四值都以 Z0 为中心 ±10 |

### B. 导出与判读链路

| # | 坑 | 现象 | 解法 |
|---|---|---|---|
| B1 | **PDF 文件名自动加前缀** | 按视图原名去找 PDF → `FileNotFoundError` | Section 自动加「**建筑剖面-**」、Elevation 自动加「**建筑立面-**」。按前缀去 glob，不要按原名 |
| B2 | `format="IMAGE"` 精度不够 | 固定 512px，看不出弯钩 | 精细判读一律走 `format="PDF"` → 栅格化 |
| B3 | PDF 太大 | 单页 20MB 不稀奇（KL1 那张 747×800mm） | 300dpi 全页栅格化 → 缩到 1300~1500px 宽目视；需要细节时对该 PDF 做 600dpi 局部裁切 |
| B4 | 分辨率不标定就判图 | 不知道 15d=330mm 在图上有几像素 | 标定：**1:25 + 300dpi ⇒ 0.4724 px/mm 模型（15d 占 156px）；1:25 + 600dpi ⇒ 0.9449 px/mm（占 312px）；1:20 + 600dpi ⇒ 0.847 mm 模型/px（占 390px）** |
| B5 | PIL 处理超大图 | `DecompressionBombWarning` | `Image.MAX_IMAGE_PIXELS = None` |
| B6 | pymupdf 的 fitz 警告 | `FutureWarning: The fitz API is deprecated` | 无害，忽略 |
| B7 | 只看缩图就判定弯折 | 缩图上 84.72° 与 90° 分不出 | 弯折角一律**以 600dpi 局部裁切 + `get_rebar_geometry` 量化回读**为准，缩图只看整体布置 |

### C. DXF 链路专属坑（这就是为什么它不再作主链路）

| # | 坑 | 现象 | 结论 |
|---|---|---|---|
| C1 | **Section DXF 的 offset/scale 随 originZ 变化且无规律** | 3 轮标定（`calib_elev.py` / `calib2.py` / `calib3.py`）全部失败，同一套公式换 originZ 就失效 | 无法建立稳定换算关系 → DXF 坐标不可信 |
| C2 | `S-RBAR-OTLN` 层污染 | 混入同轴相邻梁的投影圆点（KL2 的 z=3947 出现 ±200 的吊筋顶段） | 验收只能认 `S-RBAR-MCUT` 层，OTLN 仅作辅助 |
| C3 | 轴网/梁线擦不掉 | MCP 没有 VG 类别开关；`override_graphics` 设白色+透明 100 在 API 层返回成功，但对导出**完全没有视觉效果** | 只能靠 DXF 按图层剥离 |
| C4 | 梁纵向剖面里断面圆严重污染 | r≤6 圆 474 个、唯一 X 值 198 个，自动聚类能切出 48 组且不稳定（同一道被切成 12mm 间距的一对圆） | 道位必须由 `cfg.segments` 生成，DXF 只做核验 |
| C5 | 纵向大样最终被迫绕路 | 放弃 Revit DXF，改用 items JSON（建筋源几何）自己投影 | **等于绕过了一半链路**——这就是 DXF 链路低效的直接证据 |
| C6 | 每种构件一套渲染器 | V1→V2→V3→V4 四代 + 两套 cfg JSON，换构件类型要重付一遍 | 与 PDF 链路的「2 个通用脚本共 1.9KB」形成数量级差距 |
| C7 | 重构出的图 ≠ 屏幕上看到的图 | AI 判的图是二次重构产物，与用户交付的视图不是同一张 | 判读对象与交付物脱节，出争议时无法对账 |

### D. 流程与验收坑

| # | 坑 | 现象 | 解法 |
|---|---|---|---|
| D1 | **端部弯折段在全图上判读不可靠** | 15d 弯折段只占全图约 3% 高度，肉眼分不出 84.72° 与 90°（本项目柱顶曾因此 12/12 漏判） | 必须「分段视图（crop.x 卡端部）」+「`get_rebar_geometry` 量化回读」双轨。**只看全长图上有条折线就判合格 = 漏检** |
| D2 | 中支座柱内无箍像断口 | 600mm 空白被误读成漏建 | 在该段加浅灰底 + 语义标注「柱内不设箍筋（正确）」；非柱支座按实际对象写（「LB 梁端面」「L3 梁侧支承区」「梁端外侧」） |
| D3 | 两向图看着像同一方向 | 方柱对称配筋时 X/Y 两图的线的位置完全重合，用户会问「这是同一个方向吧？」 | 四件套缺一不可：顶部通栏色带（两向不同色）+ 主图内三轴指示 + 每根实线标 elementId + 主图底色分色；另加「两张图到底差在哪」对照表 |
| D4 | `delete_element` 删视图 | 1 个视图连带删 9 个依赖元素（标注、视口、日光路径…） | **先 `dryRun=true` 看 cascade 数量**，再执行 |
| D5 | 试验件留在项目里 | 项目浏览器被 20 多个试验视图污染，用户找不到交付视图 | 定稿后**立即清理**：先用 `ai_element_filter(filterCategory="OST_Views")` 列全量、逐条核对，再批量删 |
| D6 | 逐个查宿主钢筋数太慢 | 12 根梁要 12 次调用 | `batch_get_rebar_summary(hosts=[...], includeRebars=false)` 一次核完 12 个 rebarCount |
| D7 | 反复 `connect_mcp_server` 确认连接 | 每次返回 289 工具清单，白烧上下文 | `check_mcp_status` 一次就够，**严禁反复连接** |
| D8 | 宿主 `rebarCount=0` 拿来出图 | 图上什么都没有，浪费时间 | 出图前先 `get_rebar_host_data`，=0 换一根 |

---

## 二、定稿配方（照抄即可，本项目 12 根梁全部验证通过）

### 2.1 X 向梁纵向大样（Section north + `crop.x` 精确分段）★ rev3 订正

**★ 必须分段，不能只出全长。** 4m 层按段界建了 **28 张分段视图**，端部弯折全部清晰可判；8m 层只出全长图，端部立刻不可判。

```
create_view(
  viewType="section",
  direction="north",                          // right=+X, up=+Z, viewDir=−Y（右手系成立）
  originX = 段中心X,
  originY = 梁轴Y + 500,
  originZ = 梁中Z,
  scale = 25,                                 // 次梁/短梁可用 15~20
  detailLevel = "Fine",
  cropActive = true,
  cropMin = {x: 段起点X, y: 梁中Z-10000},      // ★ crop.x 精确（±20mm）→ 卡段界
  cropMax = {x: 段终点X, y: 梁中Z+10000}       // ★ crop.y 给足够大即可
)
```
- Section 在 **HLR 下钢筋即可见**，无需 Wireframe。
- **分段规划（SEGS）**：S1 左端→左端+3500（看左端 90°+15d）；S2 跨中段（看贯通无断口）；S3 右端−3500→右端（看右端弯锚）；跨 16000 的梁多切几段。
- **要一张全长总览**：同一 `originX`，`crop.x` 给 `±17000`。**不要真的不传 crop**（见 A22）。
- **端部 600dpi 裁切只能在分段视图的 PDF 上做**（分段图里有梁端）；全长图 PDF 里没有（见 A23）。

### 2.2 Y 向梁纵向大样（Elevation south，四要素）

```
create_view(
  viewType="elevation",
  direction="south",              // index=2 → YZ 平面，水平轴 = −Y，气泡 C→B→A 从左到右
  originX = 梁中心X,               // ★ 决定远剪裁隔离哪根梁
  originY = 8000,                 // 任意，只作标记位置
  originZ = 0,                    // ★★ 关键：使 crop.y 成为绝对标高
  scale = 25,
  detailLevel = "Fine",
  cropActive = true,
  cropMin = {x:-17000, y:2950},   // crop.x 精确；crop.y 给足区间即可
  cropMax = {x: 17000, y:4250}
)
↓
set_element_parameters([
  {elementId:视图ID, builtInParameter:"VIEWER_BOUND_FAR_CLIPPING", value:"2"},
  {elementId:视图ID, builtInParameter:"VIEWER_BOUND_OFFSET_FAR",  value:"400 mm"}
])
↓
set_view_display_style(viewId=视图ID, displayStyle="Wireframe")
```

**四个要素缺一不可：**

| 要素 | 缺了会怎样 |
|---|---|
| `originZ = 0` | crop.y 基准漂到 ±0.000 附近，只截到基础/平台，上部构件全不见 |
| `crop.x` 给足（如 ±17000） | 只看到部分轴线，缺轴 |
| 远剪裁 400mm | 沿视线方向把所有同轴构件都摊进来，分不清是哪一根 |
| `Wireframe` | 钢筋被混凝土挡住，只看到轮廓 |

**crop.y 取值**（按构件 z 范围）：KL 600×900（z 3100~4000）→ 2950~4250；次梁 300×450（z 3550~4000）→ 2950~4250（统一区间实测够用）。

### 2.3 横截面（垂直构件轴）

```
create_view(垂直于构件轴, originX/originY/originZ=截面中心, scale=1 或 20, detailLevel="Fine")
```
- 一根用混凝土填充（截面范围最直观），其余 `Wireframe`。
- 梁横截面与柱横截面同理。

### 2.4 判读链路（两个通用脚本，共 1.9 KB）

```
batch_export(format="PDF", outputDirectory=..., viewIds=[...])
  ↓ 文件名自动带前缀「建筑剖面-」/「建筑立面-」
python raster_pdfs.py <目录> 300          # 全页 300dpi 栅格化 + 自动裁白边
python shrink_pngs.py <目录> 1400         # 缩到指定宽度，便于目视
  ↓
ViewImages 目视
  ↓ 需要看端部等比例细节时（★ 输入必须是【分段视图】的 PDF）：
python probe3.py <pdf>                                      # 先探最长水平/垂直线段定位梁端 pt
python clip_pt.py <pdf> <out.png> <pt0> <pt1> 600            # 按绝对 pt 精确裁
```

**⚠ 端部裁切的前提**：该 PDF 的视图框里**本来就有梁端**。
- 分段视图（`crop.x` 卡到端部）→ 有 → 裁得出来（4m 层 `ZK_KL2_L/R` 成功）。
- 全长视图（默认视图框）→ **没有** → 任何 pt 区间都是 `vectors=0`（8m 层 6 组全失败）。

---

## 三、效率对比（本项目实测数据，用于说服自己下次别再走 DXF）

| 项 | Revit 视图 + PDF（新，默认） | DXF→重建 PNG（旧） |
|---|---|---|
| 导出产物 | 24 个 PDF，46.65 MB | 11 个 DXF，11.05 MB |
| 转图脚本 | `raster_pdfs.py` + `shrink_pngs.py`，**合计 1.9 KB，通用无分支** | V1/V2/V3/V4 四代 + 两套 cfg，**每种构件一套** |
| 标定成本 | **0**（PDF 就是屏幕所见） | **3 轮全失败**（calib_elev / calib2 / calib3） |
| 是否需要绕路 | 不需要 | **是**（纵向大样放弃 Revit DXF，改用源几何投影） |
| 所见即所得 | **是**（判读对象 = 用户双击看到的同一张图） | **否**（二次重构，出争议无法对账） |
| 分辨率上限 | 矢量 PDF → 600dpi 局部 0.9449 px/mm | 受 DXF→位图 + 视图比例双重约束 |
| 图层污染 | 无（PDF 不暴露图层） | 必须处理 `S-RBAR-OTLN` 混入、轴网擦不掉 |

**为什么新链路快**：两条链路的**难点与主要工作量完全相同**（都得先把 Revit 视图参数调对，否则 DXF 也一样空）；差别只在这一截尾巴。DXF 尾巴背一套**逐构件标定税**，换构件类型（梁→柱→板→基础→楼梯→墙）要**重付一遍**；PDF 尾巴零标定、通用脚本通吃。

**但旧链路有一条不可替代**：需要**逐图元坐标**做几何集合比对时。此时的正解是优先 `get_rebar_geometry` 回读真实中心线（比解析 DXF 更直接）；只有「比对两个不同来源的几何」且回读不可行时才回退 DXF。

---

## 四、出图链路选择规则（固化）

| 目的 | 用什么 |
|---|---|
| 给人看 / AI 目视判读 / 交付 Revit 内可双击的检查视图 | **Revit 内建视图 + `batch_export(PDF)` → 300dpi 栅格化**（默认） |
| 需要数值（角度/偏移/长度/根数/匹配率） | `get_rebar_geometry` / `batch_get_rebar_summary` **回读真实中心线**，不解析 DXF |
| 需要等比例放大看端部弯折 | ① `get_rebar_geometry` 回读（首选）；② 在**分段视图**的 PDF 上 **600dpi 局部裁切**（全长图 PDF 里没有梁端，裁不出来）；③ 柱用 `render_rebar_elevation_ortho.py`。**`scale=5~15`+`crop` 实测空图，禁用** |
| 才回退 DXF 的情形 | 需要逐图元坐标做集合比对且回读不可行；或客户明确要求交付 DXF 图纸文件本身 |

---

## 五、本项目最终成果（可作工作量参考）

- **横截面 12 张**：viewId 550111（KL1，混凝土填充）+ 551175/551233/551203/551243/551253（KL2~KL6）+ 551263/551273/551283/551293/551303/551313（L1a/L1b/L2a/L2b/L3/LB）
- **X 向纵向 6 张全长**：549880（KL1,1:25）+ 551543（KL2）+ 551599（KL3）+ 551608（L1a）+ 551617（L1b）+ 551626（LB,1:15）
- **★ 分段纵向 28 张**（`crop.x` 精确卡段界，本文件 rev3 的核心成果）：`ELEVSEG_<梁名>_S<n>.png`，12 根梁 × 2~3 段。**端部弯折在这批图上才判得出来**，全长图只作总览
- **端部 600dpi 裁切**：`ZK_KL2_L.png` / `ZK_KL2_R.png`（从**分段视图** PDF 裁，成功）；`Z_KL5_L/M/R`（Y 向）
- **Y 向纵向 6 张**：551785（KL5）+ 551795（KL4）+ 551805（KL6）+ 551815（L2a）+ 551825（L2b）+ 551835（L3）
- 全部导出 PDF 并逐张目视通过；定稿后清理 20 个试验视图（连带 180 个依赖元素）
- 交付文档里按「想核什么」组织成速查表，用户按 viewId 在项目浏览器搜索框直接定位

---

## 六、一句话总结

> **先把 Revit 视图调对（这一步两条链路都躲不掉），再用 PDF 截图判读（这一步只 PDF 链路不背标定税）。**
> **纵向必须分段（`crop.x` 卡段界），不能只出全长**；数值走回读、形状走分段截图、端部走分段图 600dpi 局部裁切或不裁直接回读、结论写进台账。
