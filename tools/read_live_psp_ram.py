"""Read only the PSP RAM range from an explicitly selected PPSSPP process."""
import argparse
import ctypes
from ctypes import wintypes
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--pid', type=int, required=True)
    parser.add_argument('--base', type=lambda v: int(v, 16), required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                       ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    kernel.ReadProcessMemory.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x0010, False, args.pid)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        size = 32 * 1024 * 1024
        buffer = ctypes.create_string_buffer(size)
        copied = ctypes.c_size_t()
        if not kernel.ReadProcessMemory(handle, args.base + 0x08000000, buffer, size, ctypes.byref(copied)):
            raise ctypes.WinError(ctypes.get_last_error())
        if copied.value != size:
            raise ValueError('Incomplete PSP RAM snapshot')
        with args.output.open('xb') as out:
            out.write(buffer.raw)
        print('PSP RAM bytes saved', copied.value)
    finally:
        kernel.CloseHandle(handle)


if __name__ == '__main__':
    main()
