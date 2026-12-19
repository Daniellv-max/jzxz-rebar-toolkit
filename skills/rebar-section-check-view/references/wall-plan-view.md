# 剪力墙检查视图：为什么必须补「平面视图」（2026-12-19 Q1 实测）

## 问题
剪力墙**水平分布筋的端部弯折在水平面（XY）内**（端柱处按 22G101-1 2-20 紧贴角筋弯 15d）。
`section north`（XZ 立面）只看得见**竖直面内**的弯折（竖向筋底部弯入梁），
水平面内的弯折在这个方向上被正投影压成一条直线 → **8 张端部放大图全部看不到它**。

> 弯折平面族 → 视图组合定理：一族一张图。墙类至少 3 族：XY（水平筋弯折）、XZ（竖筋弯折）、YZ（拉筋钩/排距）。

## 做法（实测可用）
1. **每层一张 floorplan，cut 落在该层水平筋标高**（一张平面视图只切一个 z 层）。
   - 下层：levelId 用 ±0.000，视图范围 top 370 / cut 310 / bottom 250 / depth 190（相对本层 0）。
   - 上层：levelId 用 +4.000，视图范围相对 4000 → 绝对 4370/4310/4250/4190。
   - 显示样式 `Wireframe`（否则混凝土遮挡钢筋）。
2. **floorplan 的两个坑**：
   - `cropMin/cropMax` **不生效**（导出仍是全模型平面，PDF 可上万 pt）；
   - `VIEW_SCALE` 不能用 `set_element_parameters` 改 → **只能在 create_view 时传 scale**（如 20 / 50）。
   → 折中做法：导出全模型平面 PDF → `pdf_clip_render.py <pdf> <out.png> <fx0> <fx1> <dpi>` 高 DPI 局部裁剪。
3. **隐藏非本构件钢筋**：`create_view_filter action=apply`（`isVisible=false` 必须 TCP 直传，MCP 封装会丢）→ 隐藏柱/梁/板/基础类钢筋，只留墙类；每建一张新视图都要单独 apply 一遍。
4. **判据仍是数值回读**：平面图只作视觉佐证；G1 方向改变角 90.000°、G2 Δx=0 / Δz=0、腿长、总投影由 `get_rebar_geometry` 给。
5. **测试视图要删**：删除可能 cascade（deletedCount > 请求数）→ 删后回读 host `rebarCount`；确认框（About to delete…）点 **Auto**。

## 视图清单（墙类最小集）
| 视图 | 方向 | 看什么 |
|---|---|---|
| 立面（沿墙长） | section north（XZ，注意镜像） | 水平筋道数/层位、竖筋与附加筋轴位、底部弯入梁、顶部锚固 |
| 横剖面 | elevation south（YZ，水平轴 = −Y） | 墙厚、两排、水平筋与竖筋层位关系（水平筋在外 12 mm）、拉筋钩 |
| 端部放大 | section north，scale 20 | 竖向筋底部弯折（竖直面内） |
| **平面（每层一张）** | floorplan，cut 落 H 层 | **水平筋在平面内的 90° 弯折（Y 向）** |
