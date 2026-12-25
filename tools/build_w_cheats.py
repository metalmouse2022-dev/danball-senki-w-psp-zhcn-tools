"""Generate standalone CWCheat codes for the matching W 1.02 executable."""

from dataclasses import dataclass
from pathlib import Path
import hashlib
import json
import struct

from capstone import Cs, CS_ARCH_MIPS, CS_MODE_LITTLE_ENDIAN, CS_MODE_MIPS32
from w_iso9660 import need, read_at, snapshot


ROOT = Path(__file__).resolve().parents[1]
RELEASE = ROOT / '【AI汉化】PSP Level5《纸箱战机W》'
ISO = RELEASE / '【AI汉化】PSP Level5《纸箱战机W》.iso'
WORK = ROOT / 'work/cheats_w_r01'
EBOOT_SHA = '8f84b16e7be68944faf23147976a47b72473d7b8fb02541963714056b9f2639c'
ELF_SHA = '19135f34ed0dd2a3775010d6888dee39c5e9249a84d02db221027e99e2684dcc'
USER_BASE = 0x08800000
RAM_BASE = 0x08000000
ELF_BASE = 0x08803028
MASK = 0xFFFFFFFF
ZERO, V0, A0, A1, T0, T1, S0, S2, SP = 0, 2, 4, 5, 8, 9, 16, 18, 29


@dataclass(frozen=True)
class Feature:
    name: str
    hook: int
    cave: int
    preimage: tuple[int, int]
    signature: tuple[int, int]
    factor: int
    cap: int
    increment: int
    total: int
    output: int
    store: int | None


FEATURES = (
    Feature('信用点入账 ×5', 0x0882E360, 0x08802A00, (0x18800004, 0x00808025),
            (0x0882E354, 0x27BDFFF0), 5, 99_999_999, S0, ZERO, S0, None),
    Feature('角色经验 ×3', 0x08834E84, 0x08802A80, (0x00822821, 0xAE450004),
            (0x08834E5C, 0x0E20BEB9), 3, 9_999_999, V0, A0, A1, 0xAE450004),
    Feature('武器熟练度 ×3', 0x088350C4, 0x08802B00, (0x00A42021, 0xAE240000),
            (0x088350BC, 0x8FA40004), 3, 9_999, A0, A1, A0, 0xAE240000),
    Feature('调校点数 ×3', 0x08834C80, 0x08802B80, (0x00A42021, 0xAE040008),
            (0x08834C74, 0x00408025), 3, 0x7FFFFFFF, A0, A1, A0, 0xAE040008),
)


def iword(op, rs, rt, imm):
    return (op << 26) | (rs << 21) | (rt << 16) | (imm & 0xFFFF)


def rword(fn, rd, rs, rt, shift=0):
    return (rs << 21) | (rt << 16) | (rd << 11) | (shift << 6) | fn


def jump(address):
    return 0x08000000 | ((address >> 2) & 0x03FFFFFF)


def constant(reg, value):
    return [iword(15, ZERO, reg, value >> 16), iword(13, reg, reg, value)]


def stub(feature):
    f = feature
    # Keep every scratch register intact and preserve the original stack frame
    # and HI/LO. Money's original delay slot already copied a0 to s0.
    words = [iword(9, SP, SP, -16), iword(43, SP, T0, 0), iword(43, SP, T1, 4)]
    branches = []

    def branch(op, rs, rt, label):
        branches.append((len(words), op, rs, rt, label))
        words.append(0)

    branch(6, f.increment, ZERO, 'original')
    words.append(0)
    if f.store is not None:
        # Negative totals are outside the normal progression range. Use the
        # original arithmetic for them instead of treating them as unsigned.
        branch(1, f.total, ZERO, 'original')
        words.append(0)
    words += constant(T0, f.cap // f.factor)
    words.append(rword(43, T0, T0, f.increment))
    branch(5, T0, ZERO, 'cap')
    words.append(rword(0, T1, ZERO, f.increment, 2 if f.factor == 5 else 1))
    words.append(rword(33, T1, T1, f.increment))
    if f.store is not None:
        words += constant(T0, f.cap)
        # Both operands are nonnegative signed values, so their difference fits.
        words.append(rword(35, T0, T0, f.total))
        words.append(rword(42, T0, T0, T1))
        branch(5, T0, ZERO, 'cap')
        words.append(0)
    branch(4, ZERO, ZERO, 'positive')
    words.append(rword(33, f.output, f.total, T1))
    cap = len(words)
    words += constant(f.output, f.cap)
    positive = len(words)
    if f.store is None:
        words += [iword(35, SP, T0, 0), iword(35, SP, T1, 4), jump(f.hook + 8), iword(9, SP, SP, 16)]
        original = len(words)
        words += [iword(35, SP, T0, 0), iword(35, SP, T1, 4), jump(0x0882E374), iword(9, SP, SP, 16)]
    else:
        branch(4, ZERO, ZERO, 'return')
        words.append(0)
        original = len(words)
        words.append(f.preimage[0])
        resume = len(words)
        words += [iword(35, SP, T0, 0), iword(35, SP, T1, 4), iword(9, SP, SP, 16), jump(f.hook + 8), f.store]
    labels = {'cap': cap, 'original': original, 'positive': positive}
    if f.store is not None:
        labels['return'] = resume
    for index, op, rs, rt, label in branches:
        words[index] = iword(op, rs, rt, labels[label] - index - 1)
    return words


def command(op, address, value):
    offset = address - USER_BASE
    need(0 <= offset < 0x01800000 and address % 4 == 0, 'invalid CWCheat word address')
    return ((op << 28) | offset, value)


def restore_block(feature):
    f = feature
    patched = [jump(f.cave)] if f.store is None else [jump(f.cave), 0]
    writes = [command(2, f.hook + 4 * i, f.preimage[i]) for i in range(len(patched))]
    checks = [(f.hook + 4 * i + j * 2, (w >> (16 * j)) & 0xFFFF)
              for i, w in enumerate(patched) for j in range(2)]
    return [(0xE0000000 | ((len(checks) - i - 1 + len(writes)) << 16) | half, address - USER_BASE)
            for i, (address, half) in enumerate(checks)] + writes


def generate(elf, ram_images):
    def word(address):
        return struct.unpack_from('<I', elf, address - ELF_BASE)[0]

    groups = {}
    traces = []
    restoring = []
    md = Cs(CS_ARCH_MIPS, CS_MODE_MIPS32 | CS_MODE_LITTLE_ENDIAN)
    phoff = struct.unpack_from('<I', elf, 28)[0]
    phsize, phcount = struct.unpack_from('<HH', elf, 42)
    loads = [struct.unpack_from('<8I', elf, phoff + phsize * i) for i in range(phcount)]
    first_load = min(p[2] for p in loads if p[0] == 1)
    for f in FEATURES:
        words = stub(f)
        end = f.cave + 4 * len(words)
        need(end <= f.cave + 0x80 and end <= first_load, f'code scratch range overlaps loaded program: {f.name}')
        original = struct.pack('<2I', *f.preimage)
        need((word(f.hook), word(f.hook + 4)) == f.preimage, f'wrong hook preimage: {f.name}')
        need(word(f.signature[0]) == f.signature[1], f'wrong guard preimage: {f.name}')
        for ram in ram_images:
            need(ram[f.hook - RAM_BASE:f.hook - RAM_BASE + 8] == original, f'RAM hook differs: {f.name}')
            need(not any(ram[f.cave - RAM_BASE:end - RAM_BASE]), f'RAM scratch range occupied: {f.name}')
        guards = [command(12, *f.signature), command(12, f.hook, f.preimage[0]), command(12, f.hook + 4, f.preimage[1])]
        cave = [command(2, f.cave + 4 * i, w) for i, w in enumerate(words)]
        writes = [command(2, f.hook, jump(f.cave))]
        if f.store is not None:
            writes.insert(0, command(2, f.hook + 4, 0))
        groups[f.name] = guards + cave + writes
        restoring += restore_block(f)
        traces.append({'name': f.name, 'hook': hex(f.hook), 'cave': hex(f.cave),
                       'preimage': [f'{w:08X}' for w in f.preimage], 'factor': f.factor, 'cap': f.cap,
                       'instructions': [f'{i.address:08X} {i.mnemonic} {i.op_str}'.rstrip()
                                        for i in md.disasm(struct.pack(f'<{len(words)}I', *words), f.cave)]})
        need(len(traces[-1]['instructions']) == len(words), f'undecodable stub: {f.name}')
    groups['恢复原版指令（先关掉上述倍率）'] = [command(12, *f.signature) for f in FEATURES] + restoring
    return groups, traces


def apply_codes(lines, memory):
    """Exercise the generated INI subset on a sparse, offline word image."""
    i = 0
    while i < len(lines):
        code, value = lines[i]
        op = code >> 28
        address = USER_BASE + (code & 0x0FFFFFFF)
        if op == 12:
            if memory.get(address, 0) != value:
                break
        elif op == 2:
            memory[address] = value
        elif op == 14:
            address = USER_BASE + value
            shift = (address & 2) * 8
            if (memory.get(address & ~3, 0) >> shift) & 0xFFFF != code & 0xFFFF:
                i += (code >> 16) & 0xFF
        else:
            raise ValueError('unexpected CWCheat instruction')
        i += 1


def execute(f, image, increment, total):
    """Run the exact patched delay-slot sequence, excluding the game loop."""
    reg = [0] * 32
    reg[SP], reg[T0], reg[T1] = 0x09FFF000, 0xAAAAAAAA, 0xBBBBBBBB
    reg[S0], reg[S2] = 0x09101000, 0x09102000
    reg[A0 if f.store is None else f.increment] = increment & MASK
    if f.store is not None:
        reg[f.total] = total & MASK
    data = {}

    def signed(x):
        return x if x < 0x80000000 else x - 0x100000000

    def step(insn, pc):
        op, rs, rt, rd = insn >> 26, (insn >> 21) & 31, (insn >> 16) & 31, (insn >> 11) & 31
        imm = insn & 0xFFFF
        simm = imm if imm < 0x8000 else imm - 0x10000
        a, b = reg[rs], reg[rt]
        target = None
        if op == 0:
            fn = insn & 63
            if fn == 0:
                reg[rd] = (b << ((insn >> 6) & 31)) & MASK
            elif fn == 33:
                reg[rd] = (a + b) & MASK
            elif fn == 35:
                reg[rd] = (a - b) & MASK
            elif fn == 37:
                reg[rd] = a | b
            elif fn == 42:
                reg[rd] = int(signed(a) < signed(b))
            elif fn == 43:
                reg[rd] = int(a < b)
            else:
                raise ValueError(f'unsupported MIPS function {fn}')
        elif op == 2:
            target = ((pc + 4) & 0xF0000000) | ((insn & 0x03FFFFFF) << 2)
        elif op in (1, 4, 5, 6):
            taken = ((op == 1 and rt == 0 and signed(a) < 0) or (op == 4 and a == b) or
                     (op == 5 and a != b) or (op == 6 and signed(a) <= 0))
            target = pc + 4 + 4 * simm if taken else pc + 8
        elif op == 9:
            reg[rt] = (a + simm) & MASK
        elif op == 13:
            reg[rt] = a | imm
        elif op == 15:
            reg[rt] = imm << 16
        elif op == 35:
            reg[rt] = data[a + simm]
        elif op == 43:
            data[a + simm] = b
        else:
            raise ValueError(f'unsupported MIPS opcode {op}')
        reg[0] = 0
        return target

    pc = f.hook
    for _ in range(64):
        target = step(image[pc], pc)
        if target is not None:
            need(step(image[pc + 4], pc + 4) is None, 'transfer in a delay slot')
            pc = target
        else:
            pc += 4
        if pc in (f.hook + 8, 0x0882E374):
            break
    else:
        raise ValueError('stub did not return')
    expected_pc = 0x0882E374 if f.store is None and increment <= 0 else f.hook + 8
    need(pc == expected_pc, 'wrong continuation')
    need((reg[SP], reg[T0], reg[T1]) == (0x09FFF000, 0xAAAAAAAA, 0xBBBBBBBB), 'scratch state changed')
    if f.store is None:
        return signed(reg[S0])
    store_rs = (f.store >> 21) & 31
    destination = reg[store_rs] + (f.store & 0xFFFF)
    need(data[destination] == reg[f.output], 'reward store did not receive the final sum')
    need(set(data) == {destination, 0x09FFEFF0, 0x09FFEFF4}, 'unexpected memory write')
    return signed(data[destination])


def verify(groups):
    original = {f.signature[0]: f.signature[1] for f in FEATURES}
    for f in FEATURES:
        original[f.hook], original[f.hook + 4] = f.preimage
    memory = original.copy()
    cases = 0
    for f in FEATURES:
        lines = groups[f.name]
        for address in (f.signature[0], f.hook, f.hook + 4):
            wrong = original.copy()
            wrong[address] ^= 1
            before = wrong.copy()
            apply_codes(lines, wrong)
            need(wrong == before, f'wrong version was patched: {f.name}')
        apply_codes(lines, memory)
        applied = memory.copy()
        apply_codes(lines, memory)
        need(memory == applied, 'periodic refresh rewrote a patched cheat')
        increments = [-2_147_483_648, -100, -1, 0, 1, 17, f.cap // f.factor,
                      f.cap // f.factor + 1, f.cap, 2_147_483_647]
        totals = [0] if f.store is None else [-20, 0, 1, 90, f.cap - 1, f.cap, 2_147_483_647]
        for total in totals:
            for inc in increments:
                actual = execute(f, memory, inc, total)
                expected = min(f.cap, total + inc * f.factor) if inc > 0 and total >= 0 else total + inc
                expected = ((expected + 0x80000000) & MASK) - 0x80000000
                need(actual == expected, f'{f.name}: total={total} reward={inc} got={actual} expected={expected}')
                cases += 1
    restore = list(groups.values())[-1]
    for f in FEATURES:
        selected = original.copy()
        apply_codes(groups[f.name], selected)
        apply_codes(restore, selected)
        need(all(selected[a] == w for a, w in original.items()), f'individual restore failed: {f.name}')
    apply_codes(restore, memory)
    need(all(memory[a] == w for a, w in original.items()), 'combined restore failed')
    return cases


def main():
    with ISO.open('rb') as f:
        files, _ = snapshot(f, ISO.stat().st_size)
        eboot = files['/PSP_GAME/SYSDIR/EBOOT.BIN']
        need(hashlib.sha256(read_at(f, eboot.lba * 2048, eboot.size)).hexdigest() == EBOOT_SHA, 'unexpected ISO EBOOT')
        sfo = files['/PSP_GAME/PARAM.SFO']
        data = read_at(f, sfo.lba * 2048, sfo.size)
    _, _, key_table, value_table, count = struct.unpack_from('<4s4I', data)
    fields = {}
    for i in range(count):
        key, fmt, size, _, offset = struct.unpack_from('<HHIII', data, 20 + i * 16)
        if fmt == 0x0204:
            name = data[key_table + key:].split(b'\0', 1)[0].decode('ascii')
            fields[name] = data[value_table + offset:value_table + offset + size].rstrip(b'\0').decode('utf8')
    need(fields['DISC_ID'] == 'NPJH50618' and fields['DISC_VERSION'] == '1.02', 'unexpected disc revision')
    elf = (ROOT / 'work/font_relocation_probe/EBOOT.elf').read_bytes()
    need(hashlib.sha256(elf).hexdigest() == ELF_SHA, 'wrong offline ELF')
    ram_dir = ROOT / 'work/whiteblock_live_20261117'
    ram = [(ram_dir / name).read_bytes() for name in ('ram_initial.bin', 'ram_natural_e358.bin')]
    groups, traces = generate(elf, ram)
    lines = ['_S NPJH-50618', '_G 纸箱战机 W 简体中文版 v008（盘版 1.02）',
             '// metalmouse 汉化版通关辅助 r01，全部默认关闭。']
    for name, rows in groups.items():
        lines += ['', f'_C0 {name}']
        lines += [f'_L 0x{code:08X} 0x{value:08X}' for code, value in rows]
    ini = '\n'.join(lines) + '\n'
    parsed = {}
    for line in ini.splitlines():
        if line.startswith('_C0 '):
            parsed[line[4:]] = []
        elif line.startswith('_L '):
            a, b = line[3:].split()
            parsed[next(reversed(parsed))].append((int(a, 16), int(b, 16)))
    need(parsed == groups, 'serialized cheat file differs from the generated codes')
    cases = verify(parsed)
    target = RELEASE / '专用金手指' / 'NPJH50618.ini'
    target.parent.mkdir(exist_ok=True)
    if target.exists():
        need(target.read_text('utf8') == ini, 'existing user cheat file differs')
    else:
        target.write_text(ini, encoding='utf8')
    report = dict(iso=str(ISO), disc_id=fields['DISC_ID'], disc_version=fields['DISC_VERSION'],
                  app_version=fields['APP_VER'], eboot_sha256=EBOOT_SHA, elf_sha256=ELF_SHA,
                  ini=str(target), ini_sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
                  instructions=traces, offline_mips_cases=cases, offline_guard_negative_cases=12,
                  offline_restore_cases=5, ram_snapshots_checked=2, runtime_verified=False)
    WORK.mkdir(exist_ok=True)
    (WORK / 'verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    print(f'{target}\nMIPS cases: {cases}; guard failures checked: 12; restore cases: 5')


if __name__ == '__main__':
    main()
