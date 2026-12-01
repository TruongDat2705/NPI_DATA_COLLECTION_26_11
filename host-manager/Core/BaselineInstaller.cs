using System.Diagnostics;
using System.IO.Compression;
using System.Security.Cryptography;
using System.Text.Json;

namespace Npi.HostManager.Core;

public static class BaselineInstaller
{
    private static readonly HashSet<string> Allowed = new(StringComparer.Ordinal)
    {
        "patch_host_smb.py", "patch_host_pair_updates.py", "upgrade_host_pair.py",
        "upgrade_web_pair_baseline.py", "apply_web_pair_updates.bat", "rollback_web_pair_baseline.bat",
        "rollback_web_pair_tooling.bat", "WEB_PAIR_UPDATES.md", "patch.json", "pair.json",
        "payload/scripts/host_supervisor.py", "payload/src/web_update_engine.py",
        "release/NPI-ui-v1.0.5.zip", "release/NPI-ui-v1.0.5.zip.sha256",
        "release/NPI-backend-v1.0.4.zip", "release/NPI-backend-v1.0.4.zip.sha256",
    };
    private static readonly HashSet<string> Allowed111 = new(StringComparer.Ordinal)
    {
        "patch_host_smb.py", "patch_host_pair_updates.py", "upgrade_host_pair.py",
        "upgrade_web_pair_111.py", "preflight_web_pair_111.py", "HOST_MANAGER_1_0_1.md", "patch.json", "pair.json",
        "payload/scripts/host_supervisor.py", "payload/src/web_update_engine.py",
        "release/NPI-ui-v1.1.2.zip", "release/NPI-ui-v1.1.2.zip.sha256",
        "release/NPI-backend-v1.1.2.zip", "release/NPI-backend-v1.1.2.zip.sha256",
    };

    public static void VerifyBundle(string path)
    {
        using var archive = ZipFile.OpenRead(path);
        VerifyBundle(archive);
    }

    private static void VerifyBundle(ZipArchive archive)
    {
        var entries = archive.Entries.ToDictionary(entry => entry.FullName, StringComparer.Ordinal);
        var allowed = entries.ContainsKey("release/NPI-ui-v1.1.2.zip") ? Allowed111 : Allowed;
        if (entries.Count != allowed.Count + 1 || !entries.Keys.ToHashSet(StringComparer.Ordinal)
            .SetEquals(allowed.Append("bundle.json")))
            throw new InvalidDataException("Invalid integration bundle file list.");
        if (entries.Values.Any(entry => entry.Length > 256 * 1024 * 1024) ||
            entries.Values.Sum(entry => entry.Length) > 512L * 1024 * 1024 || entries["bundle.json"].Length > 16384)
            throw new InvalidDataException("Integration bundle exceeds the size limit.");
        using var document = JsonDocument.Parse(entries["bundle.json"].Open());
        var root = document.RootElement;
        if (root.GetProperty("format").GetInt32() != 1)
            throw new InvalidDataException("Invalid integration bundle format.");
        var files = root.GetProperty("files").EnumerateObject().ToArray();
        if (files.Length != allowed.Count || !files.Select(item => item.Name).ToHashSet(StringComparer.Ordinal).SetEquals(allowed))
            throw new InvalidDataException("Invalid integration bundle manifest.");
        foreach (var item in files)
        {
            var expected = item.Value.GetString();
            using var stream = entries[item.Name].Open();
            var actual = Convert.ToHexString(SHA256.HashData(stream)).ToLowerInvariant();
            if (expected != actual)
                throw new InvalidDataException($"Integration bundle hash mismatch: {item.Name}");
        }
    }

    public static async Task InstallAsync(string root, string bundlePath, string expectedHash, Action<string> log)
    {
        using var host = new HostService(root);
        var statePath = Path.Combine(host.Root, "runtime", ".npi-supervisor", "state.json");
        using var state = JsonDocument.Parse(await File.ReadAllBytesAsync(statePath));
        var active = state.RootElement.GetProperty("active");
        using var stream = new FileStream(bundlePath, FileMode.Open, FileAccess.Read, FileShare.Read);
        var actual = Convert.ToHexString(SHA256.HashData(stream)).ToLowerInvariant();
        if (!string.Equals(actual, expectedHash, StringComparison.Ordinal))
            throw new InvalidDataException("The bundled integration package checksum does not match.");
        stream.Position = 0;
        using var archive = new ZipArchive(stream, ZipArchiveMode.Read);
        VerifyBundle(archive);
        var is111 = archive.GetEntry("release/NPI-ui-v1.1.2.zip") != null;
        var expectedUi = is111 ? "1.1.1" : "1.0.4";
        var expectedBackend = is111 ? "1.1.1" : "1.0.3";
        var actualUi = active.GetProperty("ui").GetString();
        var actualBackend = active.GetProperty("backend").GetString();
        if (actualUi != expectedUi || actualBackend != expectedBackend)
            throw new InvalidOperationException($"Expected UI {expectedUi} / Backend {expectedBackend}; found UI {actualUi} / Backend {actualBackend}. No host files changed.");
        if (state.RootElement.GetProperty("currentJob").ValueKind != JsonValueKind.Null ||
            (state.RootElement.TryGetProperty("halted", out var halted) && halted.ValueKind == JsonValueKind.True))
            throw new InvalidOperationException("Host has an unfinished or blocked update; review it before preparing.");
        if (is111)
        {
            VerifyBaseline(host.Root, active.GetProperty("uiDirectory").GetString()!,
                "85695063a6039cdbc04ca84c12032800adb44e8f651c77e2b154fee11eec1be5");
            VerifyBaseline(host.Root, active.GetProperty("backendDirectory").GetString()!,
                "09656d3bbc7f3b3a7b6a7806f48a1b2c9a2fabf9efaa02943dd5bf2a617a638a");
        }
        var temporary = Path.Combine(Path.GetTempPath(), "npi-manager-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(temporary);
        try
        {
            foreach (var entry in archive.Entries)
            {
                var target = Path.Combine(temporary, entry.FullName.Replace('/', Path.DirectorySeparatorChar));
                Directory.CreateDirectory(Path.GetDirectoryName(target)!);
                using var input = entry.Open();
                using var output = new FileStream(target, FileMode.CreateNew, FileAccess.Write, FileShare.None);
                await input.CopyToAsync(output);
            }
            var python = Path.Combine(host.Root, "python_portable", "python.exe");
            if (is111)
                await RunStepAsync(python, host.Root, Path.Combine(temporary, "preflight_web_pair_111.py"), log);
            await RunStepAsync(python, host.Root, Path.Combine(temporary, "patch_host_pair_updates.py"), log);
            try
            {
                await RunStepAsync(python, host.Root, Path.Combine(temporary,
                    is111 ? "upgrade_web_pair_111.py" : "upgrade_web_pair_baseline.py"), log);
            }
            catch (Exception error)
            {
                throw new InvalidOperationException("Pair preparation failed after the tooling patch. Do not restart; inspect the host and use the documented tooling rollback.", error);
            }
        }
        finally
        {
            Directory.Delete(temporary, recursive: true);
        }
    }

    private static void VerifyBaseline(string hostRoot, string directory, string manifestHash)
    {
        var root = Path.GetFullPath(directory);
        if (!root.StartsWith(hostRoot + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("Baseline directory is outside the host folder.");
        var manifestPath = Path.Combine(root, "release.json");
        var manifestBytes = File.ReadAllBytes(manifestPath);
        if (Convert.ToHexString(SHA256.HashData(manifestBytes)).ToLowerInvariant() != manifestHash)
            throw new InvalidDataException("Host 1.1.1 manifest differs from the verified source. No host files changed.");
        using var manifest = JsonDocument.Parse(manifestBytes);
        foreach (var item in manifest.RootElement.GetProperty("files").EnumerateObject())
        {
            var path = Path.GetFullPath(Path.Combine(root, item.Name.Replace('/', Path.DirectorySeparatorChar)));
            if (!path.StartsWith(root + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase) ||
                !File.Exists(path) || (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
                throw new InvalidDataException("Invalid or missing baseline file.");
            for (var parent = new FileInfo(path).Directory; parent != null &&
                 parent.FullName.StartsWith(hostRoot + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase);
                 parent = parent.Parent)
                if ((parent.Attributes & FileAttributes.ReparsePoint) != 0)
                    throw new InvalidDataException("Baseline paths cannot contain links or junctions.");
            using var input = File.OpenRead(path);
            if (Convert.ToHexString(SHA256.HashData(input)).ToLowerInvariant() != item.Value.GetString())
                throw new InvalidDataException($"Baseline file changed: {item.Name}. No host files changed.");
        }
    }

    private static async Task RunStepAsync(string python, string root, string script, Action<string> log)
    {
        var start = new ProcessStartInfo(python)
        {
            WorkingDirectory = root, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardOutput = true, RedirectStandardError = true,
        };
        foreach (var name in start.Environment.Keys.Where(name => name.StartsWith("NPI_", StringComparison.OrdinalIgnoreCase)
                     || name.StartsWith("PYTHON", StringComparison.OrdinalIgnoreCase)
                     || name.Equals("VIRTUAL_ENV", StringComparison.OrdinalIgnoreCase)
                     || name is "SECRET_KEY" or "HOST" or "PORT").ToArray())
            start.Environment.Remove(name);
        foreach (var argument in new[] {"-B", script, "--host-root", root})
            start.ArgumentList.Add(argument);
        using var process = new Process { StartInfo = start };
        process.OutputDataReceived += (_, args) => { if (args.Data != null) log(args.Data); };
        process.ErrorDataReceived += (_, args) => { if (args.Data != null) log(args.Data); };
        if (!process.Start()) throw new InvalidOperationException("Could not start reviewed integration step.");
        process.BeginOutputReadLine();
        process.BeginErrorReadLine();
        await process.WaitForExitAsync();
        if (process.ExitCode != 0)
            throw new InvalidOperationException($"Reviewed integration step failed ({process.ExitCode}); check logs.");
    }
}