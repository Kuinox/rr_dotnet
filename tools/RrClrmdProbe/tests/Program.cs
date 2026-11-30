using System.Diagnostics;
using System.Reflection;
using System.Runtime.CompilerServices;
using Microsoft.Diagnostics.Runtime;

// Runs on Linux without rr. Inspect a real JITted, stopped child of this process.
// This exercises the same DAC, runtime method/IL maps and portable PDB reader as replay.
if (args is ["child"])
{
    Marker();
    Console.ReadLine();
    return;
}
var image = Assembly.GetExecutingAssembly().Location;
var psi = new ProcessStartInfo(Environment.ProcessPath!) { RedirectStandardInput = true, RedirectStandardOutput = true };
if (Path.GetFileNameWithoutExtension(psi.FileName) == "dotnet") psi.ArgumentList.Add(image);
psi.ArgumentList.Add("child");
using var child = Process.Start(psi)!;
try
{
    var source = await child.StandardOutput.ReadLineAsync().WaitAsync(TimeSpan.FromSeconds(10));
    var line = int.Parse((await child.StandardOutput.ReadLineAsync())!);
    using var target = DataTarget.AttachToProcess(child.Id, suspend: true);
    using var runtime = target.ClrVersions.Single().CreateRuntime();
    var symbols = new PortableSymbols(runtime, image);
    var ips = symbols.Resolve(source!, line).ToArray();
    if (ips.Length == 0) throw new Exception("No native addresses for executed statement.");
    foreach (var ip in ips)
    {
        var method = runtime.GetMethodByInstructionPointer(ip) ?? throw new Exception("IP outside managed code");
        var location = symbols.Locate(method, ip);
        if (location?.Path != source || location?.Line != line) throw new Exception($"Location {location} failed to round-trip.");
    }
    if (symbols.Resolve(source!, int.MaxValue).Any()) throw new Exception("Bound nonexistent line");
    Console.WriteLine($"PASS {source}:{line}: {ips.Length} verified native addresses");
}
finally
{
    child.StandardInput.Close();
    if (!child.WaitForExit(5000)) child.Kill(true);
}
[MethodImpl(MethodImplOptions.NoInlining)]
static void Marker()
{
    Report();
}
[MethodImpl(MethodImplOptions.NoInlining)]
static void Report([CallerFilePath] string path = "", [CallerLineNumber] int line = 0)
{
    Console.WriteLine(path);
    Console.WriteLine(line);
}
