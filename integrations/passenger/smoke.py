"""Patch a disposable checkout copy; compile the replay launcher and exercise its indexed launch over stdio."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
from rrhistory import dap, store

PIN = '97bfff04bca39037045937bc6451172f0b2edfcb'


def main(source):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        checkout = root / 'passenger'
        subprocess.run(['git', 'clone', '--quiet', '--no-hardlinks', '--no-checkout', source, checkout], check=True)
        subprocess.run(['git', 'checkout', '--quiet', '--detach', PIN], cwd=checkout, check=True)
        subprocess.run(['git', 'apply', HERE / 'rr-replay.patch'], cwd=checkout, check=True)
        probe = root / 'probe'
        probe.mkdir()
        (probe / 'RrReplay.cs').write_bytes((checkout / 'src/Passenger.App/Debugging/RrReplay.cs').read_bytes())
        (probe / 'probe.csproj').write_text('<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net10.0</TargetFramework><OutputType>Exe</OutputType><ImplicitUsings>enable</ImplicitUsings><Nullable>enable</Nullable></PropertyGroup></Project>')
        (probe / 'Program.cs').write_text('''using Passenger.App.Debugging;
using System.Text.Json;
var env = new Dictionary<string,string>{["RR_PASSENGER_ADAPTER"]=args[0], ["RR_PASSENGER_HISTORY"]=args[1]};
RrReplay Read() => RrReplay.Read(k => env.GetValueOrDefault(k));
var replay = Read();
Console.WriteLine(JsonSerializer.Serialize(new { file=replay.Start.FileName, args=replay.Start.ArgumentList, launch=replay.Arguments }));
env.Add("RR_PASSENGER_TRACE", args[2]);
try { Read(); throw new Exception("accepted conflicting inputs"); } catch(ArgumentException) { }
env.Remove("RR_PASSENGER_HISTORY");
env.Add("RR_PASSENGER_EVENT", "420");
string dll = Path.Combine(args[2], "publish dir", "RrDotNet.Dap.dll");
Directory.CreateDirectory(Path.GetDirectoryName(dll)!);
File.WriteAllText(dll, ""); // Validate argv construction; no trace replay is simulated here.
env["RR_PASSENGER_ADAPTER"] = dll;
var live=Read();
if (live.Start.FileName != "dotnet" || !live.Start.ArgumentList.SequenceEqual(new[]{dll}) || JsonSerializer.SerializeToElement(live.Arguments).GetProperty("event").GetString() != "420") throw new Exception("bad trace launch");
''')
        subprocess.run(['dotnet', 'build', '--nologo', '-v:q'], cwd=probe, check=True)
        history = root / 'history ü.sqlite'
        raw = root / 'hits.jsonl'
        raw.write_text(''.join(json.dumps(dict(file='P.cs', line=i, thread=1, method='M', values={'n':str(i)}))+'\n' for i in (1, 2, 3)))
        store.build_index(raw, str(history))
        exe = ROOT / 'cli/rr-dotnet'
        launch = json.loads(subprocess.check_output(['dotnet', 'run', '--no-build', '--', exe, history, root], cwd=probe))
        assert launch == dict(file=str(exe), args=['dap'], launch={'history':str(history)})
        requests = [('initialize',dict(clientID='passenger', adapterID='rr-dotnet', linesStartAt1=True, columnsStartAt1=True)), ('launch', launch['launch']), ('configurationDone',{}), ('threads',{}), ('next',dict(threadId=1)), ('stepBack',dict(threadId=1)), ('next',dict(threadId=1)), ('reverseContinue',dict(threadId=1)), ('disconnect',{})]
        stream = io.BytesIO()
        for n,(cmd,args) in enumerate(requests,1):
            dap.write_message(stream, dict(seq=n, type='request', command=cmd, arguments=args))
        result = subprocess.run([launch['file'], *launch['args']], input=stream.getvalue(), stdout=subprocess.PIPE, timeout=15, check=True)
        stream = io.BytesIO(result.stdout)
        messages = list(iter(lambda: dap.read_message(stream), None))
        answers = [m for m in messages if m['type']=='response']
        assert len(answers) == len(requests) and all(m['success'] for m in answers), answers
        assert answers[0]['body']['supportsStepBack']
        assert any(m.get('event')=='initialized' for m in messages)
        assert sum(m.get('event')=='stopped' for m in messages) >= 4
        print('PASS: patch application, launcher inputs, indexed startup, forward and reverse replay over stdio')


if __name__ == '__main__':
    main(sys.argv[1])
