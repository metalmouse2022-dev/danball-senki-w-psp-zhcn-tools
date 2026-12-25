# Environment and Reproduction Guide

[简体中文](环境与复现指南.md) | **English**

## 1. Base Environment

- **OS**: Windows (`pwsh` used in original workspace; core Python parsers/packers are portable).
- **Python**: 3.10+ (3.11+ recommended).
- **Dependencies**:
  ```bash
  pip install -r requirements.txt
  ```
- **C compiler (only for DLC `EDAT/PGD`)**: MSVC (`cl.exe`) or MinGW/GCC plus user-supplied `libkirk` source (see `tools/compile_w_dlc_pgd.cmd`).

## 2. User-Supplied External Modules & Inputs

| Category | Details / Reference Checksum | Location / Env Var |
| --- | --- | --- |
| Retail JP ISO | PSP *Danball Senki W* (`NPJH50618`, disc `1.02` / `APP_VER 01.00`), `1,750,728,704` B, SHA-256 `17222f0511ac5448da8faa5cf4a37dfb9db5bad64c01b4223254e220beedd42b` | Point script constants at a local **copy** |
| `rmd.py` / `slz.py` | From [tr45hcode/danball-senki-wars-english-patch](https://github.com/tr45hcode/danball-senki-wars-english-patch) | Historically at `work/investigation_20261116/references/wars/` |
| `boost_cpk` | Optional `UtfTable`/`layla_decode` helper (standard CRI `@UTF`/CRILAYLA works too) | `LBX_BOOST_DIR` |
| `libkirk` | Required to compile `tools/w_dlc_read_pgd.c` | `work/dlc_image_sync/libkirk/` |
| Fonts | Fusion Pixel Simplified `8/10/12px`, HarmonyOS Sans SC Black, `msyh.ttc` | `LBXW_PIXEL_FONTS_DIR` / `fonts/` |
| Optional LLM API | Sanitized; pass local config path via `GEMINI_API_CONFIG` | Never commit keys |

## 3. Core Mainline Pipeline (`1.02`)

Always work on a **copy** of your retail ISO and separate output directories:

1. **Inspection & extraction**: `tools/investigation/probe_resources.py`, `probe_slz.py`, `probe_lua.py`, `tools/extract_w_text.py`
2. **Translation prep & merge**: `tools/prepare_w_translation.py` → `tools/translate_w_api.py` (optional) → `tools/merge_w_translation.py`
3. **Install-area relocation & atlas growth probes**: `tools/build_w_relocation_probe.py`, `tools/build_w_font_growth_probe.py`
4. **Full text injection & native pixel font**: `tools/build_w_full.py --revision v005` → `tools/verify_w_native_pixels.py` → `tools/pack_w_full.py --revision v005`
5. **White-block loading fix (mandatory!)**: `tools/inventory_w_whiteblocks.py` → `tools/build_w_whiteblocks_v006.py` → `tools/verify_w_whiteblocks_v006.py` (fixes `RMD +0x78` texture count, `TDMR` SLZ `+0x18 bit 0`, `0xFFFFFF80`-aligned texture keys & `SeekFile RIF` lengths).
6. **Image & system graphic edits**: `tools/render_w_image_edits.py` → `tools/check_w_image_budgets.py` → `tools/prepare_w_system_images.py` → `tools/pack_w_images_v007.py` → `tools/verify_w_images_v007.py` → `tools/build_w_title_manual_v008.py`
7. **Hardware black-screen `SLZ2` header alignment (mandatory!)**: `tools/build_w_vita_boot_probe.py` (`blocks()` / `aligned_stream()`) and `tools/build_w_vita_ins_align.py` (`collect()`)—every non-final compressed block header must start on an even offset without exceeding slot or parent RIF read length.

## 4. Mizel Arc DLC (`Ver.2.02`) Pipeline

1. Build `tools/w_dlc_read_pgd.c` with `libkirk` to decrypt `DA2File_psp_ex01.EDAT` / `DA2File_psp_ex02.EDAT`.
2. `tools/prepare_w_dlc_text.py` → `tools/translate_w_dlc.py` → `tools/review_w_dlc_translation.py` → `tools/build_w_dlc_text.py`
3. `tools/build_w_dlc_graphics_r04.py` (ports title/credit & fixes 36 `SLZ2` header alignments)
4. `tools/build_w_dlc_image_sync.py` (syncs 14 localized button/combat textures / 19 refs)

## 5. QoL Cheats (`1.02`) & PSV (`PCSG00077`) Notes

```bash
python tools/build_w_cheats.py
```
Outputs `cheats/NPJH50618.ini` and `data/cheats_verification.json` (**disc `1.02` only—do not enable under `Ver.2.02`**).

For future PS Vita (`PCSG00077`) research: `CPK / MRON3.00 / SLZ / RMD` logic, glossary, white-block registration, and `SLZ2` alignment lessons carry over directly, whereas GXT/PowerVR textures, `960×544` layouts, and ARM `eboot.bin` cheats require separate adaptation.
