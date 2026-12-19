# 两道闸门的已知误报口径（8m 屋面板实测，2026-12-17）

> 两个闸门脚本都在 `E:\jzxz\Settings\IsolatedPython\AiScripts\`：
> `check_slab_cover.py`（覆盖完整性）、`check_rebar_dist_axis.py`（分布轴）。
> 本文件只记「跑出来的数字看起来不对，其实是口径问题」的几种情形——**先对口径，再谈修模型**。

---

## 一、`check_rebar_dist_axis.py`：z 跨度判据只对平直筋成立

**现象**：8m 屋面板跑通用版 → 退出码 1，`PASS 96 / WARN 0 / FAIL 200`。

**原因**（不是建错）：

- 脚本默认判据 `--zspan-max 20`（mm）：多站位组的 Z 向跨度应 ≈ 筋径（12），留到 20 已宽容。
- 该判据假设**整组是平直筋**。8m 层有 3 类**带竖向弯折**的族：
  - 负筋：两端 90° 下弯 15d=180 → 组 bbox Z 跨度 ≈ 204；
  - 马凳：几字形 高 128 → Z 跨度 ≈ 152；
  - 拉钩：135° 钩 上下贯通 → Z 跨度 ≈ 144；
  加上 bbox 还含 2×直径膨胀。
- 这些族的 Z 跨度天然 > 20，被判 FAIL 是**误报**。

**正解**：改用 **分族适配复算**（脚本：`AiScripts/verify_axis_family.py`）：

- 判据改为「**分布轴 = 该族站位推进方向的水平轴**」：主筋沿 X → 分布轴 Y；主筋沿 Y → 分布轴 X；
- 只有**分布轴 = Z** 才是真 FAIL（沿高度堆叠）；
- 每个族单独输出：组数 / 根数 / 总长 / 分布轴（组数）/ 实测间距 / Z 跨度 / 判定。
- 8m 结果：**分布轴=Z 的组 0 个，PASS 296 组**（bot 32 组 752 根、neg 40 组 940 根、dist 64 组 504 根、temp 32 组 248 根、stool 64 组 256 根、tie 64 组 128 根）。

**判定顺序**：先看「分布轴是不是水平轴」，不要一上来就看 Z 跨度。

---

## 二、`check_slab_cover.py`：输出不是合法 JSON、只用退出码与文本结论

- 输出是**带 BOM 的文本**（`json.load` 会失败）→ 只看退出码（0 通过 / 1 阻塞 / 2 输入错）与文本里的「缺口合计」。
- **只用于满铺层**（整层铺满的底筋 / 顶筋）。负筋只伸到 ln/3、温度筋只在跨中区 → 属**设计性部分覆盖**，不能用满铺闸门，改用 `verify_design_vs_read.py`（设计台账 vs 回读：逐组比 n / host / barType / 分布轴位首末，容差 14mm）→ 8m 结果：**差异 0**。
- 跑之前必须确认 `beams` 六个数全给（三维 bbox），缺 z0/z1 脚本直接报错退出。

---

## 三、其他回读口径（踩过即记）

| 现象 | 口径 |
|---|---|
| `get_rebar_geometry` 只返第 1 根 | 它忽略 `barPositionIndex`；逐根位置/根数用 `batch_get_rebar_summary` 的 `numberOfBarPositions` / `totalLengthMm` + bbox 反推；长度核对以 `totalLengthMm` 为唯一可靠值 |
| DXF 里 layout 组只有 1 条线 | 多站位 Layout 组 DXF 只导第 1 根代表筋 → DXF 根数 ≠ 实测根数（4m 实测 8 组/214 根 → 8 条线） |
| `ai_element_filter(levelFilter=...)` 梁返回 0 | 梁的 level 属性为 null → 改用三维 bbox 选梁 |
| 大结果被截断 | `maxElements` ≥ 3000；落盘后写脚本聚合 |
