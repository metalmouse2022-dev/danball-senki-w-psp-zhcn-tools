# *Danball Senki W* QoL Cheats r01

[简体中文](金手指.md) | **English**

Targets `NPJH50618` disc version **`1.02`** (`DISC_VERSION=1.02`, `APP_VER=01.00`; `EBOOT.BIN` SHA-256 `8f84b16e7be68944faf23147976a47b72473d7b8fb02541963714056b9f2639c`). **All four multipliers default to OFF** inside `cheats/NPJH50618.ini` and may be toggled independently.

| Toggle | Effect |
| --- | --- |
| Credits ×5 | Multiplies positive credit gains by 5×; purchases/gacha deductions stay normal (cap `99,999,999`) |
| Character EXP ×3 | Multiplies character EXP gains by 3×; preserves level-up & cap logic |
| Weapon Proficiency ×3 | Multiplies weapon proficiency gains by 3× |
| Tuning Points ×3 | Multiplies LBX part tuning point gains by 3× |
| Restore Original Instructions | Restores patched entrypoints within the current session |

## Install & Disable

1. Copy `cheats/NPJH50618.ini` to your PPSSPP memory stick's `PSP/Cheats/` folder (back up any existing file first). See [PPSSPP Cheats Reference](https://www.ppsspp.org/docs/reference/cwcheats/).
2. Enable cheats in PPSSPP, cold-boot disc `1.02` (**do not enable with `Ver.2.02` update active**), and toggle desired options in the pause menu.
3. To disable, uncheck multipliers and restart the game (or briefly enable "Restore Original Instructions" while idle in-game). Already-saved progress is kept.

## Verification Notes

- Hook addresses verified against decrypted ELF and two RAM snapshots: credits `0x0882E360`, character EXP `0x08834E84`, weapon proficiency `0x088350C4`, tuning points `0x08834C80` (code caves sit in verified zero-filled padding ahead of the main load address).
- Tested offline across 220 MIPS snippet cases (positive/negative deltas, saturation, delay slots, register/stack restore), 12 signature-mismatch guards, and 5 restore combos against [PPSSPP v1.19.3 `CwCheat.cpp`](https://github.com/hrydgard/ppsspp/blob/v1.19.3/Core/CwCheat.cpp).
- Rebuild & verify entry: `python -X utf8 tools/build_w_cheats.py`.
- In-game PPSSPP and PSP plugin testing remain pending.
