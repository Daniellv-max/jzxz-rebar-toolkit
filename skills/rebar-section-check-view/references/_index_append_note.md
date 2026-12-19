# 索引补遗（2026-12-17 新增的三个 references）

> SKILL.md §九 的索引表尚未收录下面三条，先在此登记，逐条都是"建视图前必读"级别。

| 文件 | 内容 | 何时读 |
|---|---|---|
| **`references/layer-by-layer-plan-views.md`**（本技能） | **★ 按层出图：一张平面视图只切一个 z 层**（8m 屋面板实测）。含：楼层平面 cut 以上被截的机制；按层建视图 + `batch_modify_view_range` 偏移含义；原生过滤器必须 TCP 直传 `isVisible=false`（已 apply 无 toggle、`activate_view` 未注册）；DXF 判据（MCUT 圆半径只出现本构件筋径、轮廓层数量不变）；Section 走 TCP `create_view` 传 `width/height/depth`（cropMin/cropMax 出空图）；空图判据 PDF<10KB / drawings=0；竖向件（马凳/拉钩）靠回读 + 剖面 | **建板/基础底板多层平面检查视图前必读** |
| `rebar-geometry-verify/references/gate-false-positive.md` | 两道闸门的已知误报口径：`check_rebar_dist_axis.py` 的 zspan≤20 判据只对平直筋成立（含弯折筋族必误报；改用 `AiScripts/verify_axis_family.py` 分族复算，分布轴=Z 才是真 FAIL）；`check_slab_cover.py` 输出非合法 JSON、仅限满铺层；`get_rebar_geometry` 只返第 1 根；DXF layout 组只导代表根 | 跑闸门/回读前 |
| `slab-rebar-spec/references/slab-layer-z-plan.md` | 板筋层位表模板：各层按 12mm 步距错开 z（8 层位：底X/底Y/顶负X/顶负Y/温X/温Y/分布Y/分布X），温度筋与同向负筋搭接段共线必须错开 z，负筋 15d 下弯压到板底以下按图纸并记为不一致项 | 做板层位表前 |
