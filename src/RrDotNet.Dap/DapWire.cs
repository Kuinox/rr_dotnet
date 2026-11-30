using System.Globalization;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

/// <summary>DAP stdio transport. One reader; any number of concurrent senders.</summary>
public sealed class DapWire(Stream input, Stream output)
{
    private const int MaxHeader = 8192;
    private const int MaxBody = 16 * 1024 * 1024;
    private static readonly JsonSerializerOptions Json = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
        DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
    };
    private readonly BufferedStream reader = new(input);
    private readonly byte[] header = new byte[MaxHeader];
    private readonly SemaphoreSlim writer = new(1, 1);
    private int lastSeq;

    public async Task<JsonElement?> ReadAsync()
    {
        int n = 0;
        while (true)
        {
            if (n == header.Length) throw new InvalidDataException("DAP header too large");
            if (await reader.ReadAsync(header.AsMemory(n, 1)) == 0)
            {
                if (n == 0) return null;
                throw new EndOfStreamException("Truncated DAP header");
            }
            byte b = header[n++];
            if ((b == '\n' && (n < 2 || header[n - 2] != '\r')) ||
                (n >= 2 && header[n - 2] == '\r' && b != '\n') ||
                (b < 32 && b is not (9 or 10 or 13)) || b > 126)
                throw new InvalidDataException("Invalid DAP header byte");
            if (n >= 4 && header.AsSpan(n - 4, 4).SequenceEqual("\r\n\r\n"u8)) break;
        }

        int? length = null;
        foreach (var line in Encoding.ASCII.GetString(header, 0, n - 4).Split("\r\n"))
        {
            int colon = line.IndexOf(':');
            if (colon < 1 || !line[..colon].All(c => char.IsAsciiLetterOrDigit(c) || "!#$%&'*+-.^_`|~".Contains(c)))
                throw new InvalidDataException("Malformed DAP header field");
            if (!line[..colon].Equals("Content-Length", StringComparison.OrdinalIgnoreCase)) continue;
            if (length.HasValue || !int.TryParse(line[(colon + 1)..].Trim(' ', '\t'), NumberStyles.None,
                    CultureInfo.InvariantCulture, out int size) || size is < 1 or > MaxBody)
                throw new InvalidDataException("Invalid DAP Content-Length");
            length = size;
        }
        var payload = new byte[length ?? throw new InvalidDataException("Missing DAP Content-Length")];
        await reader.ReadExactlyAsync(payload);
        using var doc = JsonDocument.Parse(payload);
        return doc.RootElement.Clone();
    }

    public Task ResponseAsync(JsonElement req, object? body = null, string? error = null) => SendAsync(seq => new
    {
        seq, type = "response", request_seq = req.GetProperty("seq").GetInt32(),
        command = req.GetProperty("command").GetString(), success = error is null, message = error, body,
    });

    public Task EventAsync(string name, object? body = null) => SendAsync(seq => new
    {
        seq, type = "event", @event = name, body,
    });

    private async Task SendAsync(Func<int, object> message)
    {
        await writer.WaitAsync();
        try
        {
            byte[] payload = JsonSerializer.SerializeToUtf8Bytes(message(checked(lastSeq + 1)), Json);
            if (payload.Length > MaxBody) throw new InvalidDataException("DAP payload too large");
            byte[] prefix = Encoding.ASCII.GetBytes(FormattableString.Invariant($"Content-Length: {payload.Length}\r\n\r\n"));
            await output.WriteAsync(prefix);
            await output.WriteAsync(payload);
            await output.FlushAsync();
            lastSeq++;
        }
        finally { writer.Release(); }
    }
}
