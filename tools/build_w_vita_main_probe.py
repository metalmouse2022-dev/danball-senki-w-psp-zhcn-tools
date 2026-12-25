"""Replace one original CPK in a Vita-tested base with its translated counterpart."""
import argparse
import hashlib
import json
from pathlib import Path

from build_w_psp_r01 import ROOT, JP_SHA, MAIN, INS, copy_region, region_hash
from build_w_vita_xmb_probe import SOURCE as ALIGNED, SOURCE_SHA as ALIGNED_SHA
from build_w_vita_ins_align import TARGET as D_IMAGE
from w_iso9660 import snapshot, owners, need


def swap_package(base_path, base_sha, donor_path, donor_sha, package, target):
    partial = target.with_suffix('.iso.partial')
    report = target.with_suffix('.json')
    need(not any(p.exists() for p in (target, partial, report)), 'test output already exists')
    size = base_path.stat().st_size
    with base_path.open('rb') as base, donor_path.open('rb') as cn:
        need(hashlib.file_digest(base, 'sha256').hexdigest() == base_sha, 'test base differs')
        need(hashlib.file_digest(cn, 'sha256').hexdigest() == donor_sha, 'CPK donor differs')
        original, ranges = snapshot(base, size)
        donor, _ = snapshot(cn, donor_path.stat().st_size)
        entry = original[package]
        start, end = entry.allocation
        need(entry.size == end - start == donor[package].size and owners(ranges, (start, end)) == [package],
             'CPK does not fit the original slot')
        donor_start = donor[package].allocation[0]
        with partial.open('xb') as out:
            copy_region(base, out, 0, start)
            copy_region(cn, out, donor_start, entry.size)
            copy_region(base, out, end, size - end)
        with partial.open('rb') as out:
            need(snapshot(out, partial.stat().st_size)[0] == original, 'original disc directory differs')
            for inp, offset, output_offset, length in (
                (base, 0, 0, start), (cn, donor_start, start, entry.size), (base, end, end, size - end),
            ):
                need(region_hash(inp, offset, length) == region_hash(out, output_offset, length),
                     'disc extent does not match its source')
            out.seek(0)
            sha = hashlib.file_digest(out, 'sha256').hexdigest()
    partial.rename(target)
    result = dict(iso=target.name, sha256=sha, bytes=size, base_sha256=base_sha, donor_sha256=donor_sha,
                  replaced_file=package, start_lba=entry.lba, cpk_bytes=entry.size,
                  offline_verified=True, vita_test='pending')
    report.write_text(json.dumps(result, indent=2) + '\n', encoding='utf8')
    print(sha)


def main(base_path, add_ins=False):
    if add_ins:
        swap_package(base_path, 'c630d1eb4b976196a7d98aefd1a6321afe29fe6c3e2624c321ae9ecd02e0d126',
                     ALIGNED, ALIGNED_SHA, INS, ROOT / 'build/W_C_INS.iso')
    else:
        swap_package(base_path, JP_SHA, ALIGNED, ALIGNED_SHA, MAIN, ROOT / 'build/W_JP_CNMAIN.iso')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base', type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--add-ins-to-a', action='store_true', help='use the passing A ISO as base')
    mode.add_argument('--full-vita', action='store_true', help='merge the tested D install CPK into ALIGN')
    args = parser.parse_args()
    if args.full_vita:
        swap_package(args.base, ALIGNED_SHA, D_IMAGE, 'e02e6e3e264050aa9fca73a3e8d30261502e363ce3ac32b6459ac80a9b61016f',
                     INS, ROOT / 'build/W_VITA_FULL.iso')
    else:
        main(args.base, args.add_ins_to_a)
