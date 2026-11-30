using System.Text.Json;

internal sealed partial class ReplayAdapter
{
    private sealed record Binding(int Id, int Line, string? Rejection, BoundBreakpoint? Current);
    private readonly Dictionary<string, List<Binding>> bindings = new(StringComparer.Ordinal);
    private int lastBreakpoint;

    private async Task<object[]> ReplaceBreakpointsAsync(JsonElement args)
    {
        var source = Text(Arg(args, "source"), "path") ?? throw new ArgumentException("Source path required.");
        var requested = Arg(args, "breakpoints");
        var old = bindings.GetValueOrDefault(source) ?? [];
        var list = new List<Binding>();
        if (requested.ValueKind == JsonValueKind.Array)
            foreach (var item in requested.EnumerateArray())
            {
                var line = checked((Int(item, "line") ?? throw new ArgumentException("Line required.")) + (linesStartAt1 ? 0 : 1));
                var rejection = line <= 0 ? "Line is outside the document." : new[] { "condition", "hitCondition", "logMessage" }.Any(k => Text(item, k) is { Length: > 0 }) ? "Conditional, hit-count and log breakpoints are not supported." : null;
                var existing = old.FirstOrDefault(b => b.Line == line && b.Rejection == rejection);
                list.Add(existing ?? new(++lastBreakpoint, line, rejection, null));
            }
        bindings[source] = list;
        if (session != null) await ApplyAsync(source);
        return list.Select(b => Breakpoint(source, b)).ToArray();
    }
    private object Breakpoint(string source, Binding b) => new { id = b.Id, verified = b.Current?.Verified == true, line = b.Line - (linesStartAt1 ? 0 : 1), source = new { name = Path.GetFileName(source), path = source }, message = b.Rejection ?? (session == null ? "Pending replay launch." : b.Current?.Message) };
    private async Task ApplyAsync(string source)
    {
        var list = bindings[source];
        var results = await Session.SetBreakpointsAsync(source, list.Where(b => b.Rejection == null).Select(b => b.Line).Distinct().ToArray());
        for (int i = 0; i < list.Count; i++) if (list[i].Rejection == null) list[i] = list[i] with { Current = results.First(r => r.Line == list[i].Line) };
    }
    private async Task ApplyPendingAsync()
    {
        foreach (var (source, list) in bindings)
        {
            await ApplyAsync(source);
            foreach (var b in list.Where(b => b.Rejection == null)) await ChangedAsync(source, b);
        }
    }
    private async Task NotifyBindingChangesAsync()
    {
        var current = Session.Breakpoints.ToDictionary(b => b.Id);
        foreach (var (source, list) in bindings)
            for (int i = 0; i < list.Count; i++)
            {
                var b = list[i];
                if (b.Current != null && current.TryGetValue(b.Current.Id, out var value) && value != b.Current)
                    await ChangedAsync(source, list[i] = b with { Current = value });
            }
    }
    private Task ChangedAsync(string source, Binding binding) => wire.EventAsync("breakpoint", new { reason = "changed", breakpoint = Breakpoint(source, binding) });
    private int[] ToDapIds(int[]? ids) => bindings.Values.SelectMany(b => b).Where(b => b.Current != null && ids?.Contains(b.Current.Id) == true).Select(b => b.Id).ToArray();
}
