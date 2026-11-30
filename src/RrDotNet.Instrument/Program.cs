using System.Reflection.PortableExecutable;
using Mono.Cecil;
using Mono.Cecil.Cil;
using RrDotNet.Recorder;

namespace RrDotNet.Instrument;

internal static class Program
{
    static int Main(string[] args)
    {
        var filters = new List<string>();
        for (int i = 2; i + 1 < args.Length; i += 2)
        {
            if (args[i] != "--method" || args[i + 1].Length == 0) break;
            filters.Add(args[i + 1]);
        }
        if (args.Length != 2 + filters.Count * 2)
        {
            Console.Error.WriteLine("Usage: RrDotNet.Instrument <input.dll> <staged-dir/input.dll> [--method <substring>]...\nCopy the app output directory (including .deps.json) to staged-dir first.");
            return 2;
        }
        try
        {
            Run(Path.GetFullPath(args[0]), Path.GetFullPath(args[1]), filters);
            return 0;
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine($"Instrumentation failed: {ex.Message}");
            return 1;
        }
    }

    static void Run(string input, string output, List<string> filters)
    {
        var dir = Path.GetDirectoryName(output)!;
        var name = Path.GetFileName(output);
        if (input == output || name != Path.GetFileName(input) || !name.EndsWith(".dll", StringComparison.OrdinalIgnoreCase))
            throw new ArgumentException("Use a separate staging directory and preserve the input DLL filename.");
        using (var stream = File.OpenRead(input))
        using (var pe = new PEReader(stream))
        {
            if (pe.PEHeaders.CorHeader is not { ManagedNativeHeaderDirectory.Size: 0 } ||
                pe.PEHeaders.PEHeader is not { CertificateTableDirectory.Size: 0 })
                throw new NotSupportedException("Expected an unsigned managed IL assembly (not ReadyToRun or native code).");
        }

        using var resolver = new DefaultAssemblyResolver();
        resolver.AddSearchDirectory(Path.GetDirectoryName(input)!);
        resolver.AddSearchDirectory(Path.GetDirectoryName(typeof(object).Assembly.Location)!);
        using var module = ModuleDefinition.ReadModule(input, new ReaderParameters {
            AssemblyResolver = resolver, ReadSymbols = true, SymbolReaderProvider = new PortablePdbReaderProvider()
        });
        if (module.Assembly is null || module.Assembly.Modules.Count != 1 || module.Assembly.Name.HasPublicKey ||
            !module.Attributes.HasFlag(ModuleAttributes.ILOnly))
            throw new NotSupportedException("Only unsigned, single-module, IL-only assemblies are supported.");
        var recorder = typeof(History).Assembly;
        string recorderName = recorder.GetName().Name!;
        if (module.Assembly.Name.Name == recorderName || module.AssemblyReferences.Any(a => a.Name == recorderName))
            throw new InvalidOperationException("Input is the recorder or already references it; start with clean build artifacts.");

        int hits = Weaver.Instrument(module, filters);
        if (hits == 0) throw new InvalidOperationException(filters.Count == 0
            ? "No visible portable PDB sequence points found."
            : "No methods with visible portable PDB sequence points matched the --method filters.");
        Directory.CreateDirectory(dir);
        var manifests = DepsManifest.WithRecorder(dir, name, recorder.GetName());
        string recorderFile = recorderName + ".dll";
        var existing = Path.Combine(dir, recorderFile);
        if (File.Exists(existing) && !File.ReadAllBytes(existing).AsSpan().SequenceEqual(File.ReadAllBytes(recorder.Location)))
            throw new IOException($"Conflicting {existing}; use a fresh staging directory.");

        // Prepare all files before replacing any staged artifact. A stream without a
        // path makes Cecil emit an assembly-relative CodeView path, not a temp path.
        string scratch = Path.Combine(dir, ".rr-instrument-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(scratch);
        try
        {
            using var pdb = new MemoryStream();
            module.Write(Path.Combine(scratch, name), new WriterParameters {
                WriteSymbols = true, SymbolWriterProvider = new PortablePdbWriterProvider(), SymbolStream = pdb,
                DeterministicMvid = true
            });
            File.WriteAllBytes(Path.Combine(scratch, Path.ChangeExtension(name, ".pdb")), pdb.ToArray());
            File.Copy(recorder.Location, Path.Combine(scratch, recorderFile));
            foreach (var (manifest, json) in manifests)
                File.WriteAllText(Path.Combine(scratch, manifest), json);
            foreach (var artifact in Directory.EnumerateFiles(scratch))
                File.Move(artifact, Path.Combine(dir, Path.GetFileName(artifact)), overwrite: true);
        }
        finally { Directory.Delete(scratch, recursive: true); }
        if (manifests.Count == 0)
            Console.Error.WriteLine("Note: no staged .deps.json lists this module. Ensure the host resolves RrDotNet.Recorder.dll before launching.");
        Console.WriteLine($"Instrumented {hits} visible sequence points: {output}");
    }
}
