using System.Reflection;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace RrDotNet.Instrument;

// dotnet <app.dll> normally resolves managed dependencies from the app's
// .deps.json, not by probing for every adjacent DLL. Update matching staged
// hosts; no change to the original build, project, or NuGet dependency graph.
internal static class DepsManifest
{
    internal static Dictionary<string, string> WithRecorder(string directory, string moduleFile, AssemblyName recorder)
    {
        string name = recorder.Name!, version = recorder.Version!.ToString(3), id = $"{name}/{version}";
        var result = new Dictionary<string, string>();
        foreach (var path in Directory.EnumerateFiles(directory, "*.deps.json"))
        {
            var doc = JsonNode.Parse(File.ReadAllText(path))!.AsObject();
            var targets = doc["targets"]!.AsObject();
            bool changed = false;
            foreach (var (_, target) in targets)
            {
                var libraries = target!.AsObject();
                var owners = libraries.Select(p => p.Value!.AsObject()).Where(lib =>
                    lib["runtime"] is JsonObject assets && assets.Any(a => Path.GetFileName(a.Key) == moduleFile)).ToList();
                if (owners.Count == 0) continue;
                changed = true;
                foreach (var owner in owners)
                {
                    var dependencies = (owner["dependencies"] ??= new JsonObject()).AsObject();
                    dependencies[name] = version;
                }
                libraries[id] = new JsonObject { ["runtime"] = new JsonObject { [name + ".dll"] = new JsonObject() } };
            }
            if (!changed) continue;
            doc["libraries"]![id] = new JsonObject { ["type"] = "project", ["serviceable"] = false, ["sha512"] = "" };
            result.Add(Path.GetFileName(path), doc.ToJsonString(new JsonSerializerOptions { WriteIndented = true }) + "\n");
        }
        return result;
    }
}
