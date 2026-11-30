using System.Diagnostics;
using System.Globalization;
using System.Runtime.CompilerServices;

int iterations = int.Parse(args[0], CultureInfo.InvariantCulture);
Run(256); // warm JIT, recorder and serializer before the measured loop
long before = GC.GetAllocatedBytesForCurrentThread();
long start = Stopwatch.GetTimestamp();
long checksum = Run(iterations);
TimeSpan elapsed = Stopwatch.GetElapsedTime(start);
long allocated = GC.GetAllocatedBytesForCurrentThread() - before;
Console.WriteLine(FormattableString.Invariant($"{checksum} {elapsed.TotalMilliseconds:R} {allocated}"));

static long Run(int n)
{
    long total = 0;
    for (int i = 0; i < n; ++i)
        total += Workload.Update(i, i * 7919L, i % 3 == 0, i % 2 == 0 ? "north\nα" : "south\"β");
    return total;
}

static class Workload
{
    [MethodImpl(MethodImplOptions.NoInlining)]
    public static long Update(int tick, long price, bool active, string venue)
    {
        double delta = price * 0.125 - tick;
        char lane = venue[0];
        uint quantity = (uint)(tick % 57 + 1);
        long adjusted = active ? price + (long)delta : price - quantity;
        return adjusted + lane;
    }
}
