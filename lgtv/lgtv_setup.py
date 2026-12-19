#!/usr/bin/env python3
"""Find an LG webOS TV on the local /24, pair with it via bscpylgtv,
save the client key, then send a toast and lower the volume 2 steps.

Usage:
    pip install bscpylgtv
    python3 lgtv_setup.py            # auto-scan
    python3 lgtv_setup.py 192.168.1.50   # skip the scan
"""
import asyncio
import ipaddress
import json
import socket
import sys
from pathlib import Path

from bscpylgtv import WebOsClient

KEY_DB = str(Path.home() / ".bscpylgtv.sqlite")   # bscpylgtv's own key store
KEY_JSON = Path.home() / ".lgtv_client_key.json"  # plain-text copy for you
PORTS = (3000, 3001)


def local_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # no packet is sent
        return s.getsockname()[0]
    finally:
        s.close()


async def port_open(ip: str, port: int, timeout: float = 0.6) -> bool:
    try:
        _, w = await asyncio.wait_for(asyncio.open_connection(ip, port), timeout)
        w.close()
        return True
    except Exception:
        return False


async def scan() -> list[str]:
    me = local_ip()
    net = ipaddress.ip_network(f"{me}/24", strict=False)
    print(f"Scanning {net} on ports {PORTS} ...")
    sem = asyncio.Semaphore(200)

    async def check(ip):
        async with sem:
            hits = [p for p in PORTS if await port_open(ip, p)]
            return ip, hits

    results = await asyncio.gather(*(check(str(h)) for h in net.hosts()))
    found = [(ip, hits) for ip, hits in results if hits]
    for ip, hits in found:
        print(f"  {ip}: open {hits}")
    return [ip for ip, _ in found]


async def main():
    if len(sys.argv) > 1:
        candidates = [sys.argv[1]]
    else:
        candidates = await scan()
        if not candidates:
            sys.exit("No host with port 3000/3001 open. Is the TV on and on this network?")

    for ip in candidates:
        print(f"\nTrying {ip} (wss://{ip}:3001) - accept the prompt on the TV ...")
        try:
            client = await WebOsClient.create(ip, ping_interval=None, states=[],
                                              key_file_path=KEY_DB)
            await asyncio.wait_for(client.connect(), 60)
        except Exception as e:
            print(f"  not a webOS TV / pairing failed: {e!r}")
            continue

        KEY_JSON.write_text(json.dumps({"ip": ip, "client_key": client.client_key}, indent=2))
        KEY_JSON.chmod(0o600)
        print(f"  Paired. Client key saved to {KEY_JSON} (and {KEY_DB})")

        await client.send_message("Hello from Claude")
        print("  Toast sent.")
        for i in range(2):
            await client.volume_down()
            await asyncio.sleep(0.3)
        print("  Volume down x2.")
        try:
            print(f"  Current volume: {await client.get_volume()}")
        except Exception:
            pass
        await client.disconnect()
        return

    sys.exit("None of the candidates accepted pairing.")


if __name__ == "__main__":
    asyncio.run(main())
