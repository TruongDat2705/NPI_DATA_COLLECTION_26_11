using System.Diagnostics;
using System.Security.Cryptography;
using System.Text.Json;

namespace Npi.HostManager.Core;

public sealed class HostService : IDisposable
{
    private readonly string executable;
    private readonly string supervisor;
    private readonly string runtime;
    private readonly HostActivityLog? activityLog;
    private readonly string address = @"\\.\pipe\npi-manager-" + Convert.ToHexString(RandomNumberGenerator.GetBytes(16)).ToLowerInvariant();
    private readonly string key = Convert.ToHexString(RandomNumberGenerator.GetBytes(32)).ToLowerInvariant();
    private Process? process;
    private ControlClient? client;
    private JsonElement? recommendation;
    private object? pending;
    private bool logFailureNotified;
    private readonly object observationLock = new();
    private string? lastObservedJob;
    private string? lastObservedVersions;

    public string Root { get; }
    public string PythonExecutable => executable;
    public bool IsRunning => process is { HasExited: false };
    public bool HasPending => pending != null;
    public int InvalidPairCount { get; private set; }
    public event Action<string>? LogReceived;

    public HostService(string root, string? executableOverride = null, string? supervisorOverride = null,
                       HostActivityLog? activityLog = null)
    {
        Root = ValidateRoot(root);
        runtime = Path.Combine(Root, "runtime");
        var migration = Path.Combine(runtime, ".npi-supervisor", "shared-python-migration.json");
        if (File.Exists(migration))
        {
            var journal = new FileInfo(migration);
            if ((journal.Attributes & FileAttributes.ReparsePoint) != 0 || journal.Length > 4 * 1024 * 1024)
                throw new InvalidDataException("Invalid Python migration journal.");
            using var record = JsonDocument.Parse(File.ReadAllBytes(migration));
            if (record.RootElement.GetProperty("format").GetInt32() != 1 ||
                record.RootElement.GetProperty("phase").GetString() != "prepared")
                throw new InvalidDataException("Python migration is incomplete; recover before starting.");
        }
        var hostPython = ResolveHostPython(Root);
        var hostSupervisor = Path.Combine(Root, "scripts", "host_supervisor.py");
        var hostController = Path.Combine(Root, "scripts", "host_controller.py");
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
        if (File.Exists(migration))
        {
            using var record = JsonDocument.Parse(File.ReadAllBytes(migration));
            var candidate = record.RootElement.GetProperty("candidate");
            var active = state.RootElement.GetProperty("active");
            var candidateUi = candidate.GetProperty("ui").GetString();
            var candidateBackend = candidate.GetProperty("backend").GetString();
            var activeUi = active.GetProperty("ui").GetString();
            var activeBackend = active.GetProperty("backend").GetString();
            if (!File.Exists(Path.Combine(Root, "python-executable.txt")) ||
                !string.Equals(hostPython, record.RootElement.GetProperty("python").GetString(), StringComparison.OrdinalIgnoreCase) ||
                candidateUi != candidateBackend || activeUi != activeBackend)
                throw new InvalidDataException("Prepared migration Python or App identity does not match.");
            if (candidateUi == activeUi)
            {
                foreach (var name in new[] {"uiDirectory", "backendDirectory", "deployment"})
                    if (!string.Equals(candidate.GetProperty(name).GetString(), active.GetProperty(name).GetString(),
                                       StringComparison.OrdinalIgnoreCase))
                        throw new InvalidDataException("Prepared migration deployment does not match.");
            }
            else if (!Version.TryParse(candidateUi, out var expectedVersion) ||
                     !Version.TryParse(activeUi, out var activeVersion) || activeVersion <= expectedVersion)
                throw new InvalidDataException("Active App does not match the prepared migration.");
        }
        executable = executableOverride ?? hostPython;
        this.activityLog = activityLog;
        if (File.Exists(hostController) && (File.GetAttributes(hostController) & FileAttributes.ReparsePoint) != 0)
            throw new InvalidDataException("Host controller cannot be a link or junction.");
        supervisor = supervisorOverride ?? (File.Exists(hostController) ? hostController : hostSupervisor);
    }

    private static string ResolveHostPython(string root)
    {
        var config = Path.Combine(root, "python-executable.txt");
        if (!File.Exists(config)) return Path.Combine(root, "python_portable", "python.exe");
        var info = new FileInfo(config);
        if ((info.Attributes & FileAttributes.ReparsePoint) != 0 || info.Length > 32768)
            throw new InvalidDataException("Invalid Python configuration file.");
        var executable = File.ReadAllText(config).Trim();
        if (!Path.IsPathFullyQualified(executable) || executable.StartsWith(@"\\") ||
            !string.Equals(Path.GetFileName(executable), "python.exe", StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("Python executable must be an absolute local python.exe path.");
        executable = Path.GetFullPath(executable);
        if (new DriveInfo(Path.GetPathRoot(executable)!).DriveType == DriveType.Network ||
            !File.Exists(executable) || (File.GetAttributes(executable) & FileAttributes.ReparsePoint) != 0)
            throw new InvalidDataException("Configured Python executable is unavailable or unsafe.");
        for (var directory = new FileInfo(executable).Directory; directory != null; directory = directory.Parent)
            if ((directory.Attributes & FileAttributes.ReparsePoint) != 0)
                throw new InvalidDataException("Python folders cannot contain links or junctions.");
        return executable;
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
        Record(HostActivityEvent.HostStartRequested);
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
        var ownedProcess = new Process { StartInfo = start, EnableRaisingEvents = true };
        process = ownedProcess;
        ownedProcess.Exited += (_, _) =>
        {
            try { Record(HostActivityEvent.HostProcessExited, exitCode: ownedProcess.ExitCode); }
            catch (InvalidOperationException error) { Record(HostActivityEvent.HostProcessExited, error: error); }
        };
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
                {
                    Record(HostActivityEvent.HostStarted);
                    return;
                }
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

    public async Task<JsonElement> StatusAsync()
    {
        var result = await RequestAsync(new { operation = "status" });
        if (result.TryGetProperty("active", out var active) && active.ValueKind == JsonValueKind.Object)
            ObserveVersions(active);
        if (result.TryGetProperty("currentJob", out var job) && job.ValueKind == JsonValueKind.Object)
            ObserveJob(job);
        else if (result.TryGetProperty("lastJob", out job) && job.ValueKind == JsonValueKind.Object)
            ObserveJob(job);
        return result;
    }

    public async Task<JsonElement> JobAsync(string jobId)
    {
        var result = await RequestAsync(new { operation = "job", jobId });
        if (result.TryGetProperty("job", out var job) && job.ValueKind == JsonValueKind.Object)
            ObserveJob(job);
        return result;
    }

    public async Task<JsonElement?> CheckAsync()
    {
        Record(HostActivityEvent.UpdateCheckRequested);
        recommendation = null;
        var result = await RequestAsync(new { operation = "check" }, 70);
        if (result.TryGetProperty("error", out var error) && error.ValueKind == JsonValueKind.True)
            throw new InvalidOperationException(result.GetProperty("message").GetString());
        if (result.TryGetProperty("recommendation", out var item) && item.ValueKind == JsonValueKind.Object)
        {
            recommendation = item.Clone();
            Record(HostActivityEvent.UpdateAvailable, version: Text(item, "version"),
                   uiVersion: item.TryGetProperty("ui", out var ui) ? Text(ui, "version") : null,
                   backendVersion: item.TryGetProperty("backend", out var backend) ? Text(backend, "version") : null);
        }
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
         Record(HostActivityEvent.UpdateSubmitted, jobId: id.GetString(),
             version: result.TryGetProperty("job", out var job) ? Text(job, "version") : null);
        pending = null;
        recommendation = null;
        return result;
    }

    public async Task StopAsync()
    {
        if (process == null || process.HasExited)
            return;
        Record(HostActivityEvent.HostStopRequested);
        var result = await RequestAsync(new { operation = "shutdown" });
        if (!result.TryGetProperty("stopping", out var stopping) || stopping.ValueKind != JsonValueKind.True)
            throw new InvalidOperationException("Supervisor did not confirm shutdown.");
        using var cancel = new CancellationTokenSource(TimeSpan.FromSeconds(90));
        await process.WaitForExitAsync(cancel.Token);
        if (process.ExitCode != 0)
            throw new InvalidOperationException($"Supervisor stopped with exit code {process.ExitCode}.");
        Record(HostActivityEvent.HostStopped);
    }

    private void Record(HostActivityEvent eventType, string? state = null, string? jobId = null,
                        string? version = null, string? uiVersion = null, string? backendVersion = null,
                        Exception? error = null, int? exitCode = null)
    {
        if (activityLog == null) return;
        lock (observationLock)
        {
            if (activityLog.Write(eventType, state, jobId, version, uiVersion, backendVersion,
                                  error, exitCode: exitCode))
                logFailureNotified = false;
            else if (!logFailureNotified)
            {
                logFailureNotified = true;
                LogReceived?.Invoke("Unable to write the Host Manager activity log.");
            }
        }
    }

    private static string? Text(JsonElement item, string name) =>
        item.ValueKind == JsonValueKind.Object && item.TryGetProperty(name, out var value) &&
        value.ValueKind == JsonValueKind.String ? value.GetString() : null;

    private void ObserveJob(JsonElement job)
    {
        var id = Text(job, "id");
        var state = Text(job, "state");
        if (id == null || state == null) return;
        var identity = id + ":" + state;
        lock (observationLock)
        {
            if (identity == lastObservedJob) return;
            lastObservedJob = identity;
            Record(HostActivityEvent.UpdateStateChanged, state: state, jobId: id, version: Text(job, "version"));
        }
    }

    private void ObserveVersions(JsonElement active)
    {
        var ui = Text(active, "ui");
        var backend = Text(active, "backend");
        if (ui == null || backend == null) return;
        var identity = ui + ":" + backend;
        lock (observationLock)
        {
            if (identity == lastObservedVersions) return;
            lastObservedVersions = identity;
            Record(HostActivityEvent.HostVersionsObserved, uiVersion: ui, backendVersion: backend);
        }
    }

    public void Dispose() => process?.Dispose();
}