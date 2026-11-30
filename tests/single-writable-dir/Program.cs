using System;
using System.IO;

class Program
{
    static void Main(string[] keys)
    {
        Console.WriteLine("CWD=" + Environment.CurrentDirectory);
        foreach (var key in keys)
            Console.WriteLine(key + "=" + Environment.GetEnvironmentVariable(key));

        var temp = Path.GetTempFileName();
        Console.WriteLine("TEMPFILE=" + temp);
        File.Delete(temp);
        Console.WriteLine("RELATIVE=" + File.ReadAllText("probe-relative.txt"));
    }
}
