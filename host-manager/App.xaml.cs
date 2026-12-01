using System.Windows;
using System.Security.Principal;
using System.Security.Cryptography;
using System.Threading;
using System.IO;
using Npi.HostManager.Core;

namespace Npi.HostManager;

public partial class App : System.Windows.Application
{
	private Mutex? instance;

	protected override void OnStartup(StartupEventArgs args)
	{
		if (args.Args.Contains("--verify-bundled-baseline"))
		{
			try { VerifyBundledBaseline(); Shutdown(0); }
			catch { Shutdown(1); }
			return;
		}
		var identity = WindowsIdentity.GetCurrent().User?.Value ?? Environment.UserName;
		instance = new Mutex(true, @"Local\NPIHostManager-" + identity, out var created);
		if (!created)
		{
			System.Windows.MessageBox.Show("NPI Host Manager is already running. Open it from the system tray.", "NPI Host Manager");
			Shutdown();
			return;
		}
		base.OnStartup(args);
	}

	protected override void OnExit(ExitEventArgs args)
	{
		instance?.Dispose();
		base.OnExit(args);
	}

	private static void VerifyBundledBaseline()
	{
		var bundle = GetResourceStream(new Uri("pack://application:,,,/baseline.zip"))
					 ?? throw new InvalidDataException("Missing baseline bundle.");
		var checksum = GetResourceStream(new Uri("pack://application:,,,/baseline.sha256"))
					   ?? throw new InvalidDataException("Missing baseline checksum.");
		var temporary = Path.Combine(Path.GetTempPath(), "npi-resource-" + Guid.NewGuid().ToString("N") + ".zip");
		try
		{
			using (var output = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None))
				bundle.Stream.CopyTo(output);
			using var reader = new StreamReader(checksum.Stream);
			var expected = reader.ReadToEnd().Split(' ', StringSplitOptions.RemoveEmptyEntries)[0].Trim();
			using var file = File.OpenRead(temporary);
			var actual = Convert.ToHexString(SHA256.HashData(file)).ToLowerInvariant();
			if (actual != expected) throw new InvalidDataException("Bundled baseline checksum mismatch.");
			BaselineInstaller.VerifyBundle(temporary);
		}
		finally { if (File.Exists(temporary)) File.Delete(temporary); }
	}
}