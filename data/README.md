# data/ 技术数据与审计摘要说明

**简体中文** | [English](README.en.md)

本目录仅保留**不含游戏资源、不含字形像素、不含海量原始文本提取**的纯技术规范与离线校验报告。

| 文件 | 用途 |
| --- | --- |
| `glossary.json` | 469 条中日术语对照表（数组，字段含 `ja` / `zh` / `status` / `source` / `usage`），用于统一全篇与 DLC 译名。 |
| `coverage.json` | 全量文本提取覆盖率统计。 |
| `round1_audit.json` / `round2_audit.json` | 第一、二轮译文离线验收统计（数量、控制码、术语、来源分布）。 |
| `translation_manifest.json` / `translation_progress.json` | 唯一条目、去重命中与回填进度摘要。 |
| `dlc_status.json` / `dlc_translation_status.json` | 米泽尔篇 DLC `Ver.2.02` 文本/图片去重与翻译进度统计。 |
| `whiteblock_final_readback.json` | 白块全量修复 v006 的成品抽查（16 组字体 + 483 条 RIF 长度）回读记录。 |
| `cheats_verification.json` | 盘版 `1.02` 金手指 MIPS 片段离线单元测试结果。 |
| `r05_image_sync_report.json` | DLC `r05` 从本篇同步 14 种 / 19 处中文贴图的离线校验摘要。 |

## 已主动排除的数据

以下文件出于版权保护、体积与去资源化原则**未**纳入本仓库：
- `glyph_bitmaps.json`（提取的游戏字形点阵像素）
- `occurrences.jsonl`、`unique.jsonl`、`resources.jsonl`、`translation_memory.jsonl`（大规模提取文本/二进制元数据记录）
- 所有 `.iso`、`.edat`、`.dns`、`.pbp`、`.cpk`、`.mron`、`.rmd`、`.rmdt`、`.slz`、`.png`、`.mp4`、`.zip`、`.exe`、`ram_*.bin` 与玩家存档。
