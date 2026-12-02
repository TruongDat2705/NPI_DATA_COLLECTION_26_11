using System.Security;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace Npi.HostManager.Core;

public enum HostActivityEvent
{
    ManagerStarted,
    ManagerExited,
    HostStartRequested,
    HostStarted,
    HostVersionsObserved,
    HostStopRequested,
    HostStopped,
    HostProcessExited,
    UpdateCheckRequested,
    UpdateAvailable,
    UpdateSubmitted,
    UpdateStateChanged,
    PrepareRequested,
    PrepareSucceeded,
    HostConnectionLost,
    HostConnectionRestored,
    OperationFailed,
}

public enum HostActivityOperation
{
    LoadSettings,
    SelectHost,
    Prepare,
    Start,
    Stop,
    CheckUpdates,
    SubmitUpdate,
    RetryUpdate,
    PollStatus,
    OpenWebsite,
}

public sealed class HostActivityLog
{
    private static readonly HashSet<string> AllowedStates = new(StringComparer.Ordinal)
    {
        "queued", "staging", "draining", "backup", "handoff", "switching", "starting",
        "recovering", "succeeded", "rolled_back", "failed", "blocked",
    };
    private static readonly Regex VersionPattern = new(@"\A(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\z",
                                                       RegexOptions.CultureInvariant);
    private readonly string directory;
    private readonly long maxBytes;
    private readonly object sync = new();

    public HostActivityLog(string directory, long maxBytes = 2 * 1024 * 1024)
    {
        if (string.IsNullOrWhiteSpace(directory) || maxBytes < 256)
            throw new ArgumentException("Invalid activity log settings.");
        this.directory = Path.GetFullPath(directory);
        this.maxBytes = maxBytes;
    }

    public bool Write(HostActivityEvent eventType, string? state = null, string? jobId = null,
                      string? version = null, string? uiVersion = null, string? backendVersion = null,
                      Exception? error = null, HostActivityOperation? operation = null, int? exitCode = null)
    {
        if (!Enum.IsDefined(eventType)) return false;
        var entry = new Dictionary<string, string>
        {
            ["timestampUtc"] = DateTimeOffset.UtcNow.ToString("O"),
            ["event"] = eventType.ToString(),
        };
        if (state != null && AllowedStates.Contains(state)) entry["state"] = state;
        if (operation.HasValue && Enum.IsDefined(operation.Value)) entry["operation"] = operation.Value.ToString();
        if (exitCode.HasValue) entry["exitCode"] = exitCode.Value.ToString(System.Globalization.CultureInfo.InvariantCulture);
        if (Guid.TryParseExact(jobId, "D", out var identifier)) entry["jobId"] = identifier.ToString("D");
        foreach (var (name, value) in new[] { ("version", version), ("uiVersion", uiVersion),
                                              ("backendVersion", backendVersion) })
            if (value is { Length: > 0 and <= 32 } && VersionPattern.IsMatch(value)) entry[name] = value;
        var errorType = error?.GetType().Name;
        if (errorType is { Length: > 0 and <= 80 } && errorType.All(character =>
                character is >= 'A' and <= 'Z' or >= 'a' and <= 'z' or >= '0' and <= '9' or '_'))
        {
            entry["errorType"] = errorType;
            entry["errorCode"] = error!.HResult.ToString("X8");
        }
        var bytes = JsonSerializer.SerializeToUtf8Bytes(entry);
        if (bytes.Length + 1 > maxBytes) return false;
        lock (sync)
        {
            try
            {
                EnsureNoLinks(directory);
                Directory.CreateDirectory(directory);
                EnsureNoLinks(directory);
                var current = Path.Combine(directory, "host-manager.jsonl");
                var previous = Path.Combine(directory, "host-manager.1.jsonl");
                EnsureNoLinks(current);
                EnsureNoLinks(previous);
                if (File.Exists(current) && new FileInfo(current).Length + bytes.Length + 1 > maxBytes)
                    File.Move(current, previous, overwrite: true);
                using var stream = new FileStream(current, FileMode.Append, FileAccess.Write, FileShare.Read);
                stream.Write(bytes);
                stream.WriteByte((byte)'\n');
                stream.Flush(flushToDisk: true);
                return true;
            }
            catch (Exception writeError) when (writeError is IOException or UnauthorizedAccessException or SecurityException)
            {
                return false;
            }
        }
    }

    private static void EnsureNoLinks(string path)
    {
        for (var item = path; !string.IsNullOrEmpty(item); item = Path.GetDirectoryName(item))
            if ((File.Exists(item) || Directory.Exists(item)) &&
                (File.GetAttributes(item) & FileAttributes.ReparsePoint) != 0)
                throw new IOException("Activity log paths cannot contain links or junctions.");
    }
}