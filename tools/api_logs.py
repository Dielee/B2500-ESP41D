#!/usr/bin/env python3
"""Read-only: ESPHome-Logs ueber die Native-API mitlesen. Flasht NICHTS.
Usage: api_logs.py <host> <secrets.yaml> <seconds> [grep-regex]
"""
import asyncio, sys, re, pathlib, time
from aioesphomeapi import APIClient
from aioesphomeapi.api_pb2 import LogLevel

HOST, SECRETS, DUR = sys.argv[1], pathlib.Path(sys.argv[2]), float(sys.argv[3])
PAT = re.compile(sys.argv[4]) if len(sys.argv) > 4 else None
KEY = re.search(r'api_encryption_key:\s*["\']?([A-Za-z0-9+/=]+)', SECRETS.read_text()).group(1)
ANSI = re.compile(r'\x1b\[[0-9;]*m')

async def main():
    cli = APIClient(HOST, 6053, password="", noise_psk=KEY)
    await cli.connect(login=True)
    t0 = time.time()
    def on_log(msg):
        line = ANSI.sub('', msg.message.decode(errors='replace'))
        if PAT is None or PAT.search(line):
            print(f"{time.time()-t0:6.1f}s {line}", flush=True)
    cli.subscribe_logs(on_log, log_level=LogLevel.LOG_LEVEL_INFO)
    await asyncio.sleep(DUR)
    await cli.disconnect()

asyncio.run(main())
