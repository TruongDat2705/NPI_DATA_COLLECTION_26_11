using System.IO.Pipes;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace Npi.HostManager.Core;

public sealed class ControlClient(string address, string keyHex)
{
    private const int MessageLimit = 65536;
    private const string Prefix = @"\\.\pipe\";
    private readonly string pipeName = GetPipeName(address);
    private readonly byte[] key = GetKey(keyHex);

    public async Task<JsonElement> SendAsync(object message, TimeSpan timeout)
    {
        if (!OperatingSystem.IsWindows())
            throw new PlatformNotSupportedException("Windows named pipes are required.");
        using var cancel = new CancellationTokenSource(timeout);
        using var pipe = new NamedPipeClientStream(".", pipeName, PipeDirection.InOut, PipeOptions.Asynchronous);
        await pipe.ConnectAsync(cancel.Token);
        pipe.ReadMode = PipeTransmissionMode.Message;
        var challenge = await ReadMessageAsync(pipe, 32, cancel.Token);
        if (challenge.Length != 32)
            throw new InvalidDataException("Invalid control challenge.");
        var nonce = RandomNumberGenerator.GetBytes(32);
        await pipe.WriteAsync(nonce.Concat(Proof("client", challenge, nonce)).ToArray(), cancel.Token);
        var serverProof = await ReadMessageAsync(pipe, 32, cancel.Token);
        if (!CryptographicOperations.FixedTimeEquals(serverProof, Proof("server", challenge, nonce)))
            throw new InvalidDataException("Supervisor authentication failed.");
        var request = JsonSerializer.SerializeToUtf8Bytes(message);
        if (request.Length > MessageLimit)
            throw new InvalidDataException("Control request is too large.");
        await pipe.WriteAsync(request, cancel.Token);
        var response = await ReadMessageAsync(pipe, MessageLimit, cancel.Token);
        using var document = JsonDocument.Parse(response);
        var root = document.RootElement;
        if (root.TryGetProperty("error", out var error) && error.ValueKind == JsonValueKind.String)
            throw new InvalidOperationException(error.GetString());
        if (!root.TryGetProperty("result", out var result) || result.ValueKind != JsonValueKind.Object)
            throw new InvalidDataException("Invalid supervisor response.");
        return result.Clone();
    }

    private byte[] Proof(string label, byte[] challenge, byte[] nonce)
    {
        return HMACSHA256.HashData(key, Encoding.ASCII.GetBytes(label).Concat(challenge).Concat(nonce).ToArray());
    }

    private static async Task<byte[]> ReadMessageAsync(NamedPipeClientStream pipe, int limit, CancellationToken token)
    {
        using var buffer = new MemoryStream();
        var chunk = new byte[Math.Min(limit + 1, 4096)];
        do
        {
            var count = await pipe.ReadAsync(chunk, token);
            if (count == 0)
                throw new EndOfStreamException("Supervisor disconnected.");
            buffer.Write(chunk, 0, count);
            if (buffer.Length > limit)
                throw new InvalidDataException("Control response is too large.");
        } while (!pipe.IsMessageComplete);
        return buffer.ToArray();
    }

    private static string GetPipeName(string address)
    {
        if (!address.StartsWith(Prefix, StringComparison.OrdinalIgnoreCase))
            throw new ArgumentException("A local Windows named pipe is required.");
        var name = address[Prefix.Length..];
        if (name.Length == 0 || name.Contains('\\') || name.Contains('/'))
            throw new ArgumentException("Invalid local named pipe.");
        return name;
    }

    private static byte[] GetKey(string value)
    {
        var result = Convert.FromHexString(value);
        if (result.Length != 32)
            throw new ArgumentException("Control key must contain 32 bytes.");
        return result;
    }
}