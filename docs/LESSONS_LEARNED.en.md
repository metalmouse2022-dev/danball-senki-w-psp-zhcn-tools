# *Danball Senki W* Localization Lessons Learned

[简体中文](汉化经验总结.md) | **English**

Applies to PSP `NPJH50618` disc version `1.02`. Both major hardware/rendering failures were traced to **SLZ2 block-header alignment during decompression** and **texture registration metadata during text rendering**.

## 1. Hardware Black Screen & `SLZ2` Block-Header Alignment

PPSSPP booted fine and retail JP booted fine on PS Vita Adrenaline, yet the localized build black-screened (followed by `C1-2858-3` on relaunch). Single-variable hardware A/B testing isolated `DA2File_psp_ins.cpk`:

| Build | Vita Adrenaline Result |
| --- | --- |
| A: Retail + localized main CPK (9 fixed streams) | Boots |
| C: Build A + localized `DA2File_psp_ins.cpk` | Black screen |
| D: Build C + 68 `SLZ2` block-header alignments across 56 members | Boots |

**Root cause**: At `0x08AD3B28`, the engine reads each 16-bit block length using **`lhu`** and jumps to `hdr + 2 + block_len`. Whenever a non-final compressed block had an odd length, the next block header landed on an **odd address** (e.g., `main/1100/2` jumped to offset `53,137`). PPSSPP's interpreter tolerated it; real MIPS hardware triggered an address error exception ([MIPS32 Manual](https://s3-eu-west-1.amazonaws.com/downloads-mips/documents/MD00086-2B-MIPS32BIS-AFP-05.04.pdf) · [PPSSPP MIPSInt.cpp](https://github.com/hrydgard/ppsspp/blob/v1.20.4/Core/MIPS/MIPSInt.cpp)).

**In-place fix**: Pad odd-length non-final compressed blocks with 1 zero byte, increment the block length by 1, and update the compressed payload size at stream header `+0x08`—keeping decompression length, block size, and texture flags intact, and verifying parent `SeekFile RIF` read lengths. DLC `r04` fixed 36 additional instances. Run:

```powershell
python -B tools/check_w_slz2_sample.py
```

Key helpers: `blocks()` / `aligned_stream()` in [`../tools/build_w_vita_boot_probe.py`](../tools/build_w_vita_boot_probe.py) and `collect()` in [`../tools/build_w_vita_ins_align.py`](../tools/build_w_vita_ins_align.py).

## 2. White-Block Glyphs: Tracing Text to Texture Registration

On v005, two location labels (`ins/6580`, messages `18000` & `19000`) rendered as solid white blocks on cold boot without install cache. Step-by-step live breakpoint inspection established:

| Checkpoint | Finding |
| --- | --- |
| Glyph data in RAM? | Both RMDs, Chinese glyphs, and RMDTs were present in RAM. |
| Texture count? | `RMD +0x78` was still `0`. Changing it to `1` immediately created texture objects. |
| Handle at draw time? | Breakpoint at `0x0893E358` returned cached handle `0`. |
| Buffer registration? | Normalized image key existed, but pixel UUID was missing from AMF's buffer table. |
| Which flag branched differently? | Loader at `0x08967270` checks **`SLZ header +0x18 bit 0`**. Newly added RMDTs copied plain RMD text headers (`bit 0 == 0`), skipping AMF registration. Fixing `bit 0` (and `+0x1A = 16`) enabled registration. |

Additionally, the engine masks the low word of texture IDs by **`0xFFFFFF80`**; new single-page atlases must allocate unique 128-aligned keys across both image and palette references.

**Rollout (`v006`)**: After proving the fix on the two `ins/6580` labels (`whiteblock_r01`), v006 fixed **442 texture counts**, **389 RMDT registration headers**, and **483 `SeekFile RIF` read lengths** (480 pre-existing shortfalls + 3 from recompression). Passed user hardware verification. See [`白块全量修复_v006.md`](白块全量修复_v006.md) (Chinese) and [`白块现场离线分析_20261117.md`](白块现场离线分析_20261117.md) (Chinese).

## 3. Other Key Lessons

- **Relocate before expanding**: Real game data lives in `DA2File_psp_ins.cpk`. Relocate intact over `INSDIR/INSDATA.DNS` first (`r01`), verify, then expand atlases (`r02`).
- **Keep pixel fonts 1:1**: Pad 12 px Fusion Pixel glyphs transparently into 14×14 regions rather than stretching (`v005`).
- **Layer text, graphics, DLC & cheats separately**: Protect English/icons via ATD visible slices (`v007`/`v008`), verify active game version and icon sources separately inside DLC updates, and ship `1.02` cheats as a separate default-off INI.
