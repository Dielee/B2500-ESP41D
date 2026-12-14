#!/usr/bin/env python3
"""B2500 mainboard OTA over the ESP32 FC41D-replacement (EXPERIMENTAL).

Drives the host MCU's own bootloader update protocol through the ESPHome API action
`mb_ota_frame` (B2500-ESP41D firmware with the persistent "Mainboard OTA" switch):

  1. 73 06 23 2b 01 xor   app: "enter upgrade" -> bootloader mode 1 (5 min window), reboot.
                          The bootloader power-cycles the FC41D slot -> the ESP reboots too.
  2. reconnect, confirm the ESP rebooted and the host is NOT the app any more
  3. 73 06 3a 00 02 xor   bootloader: OTA mode 2 (persistent, no timeout)  <- point of no return
  4. 0x50 INIT size,~sum  5. 0x51 WRITE x N (offset,128 B)  6. 0x52 DONE -> mode 0, new app

Default is a DRY RUN (checks only). Use --write to really flash. Every host line and frame is
written to /tmp/mb_ota_<time>.log. Usage:
  mb_ota.py <host> <secrets.yaml> <full-image.bin> [--write] [--resume]
  --resume: device already sits in bootloader mode 2 (previous run failed after step 3) ->
            skip 1-2, start at 0x3a/INIT.
"""
import asyncio, sys, re, pathlib, struct, time, hashlib
from aioesphomeapi import APIClient
from aioesphomeapi.api_pb2 import LogLevel

HOST, SECRETS, IMG = sys.argv[1], pathlib.Path(sys.argv[2]), pathlib.Path(sys.argv[3])
WRITE, RESUME = "--write" in sys.argv, "--resume" in sys.argv
KEY = re.search(r'api_encryption_key:\s*["\']?([A-Za-z0-9+/=]+)', SECRETS.read_text()).group(1)
ANSI = re.compile(r'\x1b\[[0-9;]*m')
APP_OFF, MAX_APP, WINDOW = 0x7800, 0x2D000, 280          # mode-1 window is 300 s
APP_ONLY = ("QISEND", "QHTTP", "QMT", "QSSL", "QIOPEN", "QSTAST", "QGETIP", "TRANMODE")
LOGF = open(f"/tmp/mb_ota_{time.strftime('%Y%m%d_%H%M%S')}.log", "w")

def log(*a):
    s = time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a)
    print(s, flush=True); LOGF.write(s + "\n"); LOGF.flush()

def frame(t, payload=b""):
    f = bytearray([0x73, 0, t]) + payload
    f[1] = len(f) + 1
    if t == 0x51: f[1] -= 0x80          # bootloader UART RX adds 128 itself for 0x51 (0x8001b84)
    x = 0
    for b in f: x ^= b
    return bytes(f) + bytes([x])

# ------------------------------------------------------------------ image checks
img = IMG.read_bytes()
app = img[APP_OFF:]
size, cksum = len(app), (~sum(app)) & 0xFFFFFFFF
NBLK = size // 128
sp, rst = struct.unpack("<II", app[:8])
types = sorted(set(m.decode() for m in re.findall(rb'HM[A-Z]-\d+', img)))
assert size % 128 == 0 and size <= MAX_APP, f"bad app size {size:#x}"
assert 0x20000000 < sp < 0x20020000 and 0x08007800 < rst < 0x08040000 and rst & 1, "no app VT @0x7800"
log(f"image {IMG.name}: sha256={hashlib.sha256(img).hexdigest()[:16]}… app={size:#x} ({NBLK} blocks) "
    f"~sum={cksum:#010x}")

# ------------------------------------------------------------------ reconnecting link
class Link:
    def __init__(self):
        self.cli = None; self.up = False; self.rx = asyncio.Queue(); self.at = []
        self.states = {}; self.byname = {}; self.svc = None

    async def ensure(self, tries=60):
        for _ in range(tries):
            if self.up: return True
            try:
                self.cli = APIClient(HOST, 6053, password="", noise_psk=KEY)
                async def on_stop(expected): self.up = False; log("   [api] disconnected")
                await self.cli.connect(on_stop=on_stop, login=True)
                ents, services = await self.cli.list_entities_services()
                self.byname = {e.name: e for e in ents}
                self.svc = next((s for s in services if s.name == "mb_ota_frame"), None)
                self.cli.subscribe_states(lambda st: self.states.__setitem__(getattr(st, "key", None),
                                                                             getattr(st, "state", None)))
                self.cli.subscribe_logs(self._on_log, log_level=LogLevel.LOG_LEVEL_INFO)
                self.up = True; log("   [api] connected")
                await asyncio.sleep(1.5)
                return True
            except Exception as e:
                self.up = False
                await asyncio.sleep(2)
        return False

    def _on_log(self, m):
        line = ANSI.sub("", m.message.decode(errors="replace"))
        mm = re.search(r"b2500_ota(?::\d+)?\]:\s*(rx|at|tx)\s+(.*)$", line)
        if not mm:
            if "b2500_ota" in line: LOGF.write("   esp: " + line + "\n")
            return
        kind, rest = mm.groups(); rest = rest.strip()
        LOGF.write(f"   {kind}: {rest}\n")
        if kind == "rx":
            try: self.rx.put_nowait(bytes.fromhex(rest))
            except ValueError: pass
        elif kind == "at":
            self.at.append((time.time(), rest))
            if len(self.at) < 40: log("   host:", rest[:80])

    def state(self, name):
        e = self.byname.get(name); return self.states.get(e.key) if e else None

    async def send(self, f):
        await self.cli.execute_service(self.svc, {"frame": list(f)})

    def switch(self, on):
        self.cli.switch_command(self.byname["Mainboard OTA"].key, on)

    def drain(self):
        while not self.rx.empty(): self.rx.get_nowait()

    async def expect(self, cmd, timeout):
        end = time.time() + timeout
        while time.time() < end and self.up:
            try: b = await asyncio.wait_for(self.rx.get(), max(0.05, end - time.time()))
            except asyncio.TimeoutError: break
            # app frames: 73 len cmd payload xor; bootloader: 73 lenH lenL cmd 00 payload xor
            if len(b) > 5 and b[0] == 0x73 and b[1] == 0 and b[3] == cmd:
                return b[5:-1]
            if len(b) > 4 and b[0] == 0x73 and b[1] != 0 and b[2] == cmd:
                return b[3:-1]
        return None

async def main():
    L = Link()
    assert await L.ensure(5), "ESP not reachable"
    assert L.svc and "Mainboard OTA" in L.byname, "ESP firmware without mb_ota_frame / 'Mainboard OTA'"
    dev_type, fw, up0 = L.state("Device Type"), L.state("Device Firmware Version"), L.state("ESP Uptime")
    log(f"device: type={dev_type} fw={fw} esp_uptime={up0}")
    if not RESUME:
        assert dev_type, "device type unknown yet (ESP polls device info every ~90 s) – retry shortly"
        assert dev_type in types, f"image is not for {dev_type}"
    if not WRITE:
        log("DRY RUN ok – nothing sent. Re-run with --write to flash."); return

    L.switch(True); await asyncio.sleep(1)
    if not RESUME:
        # ---- 1) app -> bootloader
        L.at.clear(); L.drain()
        log("1) 0x2b enter-upgrade -> app")
        await L.send(frame(0x23, b"\x2b\x01"))
        t2b = time.time()
        r = await L.expect(0x2b, 15)
        log(f"   app reply 0x2b: {r.hex() if r is not None else 'none (ESP probably power-cycled)'}")
        if r is not None and r[:1] == b"\x00":
            raise SystemExit("app refused 0x2b (status 0)")
        # ---- 2) wait for the ESP reboot, then make sure the host is not the app
        log("2) waiting for host reboot into bootloader (ESP power-cycle) …")
        rebooted = False
        while time.time() - t2b < 60:
            if not L.up: await L.ensure(30)
            u = L.state("ESP Uptime")
            if L.up and u is not None and up0 is not None and u < up0:
                rebooted = True; break
            await asyncio.sleep(1)
        if not rebooted:
            raise SystemExit("no ESP power-cycle seen within 60 s – host did not enter the bootloader")
        log(f"   ESP rebooted (uptime {L.state('ESP Uptime'):.0f}s), Mainboard OTA switch = "
            f"{L.state('Mainboard OTA')}")
        await asyncio.sleep(3)
        app_lines = [a for _, a in L.at if any(k in a for k in APP_ONLY)]
        if app_lines:
            raise SystemExit(f"host already talks like the app ({app_lines[0][:50]}) – aborted, nothing written")
    # ---- 3) OTA mode 2
    log("3) 0x3a -> bootloader OTA mode 2")
    acked = False
    end = time.time() + WINDOW
    while time.time() < end:
        if not L.up: await L.ensure(10); continue
        app_lines = [a for _, a in L.at if any(k in a for k in APP_ONLY)]
        if app_lines and not RESUME:
            raise SystemExit(f"host is the app again ({app_lines[0][:50]}) – window missed, nothing written")
        L.drain(); await L.send(frame(0x3a, b"\x00\x02"))
        r = await L.expect(0x3a, 2)
        if r is not None and r[:1] == b"\x01": acked = True; break
    if not acked:
        raise SystemExit("bootloader never acknowledged 0x3a – nothing written (mode-1 timeout returns to app)")
    log("   ACK: bootloader in OTA mode 2 – stays there until an image is accepted")

    # ---- 4-6) INIT / WRITE / DONE, restart from INIT on any problem
    for attempt in range(1, 6):
        if not L.up: await L.ensure(30)
        try:
            L.drain(); await L.send(frame(0x50, struct.pack("<II", size, cksum)))
            r = await L.expect(0x50, 5)
            log(f"4) INIT (attempt {attempt}) -> {r.hex() if r is not None else 'none'}")
            if r is None: continue
            t0, ok = time.time(), True
            for i in range(NBLK):
                L.drain(); await L.send(frame(0x51, struct.pack("<I", i * 128) + app[i*128:(i+1)*128]))
                if await L.expect(0x51, 4) is None:
                    log(f"   no ack for block {i} – restart from INIT"); ok = False; break
                if i % 82 == 0 or i == NBLK - 1:
                    log(f"   block {i+1}/{NBLK} {100*(i+1)//NBLK}% {time.time()-t0:.0f}s")
            if not ok: continue
            L.drain(); await L.send(frame(0x52))
            r = await L.expect(0x52, 20)
            log(f"6) DONE -> {r.hex() if r is not None else 'none'}")
            if r is not None and r[:1] == b"\x01":
                log("SUCCESS: image accepted – bootloader sets mode 0 and starts the new app"); break
        except Exception as e:
            log(f"   error {type(e).__name__}: {e} – reconnect + restart from INIT"); L.up = False
    else:
        raise SystemExit("not accepted after 5 attempts – device stays in bootloader mode 2; "
                         "re-run with --write --resume")

    # ---- wait for the new app
    log("waiting for the new app …")
    try:
        L.switch(False)
    except Exception: pass
    end = time.time() + 300
    while time.time() < end:
        await asyncio.sleep(5)
        if not L.up: await L.ensure(10); continue
        v = L.state("Device Firmware Version")
        if v and v != fw: log(f"device firmware now: {v} (was {fw})"); break
    else:
        log("version not reported within 5 min – check device")

LINK = None
async def run():
    try:
        await main()
    finally:
        # never leave the ESP silenced: switch "Mainboard OTA" off (a --resume run turns it on again)
        try:
            c = APIClient(HOST, 6053, password="", noise_psk=KEY)
            await asyncio.wait_for(c.connect(login=True), 15)
            ents, _ = await c.list_entities_services()
            sw = next(e for e in ents if e.name == "Mainboard OTA")
            c.switch_command(sw.key, False); await asyncio.sleep(1); await c.disconnect()
            log("Mainboard OTA switch -> off")
        except Exception as e:
            log(f"could not switch 'Mainboard OTA' off ({e}) – ESP turns it off after 10 min")
        LOGF.close()
asyncio.run(run())
