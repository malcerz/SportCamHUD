// SportCamHUD MSIX Desktop Bridge bootstrap launcher (P10.58A).
// Launches the bundled embedded Python runtime directly from the read-only MSIX
// package root without any SFX extraction, console window, or self-updater.

using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Windows.Forms;

namespace SportCamHUDMsixLauncher
{
    static class Program
    {
        static string QuoteArg(string arg)
        {
            if (string.IsNullOrEmpty(arg)) return "\"\"";
            if (arg.IndexOfAny(new[] { ' ', '\t', '\n', '\v', '"' }) < 0) return arg;
            var sb = new StringBuilder();
            sb.Append('"');
            int backslashes = 0;
            foreach (char c in arg)
            {
                if (c == '\\')
                {
                    backslashes++;
                }
                else if (c == '"')
                {
                    sb.Append('\\', backslashes * 2 + 1);
                    sb.Append('"');
                    backslashes = 0;
                }
                else
                {
                    if (backslashes > 0)
                    {
                        sb.Append('\\', backslashes);
                        backslashes = 0;
                    }
                    sb.Append(c);
                }
            }
            if (backslashes > 0) sb.Append('\\', backslashes * 2);
            sb.Append('"');
            return sb.ToString();
        }

        [STAThread]
        static int Main(string[] args)
        {
            string appRoot = AppDomain.CurrentDomain.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            string pythonExe = Path.Combine(appRoot, "python", "python.exe");
            string entryScript = Path.Combine(appRoot, "SportCamHUD.py");

            if (!File.Exists(pythonExe) || !File.Exists(entryScript))
            {
                MessageBox.Show(
                    "SportCamHUD package runtime is incomplete.\nMissing python\\python.exe or SportCamHUD.py in:\n" + appRoot,
                    "SportCamHUD",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return 2;
            }

            var argList = new StringBuilder();
            argList.Append("-s -E -B ");
            argList.Append(QuoteArg(entryScript));
            foreach (string a in args)
            {
                argList.Append(' ');
                argList.Append(QuoteArg(a));
            }

            var psi = new ProcessStartInfo
            {
                FileName = pythonExe,
                Arguments = argList.ToString(),
                WorkingDirectory = appRoot,
                UseShellExecute = false,
                CreateNoWindow = true,
            };
            psi.EnvironmentVariables["PYTHONDONTWRITEBYTECODE"] = "1";
            psi.EnvironmentVariables["SPORTCAMHUD_SFX_SILENT"] = "1";

            try
            {
                using (Process proc = Process.Start(psi))
                {
                    if (proc == null)
                    {
                        MessageBox.Show("Failed to start SportCamHUD runtime.", "SportCamHUD", MessageBoxButtons.OK, MessageBoxIcon.Error);
                        return 1;
                    }
                    proc.WaitForExit();
                    return proc.ExitCode;
                }
            }
            catch (Exception ex)
            {
                MessageBox.Show("Failed to launch SportCamHUD:\n" + ex.Message, "SportCamHUD", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
        }
    }
}
