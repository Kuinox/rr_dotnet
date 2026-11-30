"""Run with python3 tests/RrDotNet.Instrument.Tests/test_instrument.py -v."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DOTNET = os.environ.get("DOTNET", "dotnet")
HISTORY = "RR_DOTNET_HISTORY"


def run(*args, cwd=ROOT, env=None, check=True):
    result = subprocess.run(args, cwd=cwd, env=env, text=True, capture_output=True,
                            timeout=180)
    if check and result.returncode:
        raise AssertionError(f"{args} exited {result.returncode}\n{result.stdout}{result.stderr}")
    return result


class InstrumentCli(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory(prefix="rr instrument test ")
        cls.addClassCleanup(temporary.cleanup)
        cls.tmp = Path(temporary.name)
        tool = cls.tmp / "tool"
        run(DOTNET, "build", ROOT / "src/RrDotNet.Instrument/RrDotNet.Instrument.csproj",
            "-c", "Release", "-o", tool)
        cls.cli = tool / "RrDotNet.Instrument.dll"

        src = cls.tmp / "sources"
        shutil.copytree(HERE / "Fixture", src, ignore=shutil.ignore_patterns("bin", "obj"))
        original = cls.tmp / "application"
        run(DOTNET, "build", src / "Fixture.csproj", "-c", "Debug", "-o", original)
        cls.stage = cls.tmp / "instrumented app"
        shutil.copytree(original, cls.stage)  # Real .deps.json + .runtimeconfig.json, no testhost.
        cls.app = cls.stage / "Fixture.dll"
        run(DOTNET, cls.cli, original / cls.app.name, cls.app)
        cls.no_symbols = cls.tmp / "without symbols" / cls.app.name
        cls.no_symbols.parent.mkdir()
        shutil.copyfile(original / cls.app.name, cls.no_symbols)
        # Keep a clean input for filter tests, away from the original PDB lookup path.
        cls.clean = cls.tmp / 'clean'
        original.rename(cls.clean)
        shutil.rmtree(src)  # Stack trace must resolve the rewritten sidecar, not the original.

    def execute(self, *prefix, history=None, stacks=False, args=(), check=True):
        env = os.environ.copy()
        for k in (HISTORY, "DOTNET_ADDITIONAL_DEPS", "DOTNET_STARTUP_HOOKS", "RR_DOTNET_STACKS"):
            env.pop(k, None)
        if history is not None:
            env[HISTORY] = str(history)
        if stacks:
            env['RR_DOTNET_STACKS'] = '1'
        return run(*prefix, DOTNET, self.app.name, *args, cwd=self.stage, env=env, check=check)

    def launch(self, *prefix, **options):
        output = self.execute(*prefix, **options).stdout
        self.assertEqual(output.splitlines()[0], "6")
        self.assertRegex(output, r"Program\.Fail\(\).*ProbePoints\.cs:line 200")
        match = re.search(r'^managed thread: ([1-9]\d*)$', output, re.MULTILINE)
        self.assertIsNotNone(match, output)
        return int(match[1])

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux recorder')
    def test_method_filters_select_union(self):
        stage = self.tmp / 'filtered'
        shutil.copytree(self.clean, stage)
        run(DOTNET, self.cli, self.clean / self.app.name, stage / self.app.name,
            '--method', 'Program::Count(System.Int32)', '--method', '::Fail(', '--method', '::Count(')
        history = stage / 'history.jsonl'
        run(DOTNET, stage / self.app.name, env={**os.environ, HISTORY: str(history)})
        with history.open() as stream:
            hits = list(map(json.loads, stream))
        self.assertEqual({h['method'] for h in hits},
                         {'System.Int32 Program::Count(System.Int32)', 'System.Void Program::Fail()'})
        self.assertEqual(sum(h['line'] == 100 for h in hits), 4)

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux recorder')
    def test_large_records_mixed_with_concurrent_small_records(self):
        stage = self.tmp / 'stress'
        shutil.copytree(self.clean, stage)
        run(DOTNET, self.cli, self.clean / self.app.name, stage / self.app.name,
            '--method', '::Mixed(')
        history = stage / 'history.jsonl'
        run(DOTNET, stage / self.app.name, 'stress', env={**os.environ, HISTORY: str(history)})
        seen = set()
        with history.open() as stream:
            for row in map(json.loads, stream):
                if row['line'] != 700:
                    continue
                v = row['values']
                pair = int(v['worker']), int(v['seq'])
                self.assertNotIn(pair, seen)
                seen.add(pair)
                self.assertEqual(v['number'], '-12.75')
                self.assertEqual(v['special'], 'é')
                self.assertEqual(v['text'], 'x' * 200_000 if pair[1] == 0 else 'line\n"')
        self.assertEqual(seen, {(w, i) for w in range(8) for i in range(30)})

    def test_method_filter_rejections(self):
        output = self.tmp / 'no matches' / self.app.name
        for options, expected_code in ((['--method', '::count('], 1), (['--method'], 2),
                                       (['--method', ''], 2), (['--unknown', 'x'], 2)):
            with self.subTest(options=options):
                result = run(DOTNET, self.cli, self.clean / self.app.name, output, *options, check=False)
                self.assertEqual(result.returncode, expected_code, result.stderr)
                self.assertIn('--method', result.stderr)
                self.assertFalse(output.parent.exists())

    def test_deployment_and_symbols(self):
        for name in ("Fixture.pdb", "RrDotNet.Recorder.dll"):
            self.assertTrue((self.stage / name).is_file(), name)
        self.launch()
        self.launch(history=self.tmp / "missing-directory" / "history")

    @unittest.skipUnless(sys.platform.startswith('linux') and shutil.which('strace'),
                         'needs Linux strace')
    def test_short_write_aborts_without_retry(self):
        trace = self.tmp / 'short.trace'
        probe = run('strace', '-o', trace, 'true', check=False)
        if probe.returncode and 'Operation not permitted' in probe.stderr:
            self.skipTest(probe.stderr)
        self.assertEqual(probe.returncode, 0, probe.stderr)
        # Impose the limit on the tracee, not strace's own log. A nonempty file
        # approaching RLIMIT_FSIZE makes Linux return a real positive short count.
        history = self.tmp / 'short.jsonl'
        # CoreCLR also uses sizable memfd mappings; do not give it a tiny limit.
        limit = 16 * 1024**3
        with history.open('wb') as sparse:
            sparse.truncate(limit - 13)
        result = self.execute('strace', '-f', '-e', 'trace=write', '-o', trace,
                    sys.executable, '-c',
                    'import os, resource, sys; resource.setrlimit(resource.RLIMIT_FSIZE, '
                    f'({limit},{limit})); os.execvp(sys.argv[1],sys.argv[1:])', history=history, check=False)
        self.assertEqual(result.returncode, 74, result.stderr)
        self.assertIn('incomplete history write on fd 198', result.stderr)
        writes = [row for row in trace.read_text().splitlines() if 'write(198,' in row]
        self.assertEqual(len(writes), 1, writes)
        self.assertRegex(writes[0], r'\)\s+= 13$')
        self.assertEqual(history.stat().st_size, limit)

    def test_missing_input_is_an_error(self):
        output = self.tmp / "rejected" / "missing.dll"
        self.assertNotEqual(run(DOTNET, self.cli, self.tmp / "missing.dll", output,
                                check=False).returncode, 0)
        self.assertFalse(output.exists())

    def test_missing_sidecar_is_an_error(self):
        output = self.tmp / "rejected" / self.no_symbols.name
        self.assertNotEqual(run(DOTNET, self.cli, self.no_symbols, output,
                                check=False).returncode, 0)
        self.assertFalse(output.exists())

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux recorder")
    def test_repeated_sequence_point_values(self):
        history = self.tmp / "values.jsonl"
        managed_thread = self.launch(history=history)
        records = [json.loads(row) for row in history.read_bytes().splitlines()]
        for r in records:
            self.assertNotIn('callers', r)
            self.assertNotIn('callersTruncated', r)
            self.assertNotIn('locals', r)
            self.assertIs(type(r['thread']), int)
            self.assertEqual(r['thread'], managed_thread)
            self.assertIs(type(r['osThread']), int)
            self.assertGreater(r['osThread'], 0)
            self.assertIsInstance(r['values'], dict)
        points = [r for r in records if Path(r['file']).name == 'ProbePoints.cs']
        # Before the assignment in SkipLocalsInit even an int slot cannot be read.
        self.assertEqual([r['values'] for r in points if r['line'] == 300], [{'seed': '4'}])
        # No boxed placeholder or attempted dereference for ref, generic, object,
        # array, or decimal (the only supported slot at this point is seed).
        self.assertEqual([r['values'] for r in points if r['line'] == 400], [{'seed': '5'}])
        adds = [r for r in points if r['line'] == 100]
        self.assertEqual([r['values']['i'] for r in adds], ['0', '1', '2', '3'])
        self.assertEqual([r['values']['total'] for r in adds], ['0', '0', '1', '3'])
        for r in adds:
            self.assertIn('Count', r['method'])

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux recorder')
    def test_caller_order_locations_and_truncation(self):
        for depth in (2, 132):
            with self.subTest(depth=depth):
                history = self.tmp / f'stacks-{depth}.jsonl'
                self.launch(stacks=True, history=history, args=[str(depth)])
                with history.open(encoding='utf-8') as stream:
                    leaves = [r for r in map(json.loads, stream) if r['line'] == 510]
                self.assertEqual(len(leaves), 1)
                leaf = leaves[0]
                callers = leaf['callers']
                self.assertIs(leaf.get('callersTruncated', False), depth > 128)
                expected = ([('Recurse', 520)] * depth + [('Outer', 530), ('Main', 540)])[:128]
                self.assertEqual(len(callers), len(expected))
                for frame, (name, line) in zip(callers, expected):
                    self.assertEqual(Path(frame['file']).name, 'StackPoints.cs')
                    self.assertEqual(frame['line'], line)
                    parameter = r'(?:System\.)?String\[\]' if name == 'Main' else r'(?:System\.)?Int32'
                    self.assertRegex(frame['method'], rf'Program(?:::|\.){name}\({parameter}\)')

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux fd inheritance")
    def test_refuses_occupied_descriptor(self):
        history = self.tmp / "reserved.jsonl"
        # Set the descriptor only in a disposable child, then exec dotnet in place.
        occupied = self.tmp / 'occupied-fd'
        occupied.write_bytes(b'sentinel')
        wrapper = ("import os, sys; os.dup2(os.open(sys.argv[1], os.O_WRONLY), 198); "
                   "os.set_inheritable(198, True); os.execvp(sys.argv[2], sys.argv[2:])")
        result = self.execute(sys.executable, '-c', wrapper, occupied, history=history, check=False)
        self.assertEqual(result.returncode, 74, result.stderr)
        self.assertIn('cannot reserve fd 198', result.stderr)
        self.assertEqual(occupied.read_bytes(), b'sentinel')
        self.assertFalse(history.exists() and history.stat().st_size)

    @unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("strace"),
                         "needs Linux strace")
    def test_each_record_is_one_write_on_fd_198(self):
        trace = self.tmp / "syscalls"
        # Check permission independently; don't mistake a broken app for a ptrace restriction.
        probe = run("strace", "-o", trace, "true", check=False)
        if probe.returncode and 'Operation not permitted' in probe.stderr:
            self.skipTest(probe.stderr)
        self.assertEqual(probe.returncode, 0, probe.stderr)
        history = self.tmp / "writes.jsonl"
        self.launch("strace", "-f", "-e", "trace=write", "-xx", "-s", "65535",
                    "-o", trace, history=history)
        writes = []
        for row in trace.read_text().splitlines():
            if 'write(198,' not in row:
                continue
            m = re.search(r'^\s*(\d+)\s+write\(198, "((?:\\x[0-9a-f]{2})+)", (\d+)\)\s+= (\d+)$', row)
            self.assertIsNotNone(m, row)
            data = bytes.fromhex(m[2].replace('\\x', ''))
            self.assertEqual(json.loads(data)['osThread'], int(m[1]))
            self.assertEqual((len(data), len(data)), (int(m[3]), int(m[4])))
            writes.append(data)
        self.assertTrue(writes, 'No write(198, ...) calls')
        self.assertEqual(history.read_bytes().splitlines(keepends=True), writes)
        for record in writes:
            self.assertTrue(record.endswith(b'\n'))
            self.assertIn('line', json.loads(record))


if __name__ == "__main__":
    unittest.main()
