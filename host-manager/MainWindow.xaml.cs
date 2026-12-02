using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Runtime.InteropServices;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;
using System.Windows.Interop;
using Microsoft.Win32;
using Npi.HostManager.Core;
using Forms = System.Windows.Forms;

namespace Npi.HostManager;

public partial class MainWindow : Window
{
    [DllImport("dwmapi.dll")]
    private static extern int DwmSetWindowAttribute(IntPtr window, int attribute, ref int value, int size);

    private readonly string settingsDirectory = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "NPI Host Manager");
    private readonly HostActivityLog activityLog;
    private readonly DispatcherTimer timer = new() { Interval = TimeSpan.FromSeconds(3) };
    private readonly Forms.NotifyIcon tray;
    private HostService? host;
    private JsonElement? candidate;
    private bool busy;
    private bool polling;
    private bool exiting;
    private bool jobRunning;
    private bool logFailureNotified;
    private bool connectionLost;

    public MainWindow()
    {
        InitializeComponent();
        activityLog = new HostActivityLog(Path.Combine(settingsDirectory, "logs"));
        SourceInitialized += (_, _) =>
        {
            var enabled = 1;
            DwmSetWindowAttribute(new WindowInteropHelper(this).Handle, 20, ref enabled, sizeof(int));
        };
        var iconInfo = System.Windows.Application.GetResourceStream(new Uri("pack://application:,,,/npi_app.ico"));
        tray = new Forms.NotifyIcon { Icon = new System.Drawing.Icon(iconInfo!.Stream), Text = "NPI Host Manager", Visible = true };
        tray.DoubleClick += (_, _) => Dispatcher.Invoke(ShowWindow);
        tray.MouseUp += (_, args) =>
        {
            if (args.Button != Forms.MouseButtons.Right) return;
            Dispatcher.Invoke(() =>
            {
                var menu = new System.Windows.Controls.ContextMenu { Placement = System.Windows.Controls.Primitives.PlacementMode.MousePoint };
                var open = new System.Windows.Controls.MenuItem { Header = "Open Host Manager" };
                open.Click += (_, _) => ShowWindow();
                var exit = new System.Windows.Controls.MenuItem { Header = "Exit Host Manager" };
                exit.Click += async (_, _) => await ExitAsync();
                menu.Items.Add(open);
                menu.Items.Add(exit);
                menu.IsOpen = true;
            });
        };
        timer.Tick += async (_, _) => await PollAsync();
        timer.Start();
        SetControls();
        RecordActivity(HostActivityEvent.ManagerStarted);
    }

    private async void WindowLoaded(object sender, RoutedEventArgs args)
    {
        var settings = Path.Combine(settingsDirectory, "settings.json");
        try
        {
            if (File.Exists(settings))
            {
                using var document = JsonDocument.Parse(await File.ReadAllBytesAsync(settings));
                HostPath.Text = document.RootElement.GetProperty("hostRoot").GetString() ?? "";
            }
            if (Environment.GetCommandLineArgs().Contains("--background") && !string.IsNullOrWhiteSpace(HostPath.Text))
            {
                Hide();
                await StartHostAsync();
            }
            else if (Environment.GetCommandLineArgs().Contains("--background"))
                Log("Select the existing host folder to continue.");
        }
        catch (Exception error) { RecordActivity(HostActivityEvent.OperationFailed, HostActivityOperation.LoadSettings, error); Log(error.Message); }
        SetControls();
    }

    private void BrowseClick(object sender, RoutedEventArgs args)
    {
        var dialog = new OpenFolderDialog { Title = "Select the existing NPI host folder" };
        if (dialog.ShowDialog(this) != true) return;
        try
        {
            using var validation = new HostService(dialog.FolderName);
            HostPath.Text = validation.Root;
            Log("Existing host folder selected.");
        }
        catch (Exception error) { RecordActivity(HostActivityEvent.OperationFailed, HostActivityOperation.SelectHost, error); Log(error.Message); }
        SetControls();
    }

    private async void PrepareClick(object sender, RoutedEventArgs args)
    {
        if (!Confirm("Prepare host", "Stop the existing host first. The reviewed tooling and UI/Backend baseline will be installed; existing data is preserved. Continue?")) return;
        RecordActivity(HostActivityEvent.PrepareRequested);
        await RunBusyAsync(async () =>
        {
            var resource = System.Windows.Application.GetResourceStream(new Uri("pack://application:,,,/baseline.zip"));
            var checksumResource = System.Windows.Application.GetResourceStream(new Uri("pack://application:,,,/baseline.sha256"));
            if (resource == null || checksumResource == null)
                throw new InvalidOperationException("The reviewed host integration bundle is not included in this build.");
            Directory.CreateDirectory(settingsDirectory);
            var bundle = Path.Combine(settingsDirectory, "baseline-" + Guid.NewGuid().ToString("N") + ".zip");
            try
            {
                await using (var output = new FileStream(bundle, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                    await resource.Stream.CopyToAsync(output);
                using var reader = new StreamReader(checksumResource.Stream);
                var hash = (await reader.ReadToEndAsync()).Split(' ', StringSplitOptions.RemoveEmptyEntries)[0].Trim();
                await BaselineInstaller.InstallAsync(HostPath.Text, bundle, hash, Log);
                SaveSettingsAndStartup();
                RecordActivity(HostActivityEvent.PrepareSucceeded);
                Log("Host preparation completed. Starting the supervisor.");
            }
            finally { if (File.Exists(bundle)) File.Delete(bundle); }
            await StartHostCoreAsync();
        }, HostActivityOperation.Prepare);
    }

    private async void StartClick(object sender, RoutedEventArgs args) => await StartHostAsync();
    private Task StartHostAsync() => RunBusyAsync(StartHostCoreAsync, HostActivityOperation.Start);

    private async Task StartHostCoreAsync()
    {
        var marker = Path.Combine(HostPath.Text, ".npi-pair-tooling-patch.json");
        var stateDirectory = Path.Combine(HostPath.Text, "runtime", ".npi-supervisor");
        var baseline = Path.Combine(stateDirectory, "manual-web-pair-baseline.json");
        var baseline111 = Path.Combine(stateDirectory, "manual-web-pair-111.json");
        if (!File.Exists(marker) || (!File.Exists(baseline) && !File.Exists(baseline111)))
            throw new InvalidOperationException("Prepare this host with the reviewed integration before starting it with Host Manager.");
        host?.Dispose();
        host = new HostService(HostPath.Text, activityLog: activityLog);
        host.LogReceived += Log;
        candidate = null;
        Log("Starting supervisor...");
        await host.StartAsync();
        Log("Host is ready.");
        await PollAsync();
    }

    private async void StopClick(object sender, RoutedEventArgs args)
    {
        if (!Confirm("Stop host", "Stop the host after active requests finish?")) return;
        await RunBusyAsync(async () =>
        {
            if (host == null) return;
            Log("Stopping supervisor...");
            await host.StopAsync();
            candidate = null;
            Log("Host stopped.");
        }, HostActivityOperation.Stop);
    }

    private async void CheckClick(object sender, RoutedEventArgs args)
    {
        await RunBusyAsync(async () =>
        {
            if (host == null) return;
            candidate = null;
            LatestVersion.Text = "Checking...";
            candidate = await host.CheckAsync();
            if (candidate is JsonElement pair)
            {
                LatestVersion.Text = pair.GetProperty("version").GetString();
                Log($"Latest compatible release {LatestVersion.Text}: UI {pair.GetProperty("ui").GetProperty("version").GetString()}, Backend {pair.GetProperty("backend").GetProperty("version").GetString()}.");
            }
            else { LatestVersion.Text = "No compatible update"; Log("No newer compatible release found."); }
            if (host.InvalidPairCount > 0) Log("A newer release is invalid or incompatible; check the release share.");
        }, HostActivityOperation.CheckUpdates);
    }

    private async void UpdateClick(object sender, RoutedEventArgs args)
    {
        if (candidate is not JsonElement pair || host == null) return;
        var version = pair.GetProperty("version").GetString();
        var ui = pair.GetProperty("ui").GetProperty("version").GetString();
        var backend = pair.GetProperty("backend").GetProperty("version").GetString();
        if (!Confirm("Install update", $"Install release {version} (UI {ui}, Backend {backend})? The host will briefly restart.")) return;
        await RunBusyAsync(async () =>
        {
            var result = await host.ApplyAsync();
            jobRunning = true;
            candidate = null;
            Log("Update submitted: " + result.GetProperty("jobId").GetString());
        }, HostActivityOperation.SubmitUpdate);
    }

    private async void RetryClick(object sender, RoutedEventArgs args)
    {
        if (host == null || !Confirm("Retry uncertain request", "Check the activity and current job first. Retry using the original request identity?")) return;
        await RunBusyAsync(async () =>
        {
            var result = await host.RetryPendingAsync();
            jobRunning = true;
            candidate = null;
            Log("Update accepted: " + result.GetProperty("jobId").GetString());
        }, HostActivityOperation.RetryUpdate);
    }

    private async Task PollAsync()
    {
        if (polling || host == null || !host.IsRunning) { SetControls(); return; }
        polling = true;
        try
        {
            var status = await host.StatusAsync();
            if (connectionLost) RecordActivity(HostActivityEvent.HostConnectionRestored);
            connectionLost = false;
            var ready = status.TryGetProperty("ready", out var value) && value.ValueKind == JsonValueKind.True;
            HostStatus.Text = ready ? "Running" : "Starting / restarting";
            StatusBadge.Text = ready ? "ONLINE" : "RECONNECTING";
            if (status.TryGetProperty("active", out var active) && active.ValueKind == JsonValueKind.Object)
                ActiveVersion.Text = $"UI {active.GetProperty("ui").GetString()} / BE {active.GetProperty("backend").GetString()}";
            var job = status.GetProperty("currentJob");
            jobRunning = job.ValueKind == JsonValueKind.Object;
            if (job.ValueKind != JsonValueKind.Object) job = status.GetProperty("lastJob");
            if (job.ValueKind == JsonValueKind.Object)
                Footer.Text = $"Update: {job.GetProperty("state").GetString()} - {job.GetProperty("message").GetString()}";
        }
        catch (Exception error)
        {
            if (!connectionLost) RecordActivity(HostActivityEvent.HostConnectionLost, HostActivityOperation.PollStatus, error);
            connectionLost = true;
            HostStatus.Text = "Unavailable"; StatusBadge.Text = "CHECK HOST"; Footer.Text = error.Message;
        }
        finally { polling = false; SetControls(); }
    }

    private async Task RunBusyAsync(Func<Task> action, HostActivityOperation operation)
    {
        if (busy) return;
        busy = true;
        SetControls();
        try { await action(); }
        catch (Exception error) { RecordActivity(HostActivityEvent.OperationFailed, operation, error); Log(error.Message); }
        finally { busy = false; SetControls(); }
    }

    private void SetControls()
    {
        var running = host?.IsRunning == true;
        var hasPath = !string.IsNullOrWhiteSpace(HostPath.Text);
        BrowseButton.IsEnabled = !running && !busy;
        PrepareButton.IsEnabled = hasPath && !running && !busy;
        StartButton.IsEnabled = hasPath && !running && !busy;
        StopButton.IsEnabled = running && !busy && !jobRunning && host?.HasPending != true;
        CheckButton.IsEnabled = running && !busy && !jobRunning && host?.HasPending != true;
        UpdateButton.IsEnabled = running && !busy && !jobRunning && candidate.HasValue && host?.HasPending != true;
        RetryButton.Visibility = host?.HasPending == true ? Visibility.Visible : Visibility.Collapsed;
        RetryButton.IsEnabled = running && !busy;
        if (!running && !busy) { HostStatus.Text = "Not running"; StatusBadge.Text = "STOPPED"; }
    }

    private void SaveSettingsAndStartup()
    {
        Directory.CreateDirectory(settingsDirectory);
        var executable = Environment.ProcessPath ?? throw new InvalidOperationException("Manager executable path is unavailable.");
        var installed = Path.Combine(settingsDirectory, "NPI Host Manager.exe");
        if (!string.Equals(executable, installed, StringComparison.OrdinalIgnoreCase))
            File.Copy(executable, installed, overwrite: true);
        var temporary = Path.Combine(settingsDirectory, "settings-" + Guid.NewGuid().ToString("N") + ".json");
        File.WriteAllText(temporary, JsonSerializer.Serialize(new { hostRoot = HostPath.Text }));
        File.Move(temporary, Path.Combine(settingsDirectory, "settings.json"), overwrite: true);
        using var key = Registry.CurrentUser.CreateSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run");
        key.SetValue("NPI Host Manager", $"\"{installed}\" --background");
        Log("Automatic start enabled for this Windows account.");
    }

    private void OpenWebClick(object sender, RoutedEventArgs args)
    {
        try
        {
            using var state = JsonDocument.Parse(File.ReadAllBytes(Path.Combine(HostPath.Text, "runtime", ".npi-supervisor", "state.json")));
            var hostname = state.RootElement.GetProperty("host").GetString() ?? "";
            var port = state.RootElement.GetProperty("port").GetInt32();
            if ((!IPAddress.TryParse(hostname, out _) && hostname != "localhost") || port is < 1 or > 65535)
                throw new InvalidDataException("Invalid host address.");
            Process.Start(new ProcessStartInfo($"http://{hostname}:{port}/") { UseShellExecute = true });
        }
        catch (Exception error) { RecordActivity(HostActivityEvent.OperationFailed, HostActivityOperation.OpenWebsite, error); Log(error.Message); }
    }

    private void Log(string message)
    {
        if (!Dispatcher.CheckAccess()) { Dispatcher.BeginInvoke(() => Log(message)); return; }
        ActivityLog.AppendText($"{DateTime.Now:HH:mm:ss}  {message}{Environment.NewLine}");
        if (ActivityLog.Text.Length > 12000) ActivityLog.Text = ActivityLog.Text[^10000..];
        ActivityLog.ScrollToEnd();
    }

    private void RecordActivity(HostActivityEvent eventType, HostActivityOperation? operation = null,
                                Exception? error = null)
    {
        if (activityLog.Write(eventType, operation: operation, error: error))
            logFailureNotified = false;
        else if (!logFailureNotified)
        {
            logFailureNotified = true;
            Log("Unable to write the Host Manager activity log.");
        }
    }

    private bool Confirm(string title, string message)
    {
        var dialog = new Window { Owner = this, Title = title, Width = 430, SizeToContent = SizeToContent.Height,
            WindowStartupLocation = WindowStartupLocation.CenterOwner, ResizeMode = ResizeMode.NoResize,
            Background = (System.Windows.Media.Brush)FindResource("PanelBackground"), Foreground = (System.Windows.Media.Brush)FindResource("PrimaryText") };
        var panel = new StackPanel { Margin = new Thickness(20) };
        panel.Children.Add(new TextBlock { Text = message, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 0, 0, 18) });
        var buttons = new StackPanel { Orientation = System.Windows.Controls.Orientation.Horizontal, HorizontalAlignment = System.Windows.HorizontalAlignment.Right };
        var cancel = new System.Windows.Controls.Button { Content = "Cancel", Margin = new Thickness(0, 0, 8, 0), IsCancel = true };
        var confirm = new System.Windows.Controls.Button { Content = "Continue", IsDefault = true };
        confirm.Click += (_, _) => dialog.DialogResult = true;
        buttons.Children.Add(cancel); buttons.Children.Add(confirm); panel.Children.Add(buttons); dialog.Content = panel;
        return dialog.ShowDialog() == true;
    }

    private void ShowWindow() { Show(); WindowState = WindowState.Normal; Activate(); }
    private void HideClick(object sender, RoutedEventArgs args) => Hide();
    private void WindowStateChanged(object? sender, EventArgs args) { if (WindowState == WindowState.Minimized) Hide(); }
    private void WindowClosing(object? sender, CancelEventArgs args) { if (!exiting) { args.Cancel = true; Hide(); } }

    private async Task ExitAsync()
    {
        if (busy) { ShowWindow(); Log("Wait for the current operation to finish."); return; }
        if (jobRunning || host?.HasPending == true) { ShowWindow(); Log("Resolve the current update before exiting."); return; }
        if (host?.IsRunning == true)
        {
            ShowWindow();
            if (!Confirm("Exit Host Manager", "Exit will stop the host after active requests finish. Continue?")) return;
            try { await host.StopAsync(); }
            catch (Exception error) { RecordActivity(HostActivityEvent.OperationFailed, HostActivityOperation.Stop, error); Log(error.Message); return; }
        }
        exiting = true;
        timer.Stop();
        tray.Visible = false;
        tray.Dispose();
        host?.Dispose();
        RecordActivity(HostActivityEvent.ManagerExited);
        System.Windows.Application.Current.Shutdown();
    }
}