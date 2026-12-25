"""Historical runtime probe. Idle-thread calls produced a mutex error.

Only the read-only status mode remains enabled. Use normal game-flow breakpoints
for follow-up diagnosis, as documented in docs/白块现场离线分析_20261117.md.
"""
import argparse
import base64
import json
from pathlib import Path
import struct
import time

from websockets.sync.client import connect

WORK = Path(__file__).resolve().parents[1] / 'work/whiteblock_live_20261117'


class Debugger:
    def __init__(self):
        self.socket = connect('ws://127.0.0.1:2661/debugger', subprotocols=['debugger.ppsspp.org'], open_timeout=3)
        self.ticket = 0

    def request(self, event, **params):
        self.ticket += 1
        ticket = str(self.ticket)
        self.socket.send(json.dumps({'event': event, 'ticket': ticket, **params}))
        while True:
            result = json.loads(self.socket.recv(timeout=5))
            if result.get('ticket') == ticket:
                if result['event'] == 'error':
                    raise RuntimeError(result)
                return result

    def read(self, address, size):
        return base64.b64decode(self.request('memory.read', address=address, size=size)['base64'])

    def write(self, address, data):
        return self.request('memory.write', address=address, base64=base64.b64encode(data).decode())

    def word(self, address):
        return struct.unpack('<I', self.read(address, 4))[0]

    def put(self, address, value):
        return self.request('memory.write_u32', address=address, value=value)

    def call(self, label, address, arguments):
        status = self.request('cpu.status')
        assert status['stepping'] and not status['paused'], status
        saved = self.request('cpu.getAllRegs')
        gpr = saved['categories'][0]['uintValues']
        pc, sp = gpr[32], gpr[29]
        assert pc == 0x0897b9f0, f'Expected paused idle-thread entry, found {pc:#x}'
        assert not any(b['address'] == pc for b in self.request('cpu.breakpoint.list')['breakpoints'])
        stack = self.read(sp - 4096, 4096)
        (WORK / (label + '_registers.json')).write_text(json.dumps(saved, indent=2), encoding='utf8')
        (WORK / (label + '_stack.bin')).write_bytes(stack)
        self.request('cpu.breakpoint.add', address=pc)
        for name, value in {**arguments, 'ra': pc, 'pc': address}.items():
            self.request('cpu.setReg', name=name, value=value)
        self.socket.send(json.dumps({'event': 'cpu.resume'}))
        deadline = time.monotonic() + 5
        reached = False
        while time.monotonic() < deadline:
            event = json.loads(self.socket.recv(timeout=5))
            if event['event'] == 'cpu.stepping':
                reached = event.get('pc') == pc
                break
        if not reached:
            self.socket.send(json.dumps({'event': 'cpu.stepping'}))
            raise RuntimeError('Function did not return to the saved entry; emulator left paused for diagnosis')
        returned = self.request('cpu.getAllRegs')
        self.write(sp - 4096, stack)
        for category in saved['categories']:
            for index, value in enumerate(category['uintValues']):
                self.request('cpu.setReg', category=category['id'], register=index, value=value)
        self.request('cpu.breakpoint.remove', address=pc)
        (WORK / (label + '_returned.json')).write_text(json.dumps(returned, indent=2), encoding='utf8')
        return returned['categories'][0]['uintValues'][2]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['status', 'bottom', 'top', 'rebuild_bottom', 'rebuild_top', 'resume'])
    args = parser.parse_args()
    if args.mode != 'status':
        parser.error('Idle-thread mutation probes are retired after the recorded mutex error; use normal game-flow breakpoints.')
    debugger = Debugger()
    try:
        if args.mode == 'status':
            print(debugger.request('cpu.status'))
            for obj in (0x0910d1d4, 0x0910d218):
                print(hex(obj), [hex(x) for x in struct.unpack('<17I', debugger.read(obj, 68))])
        elif args.mode in ('bottom', 'top'):
            obj, raw, texture = ((0x0910d1d4, 0x08626970, 0x08648c40) if args.mode == 'bottom' else
                                 (0x0910d218, 0x08624fc0, 0x086485d0))
            assert debugger.word(obj) == 0 and debugger.word(obj + 4) == 0
            assert debugger.word(raw) == 0x524d4420 and debugger.word(texture) == 0x41494620
            assert debugger.word(raw + 0x78) == 0
            debugger.put(raw + 0x78, 1)
            debugger.put(obj + 4, texture)
            result = debugger.call('init_' + args.mode, 0x08944f30, {'a0': obj, 'a1': raw, 'a2': obj + 4})
            debugger.put(obj + 4, 0)
            print('return', result, 'array', hex(debugger.word(obj)), 'count', debugger.word(obj + 0x2c))
        elif args.mode.startswith('rebuild_'):
            obj, slot, mid = ((0x09650a20, 21, 19000) if args.mode == 'rebuild_bottom' else (0x096507f0, 22, 18000))
            assert debugger.word(obj + 0x1b4) == mid
            debugger.put(obj + 0x1b4, 0)
            result = debugger.call(args.mode, 0x0893ddf8, {'a0': obj, 'a1': slot, 'a2': mid})
            print('return', hex(result), 'message', debugger.word(obj + 0x1b4))
        else:
            debugger.socket.send(json.dumps({'event': 'cpu.resume'}))
            print('resume requested')
    finally:
        debugger.socket.close()


if __name__ == '__main__':
    main()
