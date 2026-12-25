# tools/ 工具分层索引

**简体中文** | [English](README.en.md)

所有脚本均为脱敏后的源码，**不包含**游戏资源、字体文件、编译产物或 API 密钥。依赖与外部模块见 [../docs/环境与复现指南.md](../docs/环境与复现指南.md)。

## 1. 核心库（共用底层）
- `w_iso9660.py`：只读 ISO9660 目录与扇区区间审计。
- `w_font.py`：`RMDT` 4bpp RGBA4444 字库图集读写与校验（封装 `rmd.py`）。
- `w_aif.py`：`AIF/AMF` 图片读取与无损索引平面写回（含 PSP 16B×8 swizzle）。
- `w_slz_opt.py`：动态规划 `SLZ2` 压缩编码器（注意：写入最终镜像前必须结合 `aligned_stream` 做偶数块头对齐检查）。
- `w_dlc_read_pgd.c` + `compile_w_dlc_pgd.cmd`：DLC `EDAT/PGD` 解密解包与重封源码（需自备 `libkirk` 编译）。

## 2. 最终版主流程与修复脚本
- **全量文本回填与封包**：`extract_w_text.py` → `prepare_w_translation.py` → `merge_w_translation.py` → `build_w_full.py`（支持 `--revision v003/v004/v005`）→ `verify_w_native_pixels.py` → `pack_w_full.py`
- **白块加载修复（v006 关键）**：`inventory_w_whiteblocks.py` → `build_w_whiteblocks_v006.py` → `verify_w_whiteblocks_v006.py`
- **图片汉化与手修标题（v007 / v008）**：`extract_w_images.py`、`extract_w_image_frames.py`、`ocr_w_images.py`、`prepare_w_image_*.py`、`prepare_w_help_screenshots.py`、`clean_w_help_background.py`、`make_w_logo_face.py`、`render_w_image_edits.py`、`check_w_image_budgets.py`、`prepare_w_system_images.py`、`pack_w_images_v007.py`、`verify_w_images_v007.py`、`build_w_title_manual_v008.py`
- **PS Vita 肾上腺素黑屏修复（v3 关键）**：`build_w_vita_boot_probe.py`（`blocks()` / `aligned_stream()`）、`build_w_vita_ins_align.py`（`collect()`）、`check_w_slz2_sample.py`
- **米泽尔篇 DLC (`Ver.2.02`)**：`prepare_w_dlc_text.py`、`review_w_dlc_glyphs.py`、`translate_w_dlc.py`、`review_w_dlc_translation.py`、`build_w_dlc_text.py`、`check_w_dlc_images.py`、`build_w_dlc_graphics_r04.py`、`build_w_dlc_image_sync.py`
- **通关辅助金手指 (`1.02`)**：`build_w_cheats.py`

## 3. 初步调查与阶段参考脚本
- `investigation/probe_resources.py`、`probe_slz.py`、`probe_lua.py`、`probe_wars_compat.py`：CPK ITOC、SLZ 0-3、Lua 5.1 字节码与 3DS Wars 兼容性探针。
- `api_v002.py`、`translate_w_api.py`、`retry_w_image_api.py`、`draft_w_image_text.py`：脱敏后的翻译 API 调用参考（不含任何密钥）。
- `build_w_sample.py` / `prepare_w_sample.py` / `pack_w_sample.py` / `build_v002.py` / `build_w_relocation_probe.py` / `build_w_font_growth_probe.py` / `build_w_psp_r01.py` / `build_w_psp_fixed_lba.py` 等：各里程碑及依赖被复用脚本。
- `live_whiteblock_probe.py` / `read_live_psp_ram.py`：PPSSPP 调试器 WebSocket / 只读 RAM 诊断工具。
