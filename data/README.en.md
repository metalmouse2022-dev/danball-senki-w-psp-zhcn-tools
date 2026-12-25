# `data/` Technical Data & Audit Summaries

[简体中文](README.md) | **English**

Retains only **pure technical specifications and offline verification reports**—no game assets, glyph pixels, or bulk raw text dumps.

| File | Purpose |
| --- | --- |
| `glossary.json` | 469 JP-ZH terminology entries (`ja` / `zh` / `status` / `source` / `usage`) keeping main game and DLC consistent. |
| `coverage.json` | Full text extraction coverage stats. |
| `round1_audit.json` / `round2_audit.json` | Round 1 & 2 offline translation QA stats (counts, control codes, glossary, source breakdown). |
| `translation_manifest.json` / `translation_progress.json` | Unique entry counts, dedup hits, and injection progress. |
| `dlc_status.json` / `dlc_translation_status.json` | Mizel Arc DLC `Ver.2.02` text/image dedup & translation stats. |
| `whiteblock_final_readback.json` | v006 white-block readback spot check (16 font sets + 483 RIF lengths). |
| `cheats_verification.json` | Offline MIPS unit test report for disc `1.02` QoL cheats. |
| `r05_image_sync_report.json` | Offline verification summary of 14 textures / 19 refs synced into DLC `r05`. |

## Intentionally Excluded Data

- `glyph_bitmaps.json` (extracted game glyph pixels)
- `occurrences.jsonl`, `unique.jsonl`, `resources.jsonl`, `translation_memory.jsonl` (bulk extracted text/metadata)
- All `.iso`, `.edat`, `.dns`, `.pbp`, `.cpk`, `.mron`, `.rmd`, `.rmdt`, `.slz`, `.png`, `.mp4`, `.zip`, `.exe`, `ram_*.bin`, and player saves.
