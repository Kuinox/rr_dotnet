using System;
using System.Runtime.CompilerServices;

internal static class Program
{
    [MethodImpl(MethodImplOptions.NoInlining)]
    private static void Fail()
    {
#line 200 "ProbePoints.cs"
        throw new InvalidOperationException("expected");
#line default
    }

    private static int Count(int limit)
    {
        int total = 0;
        for (int i = 0; i < limit; i++)
        {
#line 100 "ProbePoints.cs"
            total += i;
#line default
        }
        return total;
    }

    [SkipLocalsInit]
    private static int NotInitialized(int seed)
    {
        int later;
#line 300 "ProbePoints.cs"
        later = seed + 1;
#line default
        return later;
    }

    private static void Unsupported<T>(ref int unusedRef, T generic, object boxed, int seed)
    {
        int[] array = { seed };
        decimal amount = seed;
#line 400 "ProbePoints.cs"
        GC.KeepAlive(array);
#line default
        GC.KeepAlive(amount);
    }

    [MethodImpl(MethodImplOptions.NoInlining)]
    private static int Recurse(int depth)
    {
        if (depth == 0)
#line 510 "StackPoints.cs"
            return 1;
#line 520 "StackPoints.cs"
        return Recurse(depth - 1) + 1;
#line default
    }

    [MethodImpl(MethodImplOptions.NoInlining)]
    private static int Outer(int depth)
    {
#line 530 "StackPoints.cs"
        return Recurse(depth);
#line default
    }

    [MethodImpl(MethodImplOptions.NoInlining)]
    private static void Mixed(int worker, int seq, string text, double number, char special)
    {
#line 700 "RecorderStress.cs"
        GC.KeepAlive(text);
#line default
    }

    private static void Main(string[] args)
    {
        if (args is ["stress"])
        {
            System.Globalization.CultureInfo.CurrentCulture = new("fr-FR");
            System.Threading.Tasks.Parallel.For(0, 8, worker =>
            {
                for (int i = 0; i < 30; i++)
                    Mixed(worker, i, i == 0 ? new string('x', 200_000) : "line\n\"", -12.75, '\u00e9');
            });
            return;
        }
        Console.WriteLine(Count(4));
        Console.WriteLine($"managed thread: {Environment.CurrentManagedThreadId}");
        int seed = NotInitialized(4);
        Unsupported(ref seed, "generic", new object(), seed);
        if (args.Length == 1)
#line 540 "StackPoints.cs"
            Console.WriteLine(Outer(int.Parse(args[0])));
#line default
        try { Fail(); }
        catch (InvalidOperationException ex) { Console.WriteLine(ex.StackTrace); }
    }
}
