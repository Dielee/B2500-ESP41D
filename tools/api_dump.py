#!/usr/bin/env python3
"""Read-only: alle Entity-States eines ESPHome-Geraets einmal ausgeben (optional N Sekunden Aenderungen).
Flasht NICHTS. Usage: api_dump.py <host> <secrets.yaml> [seconds]
"""
import asyncio, sys, re, pathlib, time
from aioesphomeapi import APIClient

HOST, SECRETS = sys.argv[1], pathlib.Path(sys.argv[2])
DUR = float(sys.argv[3]) if len(sys.argv) > 3 else 6
KEY = re.search(r'api_encryption_key:\s*["\']?([A-Za-z0-9+/=]+)', SECRETS.read_text()).group(1)

async def main():
    cli = APIClient(HOST, 6053, password="", noise_psk=KEY)
    await cli.connect(login=True)
    ents, _ = await cli.list_entities_services()
    names = {e.key: (type(e).__name__.replace("Info", ""), e.name) for e in ents}
    last, t0 = {}, time.time()
    def on_state(st):
        k = getattr(st, "key", None)
        if k not in names: return
        v = getattr(st, "state", None)
        if last.get(k) == v: return
        tag = "  " if k not in last else "~ "
        last[k] = v
        kind, nm = names[k]
        print(f"{tag}{time.time()-t0:5.1f}s {kind:14s} {nm:34s} {v!r}", flush=True)
    cli.subscribe_states(on_state)
    await asyncio.sleep(DUR)
    await cli.disconnect()

asyncio.run(main())
