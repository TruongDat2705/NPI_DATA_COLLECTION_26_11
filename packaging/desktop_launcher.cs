using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;

namespace NpiDesktopLauncher
{
    internal static partial class LauncherDefaults
    {
        private const string FallbackDefaultUrl = "http://vnbh01ws0004:9172";

        static partial void OverrideDefaultUrl(ref string url);

        public static string GetDefaultUrl()
        {
            string url = FallbackDefaultUrl;
            OverrideDefaultUrl(ref url);
            return url;
        }
    }

    public static class Program
    {
        private const string AppTitle = "NPI Data Collection System";
        private const string UnsafeChars = "\"'<>\\`;&|^";
        private static readonly Regex StrictUrlPattern = new Regex(
            "^https?://[A-Za-z0-9._:\\-\\[\\]]+(/[A-Za-z0-9._~/-]*)?$",
            RegexOptions.Compiled | RegexOptions.CultureInvariant
        );

        [STAThread]
        private static int Main(string[] args)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            string explicitUrl = null;
            string checkUrl = null;
            bool checkUrlRequested = false;
            bool printConfig = false;
            bool configureUrl = false;

            for (int i = 0; i < args.Length; i++)
            {
                string arg = args[i] ?? string.Empty;
                if (string.Equals(arg, "--check-url", StringComparison.OrdinalIgnoreCase))
                {
                    checkUrlRequested = true;
                    if (i + 1 >= args.Length)
                    {
                        Console.Error.WriteLine("--check-url requires a URL argument.");
                        return 1;
                    }
                    checkUrl = args[++i];
                }
                else if (string.Equals(arg, "--url", StringComparison.OrdinalIgnoreCase))
                {
                    if (i + 1 >= args.Length)
                    {
                        Console.Error.WriteLine("--url requires a URL argument.");
                        return 1;
                    }
                    explicitUrl = args[++i];
                }
                else if (string.Equals(arg, "--print-config", StringComparison.OrdinalIgnoreCase))
                {
                    printConfig = true;
                }
                else if (string.Equals(arg, "--configure-url", StringComparison.OrdinalIgnoreCase))
                {
                    configureUrl = true;
                }
            }

            if (checkUrlRequested)
            {
                try
                {
                    Console.WriteLine(BuildLoginUrl(checkUrl));
                    return 0;
                }
                catch (Exception ex)
                {
                    Console.Error.WriteLine(ex.Message);
                    return 1;
                }
            }

            if (printConfig)
            {
                try
                {
                    string activeLoginUrl = BuildLoginUrl(ResolveConfiguredUrl(explicitUrl));
                    Console.WriteLine("URL=" + activeLoginUrl);
                    Console.WriteLine("MODE=DEFAULT_BROWSER");
                    return 0;
                }
                catch (Exception ex)
                {
                    Console.Error.WriteLine(ex.Message);
                    return 1;
                }
            }

            if (configureUrl)
            {
                string current = SafeDisplayUrl(explicitUrl);
                string entered = PromptForUrl(current);
                if (entered == null)
                {
                    return 0;
                }
                try
                {
                    explicitUrl = SaveUrl(entered);
                }
                catch (Exception ex)
                {
                    MessageBox.Show(ex.Message, AppTitle, MessageBoxButtons.OK, MessageBoxIcon.Error);
                    return 1;
                }
            }

            try
            {
                string loginTarget = BuildLoginUrl(ResolveConfiguredUrl(explicitUrl));
                ProcessStartInfo psi = new ProcessStartInfo();
                psi.FileName = loginTarget;
                psi.UseShellExecute = true;
                Process.Start(psi);
                return 0;
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "Could not open the NPI Data Collection URL.\r\n\r\n" + ex.Message,
                    AppTitle,
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return 1;
            }
        }

        private static string ExeDirectory()
        {
            return AppDomain.CurrentDomain.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        }

        private static string LocalAssetsDirectory()
        {
            string localAppData = Environment.GetEnvironmentVariable("LOCALAPPDATA");
            if (string.IsNullOrWhiteSpace(localAppData))
            {
                localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            }
            return Path.Combine(localAppData.Trim(), "NPI Data Collection");
        }

        private static string ReadTrimmedIfPresent(string path)
        {
            if (string.IsNullOrWhiteSpace(path) || !File.Exists(path))
            {
                return null;
            }
            string raw = File.ReadAllText(path, Encoding.UTF8).Trim().TrimStart('\uFEFF');
            return string.IsNullOrWhiteSpace(raw) ? null : raw;
        }

        private static string SafeDisplayUrl(string candidate)
        {
            if (!string.IsNullOrWhiteSpace(candidate))
            {
                return candidate.Trim();
            }
            try
            {
                return ResolveConfiguredUrl(null);
            }
            catch
            {
                return LauncherDefaults.GetDefaultUrl();
            }
        }

        public static string ValidateBaseUrl(string url)
        {
            string text = (url ?? string.Empty).Trim();
            if (string.IsNullOrEmpty(text))
            {
                throw new ArgumentException("Server URL must be a valid http:// or https:// URL.");
            }
            for (int i = 0; i < text.Length; i++)
            {
                char ch = text[i];
                if (ch <= 32 || ch == 127 || UnsafeChars.IndexOf(ch) >= 0)
                {
                    throw new ArgumentException("Server URL contains disallowed characters or whitespace.");
                }
            }
            if (!StrictUrlPattern.IsMatch(text))
            {
                throw new ArgumentException("Server URL must be a valid http:// or https:// URL without query or fragment.");
            }

            Uri uri;
            if (!Uri.TryCreate(text, UriKind.Absolute, out uri))
            {
                throw new ArgumentException("Server URL could not be parsed.");
            }
            if (!string.Equals(uri.Scheme, "http", StringComparison.OrdinalIgnoreCase) &&
                !string.Equals(uri.Scheme, "https", StringComparison.OrdinalIgnoreCase))
            {
                throw new ArgumentException("Only http:// and https:// URLs are allowed.");
            }
            if (string.IsNullOrEmpty(uri.Host) ||
                !string.IsNullOrEmpty(uri.UserInfo) ||
                !string.IsNullOrEmpty(uri.Query) ||
                !string.IsNullOrEmpty(uri.Fragment) ||
                uri.Port < 1 ||
                uri.Port > 65535)
            {
                throw new ArgumentException("Server URL cannot contain credentials, query, fragment, or invalid port.");
            }

            return text.TrimEnd('/');
        }

        public static string BuildLoginUrl(string url)
        {
            string baseUrl = ValidateBaseUrl(url);
            if (baseUrl.EndsWith("/login", StringComparison.OrdinalIgnoreCase))
            {
                return baseUrl;
            }
            return baseUrl + "/login";
        }

        public static string ResolveConfiguredUrl(string explicitUrl)
        {
            if (!string.IsNullOrWhiteSpace(explicitUrl))
            {
                return ValidateBaseUrl(explicitUrl);
            }

            string adjacentPath = Path.Combine(ExeDirectory(), "NPI_URL.txt");
            string adjacent = ReadTrimmedIfPresent(adjacentPath);
            if (adjacent != null)
            {
                return ValidateBaseUrl(adjacent);
            }

            string localPath = Path.Combine(LocalAssetsDirectory(), "NPI_URL.txt");
            string local = ReadTrimmedIfPresent(localPath);
            if (local != null)
            {
                return ValidateBaseUrl(local);
            }

            return ValidateBaseUrl(LauncherDefaults.GetDefaultUrl());
        }

        private static void EnsureNotReparsePoint(string path, string label)
        {
            if (File.Exists(path) || Directory.Exists(path))
            {
                FileAttributes attrs = File.GetAttributes(path);
                if ((attrs & FileAttributes.ReparsePoint) != 0)
                {
                    throw new IOException(label + " cannot be a symlink or junction.");
                }
            }
        }

        private static void AtomicWriteUtf8(string targetPath, string content)
        {
            string dir = Path.GetDirectoryName(targetPath);
            if (!Directory.Exists(dir))
            {
                Directory.CreateDirectory(dir);
            }
            EnsureNotReparsePoint(dir, "Configuration directory");
            EnsureNotReparsePoint(targetPath, "Configuration file");

            string tempPath = Path.Combine(dir, ".npi_url_" + Guid.NewGuid().ToString("N") + ".tmp");
            try
            {
                File.WriteAllText(tempPath, content + Environment.NewLine, new UTF8Encoding(false));
                File.Copy(tempPath, targetPath, true);
            }
            finally
            {
                if (File.Exists(tempPath))
                {
                    try
                    {
                        File.Delete(tempPath);
                    }
                    catch
                    {
                    }
                }
            }
        }

        public static string SaveUrl(string url)
        {
            string normalized = ValidateBaseUrl(url);
            string localPath = Path.Combine(LocalAssetsDirectory(), "NPI_URL.txt");
            AtomicWriteUtf8(localPath, normalized);

            string adjacentPath = Path.Combine(ExeDirectory(), "NPI_URL.txt");
            if (File.Exists(adjacentPath))
            {
                try
                {
                    AtomicWriteUtf8(adjacentPath, normalized);
                }
                catch (UnauthorizedAccessException)
                {
                }
            }
            return normalized;
        }

        private static string PromptForUrl(string currentUrl)
        {
            using (Form dialog = new Form())
            using (Label label = new Label())
            using (TextBox input = new TextBox())
            using (Button okBtn = new Button())
            using (Button cancelBtn = new Button())
            {
                dialog.Text = AppTitle;
                dialog.FormBorderStyle = FormBorderStyle.FixedDialog;
                dialog.StartPosition = FormStartPosition.CenterScreen;
                dialog.MaximizeBox = false;
                dialog.MinimizeBox = false;
                dialog.ClientSize = new Size(460, 145);

                try
                {
                    Icon exeIcon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
                    if (exeIcon != null)
                    {
                        dialog.Icon = exeIcon;
                    }
                }
                catch
                {
                }

                label.Text = "Enter the NPI server URL (for example http://vnbh01ws0004:9172):";
                label.AutoSize = true;
                label.Location = new Point(16, 16);

                input.Text = currentUrl ?? LauncherDefaults.GetDefaultUrl();
                input.Location = new Point(16, 44);
                input.Size = new Size(428, 24);

                okBtn.Text = "Save & Open";
                okBtn.DialogResult = DialogResult.OK;
                okBtn.Location = new Point(268, 92);
                okBtn.Size = new Size(90, 30);

                cancelBtn.Text = "Cancel";
                cancelBtn.DialogResult = DialogResult.Cancel;
                cancelBtn.Location = new Point(366, 92);
                cancelBtn.Size = new Size(78, 30);

                dialog.AcceptButton = okBtn;
                dialog.CancelButton = cancelBtn;
                dialog.Controls.Add(label);
                dialog.Controls.Add(input);
                dialog.Controls.Add(okBtn);
                dialog.Controls.Add(cancelBtn);

                if (dialog.ShowDialog() == DialogResult.OK)
                {
                    string entered = (input.Text ?? string.Empty).Trim();
                    return entered.Length > 0 ? entered : null;
                }
                return null;
            }
        }
    }
}
