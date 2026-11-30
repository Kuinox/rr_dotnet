"""Build RrDotNet.Dap first. Override its path with DAP_DLL and dotnet with DOTNET."""
import json
import os
from pathlib import Path
import re
import subprocess
import unittest


PROJECT = Path(__file__).resolve().parents[1]
DLL = Path(os.environ.get("DAP_DLL", PROJECT / "bin/Debug/net10.0/RrDotNet.Dap.dll"))


def request(seq, command, args):
    body = json.dumps({"seq": seq, "type": "request", "command": command,
                       "arguments": args}, ensure_ascii=False).encode("utf-8")
    return f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body


def decode_frames(data):
    while data:
        header, separator, rest = data.partition(b"\r\n\r\n")
        lengths = re.findall(rb"(?im)^Content-Length:[ \t]*([0-9]+)[ \t]*\r?$", header)
        if not separator or len(lengths) != 1:
            raise AssertionError(f"Malformed adapter header: {header[:200]!r}")
        size = int(lengths[0])
        if not 0 < size <= len(rest):
            raise AssertionError(f"Invalid adapter body length: {size}")
        yield json.loads(rest[:size].decode("utf-8"))
        data = rest[size:]


class DapSmoke(unittest.TestCase):
    def test_stdio_session(self):
        commands = [("initialize", {"adapterID": "rr-dotnet", "clientName": "débogueur"}),
                    ("notSupported", {}), ("rr/seek", {"event": []}), ("disconnect", {})]
        frames = b"".join(request(i, cmd, args) for i, (cmd, args) in enumerate(commands, 1))
        self.assertTrue(DLL.is_file(), f"Missing {DLL}; build the adapter or set DAP_DLL")
        result = subprocess.run([os.environ.get("DOTNET", "dotnet"), str(DLL)], input=frames,
                                capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        messages = list(decode_frames(result.stdout))
        self.assertEqual([m['seq'] for m in messages], list(range(1, len(messages) + 1)))
        responses = sorted((m for m in messages if m['type'] == 'response'),
                           key=lambda m: m['request_seq'])
        self.assertEqual([r['request_seq'] for r in responses], [1, 2, 3, 4])
        self.assertEqual([r['command'] for r in responses], [cmd for cmd, _ in commands])
        self.assertEqual([r['success'] for r in responses], [True, False, False, True])
        self.assertIsInstance(responses[0]['body'], dict)
        self.assertIn('unsupported', responses[1]['message'].lower())
        self.assertIn('event', responses[2]['message'].lower())
        self.assertNotIn('body', responses[3])
        self.assertNotIn('message', responses[3])
        events = [m['event'] for m in messages if m['type'] == 'event']
        self.assertIn('initialized', events)
        self.assertIn('terminated', events)


if __name__ == '__main__':
    unittest.main()
