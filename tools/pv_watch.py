#!/usr/bin/env python3
"""Read-only live-Mitschnitt der B2500 PV-Sensoren via ESPHome Native-API.
Flasht NICHTS. Liest nur Sensor-States.
Usage: pv_watch.py <host> <secrets.yaml> <seconds>
"""
import asyncio, sys, time, re, pathlib
from aioesphomeapi import APIClient

HOST = sys.argv[1]
SECRETS = pathlib.Path(sys.argv[2])
DURATION = int(sys.argv[3]) if len(sys.argv) > 3 else 180

# Key lokal aus secrets lesen, ohne ihn auszugeben
m = re.search(r'api_encryption_key:\s*["\']?([A-Za-z0-9+/=]+)', SECRETS.read_text())
if not m:
    print("Kein api_encryption_key in", SECRETS); sys.exit(2)
KEY = m.group(1)

WATCH = ("pv", "power", "soc", "output", "input", "battery", "charg")
keys = {}        # sensor key -> name
last = {}        # name -> value
t0 = time.time()

def interesting(name):
    n = name.lower()
    return any(w in n for w in WATCH)

async def main():
    cli = APIClient(HOST, 6053, password="", noise_psk=KEY)
    try:
        await cli.connect(login=True)
    except Exception as e:
        print(f"VERBINDUNG FEHLGESCHLAGEN auf {HOST}: {e}")
        sys.exit(3)
    dev = await cli.device_info()
    print(f"# verbunden: {dev.name} (esphome {dev.esphome_version})")
    ents, _ = await cli.list_entities_services()
    for e in ents:
        nm = getattr(e, "name", "")
        if interesting(nm):
            keys[e.key] = nm
    print(f"# beobachte {len(keys)} Sensoren, {DURATION}s")

    def on_state(st):
        nm = keys.get(getattr(st, "key", None))
        if not nm:
            return
        val = getattr(st, "state", None)
        if val is None:
            return
        prev = last.get(nm)
        # nur Änderungen loggen, 0-Übergänge markieren
        if prev != val:
            flag = ""
            if isinstance(val, (int, float)):
                if val == 0 and isinstance(prev, (int, float)) and prev not in (0, None):
                    flag = "  <<< FALL AUF 0"
                elif prev == 0 and val != 0:
                    flag = "  <<< ERHOLUNG"
            print(f"{time.time()-t0:7.1f}s  {nm:32s} {val}{flag}", flush=True)
            last[nm] = val

    cli.subscribe_states(on_state)
    await asyncio.sleep(DURATION)
    await cli.disconnect()
    print("# fertig")

asyncio.run(main())
