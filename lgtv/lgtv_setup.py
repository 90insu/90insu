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
import ssl
import sys
from pathlib import Path

import websockets
from bscpylgtv import WebOsClient
from bscpylgtv.manifest import MANIFEST

KEY_JSON = Path.home() / ".lgtv_client_key.json"  # plain-text copy for you
PORTS = (3000, 3001)

# Newer LG firmware rejects the shared test certificate that open-source
# clients sign their manifest with ("403 ... blacklisted certificate detected").
# Same permission list without the signature block: pairing still works,
# just without the extra rights the signature unlocks.
UNSIGNED_MANIFEST = {k: v for k, v in MANIFEST.items() if k not in ("signed", "signatures")}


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


class MemoryKeyStore:
    """bscpylgtv writes the key back to its store after connecting; keep it in memory."""
    def __init__(self, key):
        self.key = key

    async def get_key(self, ip):
        return self.key

    async def set_key(self, ip, key):
        self.key = key


def load_saved(ip: str):
    try:
        data = json.loads(KEY_JSON.read_text())
        if data.get("ip") == ip:
            return data.get("client_key"), bool(data.get("unsigned"))
    except Exception:
        pass
    return None, False


async def pair(ip: str, client_key=None, unsigned=False):
    """Pair with the signed manifest, falling back to unsigned if the TV
    blacklists the certificate. Returns (client_key, unsigned_used)."""
    if not unsigned:
        try:
            return await raw_pair(ip, client_key, MANIFEST), False
        except RuntimeError as e:
            if "blacklisted" not in str(e).lower():
                raise
            print("  TV blacklists the signed manifest; retrying unsigned ...")
            print("  -> watch the TV and choose Allow (허용) on the prompt")
    return await raw_pair(ip, client_key, UNSIGNED_MANIFEST), True


async def raw_pair(ip: str, client_key, manifest, timeout: float = 90) -> str:
    """Do the webOS register handshake ourselves and print every TV reply,
    so a failure shows the TV's real reason instead of 'Unable to pair'."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    async with websockets.connect(f"wss://{ip}:3001", ssl=ctx,
                                  ping_interval=None, max_size=None,
                                  open_timeout=10) as ws:
        await ws.send(json.dumps({
            "type": "register", "id": "register_0",
            "payload": {"forcePairing": False, "pairingType": "PROMPT",
                        "manifest": manifest,
                        **({"client-key": client_key} if client_key else {})},
        }))
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            left = deadline - loop.time()
            if left <= 0:
                raise TimeoutError(f"no answer from the TV within {timeout:.0f}s")
            msg = json.loads(await asyncio.wait_for(ws.recv(), left))
            shown = {k: v for k, v in msg.items() if k != "payload"}
            payload = msg.get("payload") or {}
            if "client-key" in payload:
                payload = {**payload, "client-key": "<hidden>"}
            print(f"  TV -> {json.dumps({**shown, 'payload': payload}, ensure_ascii=False)}")
            if msg.get("type") == "registered":
                return msg["payload"]["client-key"]
            if msg.get("type") == "error":
                raise RuntimeError(f"TV refused pairing: {msg.get('error')}")
            if payload.get("pairingType") in ("PIN", "LGSWITCH-PIN"):
                pin = input("  Enter the PIN shown on the TV: ").strip()
                await ws.send(json.dumps({"type": "request", "id": "register_1",
                                          "uri": "ssap://pairing/setPin",
                                          "payload": {"pin": pin}}))


async def main():
    if len(sys.argv) > 1:
        candidates = [sys.argv[1]]
    else:
        candidates = await scan()
        if not candidates:
            sys.exit("No host with port 3000/3001 open. Is the TV on and on this network?")

    for ip in candidates:
        saved, unsigned = load_saved(ip)
        print(f"\nTrying {ip} (wss://{ip}:3001)"
              + (" with saved key ..." if saved else
                 " - watch the TV and choose Allow (허용) on the prompt ..."))
        try:
            key, unsigned = await pair(ip, saved, unsigned)
        except Exception as e:
            print(f"  pairing failed: {e}")
            continue

        KEY_JSON.write_text(json.dumps({"ip": ip, "client_key": key,
                                        "unsigned": unsigned}, indent=2))
        KEY_JSON.chmod(0o600)
        print(f"  Paired. Client key saved to {KEY_JSON}")

        client = await WebOsClient.create(ip, ping_interval=None, states=[],
                                          client_key=key, storage=MemoryKeyStore(key))
        if unsigned:
            client.manifest = UNSIGNED_MANIFEST  # its reconnect must not resend the signature
        await asyncio.wait_for(client.connect(), 20)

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
