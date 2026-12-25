# `tools/` Layered Script Index

[简体中文](README.md) | **English**

All scripts are sanitized source files—**no** game assets, fonts, compiled binaries, or API keys are included. See [../docs/SETUP_AND_REPRODUCE.en.md](../docs/SETUP_AND_REPRODUCE.en.md) for dependencies and external modules.

## 1. Core Libraries
- `w_iso9660.py`: Read-only ISO9660 directory and sector range auditor.
- `w_font.py`: `RMDT` 4bpp RGBA4444 font atlas reader/writer (wraps `rmd.py`).
- `w_aif.py`: `AIF/AMF` image reader and lossless indexed-plane writer (PSP 16B×8 swizzle).
- `w_slz_opt.py`: DP-optimized `SLZ2` compressor (always run `aligned_stream` even-header alignment before writing final discs).
- `w_dlc_read_pgd.c` + `compile_w_dlc_pgd.cmd`: DLC `EDAT/PGD` decrypt/unpack/repack source (supply `libkirk` separately).

## 2. Final Main Pipeline & Fix Scripts
- **Full text injection & packing**: `extract_w_text.py` → `prepare_w_translation.py` → `merge_w_translation.py` → `build_w_full.py` (`--revision v003/v004/v005`) → `verify_w_native_pixels.py` → `pack_w_full.py`
- **White-block loading fix (v006 critical)**: `inventory_w_whiteblocks.py` → `build_w_whiteblocks_v006.py` → `verify_w_whiteblocks_v006.py`
- **Images & custom title (v007 / v008)**: `extract_w_images.py`, `extract_w_image_frames.py`, `ocr_w_images.py`, `prepare_w_image_*.py`, `prepare_w_help_screenshots.py`, `clean_w_help_background.py`, `make_w_logo_face.py`, `render_w_image_edits.py`, `check_w_image_budgets.py`, `prepare_w_system_images.py`, `pack_w_images_v007.py`, `verify_w_images_v007.py`, `build_w_title_manual_v008.py`
- **PS Vita Adrenaline black-screen fix (v3 critical)**: `build_w_vita_boot_probe.py` (`blocks()` / `aligned_stream()`), `build_w_vita_ins_align.py` (`collect()`), `check_w_slz2_sample.py`
- **Mizel Arc DLC (`Ver.2.02`)**: `prepare_w_dlc_text.py`, `review_w_dlc_glyphs.py`, `translate_w_dlc.py`, `review_w_dlc_translation.py`, `build_w_dlc_text.py`, `check_w_dlc_images.py`, `build_w_dlc_graphics_r04.py`, `build_w_dlc_image_sync.py`
- **QoL cheats (`1.02`)**: `build_w_cheats.py`

## 3. Early Investigation & Reference Scripts
- `investigation/probe_resources.py`, `probe_slz.py`, `probe_lua.py`, `probe_wars_compat.py`: CPK ITOC, SLZ 0–3, Lua 5.1 bytecode & 3DS Wars probes.
- `api_v002.py`, `translate_w_api.py`, `retry_w_image_api.py`, `draft_w_image_text.py`: Sanitized API helper references (no keys).
- Milestone builders & live PPSSPP debug helpers (`live_whiteblock_probe.py`, `read_live_psp_ram.py`).
