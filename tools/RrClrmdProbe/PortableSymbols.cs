using System.Reflection.Metadata;
using System.Reflection.Metadata.Ecma335;
using System.Reflection.PortableExecutable;
using System.Security.Cryptography;
using Microsoft.Diagnostics.Runtime;

// Snapshot-scoped: create a new instance after moving the replay. Never load target assemblies.
internal sealed class PortableSymbols(ClrRuntime runtime, string? program)
{
    private sealed record Document(string Path, Guid Algorithm, byte[] Hash);
    private sealed record Point(int IL, Document? Document, int Line, int EndLine, int Column);
    private sealed record Body(int TypeToken, bool GenericType, bool GenericMethod, Point[] Points);
    private sealed record Symbols(Document[] Documents, Dictionary<int, Body> Bodies);
    private readonly Dictionary<ulong, Symbols?> _modules = new();

    public IEnumerable<ulong> Resolve(string source, int line)
    {
        if (string.IsNullOrWhiteSpace(source) || line < 1) return [];
        var modules = runtime.EnumerateModules().Select(m => (Module: m, Symbols: For(m)))
            .Where(m => m.Symbols is not null).ToArray();
        var documents = modules.SelectMany(m => m.Symbols!.Documents).ToArray();
        string? path = Match(source, documents.Select(d => d.Path));
        if (path is null) return [];

        var matchingDocs = documents.Where(d => d.Path == path && MatchesContents(source, d)).ToHashSet();
        bool Requested(Point? p) => p?.Document != null && matchingDocs.Contains(p.Document) && p.Line <= line && line <= p.EndLine;
        var matches = new Dictionary<(ulong Module, int Token), Body>();
        var types = new HashSet<(ulong Module, int Token)>();
        var genericTypes = new HashSet<(ulong Module, int Token)>();
        foreach (var (module, symbols) in modules)
        {
            foreach (var (token, body) in symbols!.Bodies)
            {
                if (!body.Points.Any(Requested)) continue;
                matches.Add((module.Address, token), body);
                types.Add((module.Address, body.TypeToken));
                if (body.GenericType) genericTypes.Add((module.Address, body.TypeToken));
            }
        }

        var result = new SortedSet<ulong>();
        var seen = new HashSet<(ulong MethodDesc, ulong Code)>();
        var seenTypes = new HashSet<ulong>();
        void Visit(ClrMethod method)
        {
            if (!matches.TryGetValue((method.Type.Module.Address, method.MetadataToken), out var body) || method.NativeCode == 0 || !seen.Add((method.MethodDesc, method.NativeCode))) return;
            var map = method.ILOffsetMap;
            if (map.IsDefaultOrEmpty) return;
            // Bind the first mapped IL in each requested sequence-point interval. Optimized
            // code need not map its first IL instruction, and a single IL can have several ranges.
            foreach (var group in map.Where(m => m.StartAddress != 0 && m.EndAddress >= m.StartAddress && m.ILOffset >= 0)
                         .GroupBy(m => At(body, m.ILOffset)))
            {
                if (!Requested(group.Key)) continue;
                int first = group.Min(m => m.ILOffset);
                foreach (var region in group.Where(m => m.ILOffset == first)) result.Add(region.StartAddress);
            }
        }
        void VisitType(ClrType? t)
        {
            if (t is null || !seenTypes.Add(t.MethodTable) || !types.Contains((t.Module.Address, t.MetadataToken))) return;
            foreach (var method in t.Methods) Visit(method);
        }
        foreach (var (module, _) in modules)
        {
            if (!types.Any(t => t.Module == module.Address)) continue;
            foreach (var (mt, token) in module.EnumerateTypeDefToMethodTableMap())
                if (types.Contains((module.Address, token))) VisitType(runtime.GetTypeByMethodTable(mt));
        }
        // The typedef map is not a list of instantiated MethodDescs. Stack frames can
        // expose generic method bodies; heap objects can expose closed generic types.
        if (matches.Values.Any(b => b.GenericType || b.GenericMethod))
        {
            foreach (var thread in runtime.Threads.Where(t => t.IsAlive))
                foreach (var frame in thread.EnumerateStackTrace())
                    if (frame.Method is { } method) { Visit(method); VisitType(method.Type); }
            if (genericTypes.Count != 0 && runtime.Heap.CanWalkHeap)
                foreach (var obj in runtime.Heap.EnumerateObjects(carefully: true))
                    if (obj.Type is { } t && genericTypes.Contains((t.Module.Address, t.MetadataToken))) VisitType(t);
        }
        return result;
    }

    public (string Path, int Line, int Column, int SequenceIL)? Locate(ClrMethod method, ulong ip)
    {
        if (For(method.Type.Module)?.Bodies.TryGetValue(method.MetadataToken, out var body) != true) return null;
        var map = method.ILOffsetMap;
        if (map.IsDefaultOrEmpty) return null;
        // DAC end addresses may coincide with the following range's start. At such
        // a boundary use the new range, including if it is hidden or the epilogue.
        var range = map.Where(r => r.StartAddress != 0 && r.StartAddress <= ip && ip <= r.EndAddress)
            .OrderByDescending(r => r.StartAddress).ThenByDescending(r => r.EndAddress).FirstOrDefault();
        return range.StartAddress != 0 && range.ILOffset >= 0 && At(body!, range.ILOffset) is { Document: { } doc } p
            ? (doc.Path, p.Line, p.Column, p.IL) : null;
    }

    private static Point? At(Body body, int il)
    {
        int lo = 0, hi = body.Points.Length;
        while (lo < hi)
        {
            int mid = lo + ((hi - lo) >> 1);
            if (body.Points[mid].IL <= il) lo = mid + 1; else hi = mid;
        }
        return lo == 0 ? null : body.Points[lo - 1];
    }

    // Prefer exact paths, then the longest unambiguous component suffix. Never let
    // the requested line number break a tie between two different source files.
    private static string? Match(string source, IEnumerable<string> paths)
    {
        string norm = source.Replace('\\', '/');
        var parts = norm.Split('/', StringSplitOptions.RemoveEmptyEntries);
        var best = 0;
        string? match = null;
        foreach (string path in paths.Distinct(StringComparer.Ordinal))
        {
            var comparison = path.Length >= 3 && path[1] == ':' ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal;
            int score = 0;
            if (norm.Equals(path, comparison)) score = int.MaxValue;
            else
            {
                var other = path.Split('/', StringSplitOptions.RemoveEmptyEntries);
                while (score < Math.Min(parts.Length, other.Length) && parts[^(score + 1)].Equals(other[^(score + 1)], comparison)) score++;
            }
            if (score > best) { best = score; match = path; }
            else if (score != 0 && score == best) match = null;
        }
        return match;
    }

    private static readonly Guid Sha1 = new("ff1816ec-aa5e-4d10-87f7-6f4963833460");
    private static readonly Guid Sha256 = new("8829d00f-11b8-4213-878b-770e8597ac16");
    private static bool MatchesContents(string source, Document doc)
    {
        if (!File.Exists(source) || doc.Hash.Length == 0) return true;
        using var file = File.OpenRead(source);
        return doc.Algorithm == Sha256 ? SHA256.HashData(file).AsSpan().SequenceEqual(doc.Hash)
            : doc.Algorithm == Sha1 && SHA1.HashData(file).AsSpan().SequenceEqual(doc.Hash);
    }

    private Symbols? For(ClrModule module)
    {
        if (_modules.TryGetValue(module.Address, out var symbols)) return symbols;
        if (!module.IsDynamic && module.Name is { Length: > 0 } name)
        {
            var candidates = new List<string> { name };
            if (!string.IsNullOrWhiteSpace(program))
            {
                string dir = Directory.Exists(program) ? program : Path.GetDirectoryName(Path.GetFullPath(program))!;
                candidates.Add(Path.Combine(dir, Path.GetFileName(name.Replace('\\', '/'))));
            }
            foreach (var file in candidates.Distinct().Where(File.Exists))
            {
                try { symbols = Load(module, file); }
                catch (Exception e) when (e is IOException or BadImageFormatException or UnauthorizedAccessException) { continue; }
                if (symbols != null) break;
            }
        }
        return _modules[module.Address] = symbols;
    }

    private Symbols? Load(ClrModule module, string file)
    {
        using var stream = File.OpenRead(file);
        using var pe = new PEReader(stream);
        if (!pe.HasMetadata || !pe.TryOpenAssociatedPortablePdb(file, p => File.Exists(p) ? File.OpenRead(p) : null, out var provider, out _)) return null;
        using (provider)
        {
            var md = pe.GetMetadataReader();
            // Read the expected MVID bytes from *target memory*. A newer build at
            // the recorded path can have perfectly self-consistent PE and PDB files.
            GuidHandle handle = md.GetModuleDefinition().Mvid;
            if (handle.IsNil || module.MetadataAddress == 0) return null;
            int offset = checked(md.GetHeapMetadataOffset(HeapIndex.Guid) + (MetadataTokens.GetHeapOffset(handle) - 1) * 16);
            if ((ulong)offset + 16 > module.MetadataLength) return null;
            Span<byte> guid = stackalloc byte[16];
            if (runtime.DataTarget.DataReader.Read(module.MetadataAddress + (ulong)offset, guid) != 16 || new Guid(guid) != md.GetGuid(handle)) return null;
            var pdb = provider!.GetMetadataReader();
            var id = new BlobContentId(pdb.DebugMetadataHeader!.Id);
            if (!pe.ReadDebugDirectory().Any(e => e.Type == DebugDirectoryEntryType.CodeView && e.Stamp == id.Stamp && pe.ReadCodeViewDebugDirectoryData(e).Guid == id.Guid)) return null;
            var docs = pdb.Documents.ToDictionary(h => h, h =>
            {
                var d = pdb.GetDocument(h);
                return new Document(pdb.GetString(d.Name).Replace('\\', '/'), pdb.GetGuid(d.HashAlgorithm), pdb.GetBlobBytes(d.Hash));
            });
            var bodies = new Dictionary<int, Body>();
            foreach (var h in pdb.MethodDebugInformation)
            {
                var info = pdb.GetMethodDebugInformation(h);
                if (info.SequencePointsBlob.IsNil) continue;
                var points = info.GetSequencePoints().Select(p => new Point(p.Offset,
                    p.IsHidden ? null : docs[p.Document.IsNil ? info.Document : p.Document], p.StartLine, p.EndLine, p.StartColumn)).ToArray();
                var mh = h.ToDefinitionHandle();
                var method = md.GetMethodDefinition(mh);
                var type = method.GetDeclaringType();
                bodies.Add(MetadataTokens.GetToken(mh), new(MetadataTokens.GetToken(type), md.GetTypeDefinition(type).GetGenericParameters().Count != 0,
                    method.GetGenericParameters().Count != 0, points));
            }
            return new(docs.Values.ToArray(), bodies);
        }
    }
}
