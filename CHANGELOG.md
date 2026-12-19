# Changelog

All notable changes to this toolkit are documented in this file.

## [1.0] - 2026-12-19

### Added

- 首次发布「建筑学长（JZXZ）钢筋建模与验收工具包 v1.0」。
- **skills/**：9 个作者原创新建的 AI 技能
  - `beam-rebar-spec`（梁和基础梁钢筋建模与验收规范）
  - `slab-rebar-spec`（楼板钢筋建模与验收规范）
  - `column-rebar-spec`（柱钢筋建模与验收规范）
  - `wall-rebar-spec`（剪力墙钢筋建模与验收规范·操作版）
  - `foundation-rebar-spec`（独立基础与承台钢筋建模与验收规范）
  - `stair-rebar-spec`（楼梯钢筋建模与验收规范）
  - `rebar-bend-angle-rule`（纵筋端部弯锚角度通则）
  - `rebar-geometry-verify`（钢筋几何建模与验收方法层技能）
  - `rebar-section-check-view`（配筋检查视图出图技能）
- **specs/**：6 份建模与验收规范（作者自编：独立基础、剪力墙、梁和基础梁、楼板、楼梯、柱）。
- **gates/**：15 个闸门与辅助脚本（梁/柱/板/墙/楼梯/基础闸门、分布轴闸门、箍筋包覆闸门、板覆盖完整闸门、轴族校验、公共核心、RevitCortex 调用客户端、分层视图辅助）。
- **workflow/**：强制三段式建模与验收工作流规则 `AGENTS.md` 与 `提示词模板.md`。
- **install/install.ps1**：一键安装脚本（自动备份同名旧文件）。

### Notes

- 本仓库只包含作者个人原创、新建与编写的工作流、技能、闸门脚本与验收规范；不包含建筑学长供应商软件本体、内置技能/文档或第三方资料。
- 本版本为作者在建筑学长 + Revit 2023 + RevitCortex MCP 下实战验证版本。
- 成果仅供工程量计算参考，非施工、非下料依据。
