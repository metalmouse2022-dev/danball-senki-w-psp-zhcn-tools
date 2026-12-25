"""Read-only alignment smoke test for one affected W DLC font stream."""
from pathlib import Path

from build_w_vita_boot_probe import aligned_stream, blocks
from build_w_vita_ins_align import independent_decode
from extract_w_text import open_loose_archive
from inventory_w_whiteblocks import decode, entries, payload
from w_iso9660 import need


sample = Path(__file__).resolve().parents[1] / 'work/dlc_202/art_r04/ex02.cpk'
with sample.open('rb') as stream:
    member = open_loose_archive(stream, sample).extract('1000')
    old = payload(member, entries(member)[88])

before = [pos for pos, *_ in blocks(old) if pos % 2]
need(before, 'sample must contain an odd block header')
new = aligned_stream(old)
need(all(pos % 2 == 0 for pos, *_ in blocks(new)), 'sample still misaligned')
need(new[:8] == old[:8] and new[12:32] == old[12:32], 'SLZ metadata differs')
need(decode(old) == decode(new) == independent_decode(new), 'unpacked bytes differ')
need(aligned_stream(new) == new, 'alignment pass is not idempotent')
print(f'ex02/1000/88: {len(before)} odd block header(s) fixed, bytes {len(old)} -> {len(new)}, unpacked data identical')
