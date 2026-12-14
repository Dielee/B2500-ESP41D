#!/usr/bin/env python3
"""Execute the REAL B2500 HMJ bootloader OTA handlers in Unicorn and drive a full
firmware upload (INIT -> WRITE*N -> DONE) against it, entirely in an emulated ARM CPU.

This validates the reverse-engineered frame format + ~sum checksum end-to-end without
touching any hardware. Flash HAL / delay / reboot are hooked out; everything else is
the device's own code running.
"""
import struct, sys
from unicorn import *
from unicorn.arm_const import *

FW = sys.argv[1] if len(sys.argv) > 1 else "116_HMJ-2_202508051050536604e3965.bin"
img = open(FW, "rb").read()

FLASH_BASE = 0x08000000
APP_OFF    = 0x7800
APP_DEST   = FLASH_BASE + APP_OFF
RAM_BASE   = 0x20000000
RAM_SIZE   = 0x20000
SENT       = 0x02000000          # return sentinel page

DISPATCH   = 0x08001be0
FLASH_WR   = 0x08003018
DELAY      = 0x08002fd4
REBOOT     = 0x080030d8
RESP       = 0x08001ec8          # response builder (+ UART send) -> hook & capture
MISC       = 0x08002db4          # called in DONE before reboot (touches peripherals)

# ----- new firmware to upload = the image's own app region -----
app = img[APP_OFF:]
size = len(app)
cksum = (~sum(app)) & 0xFFFFFFFF
assert size % 128 == 0, f"app size {size} not a multiple of 128"
nblocks = size // 128
print(f"image={FW}  app@0x{APP_OFF:x}  size={size} (0x{size:x})  blocks={nblocks}  "
      f"expected ~sum=0x{cksum:08x}")

uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)

# flash region (code + app), writable so the real checksum fn can read our uploaded bytes
flash_len = (len(img) + 0xFFF) & ~0xFFF
uc.mem_map(FLASH_BASE, flash_len)
uc.mem_write(FLASH_BASE, img)
# "erase" the app region to 0xFF so we can prove the upload actually programs it
uc.mem_write(APP_DEST, b"\xFF" * (flash_len - APP_OFF))

uc.mem_map(RAM_BASE, RAM_SIZE)
uc.mem_write(RAM_BASE, b"\x00" * RAM_SIZE)
uc.mem_map(SENT, 0x1000)

STACK = RAM_BASE + 0x10000
FRAME = RAM_BASE + 0x1F000

writes = []       # (offset, nbytes) captured from hooked flash_write
responses = []    # (cmd, payload) captured from hooked response builder

# Stub out HAL / peripheral / reboot functions: patch entry with `bx lr` (0x4770),
# and let a code hook do the Python-side work (read args etc.) before it returns.
for a in (FLASH_WR, DELAY, REBOOT, RESP, MISC):
    uc.mem_write(a, b"\x70\x47")

def hook(uc, addr, sz, _):
    if addr == FLASH_WR:
        src = uc.reg_read(UC_ARM_REG_R0)
        off = uc.reg_read(UC_ARM_REG_R1)
        uc.mem_write(APP_DEST + off, bytes(uc.mem_read(src, 0x800)))
        writes.append((off, 0x800))
        uc.reg_write(UC_ARM_REG_R0, 1)                 # success (nonzero)
    elif addr == RESP:
        cmd = uc.reg_read(UC_ARM_REG_R0) & 0xFF
        p   = uc.reg_read(UC_ARM_REG_R1)
        n   = uc.reg_read(UC_ARM_REG_R2)
        responses.append((cmd, bytes(uc.mem_read(p, n)) if 0 < n < 64 else b""))
    elif addr == REBOOT:
        uc.rebooted = True
        uc.emu_stop()

uc.rebooted = False
for a in (FLASH_WR, REBOOT, RESP):
    uc.hook_add(UC_HOOK_CODE, hook, begin=a, end=a+2)

def call(frame: bytes):
    """Run the dispatcher once on a frame (cmd at offset 2, payload at 3)."""
    uc.mem_write(FRAME, frame + b"\x00")
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_R0, FRAME)
    uc.reg_write(UC_ARM_REG_R1, len(frame))
    uc.reg_write(UC_ARM_REG_LR, SENT | 1)
    # DONE runs the real ~sum over 133 KB (~660k insns); give a generous budget.
    uc.emu_start(DISPATCH | 1, SENT, count=5_000_000)

# ---- INIT (0x50): size u32 @3, checksum u32 @7 ----
call(b"\x73\x00\x50" + struct.pack("<I", size) + struct.pack("<I", cksum))
print(f"after INIT: 0x20000024(size)=0x{struct.unpack('<I',uc.mem_read(0x20000024,4))[0]:x} "
      f"0x20000028(cksum)=0x{struct.unpack('<I',uc.mem_read(0x20000028,4))[0]:x} "
      f"0x2000003c(blocks)=0x{struct.unpack('<I',uc.mem_read(0x2000003c,4))[0]:x}")

# ---- WRITE (0x51): BYTE OFFSET u32 @3 (block*128, must be 0x800-aligned at page
#       boundaries), 128 data bytes @7 ----
for i in range(nblocks):
    chunk = app[i*128:(i+1)*128]
    call(b"\x73\x00\x51" + struct.pack("<I", i * 128) + chunk)

print(f"flash_write calls: {len(writes)}  (expected {nblocks//16} pages)")

# ---- DONE (0x52) ----
call(b"\x73\x00\x52")
status_resp = [r for r in responses if r[0] == 0x52]
print(f"DONE response(s): {[(hex(c), p.hex()) for c,p in status_resp]}")
print(f"computed cksum 0x2000002c=0x{struct.unpack('<I',uc.mem_read(0x2000002c,4))[0]:x}")
print(f"rebooted (apply) = {uc.rebooted}")

# ---- verify programmed flash == intended app ----
programmed = bytes(uc.mem_read(APP_DEST, size))
ok = programmed == app
print(f"\nVERIFY: programmed flash region == uploaded app : {ok}")
if not ok:
    diff = next(i for i in range(size) if programmed[i] != app[i])
    print(f"  first diff at app offset 0x{diff:x}")
status_ok = any(p == b"\x01" for c, p in status_resp)
print(f"RESULT: upload {'ACCEPTED (status=1, reboot)' if (status_ok and uc.rebooted) else 'REJECTED'}")
