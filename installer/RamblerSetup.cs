// Rambler Dictate Smart Installer (auto-detects or installs Python 3.12 + creates .venv + shortcuts)
// Compiled with built-in .NET Framework 4.x csc.exe (zero external build dependencies).

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Win32;

namespace RamblerSetup
{
    internal static class Native
    {
        private const ushort IMAGE_FILE_MACHINE_ARM64 = 0xAA64;

        [DllImport("dwmapi.dll")]
        private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int attrValue, int attrSize);

        [DllImport("user32.dll")]
        public static extern bool SetProcessDPIAware();

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool IsWow64Process2(IntPtr hProcess, out ushort processMachine, out ushort nativeMachine);

        public static void ApplyDarkTitleBar(IntPtr hwnd)
        {
            try
            {
                int val = 1;
                DwmSetWindowAttribute(hwnd, 20, ref val, sizeof(int));
            }
            catch { }
        }

        public static bool IsWindowsArm64()
        {
            try
            {
                ushort procMachine, nativeMachine;
                if (IsWow64Process2(Process.GetCurrentProcess().Handle, out procMachine, out nativeMachine))
                {
                    return nativeMachine == IMAGE_FILE_MACHINE_ARM64;
                }
            }
            catch { }

            string archW64 = (Environment.GetEnvironmentVariable("PROCESSOR_ARCHITEW6432") ?? "").ToUpperInvariant();
            string arch = (Environment.GetEnvironmentVariable("PROCESSOR_ARCHITECTURE") ?? "").ToUpperInvariant();
            return archW64 == "ARM64" || arch == "ARM64";
        }
    }

    internal static class Program
    {
        public const string AppName = "Rambler Dictate";
        public const string AppVersion = "1.0.4";
        public const string UninstallKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\RamblerDictate";
        public const string PythonInstallerUrlX64 = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe";
        public const string PythonInstallerUrlArm64 = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-arm64.exe";
        public const string ResourceName = "RamblerSetup.payload.zip";

        public static bool IsArm64 { get { return Native.IsWindowsArm64(); } }
        public static string ArchLabel { get { return IsArm64 ? "ARM64" : "x64"; } }
        public static string PythonInstallerUrl { get { return IsArm64 ? PythonInstallerUrlArm64 : PythonInstallerUrlX64; } }

        [STAThread]
        static void Main(string[] args)
        {
            Native.SetProcessDPIAware();
            ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12 | SecurityProtocolType.Tls11 | SecurityProtocolType.Tls;
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            bool isUninstall = false;
            foreach (string a in args)
            {
                if (a.Equals("/uninstall", StringComparison.OrdinalIgnoreCase) ||
                    a.Equals("--uninstall", StringComparison.OrdinalIgnoreCase))
                {
                    isUninstall = true;
                }
            }

            if (isUninstall)
            {
                RunUninstall();
                return;
            }

            Application.Run(new SetupForm());
        }

        private static void RunUninstall()
        {
            var res = MessageBox.Show(
                "Uninstall Rambler Dictate?\n\nThis will remove the application files, virtual environment, and shortcuts.\nYour config.json and history.log will be kept unless you delete the folder manually.",
                "Uninstall Rambler Dictate",
                MessageBoxButtons.YesNo,
                MessageBoxIcon.Question
            );
            if (res != DialogResult.Yes) return;

            string installDir = "";
            try
            {
                using (var k = Registry.CurrentUser.OpenSubKey(UninstallKey))
                {
                    if (k != null) installDir = (k.GetValue("InstallLocation") as string) ?? "";
                }
            }
            catch { }
            if (string.IsNullOrWhiteSpace(installDir))
            {
                installDir = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "RamblerDictate"
                );
            }

            // Stop running Rambler Dictate processes gracefully
            try
            {
                string psKill = "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*app.py*' -and $_.CommandLine -like '*Rambler*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }";
                var pKill = Process.Start(new ProcessStartInfo
                {
                    FileName = "powershell.exe",
                    Arguments = "-NoProfile -WindowStyle Hidden -Command \"" + psKill + "\"",
                    UseShellExecute = false,
                    CreateNoWindow = true,
                });
                if (pKill != null) pKill.WaitForExit(3000);
            }
            catch { }

            RemoveShortcut(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Rambler Dictate.lnk");
            RemoveShortcut(Environment.GetFolderPath(Environment.SpecialFolder.Startup), "Rambler Dictate.lnk");

            try { Registry.CurrentUser.DeleteSubKeyTree(UninstallKey, false); } catch { }

            // Delete installed app/venv while preserving user config & logs, and self-delete uninstaller via cmd
            if (Directory.Exists(installDir))
            {
                foreach (string f in new[] { "app.py", "ui.py", "hotkeys.py", "RamblerDictate.vbs", "rambler.ico", "requirements.txt", "config.example.json" })
                {
                    try { File.Delete(Path.Combine(installDir, f)); } catch { }
                }
                foreach (string d in new[] { ".venv", "__pycache__" })
                {
                    string dp = Path.Combine(installDir, d);
                    if (Directory.Exists(dp))
                    {
                        try { Directory.Delete(dp, true); } catch { }
                    }
                }

                string uninst = Path.Combine(installDir, "Uninstall.exe");
                try
                {
                    Process.Start(new ProcessStartInfo
                    {
                        FileName = "cmd.exe",
                        Arguments = "/c ping 127.0.0.1 -n 3 > nul & del /f /q \"" + uninst + "\"",
                        WindowStyle = ProcessWindowStyle.Hidden,
                        CreateNoWindow = true,
                    });
                }
                catch { }
            }

            MessageBox.Show("Rambler Dictate has been uninstalled.", "Uninstall Complete", MessageBoxButtons.OK, MessageBoxIcon.Information);
        }

        private static void RemoveShortcut(string folder, string name)
        {
            try
            {
                string p = Path.Combine(folder, name);
                if (File.Exists(p)) File.Delete(p);
            }
            catch { }
        }
    }

    internal sealed class PythonCandidate
    {
        public string ExePath;
        public string Version;
        public string Arch;
        public bool IsValid;
    }

    internal sealed class SetupForm : Form
    {
        // Claude warm dark theme
        private static readonly Color BgMain = Color.FromArgb(31, 30, 29);
        private static readonly Color BgHeader = Color.FromArgb(22, 21, 20);
        private static readonly Color BgCard = Color.FromArgb(38, 37, 35);
        private static readonly Color BgInput = Color.FromArgb(27, 26, 24);
        private static readonly Color BorderCol = Color.FromArgb(59, 57, 53);
        private static readonly Color TextPrimary = Color.FromArgb(250, 249, 245);
        private static readonly Color TextSecondary = Color.FromArgb(156, 154, 146);
        private static readonly Color Accent = Color.FromArgb(217, 119, 87);
        private static readonly Color SuccessCol = Color.FromArgb(52, 211, 153);
        private static readonly Color WarnCol = Color.FromArgb(251, 191, 36);

        private readonly TextBox _dirBox;
        private readonly Button _browseBtn;
        private readonly CheckBox _chkStartMenu;
        private readonly CheckBox _chkStartup;
        private readonly CheckBox _chkLaunch;
        private readonly Label _pythonStatusLbl;
        private readonly Label _stepLbl;
        private readonly ProgressBar _progress;
        private readonly TextBox _logBox;
        private readonly Button _installBtn;
        private readonly Button _cancelBtn;

        private PythonCandidate _detectedPython;
        private CancellationTokenSource _cts;
        private bool _installing;
        private bool _finished;

        public SetupForm()
        {
            Text = Program.AppName + " Setup";
            ClientSize = new Size(560, 514);
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = BgMain;
            ForeColor = TextPrimary;
            Font = new Font("Segoe UI", 9.5f);
            try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }

            // Header bar
            var header = new Panel
            {
                Dock = DockStyle.Top,
                Height = 74,
                BackColor = BgHeader,
                Padding = new Padding(22, 14, 22, 10),
            };
            var titleLbl = new Label
            {
                Text = "✦  Rambler Dictate Setup",
                Font = new Font("Segoe UI Semibold", 15f),
                ForeColor = TextPrimary,
                AutoSize = true,
                Location = new Point(20, 12),
            };
            var subLbl = new Label
            {
                Text = "Voice dictation & Claude Quick Write  •  Windows " + Program.ArchLabel + "  •  v" + Program.AppVersion,
                Font = new Font("Segoe UI", 9f),
                ForeColor = TextSecondary,
                AutoSize = true,
                UseMnemonic = false,
                Location = new Point(22, 42),
            };
            var hSep = new Panel { Dock = DockStyle.Bottom, Height = 1, BackColor = BorderCol };
            header.Controls.Add(titleLbl);
            header.Controls.Add(subLbl);
            header.Controls.Add(hSep);
            Controls.Add(header);

            // Body container
            int y = 90;

            // Environment / Python detection card
            var pyCard = new Panel
            {
                Location = new Point(22, y),
                Size = new Size(516, 48),
                BackColor = BgCard,
            };
            pyCard.Paint += (s, e) => ControlPaint.DrawBorder(e.Graphics, pyCard.ClientRectangle, BorderCol, ButtonBorderStyle.Solid);
            _pythonStatusLbl = new Label
            {
                Text = "Checking system for Python 3.11+...",
                ForeColor = TextSecondary,
                Font = new Font("Segoe UI", 9.5f),
                Location = new Point(14, 14),
                Size = new Size(488, 22),
                AutoEllipsis = true,
                UseMnemonic = false,
            };
            pyCard.Controls.Add(_pythonStatusLbl);
            Controls.Add(pyCard);
            y += 62;

            // Install folder selector
            var dirLbl = new Label
            {
                Text = "Install Location:",
                ForeColor = TextPrimary,
                Font = new Font("Segoe UI Semibold", 9.5f),
                Location = new Point(22, y),
                AutoSize = true,
            };
            Controls.Add(dirLbl);
            y += 24;

            string defaultDir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "RamblerDictate"
            );
            _dirBox = new TextBox
            {
                Text = defaultDir,
                Location = new Point(22, y),
                Size = new Size(418, 28),
                BackColor = BgInput,
                ForeColor = TextPrimary,
                BorderStyle = BorderStyle.FixedSingle,
                Font = new Font("Segoe UI", 9.5f),
            };
            Controls.Add(_dirBox);

            _browseBtn = MakeButton("Browse...", new Point(448, y - 1), new Size(90, 27), BgCard, TextPrimary);
            _browseBtn.Click += (s, e) => BrowseFolder();
            Controls.Add(_browseBtn);
            y += 42;

            // Checkboxes
            _chkStartMenu = new CheckBox
            {
                Text = "Create Start Menu shortcut",
                Checked = true,
                ForeColor = TextPrimary,
                Location = new Point(24, y),
                AutoSize = true,
            };
            Controls.Add(_chkStartMenu);
            y += 26;

            _chkStartup = new CheckBox
            {
                Text = "Launch automatically when Windows starts",
                Checked = false,
                ForeColor = TextPrimary,
                Location = new Point(24, y),
                AutoSize = true,
            };
            Controls.Add(_chkStartup);
            y += 26;

            _chkLaunch = new CheckBox
            {
                Text = "Launch Rambler Dictate when setup finishes",
                Checked = true,
                ForeColor = TextPrimary,
                Location = new Point(24, y),
                AutoSize = true,
            };
            Controls.Add(_chkLaunch);
            y += 34;

            // Progress & status
            _stepLbl = new Label
            {
                Text = "Ready to install. Setup preserves any existing config.json.",
                ForeColor = TextSecondary,
                Location = new Point(22, y),
                Size = new Size(516, 20),
            };
            Controls.Add(_stepLbl);
            y += 24;

            _progress = new ProgressBar
            {
                Location = new Point(22, y),
                Size = new Size(516, 18),
                Style = ProgressBarStyle.Continuous,
                Minimum = 0,
                Maximum = 100,
            };
            Controls.Add(_progress);
            y += 26;

            _logBox = new TextBox
            {
                Location = new Point(22, y),
                Size = new Size(516, 86),
                Multiline = true,
                ReadOnly = true,
                ScrollBars = ScrollBars.Vertical,
                BackColor = BgInput,
                ForeColor = TextSecondary,
                BorderStyle = BorderStyle.FixedSingle,
                Font = new Font("Consolas", 8.5f),
            };
            Controls.Add(_logBox);

            // Footer buttons (clear spacing below log box + bottom margin)
            _cancelBtn = MakeButton("Cancel", new Point(22, 460), new Size(96, 36), BgCard, TextPrimary);
            _cancelBtn.Click += (s, e) => OnCancelClick();
            Controls.Add(_cancelBtn);

            _installBtn = MakeButton("Install", new Point(418, 460), new Size(120, 36), Accent, Color.White);
            _installBtn.Font = new Font("Segoe UI Semibold", 10f);
            _installBtn.Click += async (s, e) => await OnInstallClick();
            Controls.Add(_installBtn);

            Load += async (s, e) =>
            {
                Native.ApplyDarkTitleBar(Handle);
                await DetectPythonAsync();
            };

            FormClosing += (s, e) =>
            {
                if (_installing && !_finished)
                {
                    if (MessageBox.Show("Installation is in progress. Cancel setup?", Program.AppName, MessageBoxButtons.YesNo, MessageBoxIcon.Warning) != DialogResult.Yes)
                    {
                        e.Cancel = true;
                        return;
                    }
                    if (_cts != null) _cts.Cancel();
                }
            };
        }

        private static Button MakeButton(string text, Point loc, Size size, Color bg, Color fg)
        {
            var btn = new Button
            {
                Text = text,
                Location = loc,
                Size = size,
                BackColor = bg,
                ForeColor = fg,
                FlatStyle = FlatStyle.Flat,
                Cursor = Cursors.Hand,
            };
            btn.FlatAppearance.BorderColor = BorderCol;
            btn.FlatAppearance.BorderSize = 1;
            return btn;
        }

        private void BrowseFolder()
        {
            using (var dlg = new FolderBrowserDialog())
            {
                dlg.Description = "Choose install folder for Rambler Dictate";
                dlg.SelectedPath = _dirBox.Text;
                if (dlg.ShowDialog(this) == DialogResult.OK && !string.IsNullOrWhiteSpace(dlg.SelectedPath))
                {
                    _dirBox.Text = dlg.SelectedPath;
                }
            }
        }

        private void Log(string line)
        {
            if (IsDisposed) return;
            if (InvokeRequired)
            {
                BeginInvoke(new Action<string>(Log), line);
                return;
            }
            _logBox.AppendText(line + Environment.NewLine);
        }

        private void SetStep(string text, int pct, Color? color = null)
        {
            if (IsDisposed) return;
            if (InvokeRequired)
            {
                BeginInvoke(new Action<string, int, Color?>(SetStep), text, pct, color);
                return;
            }
            _stepLbl.Text = text;
            _stepLbl.ForeColor = color ?? TextSecondary;
            if (pct >= 0 && pct <= 100) _progress.Value = pct;
        }

        private async Task DetectPythonAsync()
        {
            _detectedPython = await Task.Run(() => FindValidPython());
            if (_detectedPython != null && _detectedPython.IsValid)
            {
                _pythonStatusLbl.Text = "✓  Python " + _detectedPython.Version + " (" + _detectedPython.Arch + ") detected";
                _pythonStatusLbl.ForeColor = SuccessCol;
                Log("Detected Windows " + Program.ArchLabel + "; found Python " + _detectedPython.Version + " (" + _detectedPython.Arch + ") at " + _detectedPython.ExePath);
            }
            else
            {
                _pythonStatusLbl.Text = "•  Python 3.11+ not found — will auto-install Python 3.12 (" + Program.ArchLabel + ")";
                _pythonStatusLbl.ForeColor = WarnCol;
                Log("Detected Windows " + Program.ArchLabel + "; Python 3.11+ not found. Will auto-install Python 3.12.10 (" + Program.ArchLabel + ").");
            }
        }

        private static PythonCandidate ProbePythonExe(string exePath, string extraArg = "")
        {
            try
            {
                if (string.IsNullOrWhiteSpace(exePath)) return null;
                string lower = exePath.ToLowerInvariant();
                if (lower.Contains("\\windowsapps\\")) return null;
                if (!File.Exists(exePath) && !exePath.Equals("py", StringComparison.OrdinalIgnoreCase) && !exePath.Equals("py.exe", StringComparison.OrdinalIgnoreCase))
                {
                    return null;
                }

                string code = "import platform, sys, tkinter, venv; print(sys.executable); print('.'.join(map(str, sys.version_info[:3]))); print(platform.machine())";
                string args = string.IsNullOrEmpty(extraArg)
                    ? "-c \"" + code + "\""
                    : extraArg + " -c \"" + code + "\"";

                var psi = new ProcessStartInfo
                {
                    FileName = exePath,
                    Arguments = args,
                    UseShellExecute = false,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true,
                    CreateNoWindow = true,
                };
                using (var p = Process.Start(psi))
                {
                    if (p == null) return null;
                    string stdout = p.StandardOutput.ReadToEnd();
                    if (!p.WaitForExit(5000) || p.ExitCode != 0) return null;

                    string[] lines = stdout.Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries);
                    if (lines.Length < 3) return null;

                    string resolvedExe = lines[0].Trim();
                    string ver = lines[1].Trim();
                    string rawArch = lines[2].Trim().ToUpperInvariant();
                    string normArch = rawArch.Contains("ARM64") ? "ARM64" : (rawArch.Contains("AMD64") || rawArch.Contains("X86_64") ? "x64" : rawArch);
                    if (resolvedExe.ToLowerInvariant().Contains("\\windowsapps\\")) return null;

                    Version parsed;
                    if (!Version.TryParse(ver, out parsed)) return null;
                    if (parsed.Major < 3 || (parsed.Major == 3 && parsed.Minor < 11)) return null;

                    return new PythonCandidate { ExePath = resolvedExe, Version = ver, Arch = normArch, IsValid = true };
                }
            }
            catch
            {
                return null;
            }
        }

        private static PythonCandidate FindValidPython()
        {
            bool wantArm64 = Program.IsArm64;
            var checkedPaths = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            PythonCandidate fallback = null;

            // 1. Try Windows Python Launcher (py.exe) — prefer native architecture first
            string[] pyFlags = wantArm64
                ? new[] { "-3.12-arm64", "-3.13-arm64", "-3.11-arm64", "-3-arm64", "-3.12", "-3.13", "-3.11", "-3" }
                : new[] { "-3.12-64", "-3.13-64", "-3.11-64", "-3.12", "-3.13", "-3.11", "-3" };

            foreach (string verFlag in pyFlags)
            {
                var cand = ProbePythonExe("py.exe", verFlag);
                if (cand != null)
                {
                    if ((wantArm64 && cand.Arch == "ARM64") || (!wantArm64 && cand.Arch == "x64"))
                        return cand;
                    if (fallback == null) fallback = cand;
                }
            }

            // 2. Standard install paths (User LocalAppData & Program Files — including -arm64 folders!)
            string localPy = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "Python");
            string progPy = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Python");
            var candidates = new List<string>();
            string[] folderNames = wantArm64
                ? new[] { "Python312-arm64", "Python313-arm64", "Python311-arm64", "Python314-arm64", "Python312", "Python313", "Python311", "Python314" }
                : new[] { "Python312", "Python313", "Python311", "Python314" };

            foreach (string folder in folderNames)
            {
                candidates.Add(Path.Combine(localPy, folder, "python.exe"));
                candidates.Add(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), folder, "python.exe"));
                candidates.Add(Path.Combine(progPy, folder, "python.exe"));
            }

            // 3. Registry PythonCore paths (captures both 3.12 and 3.12-arm64)
            foreach (var root in new[] { Registry.CurrentUser, Registry.LocalMachine })
            {
                try
                {
                    using (var baseKey = root.OpenSubKey(@"Software\Python\PythonCore"))
                    {
                        if (baseKey == null) continue;
                        foreach (string sub in baseKey.GetSubKeyNames())
                        {
                            using (var ip = baseKey.OpenSubKey(sub + @"\InstallPath"))
                            {
                                string path = ip != null ? (ip.GetValue("") as string) : null;
                                if (!string.IsNullOrWhiteSpace(path))
                                    candidates.Add(Path.Combine(path, "python.exe"));
                            }
                        }
                    }
                }
                catch { }
            }

            // 4. PATH entries (skipping WindowsApps)
            string pathEnv = Environment.GetEnvironmentVariable("PATH") ?? "";
            foreach (string dir in pathEnv.Split(new[] { ';' }, StringSplitOptions.RemoveEmptyEntries))
            {
                if (dir.ToLowerInvariant().Contains("\\windowsapps")) continue;
                candidates.Add(Path.Combine(dir.Trim(), "python.exe"));
            }

            foreach (string c in candidates)
            {
                if (!checkedPaths.Add(c)) continue;
                var probed = ProbePythonExe(c);
                if (probed != null)
                {
                    if ((wantArm64 && probed.Arch == "ARM64") || (!wantArm64 && probed.Arch == "x64"))
                        return probed;
                    if (fallback == null) fallback = probed;
                }
            }
            return fallback;
        }

        private void OnCancelClick()
        {
            if (_finished)
            {
                Close();
                return;
            }
            if (_installing)
            {
                if (_cts != null) _cts.Cancel();
                _cancelBtn.Enabled = false;
                return;
            }
            Close();
        }

        private async Task OnInstallClick()
        {
            if (_finished)
            {
                if (_chkLaunch.Checked) LaunchInstalledApp(_dirBox.Text.Trim());
                Close();
                return;
            }
            if (_installing) return;

            string installDir = _dirBox.Text.Trim();
            if (string.IsNullOrWhiteSpace(installDir))
            {
                MessageBox.Show("Please choose an install directory.", Program.AppName, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }

            _installing = true;
            _installBtn.Enabled = false;
            _browseBtn.Enabled = false;
            _dirBox.Enabled = false;
            _chkStartMenu.Enabled = false;
            _chkStartup.Enabled = false;
            _chkLaunch.Enabled = false;
            _cts = new CancellationTokenSource();

            try
            {
                await RunInstallAsync(installDir, _cts.Token);
                _finished = true;
                _installing = false;
                SetStep("Installation complete!", 100, SuccessCol);
                _installBtn.Text = _chkLaunch.Checked ? "Finish & Launch" : "Finish";
                _installBtn.Enabled = true;
                _cancelBtn.Visible = false;
            }
            catch (OperationCanceledException)
            {
                _installing = false;
                SetStep("Installation cancelled.", 0, WarnCol);
                _installBtn.Enabled = true;
                _browseBtn.Enabled = true;
                _dirBox.Enabled = true;
                _chkStartMenu.Enabled = true;
                _chkStartup.Enabled = true;
                _chkLaunch.Enabled = true;
                _cancelBtn.Enabled = true;
            }
            catch (Exception ex)
            {
                _installing = false;
                Log("ERROR: " + ex.Message);
                SetStep("Setup failed — see log below.", 0, WarnCol);
                _installBtn.Enabled = true;
                _browseBtn.Enabled = true;
                _dirBox.Enabled = true;
                _chkStartMenu.Enabled = true;
                _chkStartup.Enabled = true;
                _chkLaunch.Enabled = true;
                _cancelBtn.Enabled = true;
                MessageBox.Show(ex.Message, Program.AppName + " Setup Error", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }

        private async Task RunInstallAsync(string installDir, CancellationToken ct)
        {
            // 1. Stop any running instance targeting this folder
            SetStep("Preparing destination folder...", 5);
            await Task.Run(() =>
            {
                Directory.CreateDirectory(installDir);
                StopExistingApp(installDir);
            }, ct);

            // 2. Extract embedded payload files cleanly (preserving existing config.json & history.log)
            SetStep("Extracting Rambler Dictate files...", 15);
            await Task.Run(() => ExtractEmbeddedPayload(installDir), ct);
            Log("Extracted app files to " + installDir);

            // 3. Ensure Python 3.11+ is available (auto-install Python 3.12.10 if missing)
            if (_detectedPython == null || !_detectedPython.IsValid)
            {
                _detectedPython = await EnsurePythonInstalledAsync(ct);
            }
            Log("Using Python " + _detectedPython.Version + " (" + _detectedPython.ExePath + ")");

            // 4. Create .venv if missing
            string venvDir = Path.Combine(installDir, ".venv");
            string venvPy = Path.Combine(venvDir, "Scripts", "python.exe");
            string venvPip = Path.Combine(venvDir, "Scripts", "pip.exe");
            if (!File.Exists(venvPy) || !File.Exists(venvPip))
            {
                SetStep("Creating isolated Python environment (.venv)...", 48);
                Log("Creating virtual environment...");
                int rc = await RunProcessLoggedAsync(_detectedPython.ExePath, "-m venv \"" + venvDir + "\"", installDir, ct);
                if (rc != 0 || !File.Exists(venvPy))
                {
                    throw new Exception("Failed to create Python virtual environment (exit " + rc + ").");
                }
            }
            else
            {
                Log("Reusing existing .venv.");
            }

            // 5. Install Python dependencies
            SetStep("Installing dependencies (customtkinter, numpy, pillow, pynput, sounddevice)...", 62);
            Log("Installing Python dependencies via pip...");
            string reqPath = Path.Combine(installDir, "requirements.txt");
            int pipRc = await RunProcessLoggedAsync(
                venvPy,
                "-m pip install --upgrade --disable-pip-version-check -r \"" + reqPath + "\"",
                installDir,
                ct
            );
            if (pipRc != 0)
            {
                throw new Exception("pip failed to install dependencies (exit " + pipRc + "). Check your internet connection and retry.");
            }

            // Verify actual .venv Python architecture
            var venvInfo = await Task.Run(() => ProbePythonExe(venvPy), ct);
            if (venvInfo != null)
            {
                Log("Verified runtime: Python " + venvInfo.Version + " (" + venvInfo.Arch + ")");
            }

            // 6. Shortcuts & Windows Add/Remove Programs registration
            SetStep("Creating shortcuts and registering uninstaller...", 92);
            await Task.Run(() =>
            {
                string vbs = Path.Combine(installDir, "RamblerDictate.vbs");
                string ico = Path.Combine(installDir, "rambler.ico");

                if (_chkStartMenu.Checked)
                {
                    string sm = Environment.GetFolderPath(Environment.SpecialFolder.Programs);
                    CreateShortcut(Path.Combine(sm, "Rambler Dictate.lnk"), vbs, installDir, ico, "Rambler Dictate - Voice Dictation & Quick Write");
                    Log("Created Start Menu shortcut.");
                }
                if (_chkStartup.Checked)
                {
                    string st = Environment.GetFolderPath(Environment.SpecialFolder.Startup);
                    CreateShortcut(Path.Combine(st, "Rambler Dictate.lnk"), vbs, installDir, ico, "Rambler Dictate - Voice Dictation & Quick Write");
                    Log("Enabled Launch on Windows Startup.");
                }

                // Copy self as Uninstall.exe & write Uninstall registry key
                string uninstExe = Path.Combine(installDir, "Uninstall.exe");
                try
                {
                    string selfExe = Application.ExecutablePath;
                    if (!selfExe.Equals(uninstExe, StringComparison.OrdinalIgnoreCase))
                        File.Copy(selfExe, uninstExe, true);
                }
                catch { }

                using (var k = Registry.CurrentUser.CreateSubKey(Program.UninstallKey))
                {
                    if (k != null)
                    {
                        k.SetValue("DisplayName", Program.AppName);
                        k.SetValue("DisplayVersion", Program.AppVersion);
                        k.SetValue("Publisher", "Basym Bhamani");
                        k.SetValue("InstallLocation", installDir);
                        k.SetValue("DisplayIcon", ico);
                        k.SetValue("UninstallString", "\"" + uninstExe + "\" /uninstall");
                        k.SetValue("NoModify", 1, RegistryValueKind.DWord);
                        k.SetValue("NoRepair", 1, RegistryValueKind.DWord);
                    }
                }
            }, ct);
        }

        private async Task<PythonCandidate> EnsurePythonInstalledAsync(CancellationToken ct)
        {
            string archLabel = Program.ArchLabel;
            string pyUrl = Program.PythonInstallerUrl;
            SetStep("Downloading Python 3.12.10 (" + archLabel + ") from python.org...", 22);
            Log("Downloading " + pyUrl);
            string tempPyExe = Path.Combine(Path.GetTempPath(), "python-3.12.10-" + archLabel.ToLowerInvariant() + "-rambler.exe");
            bool downloaded = false;

            try
            {
                using (var wc = new WebClient())
                using (ct.Register(() => wc.CancelAsync()))
                {
                    int lastLoggedPct = -1;
                    wc.DownloadProgressChanged += (s, e) =>
                    {
                        int pct = 22 + (e.ProgressPercentage * 15 / 100);
                        double mb = e.BytesReceived / (1024.0 * 1024.0);
                        double tot = e.TotalBytesToReceive > 0 ? e.TotalBytesToReceive / (1024.0 * 1024.0) : 25.5;
                        SetStep(string.Format("Downloading Python 3.12.10 {0} ({1:F1} / {2:F1} MB)...", archLabel, mb, tot), pct);
                        if (e.ProgressPercentage / 25 != lastLoggedPct)
                        {
                            lastLoggedPct = e.ProgressPercentage / 25;
                            Log(string.Format("Python download: {0}%", e.ProgressPercentage));
                        }
                    };
                    await wc.DownloadFileTaskAsync(new Uri(pyUrl), tempPyExe);
                    downloaded = File.Exists(tempPyExe) && new FileInfo(tempPyExe).Length > 10 * 1024 * 1024;
                }
            }
            catch (Exception ex)
            {
                Log("Direct python.org download failed (" + ex.Message + "), trying winget fallback...");
            }

            if (downloaded)
            {
                SetStep("Installing Python 3.12.10 (" + archLabel + ") silently...", 39);
                Log("Running Python 3.12.10 (" + archLabel + ") silent installer...");
                int rc = await RunProcessLoggedAsync(
                    tempPyExe,
                    "/quiet InstallAllUsers=0 PrependPath=1 Include_test=0 Include_tcltk=1",
                    Path.GetTempPath(),
                    ct
                );
                try { File.Delete(tempPyExe); } catch { }
                if (rc != 0)
                {
                    Log("python.org installer returned exit " + rc + "; trying winget fallback...");
                    downloaded = false;
                }
            }

            if (!downloaded)
            {
                string wingetArch = Program.IsArm64 ? "arm64" : "x64";
                SetStep("Installing Python 3.12 (" + wingetArch + ") via winget...", 39);
                int wrc = await RunProcessLoggedAsync(
                    "winget.exe",
                    "install -e --id Python.Python.3.12 --architecture " + wingetArch + " --scope user --silent --accept-package-agreements --accept-source-agreements",
                    Path.GetTempPath(),
                    ct
                );
                Log("winget exit code: " + wrc);
            }

            // Re-scan after install
            var py = await Task.Run(() => FindValidPython(), ct);
            if (py == null || !py.IsValid)
            {
                throw new Exception("Could not locate Python 3.11+ after installation. Please install Python 3.12 manually from python.org and re-run Setup.");
            }
            return py;
        }

        private async Task<int> RunProcessLoggedAsync(string fileName, string args, string cwd, CancellationToken ct)
        {
            return await Task.Run(() =>
            {
                var psi = new ProcessStartInfo
                {
                    FileName = fileName,
                    Arguments = args,
                    WorkingDirectory = cwd,
                    UseShellExecute = false,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true,
                    CreateNoWindow = true,
                };
                using (var p = new Process { StartInfo = psi })
                {
                    p.OutputDataReceived += (s, e) => { if (!string.IsNullOrWhiteSpace(e.Data)) Log(e.Data); };
                    p.ErrorDataReceived += (s, e) => { if (!string.IsNullOrWhiteSpace(e.Data)) Log(e.Data); };
                    p.Start();
                    p.BeginOutputReadLine();
                    p.BeginErrorReadLine();
                    while (!p.WaitForExit(200))
                    {
                        if (ct.IsCancellationRequested)
                        {
                            try { p.Kill(); } catch { }
                            ct.ThrowIfCancellationRequested();
                        }
                    }
                    p.WaitForExit();
                    return p.ExitCode;
                }
            }, ct);
        }

        private static void ExtractEmbeddedPayload(string installDir)
        {
            var asm = Assembly.GetExecutingAssembly();
            using (Stream stream = asm.GetManifestResourceStream(Program.ResourceName))
            {
                if (stream == null)
                    throw new Exception("Embedded payload missing (" + Program.ResourceName + ").");
                using (var zip = new ZipArchive(stream, ZipArchiveMode.Read))
                {
                    foreach (var entry in zip.Entries)
                    {
                        if (string.IsNullOrEmpty(entry.Name)) continue;
                        string rel = entry.FullName.Replace('/', Path.DirectorySeparatorChar);
                        string dest = Path.GetFullPath(Path.Combine(installDir, rel));
                        if (!dest.StartsWith(Path.GetFullPath(installDir), StringComparison.OrdinalIgnoreCase))
                            continue;
                        Directory.CreateDirectory(Path.GetDirectoryName(dest));
                        entry.ExtractToFile(dest, true);
                    }
                }
            }
        }

        private static void StopExistingApp(string installDir)
        {
            try
            {
                string escaped = installDir.Replace("'", "''");
                string ps = "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*" + escaped + "*app.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }";
                var pStop = Process.Start(new ProcessStartInfo
                {
                    FileName = "powershell.exe",
                    Arguments = "-NoProfile -WindowStyle Hidden -Command \"" + ps + "\"",
                    UseShellExecute = false,
                    CreateNoWindow = true,
                });
                if (pStop != null) pStop.WaitForExit(3000);
            }
            catch { }
        }

        private static void CreateShortcut(string lnkPath, string targetPath, string workDir, string iconPath, string desc)
        {
            Type shellType = Type.GetTypeFromProgID("WScript.Shell");
            dynamic shell = Activator.CreateInstance(shellType);
            dynamic sc = shell.CreateShortcut(lnkPath);
            sc.TargetPath = targetPath;
            sc.WorkingDirectory = workDir;
            if (File.Exists(iconPath)) sc.IconLocation = iconPath + ",0";
            sc.Description = desc;
            sc.Save();
        }

        private static void LaunchInstalledApp(string installDir)
        {
            try
            {
                string vbs = Path.Combine(installDir, "RamblerDictate.vbs");
                if (File.Exists(vbs))
                {
                    Process.Start(new ProcessStartInfo
                    {
                        FileName = "wscript.exe",
                        Arguments = "\"" + vbs + "\"",
                        WorkingDirectory = installDir,
                        UseShellExecute = false,
                    });
                }
            }
            catch { }
        }
    }
}
