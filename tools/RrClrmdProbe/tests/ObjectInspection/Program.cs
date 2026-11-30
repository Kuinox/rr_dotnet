using System.Diagnostics;
using System.Reflection;
using Microsoft.Diagnostics.Runtime;

// Linux smoke test: the inspector is the parent of the ptraced process (no rr needed).
if (args is ["child"])
{
    RunChild();
    return;
}

// Keep the reference on a synchronous managed frame rather than in async Main's state machine.
static void RunChild()
{
    var root = Node.Root = new Node();
    root.Next = root;
    root.Numbers = Enumerable.Range(0, 301).Select(i => i * 3 - 200).ToArray();
    root.References = new Node?[301];
    root.References[172] = root;
    root.References[173] = new Node();
    root.References[174] = root.References[173];
    Console.WriteLine("ready");
    Console.ReadLine();
    GC.KeepAlive(root);
}
var launch = new ProcessStartInfo(Environment.ProcessPath!) { RedirectStandardInput = true, RedirectStandardOutput = true };
if (Path.GetFileNameWithoutExtension(launch.FileName) == "dotnet") launch.ArgumentList.Add(Assembly.GetExecutingAssembly().Location);
launch.ArgumentList.Add("child");
using var child = Process.Start(launch)!;
try
{
    Check(await child.StandardOutput.ReadLineAsync().WaitAsync(TimeSpan.FromSeconds(15)) == "ready", "fixture startup");
    using var target = DataTarget.AttachToProcess(child.Id, suspend: true);
    using var runtime = target.ClrVersions.Single().CreateRuntime();
    var node = runtime.Heap.GetTypeByName(nameof(Node)) ?? throw new Exception("Node type missing");
    var field = node.GetStaticFieldByName(nameof(Node.Root)) ?? throw new Exception("Node.Root field missing");
    ulong expected = field.ReadObject(node.Module.AppDomain).Address;
    Check(expected != 0, "Node.Root address");
    ulong address = runtime.Threads.Where(t => t.IsAlive).SelectMany(t => t.EnumerateStackRoots())
        .Select(r => r.Object.Address).FirstOrDefault(a => a == expected);
    Check(address != 0, "expected Node missing from EnumerateStackRoots");

    var inspector = new ManagedObjects(runtime);
    var root = inspector.Describe("root", address);
    Check(root.Name == "root" && root.Address == address && root.Type == nameof(Node), $"root: {root}");
    var fields = inspector.Children(address, 0, 0).ToDictionary(f => f.Name);
    Check(root.Named == fields.Count && root.Indexed == 0, "root child counts");
    void Leaf(string name, string text, StringComparison comparison = StringComparison.Ordinal)
    {
        var value = fields[name];
        Check(value.Address == 0 && value.Text.Equals(text, comparison), $"{name}: {value}");
    }
    Leaf(nameof(Node.Number), "-47");
    Leaf(nameof(Node.Enabled), "true", StringComparison.OrdinalIgnoreCase);
    Leaf(nameof(Node.Missing), "null");
    var label = fields[nameof(Node.Label)];
    Check(label.Address == 0 && label.Text.Trim('"') == "fixture label", $"string: {label}");
    Check(fields[nameof(Node.Next)].Address == address, "self reference lost identity");

    var numbers = fields[nameof(Node.Numbers)];
    var refs = fields[nameof(Node.References)];
    Check(numbers.Address != 0 && refs.Address != 0 && numbers.Address != refs.Address, "distinct array addresses");
    foreach (var array in new[] { numbers, refs })
    {
        Check(array.Indexed == 301, $"{array.Name} length");
        Check(inspector.Children(array.Address, 0, 0).Count() == 128, $"{array.Name} default page");
        Check(inspector.Children(array.Address, 42, 500).Count() == 128, $"{array.Name} capped page");
        Check(!inspector.Children(array.Address, 301, 1).Any(), $"{array.Name} past end");
    }
    var tail = inspector.Children(numbers.Address, 299, 128).ToArray();
    Check(tail.Length == 2, "primitive array tail length");
    for (int i = 0; i < tail.Length; ++i)
    {
        int index = 299 + i;
        Check(tail[i].Name == $"[{index}]" && tail[i].Text == (3 * index - 200).ToString() && tail[i].Address == 0, $"primitive tail: {tail[i]}");
    }
    var slice = inspector.Children(refs.Address, 171, 4).ToArray();
    Check(slice.Length == 4 && slice[0].Address == 0 && slice[0].Text == "null", "null array element");
    Check(slice[1].Address == address, "array cycle lost identity");
    Check(slice[2].Address != 0 && slice[2].Address != address && slice[2].Address == slice[3].Address, "array alias lost identity");
    Console.WriteLine("PASS live CLRMD stack root, object fields, primitive and reference array paging, cycles and aliases");
}
finally
{
    child.StandardInput.Close();
    if (!child.WaitForExit(5000)) { child.Kill(entireProcessTree: true); child.WaitForExit(); }
}

static void Check(bool condition, string detail)
{
    if (!condition) throw new InvalidOperationException(detail);
}

sealed class Node
{
    public static Node? Root;
    public int Number = -47;
    public bool Enabled = true;
    public string Label = "fixture label";
    public Node? Missing = null;
    public Node? Next;
    public int[] Numbers = [];
    public Node?[] References = [];
}
