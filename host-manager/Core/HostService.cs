using System.Diagnostics;
using System.Security.Cryptography;
using System.Text.Json;

namespace Npi.HostManager.Core;

public sealed class HostService : IDisposable
{
    private readonly string executable;
    private readonly string supervisor;
    private readonly string runtime;
    private readonly string address = @"\\.\pipe\npi-manager-" + Convert.ToHexString(RandomNumberGenerator.GetBytes(16)).ToLowerInvariant();
    private readonly string key = Convert.ToHexString(RandomNumberGenerator.GetBytes(32)).ToLowerInvariant();
    private Process? process;
    private ControlClient? client;
    private JsonElement? recommendation;
    private object? pending;

    public string Root { get; }
    public bool IsRunning => process is { HasExited: false };
    public bool HasPending => pending != null;
    public int InvalidPairCount { get; private set; }
    public event Action<string>? LogReceived;

    public HostService(string root, string? executableOverride = null, string? supervisorOverride = null)
    {
        Root = ValidateRoot(root);
        runtime = Path.Combine(Root, "runtime");
        var hostPython = Path.Combine(Root, "python_portable", "python.exe");
        var hostSupervisor = Path.Combine(Root, "scripts", "host_supervisor.py");
        var statePath = Path.Combine(runtime, ".npi-supervisor", "state.json");
        foreach (var path in new[] {hostPython, hostSupervisor, statePath,
                                    Path.Combine(runtime, "data", "npi_requests.db"),
                                    Path.Combine(runtime, "data", "secret_key.txt")})
        {
            if (!File.Exists(path) || (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
                throw new InvalidDataException("An existing adopted portable host is required.");
            for (var directory = new FileInfo(path).Directory; directory != null &&
                 directory.FullName.StartsWith(Root, StringComparison.OrdinalIgnoreCase); directory = directory.Parent)
                if ((directory.Attributes & FileAttributes.ReparsePoint) != 0)
                    throw new InvalidDataException("Host folders cannot contain links or junctions.");
        }
        if (new FileInfo(statePath).Length > 4 * 1024 * 1024)
            throw new InvalidDataException("Supervisor state exceeds size limit.");
        using var state = JsonDocument.Parse(File.ReadAllBytes(statePath));
        if (state.RootElement.GetProperty("format").GetInt32() != 1 ||
            !string.Equals(Path.GetFullPath(state.RootElement.GetProperty("runtime").GetString()!),
                           runtime, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("Supervisor state does not match the host runtime.");
        executable = executableOverride ?? hostPython;
        supervisor = supervisorOverride ?? hostSupervisor;
    }

    private static string ValidateRoot(string root)
    {
        if (string.IsNullOrWhiteSpace(root) || !Path.IsPathFullyQualified(root) || root.StartsWith(@"\\"))
            throw new InvalidDataException("Select an existing local host folder.");
        var path = Path.TrimEndingDirectorySeparator(Path.GetFullPath(root));
        if (!Directory.Exists(path) || new DriveInfo(Path.GetPathRoot(path)!).DriveType == DriveType.Network)
            throw new InvalidDataException("Select an existing local host folder.");
        for (var directory = new DirectoryInfo(path); directory != null; directory = directory.Parent)
            if ((directory.Attributes & FileAttributes.ReparsePoint) != 0)
                throw new InvalidDataException("Host folders cannot contain links or junctions.");
        return path;
    }

    public async Task StartAsync()
    {
        if (process is { HasExited: false })
            throw new InvalidOperationException("This manager already owns a running supervisor.");
        var start = new ProcessStartInfo(executable)
        {
            WorkingDirectory = Root, UseShellExecute = false, CreateNoWindow = false,
            WindowStyle = ProcessWindowStyle.Hidden, RedirectStandardOutput = true, RedirectStandardError = true,
        };
        foreach (var name in start.Environment.Keys.Where(name => name.StartsWith("NPI_", StringComparison.OrdinalIgnoreCase)
                     || name.StartsWith("PYTHON", StringComparison.OrdinalIgnoreCase)
                     || name.Equals("VIRTUAL_ENV", StringComparison.OrdinalIgnoreCase)
                     || name is "SECRET_KEY" or "HOST" or "PORT").ToArray())
            start.Environment.Remove(name);
        start.Environment["NPI_MANAGER_CONTROL_PIPE"] = address;
        start.Environment["NPI_MANAGER_CONTROL_KEY"] = key;
        foreach (var argument in new[] {"-u", supervisor, "run", "--runtime", runtime})
            start.ArgumentList.Add(argument);
        process = new Process { StartInfo = start, EnableRaisingEvents = true };
        process.OutputDataReceived += (_, args) => { if (args.Data != null) LogReceived?.Invoke(args.Data); };
        process.ErrorDataReceived += (_, args) => { if (args.Data != null) LogReceived?.Invoke(args.Data); };
        if (!process.Start())
            throw new InvalidOperationException("Could not start supervisor.");
        process.BeginOutputReadLine();
        process.BeginErrorReadLine();
        client = new ControlClient(address, key);
        var deadline = DateTime.UtcNow.AddSeconds(60);
        while (DateTime.UtcNow < deadline)
        {
            if (process.HasExited)
                throw new InvalidOperationException($"Supervisor exited with code {process.ExitCode}; check host logs.");
            try
            {
                var status = await StatusAsync();
                if (status.TryGetProperty("ready", out var ready) && ready.ValueKind == JsonValueKind.True)
                    return;
            }
            catch (Exception error) when (error is IOException or TimeoutException or OperationCanceledException)
            {
            }
            await Task.Delay(250);
        }
        throw new TimeoutException("Supervisor did not become ready; inspect its process and logs before retrying.");
    }

    private Task<JsonElement> RequestAsync(object message, int seconds = 10)
    {
        if (client == null || process == null || process.HasExited)
            throw new InvalidOperationException("The supervisor is not running under this manager.");
        return client.SendAsync(message, TimeSpan.FromSeconds(seconds));
    }

    public Task<JsonElement> StatusAsync() => RequestAsync(new { operation = "status" });
    public Task<JsonElement> JobAsync(string jobId) => RequestAsync(new { operation = "job", jobId });

    public async Task<JsonElement?> CheckAsync()
    {
        recommendation = null;
        var result = await RequestAsync(new { operation = "check" }, 70);
        if (result.TryGetProperty("error", out var error) && error.ValueKind == JsonValueKind.True)
            throw new InvalidOperationException(result.GetProperty("message").GetString());
        if (result.TryGetProperty("recommendation", out var item) && item.ValueKind == JsonValueKind.Object)
            recommendation = item.Clone();
        InvalidPairCount = result.TryGetProperty("invalidPairCount", out var count) && count.TryGetInt32(out var value)
            ? value : 0;
        return recommendation;
    }

    public async Task<JsonElement> ApplyAsync()
    {
        if (pending != null)
            throw new InvalidOperationException("An update outcome is uncertain; check status before retrying.");
        if (recommendation is not JsonElement pair)
            throw new InvalidOperationException("Check for a compatible update first.");
        pending = new { operation = "apply", type = "pair", version = pair.GetProperty("version").GetString(),
            checksum = pair.GetProperty("checksum").GetString(), idempotencyKey = Guid.NewGuid().ToString(),
            actor = new { id = "host-manager", name = "Host Manager" } };
        return await RetryPendingAsync();
    }

    public async Task<JsonElement> RetryPendingAsync()
    {
        if (pending == null)
            throw new InvalidOperationException("There is no uncertain update to retry.");
        var result = await RequestAsync(pending);
        if (result.TryGetProperty("error", out var error) && error.ValueKind == JsonValueKind.True)
        {
            pending = null;
            throw new InvalidOperationException(result.GetProperty("message").GetString());
        }
        if (!result.TryGetProperty("jobId", out var id) || id.ValueKind != JsonValueKind.String)
            throw new InvalidDataException("Update outcome is uncertain; do not start a new update.");
        pending = null;
        recommendation = null;
        return result;
    }

    public async Task StopAsync()
    {
        if (process == null || process.HasExited)
            return;
        var result = await RequestAsync(new { operation = "shutdown" });
        if (!result.TryGetProperty("stopping", out var stopping) || stopping.ValueKind != JsonValueKind.True)
            throw new InvalidOperationException("Supervisor did not confirm shutdown.");
        using var cancel = new CancellationTokenSource(TimeSpan.FromSeconds(90));
        await process.WaitForExitAsync(cancel.Token);
        if (process.ExitCode != 0)
            throw new InvalidOperationException($"Supervisor stopped with exit code {process.ExitCode}.");
    }

    public void Dispose() => process?.Dispose();
}