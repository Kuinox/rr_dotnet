#!/usr/bin/env python3
"""Check an IDE's exact adapter command over stdio (Python 3.8+, no rr trace needed)."""
import argparse
import asyncio
import json
import sys


async def check(command):
    # Deliberately do not use a shell or merge stderr into the DAP stream.
    p = await asyncio.create_subprocess_exec(*command, stdin=asyncio.subprocess.PIPE,
                                             stdout=asyncio.subprocess.PIPE)
    try:
        request = {"seq": 1, "type": "request", "command": "initialize", "arguments": {
            "adapterID": "rr-dotnet", "clientID": "rr-dotnet-preflight", "pathFormat": "path",
            "linesStartAt1": True, "columnsStartAt1": True}}
        payload = json.dumps(request).encode("utf-8")
        p.stdin.write(b"Content-Length: %d\r\n\r\n" % len(payload) + payload)
        await p.stdin.drain()
        while True:
            headers = await p.stdout.readuntil(b"\r\n\r\n")
            length = None
            for line in headers[:-4].split(b"\r\n"):
                name, value = line.split(b":", 1)
                if name.lower() == b"content-length":
                    length = int(value)
            if length is None or not 0 < length <= 4 * 1024 * 1024:
                raise ValueError("invalid DAP Content-Length")
            message = json.loads(await p.stdout.readexactly(length))
            if message.get("type") == "event":
                continue
            if (message.get("type") != "response" or message.get("command") != "initialize"
                    or message.get("request_seq") != 1 or message.get("success") is not True):
                raise ValueError(f"unexpected initialize response: {message!r}")
            print("DAP initialize OK; supportsStepBack:", message.get("body", {}).get("supportsStepBack", False))
            return
    finally:
        p.stdin.close()
        try:
            await asyncio.wait_for(p.wait(), 2)
        except asyncio.TimeoutError:
            p.kill()
            await p.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=float, default=20, metavar="SECONDS")
    parser.add_argument("command", nargs=argparse.REMAINDER,
                        help="-- EXECUTABLE [ARG ...], exactly as the IDE will start it")
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("missing adapter command")
    try:
        asyncio.run(asyncio.wait_for(check(command), args.timeout))
    except asyncio.TimeoutError:
        sys.exit("no DAP initialize response before timeout; check transport, command and paths")
    except (EOFError, ValueError, OSError, asyncio.LimitOverrunError) as e:
        sys.exit(f"DAP preflight failed ({e}); verify adapter stderr and ensure stdout carries only DAP")


if __name__ == "__main__":
    main()
