# 建筑学长（JZXZ）钢筋建模与验收工具包 v1.0

一套面向 **建筑学长电脑版（JZXZ）Agent + Autodesk Revit** 的钢筋建模与验收资源包（均为作者原创与新建）：包含可安装的 **AI 技能（Skills）**、**建模与验收规范（作者自编）**、**闸门校验脚本（Gates）** 和 **强制三段式建模工作流规则**，让建筑学长可以按规范自动完成梁、板、柱、剪力墙、楼梯、独立基础/承台的钢筋建模、检查视图出图与逐条验收。

> 适用对象：使用「建筑学长电脑版」+ Revit 2023（推荐搭配 RevitCortex MCP）做结构钢筋建模、工程量统计的工程师与 AI Agent 用户。

> **收录范围声明**：本仓库仅收录作者个人原创、新建与编写的工作流规则、AI 技能、闸门脚本和建模验收规范文档；**不包含**建筑学长软件本体、供应商内置技能/系统提示词/程序文件、商业图集或国家标准原文，也不包含作者项目的图纸与模型数据。

> **成果性质声明：本工具包及用其生成的模型/台账仅供工程量计算参考，非施工、非下料依据。使用前请结合项目图纸、现行规范与设计确认意见复核。**

---

## 一、包含内容

```
jzxz-rebar-toolkit/
├─ skills/          # 9 个可安装到建筑学长的个人技能（SKILL.md + 参考文档/脚本）
│  ├─ beam-rebar-spec/           梁和基础梁钢筋建模与验收规范（56 条 + G1~G5）
│  ├─ slab-rebar-spec/           楼板钢筋建模与验收规范（38 条 + G1~G5）
│  ├─ column-rebar-spec/         柱钢筋建模与验收规范（38 条）
│  ├─ wall-rebar-spec/           剪力墙钢筋建模与验收规范（操作版）
│  ├─ foundation-rebar-spec/     独立基础与承台钢筋建模与验收规范（52 条）
│  ├─ stair-rebar-spec/          楼梯钢筋建模与验收规范（53 条）
│  ├─ rebar-bend-angle-rule/     纵筋端部弯锚角度通则（G1~G5）
│  ├─ rebar-geometry-verify/     钢筋几何建模与验收方法层技能 + 校验脚本
│  └─ rebar-section-check-view/  配筋检查视图出图技能（含参考文档与渲染脚本）
├─ specs/           # 6 份建模与验收规范（作者自编，Markdown）
│                   # 独立基础 / 剪力墙 / 梁和基础梁 / 楼板 / 楼梯 / 柱
├─ gates/           # 15 个校验闸门与辅助脚本（Python）
├─ workflow/        # 强制三段式建模工作流规则（AGENTS.md）+ 提示词模板
├─ install/         # 一键安装脚本 install.ps1
├─ VERSION          # 1.0
├─ CHANGELOG.md
└─ README.md
```

### 核心工作流（强制三段式）

任何构件钢筋任务一律按 **「先读规范与方法 → 再建模 → 再建检查视图 → 再对照视图验收」** 四步走，规范必须**预读 + 复读两次**，并用闸门脚本做量化校验，缺任一阶段不得报“已完成”。详见 `workflow/AGENTS.md`。

### 闸门脚本（gates/）

| 脚本 | 用途 |
|---|---|
| `gate_beam.py` / `gate_column.py` / `gate_column_top.py` | 梁、柱、柱顶收口闸门 |
| `gate_slab.py` / `gate_wall.py` / `gate_stair.py` / `gate_foundation.py` | 板、墙、楼梯、基础闸门 |
| `check_rebar_dist_axis.py` | 分布轴闸门（面分布钢筋的 normal / 分布方向检查） |
| `check_rebar_enclosure.py` | 箍筋角部包覆闸门（每个转角必须包住纵筋） |
| `check_slab_cover.py` | 板筋覆盖完整性闸门（梁带避让，防整列漏建） |
| `verify_axis_family.py` | 分布轴族一致性校验 |
| `rebar_gate_core.py` / `slab_gates.py` / `rc_call.py` | 闸门公共核心、板闸门调度、RevitCortex 本地 TCP 调用客户端 |
| `build_layer_views.py` | 分层检查视图辅助生成（依赖 ezdxf） |

> 部分脚本通过 `rc_call.py` 连接本机 RevitCortex 插件的 TCP 端口（默认读取 `~/.revitcortex/settings.json` 的 Port，缺省 8081）。

---

## 二、快速安装

### 方式 A：使用安装脚本（推荐）

1. 下载或克隆本仓库到本机任意目录。
2. 确认已安装「建筑学长电脑版」和 Revit 2023（如使用 RevitCortex MCP，需先在 Revit 中打开目标项目并开启 **RevitCortex → Cortex Switch**）。
3. 以 PowerShell 运行安装脚本（把 `-JzxzDir` 换成你的建筑学长安装目录，即包含 `JZXZ.exe` 的文件夹）：

```powershell
cd <本仓库目录>
powershell -ExecutionPolicy Bypass -File .\install\install.ps1 -JzxzDir "E:\jzxz" -SpecDir "E:\建筑学长\建模和验收规范"
```

脚本会做四件事（已存在的同名文件会先备份为 `*.bak_时间戳`）：
- `skills/*` → `<建筑学长安装目录>\Settings\Skills\_user\<技能名>\`
- `gates/*` → `<建筑学长安装目录>\Settings\IsolatedPython\AiScripts\`
- `specs/*` → `-SpecDir` 指定的规范目录（默认 `E:\建筑学长\建模和验收规范`，**可自定义，但需与技能/规则中引用的路径一致**）
- `workflow\AGENTS.md` → `<建筑学长安装目录>\Settings\UserData\Awareness\AGENTS.md`

安装完成后重启建筑学长（必要时再重启 Revit）。

### 方式 B：手动复制

照上面的对应关系，把 `skills`、`specs`、`gates`、`workflow/AGENTS.md` 分别复制到对应目录即可。

### 路径提示

技能与规则中引用的默认路径是作者机器上的布局：
- 规范原文：`E:\建筑学长\建模和验收规范\`
- 建筑学长安装目录：`E:\jzxz\`（脚本目录 `Settings\IsolatedPython\AiScripts`、技能目录 `Settings\Skills\_user`）

如果你的目录不同：
- 安装脚本会把规范放到你指定的 `-SpecDir`，但请同时把 `skills/*/SKILL.md` 与 `workflow/AGENTS.md` 里引用的 `E:\建筑学长\建模和验收规范\` 路径批量替换成你的实际路径；
- 如果建筑学长安装目录不在 `E:\jzxz`，把工作流中出现的 `E:\jzxz\...` 同样替换掉；
- 若你使用自己的 Revit MCP 而非 RevitCortex MCP，请按实际工具名调整技能中的工具调用说明。

### 环境依赖

- Windows 10/11、Autodesk Revit 2023、「建筑学长电脑版」（含其自带的隔离 Python 环境 `Settings\IsolatedPython\python.exe`）
- 建议安装 RevitCortex MCP 插件（技能中的工具调用基于 289 项 RevitCortex 工具；如只使用部分功能可自行改用 Revit 原生/其他 MCP）
- `build_layer_views.py` 依赖 `ezdxf`（在建筑学长的隔离 Python 中如未安装可用其 pip 安装）
- 工作流中提到的个别本机辅助脚本（弹窗监控 `dialog-monitor.ps1`、保存/关闭面板脚本等）因与本机窗口坐标绑定，未随包发布，可按需自行编写

---

## 三、怎么用（推荐流程）

1. 在建筑学长里打开目标 Revit 项目与图纸（DXF/PDF 等）。
2. 在输入框下方的「技能」列表里勾选需要的技能：至少勾选对应构件的 `*-rebar-spec`，并建议同时勾选 `rebar-geometry-verify`、`rebar-section-check-view`，以及你本机安装的 MCP 工具项（例如 RevitCortexMCP）。
3. 给建筑学长发提示词，例如：

> 请用 RevitCortexMCP，按规范完成 ±0.000 层梁的钢筋建模与验收：先读梁和基础梁钢筋建模与验收规范原文与 rebar-geometry-verify，代表单元试配 → 批量建模 → 跑梁闸门 → 建检查视图 → 复读规范逐条验收；完成后保存模型并汇报。

多构件顺序示例（经实测的常用顺序）：

> 请用 RevitCortexMCP 按顺序完成钢筋建模与验收：1) 先梁：±0.000 层梁；2) 再板：±0.000 层楼板；3) 最后剪力墙：剪力墙 Q1。已建好的钢筋先核对确认，缺的补建、不符合规范的修正，每项都要完成建模与验收。全部完成后保存模型并汇报。

4. 建筑学长若弹出图纸/模型冲突的 **选项确认框**（`present_options`），请由工程师自行选择设计口径，或在其推荐项符合任务要求时确认；图纸冲突必须记入台账「待设计确认」。
5. 验收交付物：验收表（逐条合格/不适用/不可判定/不合格）、台账（参数、宿主 ID、检查视图 viewId、偏差与待确认项）、检查视图 PDF/PNG。

更多提示词模板见 `workflow/提示词模板.md`。

---

## 四、版本

- 当前版本：**1.0**（2026-12-19），见 `VERSION` 与 `CHANGELOG.md`。
- Git 标签：`v1.0`。

## 五、许可与免责

- 允许免费下载、安装、用于个人或商业工程项目；转载请注明出处。
- 本工具包按“现状”提供，不附带任何明示或暗示担保；建模结果与工程量数据须由工程师复核。
- 仅供工程量计算参考，非施工、非下料依据。
