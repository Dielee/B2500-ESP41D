#!/usr/bin/env python3
"""Run the REAL B2500 bootloader OTA handlers (uboot 107 or 108) in Unicorn and drive the
complete sequence exactly as the ESP will send it:

    0x3a (select target, byte4=2)  ->  0x50 INIT  ->  0x51 WRITE x N  ->  0x52 DONE

Frames are built with the real wire format `73 <len> <cmd> <payload> <xor>` (len = total
frame length incl. xor). uboot 108 enforces len 6/12/136 + XOR for 0x3a/0x50/0x51.

Usage: ota_emu2.py <bootloader-image.bin> <107|108> <new-firmware-image.bin> [--corrupt]
  bootloader-image: full flash image whose bootloader is emulated
  new-firmware:     full flash image; its app region (from 0x7800) is uploaded
Flash HAL / delay / reboot / mode-save / UART are stubbed; everything else is device code.
"""
import struct, sys
from unicorn import *
from unicorn.arm_const import *

BL_IMG, VARIANT, NEW_IMG = sys.argv[1], sys.argv[2], sys.argv[3]
CORRUPT = "--corrupt" in sys.argv

ADDR = {
    # dispatcher, flash_write, delay, reboot, resp_builder, set_mode(+save), ota-enable flag
    "107": dict(DISPATCH=0x08001be0, FLASH_WR=0x08003018, DELAY=0x08002fd4, REBOOT=0x080030d8,
                RESP=0x08001ec8, SETMODE=0x08002db4, FLAG=0x20000048),
    "108": dict(DISPATCH=0x08001c3c, FLASH_WR=0x080032dc, DELAY=0x08003298, REBOOT=0x080033a8,
                RESP=0x080020b8, SETMODE=0x08003078, FLAG=0x20000052),
}[VARIANT]

FLASH_BASE, APP_OFF = 0x08000000, 0x7800
APP_DEST = FLASH_BASE + APP_OFF
RAM_BASE, RAM_SIZE, SENT = 0x20000000, 0x20000, 0x02000000
STACK, FRAME = RAM_BASE + 0x10000, RAM_BASE + 0x1F000

bl = open(BL_IMG, "rb").read()
app = bytearray(open(NEW_IMG, "rb").read()[APP_OFF:])
size = len(app)
assert size % 128 == 0
cksum = (~sum(app)) & 0xFFFFFFFF          # checksum of the CORRECT image
if CORRUPT:
    app[size // 2] ^= 0x01                # flip one bit in what we actually send
nblocks = size // 128
print(f"bootloader={BL_IMG.split('/')[-1]} (uboot {VARIANT})  new app size={size:#x} "
      f"blocks={nblocks} ~sum={cksum:#010x} {'[CORRUPTED SEND]' if CORRUPT else ''}")

def frame(cmd, payload=b""):
    f = bytearray([0x73, 0, cmd]) + payload
    f[1] = len(f) + 1
    if cmd == 0x51: f[1] -= 0x80          # bootloader UART RX adds 128 itself for 0x51 (0x8001b84)
    x = 0
    for b in f: x ^= b
    return bytes(f) + bytes([x])

uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
FLASH_LEN = 0x40000                      # 256 KB part
uc.mem_map(FLASH_BASE, FLASH_LEN)
uc.mem_write(FLASH_BASE, bl[:APP_OFF])  # bootloader + config gap only
uc.mem_write(APP_DEST, b"\xFF" * (FLASH_LEN - APP_OFF))
uc.mem_map(RAM_BASE, RAM_SIZE)
uc.mem_map(SENT, 0x1000)

A = ADDR
for a in (A["FLASH_WR"], A["DELAY"], A["REBOOT"], A["RESP"], A["SETMODE"]):
    uc.mem_write(a, b"\x70\x47")          # bx lr

log = dict(writes=[], resp=[], modes=[], rebooted=False)
def hook(uc, addr, sz, _):
    r0, r1, r2 = (uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2))
    if addr == A["FLASH_WR"]:
        uc.mem_write(APP_DEST + r1, bytes(uc.mem_read(r0, 0x800)))
        log["writes"].append(r1)
        uc.reg_write(UC_ARM_REG_R0, 1)
    elif addr == A["RESP"]:
        log["resp"].append((r0 & 0xFF, bytes(uc.mem_read(r1, r2)) if 0 < r2 < 64 else b""))
    elif addr == A["SETMODE"]:
        log["modes"].append(r0)
    elif addr == A["REBOOT"]:
        log["rebooted"] = True
        uc.emu_stop()
for a in (A["FLASH_WR"], A["RESP"], A["SETMODE"], A["REBOOT"]):
    uc.hook_add(UC_HOOK_CODE, hook, begin=a, end=a + 2)

def call(f):
    uc.mem_write(FRAME, f + b"\x00")
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_R0, FRAME)
    uc.reg_write(UC_ARM_REG_R1, len(f))
    uc.reg_write(UC_ARM_REG_LR, SENT | 1)
    uc.emu_start(A["DISPATCH"] | 1, SENT, count=8_000_000)

def last(cmd):
    r = [p for c, p in log["resp"] if c == cmd]
    return r[-1].hex() if r else None

# 0) negative check: INIT before 0x3a must be refused
call(frame(0x50, struct.pack("<II", size, cksum)))
print(f"INIT without 0x3a        -> resp 50: {last(0x50)}  (expect refusal 0001)")
log["resp"].clear()

# 1) select target / enable OTA
call(frame(0x3a, b"\x00\x02"))
print(f"0x3a(00,02)              -> resp 3a: {last(0x3a)}  set_mode calls: {log['modes']}  "
      f"flag={uc.mem_read(A['FLAG'],1)[0]}")

# 2) INIT
call(frame(0x50, struct.pack("<II", size, cksum)))
print(f"INIT                     -> resp 50: {last(0x50)}")

# 3) WRITE
for i in range(nblocks):
    call(frame(0x51, struct.pack("<I", i * 128) + bytes(app[i*128:(i+1)*128])))
w51 = [p for c, p in log["resp"] if c == 0x51]
print(f"WRITE x{nblocks}             -> flash pages written: {len(log['writes'])} "
      f"(expect {(nblocks+15)//16}); 0x51 responses: {len(w51)} "
      f"distinct={sorted(set(p.hex() for p in w51))[:4]}")

# 4) DONE
call(frame(0x52))
print(f"DONE                     -> resp 52: {last(0x52)}  set_mode calls: {log['modes']}  "
      f"rebooted={log['rebooted']}")

prog = bytes(uc.mem_read(APP_DEST, size))
print(f"VERIFY flash == sent app: {prog == bytes(app)}")
ok = last(0x52) is not None and last(0x52).startswith("01") and log["rebooted"]
print("RESULT:", "ACCEPTED (status 1, mode->0, reboot)" if ok else "REJECTED (no apply)")
