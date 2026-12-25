# PSP Main Game & Mizel Arc DLC

[简体中文](PSP实机版与DLC.md) | **English**

2026-11-20: User confirmed hardware tests passed for main game fix **v3** and Mizel Arc DLC **r04**. Published reference checksums (binaries are **not** included in this repository):
- Main game ISO (Hardware Fix v3): SHA-256 `10de76786ea8ad7051fb1c7e1fb8fb2530390439bed418ed240b33d1e314e39e`
- Mizel Arc DLC (r04, Hardware Fix v3): SHA-256 `7025a4e889302b1e426b4deaa29dacc8b08607a96c4bdbe15ea6c5b06eb5d93b`

## Update Loading & Setup

PPSSPP `1.19.3` reported corrupted download data because it booted disc `EBOOT.BIN` without loading external `PBOOT.PBP`. Switching to PPSSPP dev `v1.20.4-5015-g9416bbcab0d7` with a clean memory stick passed verification ([old loader](https://github.com/hrydgard/ppsspp/blob/v1.19.3/Core/PSPLoaders.cpp) · [external update docs](https://github.com/hrydgard/ppsspp/blob/master/docs/pkg_notes.md#how-ppsspp-handles-them)).

| Memory Stick Path | Contents |
| --- | --- |
| `PSP/GAME/NPJH50618/` | `PBOOT.PBP` (`APP_VER 02.02`), two `EDAT` files, `DA2FILE_PSP_OVL.DNS` |
| `PSP/SAVEDATA/NPJH50618DLCDATA/` | Original Download Data copy |
| `PSP/SAVEDATA/NPJH50618UNLOCKDATA/` | Original Unlock Data copy |

Cold-boot the ISO and verify `Ver.2.02` appears at the bottom-left of the title screen. Clear old install cache `PSP/SAVEDATA/NPJH50618DAT` when testing main game standalone so Japanese resources are not loaded from cache.

## DLC Injection Summary

- **r03 (Text)**: Unpacked `EDAT/PGD` via `w_dlc_read_pgd.c`, reserved 271 & 297 shared 16 px slots, injected `49,079` lines (5 oversized sections tightened; 50 gacha/arrival prompts kept in short English with Chinese unit names; `164` illegible/internal tags preserved), and repacked `PGD` with verified hashes.
- **r04 (Graphics + alignment)**: Ported localized title backgrounds/logos (`1100/2`, `1100/8`), replaced `PBOOT.PBP` `ICON0`/`PIC0` with credits, localized both `SAVEDATA` icons, and fixed `30 + 6 = 36` unaligned `SLZ2` block headers.
- **r05 (Main-game image sync)**: Matched `1000/86` (generic button prompts) and `1049/0` (battle prep buttons) by JP decompressed hash, syncing 14 unique textures across 19 references (`14` in `ex01`, `5` in `ex02`) with verified `SLZ2` alignment, CPK indices, and `PGD` checks.

## PS Vita Adrenaline Black-Screen Comparison

Comparing retail JP vs. v2 narrowed changes to 6 PNGs and 2 CPKs. Final v3 combines the boot-verified Build D CPKs (with 68 `SLZ2` block-header alignments in `DA2File_psp_ins.cpk`) and all 6 localized PSP system PNGs. See [LESSONS_LEARNED.en.md](LESSONS_LEARNED.en.md).
