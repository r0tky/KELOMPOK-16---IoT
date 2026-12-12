import argparse
import asyncio

import aiocoap


async def run_discover(ctx: aiocoap.Context, host: str, port: int, mtype: int) -> None:
    uri = f"coap://{host}:{port}/.well-known/core"
    req = aiocoap.Message(code=aiocoap.GET, uri=uri, mtype=mtype)
    resp = await asyncio.wait_for(ctx.request(req).response, timeout=5.0)
    print(f"[DISCOVER] Status: {resp.code}")
    print(resp.payload.decode("utf-8", errors="replace"))


async def run_get(ctx: aiocoap.Context, host: str, port: int, path: str, mtype: int) -> None:
    norm_path = path if path.startswith("/") else f"/{path}"
    uri = f"coap://{host}:{port}{norm_path}"
    req = aiocoap.Message(code=aiocoap.GET, uri=uri, mtype=mtype)
    resp = await asyncio.wait_for(ctx.request(req).response, timeout=5.0)
    print(f"[GET {norm_path}] Status: {resp.code}")
    print(resp.payload.decode("utf-8", errors="replace"))


async def run_put(
    ctx: aiocoap.Context, host: str, port: int, path: str, payload: str, mtype: int
) -> None:
    norm_path = path if path.startswith("/") else f"/{path}"
    uri = f"coap://{host}:{port}{norm_path}"
    req = aiocoap.Message(
        code=aiocoap.PUT,
        uri=uri,
        mtype=mtype,
        payload=payload.encode("utf-8"),
        content_format=50,
    )
    resp = await asyncio.wait_for(ctx.request(req).response, timeout=5.0)
    print(f"[PUT {norm_path}] Status: {resp.code}")
    print(resp.payload.decode("utf-8", errors="replace"))


async def run_observe(ctx: aiocoap.Context, host: str, port: int, path: str) -> None:
    norm_path = path if path.startswith("/") else f"/{path}"
    uri = f"coap://{host}:{port}{norm_path}"
    req = aiocoap.Message(code=aiocoap.GET, uri=uri, observe=0)
    pr = ctx.request(req)
    first_resp = await asyncio.wait_for(pr.response, timeout=5.0)
    print(f"[OBS INIT] Status: {first_resp.code} | {first_resp.payload.decode('utf-8', errors='replace')}")
    print("[OBS] Menunggu notifikasi periodik (Ctrl+C untuk berhenti)...")
    try:
        async for resp in pr.observation:
            print(f"[OBS PUSH] {resp.payload.decode('utf-8', errors='replace')}")
    except (asyncio.CancelledError, KeyboardInterrupt):
        pass


async def async_main(args: argparse.Namespace) -> None:
    ctx = await aiocoap.Context.create_client_context()
    mtype = aiocoap.CON if args.mtype == "CON" else aiocoap.NON
    try:
        if args.mode == "discover":
            await run_discover(ctx, args.host, args.port, mtype)
        elif args.mode == "get":
            target_path = args.path or "/sensor/water"
            await run_get(ctx, args.host, args.port, target_path, mtype)
        elif args.mode == "put":
            target_path = args.path or "/actuator/siren"
            await run_put(ctx, args.host, args.port, target_path, args.payload, mtype)
        elif args.mode == "observe":
            target_path = args.path or "/sensor/water"
            await run_observe(ctx, args.host, args.port, target_path)
    finally:
        await ctx.shutdown()


def main() -> None:
    parser = argparse.ArgumentParser(description="CoAP Client Demo (RFC 7252 & RFC 7641)")
    parser.add_argument("--host", default="coap-server", help="Host CoAP server")
    parser.add_argument("--port", type=int, default=5683, help="Port UDP CoAP server")
    parser.add_argument(
        "--mode",
        required=True,
        choices=["discover", "get", "put", "observe"],
        help="Mode pengujian CoAP",
    )
    parser.add_argument("--path", default="", help="Path resource CoAP (mis. /sensor/water)")
    parser.add_argument("--payload", default="ON", help="Payload untuk mode PUT")
    parser.add_argument("--mtype", default="CON", choices=["CON", "NON"], help="Tipe pesan CoAP")
    args = parser.parse_args()

    try:
        asyncio.run(async_main(args))
    except KeyboardInterrupt:
        print("\n[OBS] Dihentikan oleh pengguna.")


if __name__ == "__main__":
    main()
