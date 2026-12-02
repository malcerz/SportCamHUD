// SportCamHUD self-extracting launcher (P10.54A).
//
// Layout of the distributed EXE:
//   [this .NET Framework 4.x x64 stub][portable ZIP payload, byte-for-byte][trailer]
//   trailer = int64 LE payload length + 16-byte magic "SCHUD-SFX-PAYLD1"
// If the EXE is ever Authenticode-signed, the signature is appended after the trailer; the
// stub reads the PE security directory to find where the unsigned image ends.
//
// First start (or a new build): verifies the payload SHA-256, extracts it once into a persistent
// per-user application directory (%LOCALAPPDATA%\Programs\SportCamHUD), checks every extracted
// file against portable_manifest.json, then starts the bundled Python without a console window.
// Later starts only compare the installed build marker and launch directly.
//
// User data is never overwritten: def_layout.json (the user's layout) is kept when it already
// exists; presets the user changed are kept; AppData (queue, preferences, map/tile cache, logs)
// is outside the application directory and never touched. No network access.
//
// Must compile with the .NET Framework 4.x csc (C# 5): no string interpolation, no ?. operator.

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

[assembly: AssemblyTitle("SportCamHUD")]
[assembly: AssemblyDescription("SportCamHUD - action camera telemetry HUD (Windows x64)")]
[assembly: AssemblyCompany("SportCamHUD")]
[assembly: AssemblyProduct("SportCamHUD")]
[assembly: AssemblyCopyright("SportCamHUD project")]
[assembly: AssemblyVersion(BuildInfo.FileVersion)]
[assembly: AssemblyFileVersion(BuildInfo.FileVersion)]
[assembly: AssemblyInformationalVersion(BuildInfo.ProductVersion)]

namespace SportCamHUDLauncher
{
    sealed class ManifestEntry
    {
        public long Size;
        public string Sha256;
    }

    sealed class SubStream : Stream
    {
        readonly Stream _base;
        readonly long _offset;
        readonly long _length;
        long _pos;

        public SubStream(Stream baseStream, long offset, long length)
        {
            _base = baseStream; _offset = offset; _length = length; _pos = 0;
        }

        public override bool CanRead { get { return true; } }
        public override bool CanSeek { get { return true; } }
        public override bool CanWrite { get { return false; } }
        public override long Length { get { return _length; } }
        public override long Position
        {
            get { return _pos; }
            set { if (value < 0 || value > _length) throw new ArgumentOutOfRangeException("value"); _pos = value; }
        }
        public override void Flush() { }
        public override int Read(byte[] buffer, int offset, int count)
        {
            long remaining = _length - _pos;
            if (remaining <= 0) return 0;
            if (count > remaining) count = (int)remaining;
            _base.Position = _offset + _pos;
            int n = _base.Read(buffer, offset, count);
            _pos += n;
            return n;
        }
        public override long Seek(long offset, SeekOrigin origin)
        {
            long target = origin == SeekOrigin.Begin ? offset : origin == SeekOrigin.Current ? _pos + offset : _length + offset;
            Position = target;
            return _pos;
        }
        public override void SetLength(long value) { throw new NotSupportedException(); }
        public override void Write(byte[] buffer, int offset, int count) { throw new NotSupportedException(); }
    }

    sealed class InstallException : Exception
    {
        public InstallException(string message) : base(message) { }
    }

    static class Native
    {
        [StructLayout(LayoutKind.Sequential)]
        public struct SECURITY_ATTRIBUTES { public int nLength; public IntPtr lpSecurityDescriptor; public int bInheritHandle; }

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        public struct STARTUPINFO
        {
            public int cb; public string lpReserved; public string lpDesktop; public string lpTitle;
            public int dwX; public int dwY; public int dwXSize; public int dwYSize;
            public int dwXCountChars; public int dwYCountChars; public int dwFillAttribute; public int dwFlags;
            public short wShowWindow; public short cbReserved2; public IntPtr lpReserved2;
            public IntPtr hStdInput; public IntPtr hStdOutput; public IntPtr hStdError;
        }

        [StructLayout(LayoutKind.Sequential)]
        public struct PROCESS_INFORMATION { public IntPtr hProcess; public IntPtr hThread; public int dwProcessId; public int dwThreadId; }

        public const int STARTF_USESTDHANDLES = 0x00000100;
        public const int CREATE_NO_WINDOW = 0x08000000;
        public const uint GENERIC_READ = 0x80000000;
        public const uint GENERIC_WRITE = 0x40000000;
        public const uint FILE_SHARE_READ = 1, FILE_SHARE_WRITE = 2, FILE_SHARE_DELETE = 4;
        public const uint OPEN_EXISTING = 3;
        public const uint INFINITE = 0xFFFFFFFF;

        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        public static extern IntPtr CreateFileW(string name, uint access, uint share, ref SECURITY_ATTRIBUTES sa, uint disposition, uint flags, IntPtr template);

        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        public static extern bool CreateProcessW(string app, StringBuilder cmdLine, IntPtr pa, IntPtr ta, bool inherit, int flags, IntPtr env, string cwd, ref STARTUPINFO si, out PROCESS_INFORMATION pi);

        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern uint WaitForSingleObject(IntPtr handle, uint ms);

        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern bool GetExitCodeProcess(IntPtr handle, out uint code);

        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern bool CloseHandle(IntPtr handle);
    }

    static class Program
    {
        static readonly byte[] Magic = Encoding.ASCII.GetBytes("SCHUD-SFX-PAYLD1");
        const string ZipRoot = "SportCamHUD/";
        const string MarkerName = ".sfx_install.json";
        const string FilesRecordName = ".sfx_install_files.json";
        const string TmpSuffix = ".sfxtmp";
        static readonly string[] AlwaysKeepIfPresent = { "def_layout.json" };

        static string _logPath;
        static bool _quiet;
        static bool _polish;

        static bool UsePolish()
        {
            try
            {
                string roaming = Environment.GetEnvironmentVariable("APPDATA");
                if (string.IsNullOrEmpty(roaming)) roaming = Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData);
                string path = Path.Combine(roaming, "SportCamHUD", "app_preferences.json");
                if (File.Exists(path))
                {
                    var prefs = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(File.ReadAllText(path));
                    object saved;
                    if (prefs != null && prefs.TryGetValue("ui_language", out saved) && saved is string)
                    {
                        string value = ((string)saved).Trim().ToLowerInvariant();
                        if (value == "polski" || value == "pl") return true;
                        if (value == "english" || value == "en") return false;
                    }
                }
            }
            catch { /* Invalid or unreadable preferences use the Windows UI language. */ }
            return CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "pl";
        }

        internal static string Text(string polish, string english, params object[] args)
        {
            return string.Format(CultureInfo.InvariantCulture, _polish ? polish : english, args);
        }

        [STAThread]
        static int Main(string[] argv)
        {
            // Must run before any System.IO path API: modern path handling (no MAX_PATH block, \\?\ paths).
            AppContext.SetSwitch("Switch.System.IO.UseLegacyPathHandling", false);
            AppContext.SetSwitch("Switch.System.IO.BlockLongPaths", false);
            _polish = UsePolish();
            bool extractOnly = false, reinstall = false;
            string verifyReport = null;
            bool verify = false;
            var forward = new List<string>();
            foreach (string a in argv)
            {
                if (a == "--sfx-extract-only") extractOnly = true;
                else if (a == "--sfx-reinstall") reinstall = true;
                else if (a == "--sfx-quiet") _quiet = true;
                else if (a == "--sfx-verify") verify = true;
                else if (a.StartsWith("--sfx-verify=", StringComparison.Ordinal)) { verify = true; verifyReport = a.Substring("--sfx-verify=".Length); }
                else forward.Add(a);
            }

            string localAppData = Environment.GetEnvironmentVariable("LOCALAPPDATA");
            if (string.IsNullOrEmpty(localAppData)) localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            string installDir = Environment.GetEnvironmentVariable("SPORTCAMHUD_INSTALL_DIR");
            if (string.IsNullOrEmpty(installDir)) installDir = Path.Combine(localAppData, "Programs", "SportCamHUD");
            installDir = Path.GetFullPath(installDir);
            string logDir = Path.Combine(localAppData, "SportCamHUD", "logs");
            try { Directory.CreateDirectory(logDir); _logPath = Path.Combine(logDir, "sfx_launcher.log"); RotateIfLarge(_logPath, 1024 * 1024); }
            catch { _logPath = null; }

            Log("start build=" + BuildInfo.BuildId + " exe=" + Application.ExecutablePath + " install=" + installDir +
                " args=" + string.Join(" ", argv));

            try
            {
                using (var mutex = new Mutex(false, "Local\\SportCamHUD.SFX.Install"))
                {
                    bool owned = false;
                    try { owned = mutex.WaitOne(TimeSpan.FromMinutes(15)); }
                    catch (AbandonedMutexException) { owned = true; }
                    if (!owned) throw new InstallException(Text("Inna instancja SportCamHUD nadal przygotowuje pliki aplikacji.",
                        "Another SportCamHUD instance is still preparing the application files."));
                    try
                    {
                        if (reinstall || !IsInstalled(installDir))
                            RunInstall(installDir);
                        else
                            Log("installed build matches (" + BuildInfo.BuildId + "); extraction skipped");
                    }
                    finally { mutex.ReleaseMutex(); }
                }

                if (verify)
                {
                    int vrc = VerifyInstalled(installDir, verifyReport);
                    Log("verify rc=" + vrc);
                    return vrc;
                }
                if (extractOnly) { Log("extract-only: done"); return 0; }
                return LaunchApp(installDir, forward);
            }
            catch (Exception ex)
            {
                Log("ERROR " + ex);
                ShowError(ex is InstallException ? ex.Message :
                    Text("Nie można przygotować lub uruchomić SportCamHUD.\n\n{0}",
                         "Could not prepare or start SportCamHUD.\n\n{0}", ex.Message));
                return 2;
            }
        }

        // ---------------------------------------------------------------- install state

        static bool IsInstalled(string installDir)
        {
            string marker = Path.Combine(installDir, MarkerName);
            if (!File.Exists(marker)) return false;
            try
            {
                var data = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(File.ReadAllText(marker, Encoding.UTF8));
                object id;
                if (!data.TryGetValue("build_id", out id) || (id as string) != BuildInfo.BuildId) return false;
            }
            catch { return false; }
            string[] required = { "SportCamHUD.py", "portable_manifest.json", Path.Combine("python", "python.exe"), "src" };
            foreach (string r in required)
            {
                string p = Path.Combine(installDir, r);
                if (!File.Exists(p) && !Directory.Exists(p)) { Log("installed build incomplete: missing " + r); return false; }
            }
            return true;
        }

        static void RunInstall(string installDir)
        {
            if (_quiet) { Install(installDir, null); return; }
            Exception failure = null;
            using (var form = new ProgressForm())
            {
                form.Shown += delegate
                {
                    var t = new Thread(delegate ()
                    {
                        try { Install(installDir, form.Report); }
                        catch (Exception ex) { failure = ex; }
                        try { form.BeginInvoke((MethodInvoker)delegate { form.Done = true; form.Close(); }); } catch { }
                    });
                    t.IsBackground = true;
                    t.Start();
                };
                Application.Run(form);
            }
            if (failure != null) throw failure;
        }

        static void Install(string installDir, Action<string, int> report)
        {
            var sw = Stopwatch.StartNew();
            string exePath = Application.ExecutablePath;
            Log("install begin -> " + installDir);
            Report(report, Text("Sprawdzanie integralności pakietu…", "Verifying the application package…"), 0);

            using (var fs = new FileStream(exePath, FileMode.Open, FileAccess.Read, FileShare.Read, 1 << 20))
            {
                long payloadOffset, payloadLength;
                LocatePayload(fs, out payloadOffset, out payloadLength);
                Log("payload offset=" + payloadOffset + " length=" + payloadLength);

                // 1. Payload SHA-256 (catches a truncated or corrupted download before anything is written).
                string payloadSha = HashStream(new SubStream(fs, payloadOffset, payloadLength), payloadLength, delegate (int pct)
                {
                    Report(report, Text("Sprawdzanie integralności pakietu…", "Verifying the application package…"), pct * 15 / 100);
                });
                if (!string.Equals(payloadSha, BuildInfo.PayloadSha256, StringComparison.OrdinalIgnoreCase))
                    throw new InstallException(Text(
                        "Plik SportCamHUD EXE jest uszkodzony lub niekompletny (SHA-256 pakietu: {0}, oczekiwano {1}). Pobierz go ponownie.",
                        "The SportCamHUD EXE is corrupt or incomplete (package SHA-256: {0}, expected {1}). Download it again.",
                        payloadSha, BuildInfo.PayloadSha256));
                Log("payload sha256 OK " + payloadSha);

                using (var zip = new ZipArchive(new SubStream(fs, payloadOffset, payloadLength), ZipArchiveMode.Read, false, Encoding.UTF8))
                {
                    ZipArchiveEntry manifestEntry = zip.GetEntry(ZipRoot + "portable_manifest.json");
                    if (manifestEntry == null) throw new InstallException(Text("Pakiet nie zawiera portable_manifest.json.",
                        "The package is missing portable_manifest.json."));
                    string manifestText;
                    using (var r = new StreamReader(manifestEntry.Open(), Encoding.UTF8)) manifestText = r.ReadToEnd();
                    Dictionary<string, ManifestEntry> newManifest = ParseManifest(manifestText);

                    // SHA-256 of every file as shipped by the previously installed build (written by this launcher).
                    Dictionary<string, string> oldShipped = LoadFilesRecord(installDir);
                    var newShipped = new Dictionary<string, string>(StringComparer.Ordinal);

                    long totalBytes = 0;
                    foreach (var e in newManifest.Values) totalBytes += e.Size;
                    Directory.CreateDirectory(installDir);
                    CheckFreeSpace(installDir, totalBytes);

                    // Invalidate the marker first: an interrupted install must never look complete.
                    string marker = Path.Combine(installDir, MarkerName);
                    if (File.Exists(marker)) File.Delete(marker);

                    string rootFull = installDir.TrimEnd('\\') + "\\";
                    var kept = new List<string>();
                    long doneBytes = 0;
                    int fileCount = 0;
                    var buffer = new byte[1 << 20];
                    foreach (ZipArchiveEntry entry in zip.Entries)
                    {
                        string name = entry.FullName.Replace('\\', '/');
                        if (name.EndsWith("/")) continue;
                        if (!name.StartsWith(ZipRoot, StringComparison.Ordinal)) throw new InstallException(Text(
                            "Nieoczekiwany wpis w pakiecie: {0}", "Unexpected package entry: {0}", name));
                        string rel = name.Substring(ZipRoot.Length);
                        string target = Path.GetFullPath(Path.Combine(installDir, rel.Replace('/', '\\')));
                        if (!target.StartsWith(rootFull, StringComparison.OrdinalIgnoreCase)) throw new InstallException(Text(
                            "Niedozwolona ścieżka w pakiecie: {0}", "Disallowed package path: {0}", name));

                        ManifestEntry expected;
                        bool inManifest = newManifest.TryGetValue(rel, out expected);
                        if (!inManifest && rel != "portable_manifest.json")
                            throw new InstallException(Text("Plik spoza manifestu w pakiecie: {0}", "Package file missing from the manifest: {0}", rel));

                        string lt = LP(target);
                        if (File.Exists(lt) && (IsAlwaysKept(rel) || rel.StartsWith("presets/", StringComparison.OrdinalIgnoreCase)))
                        {
                            string shippedSha = HashEntry(entry, expected, rel);
                            string currentSha = HashFile(lt);
                            newShipped[rel] = shippedSha;
                            if (string.Equals(currentSha, shippedSha, StringComparison.OrdinalIgnoreCase))
                            {
                                doneBytes += entry.Length;
                                continue;  // already the shipped content
                            }
                            string prevSha;
                            bool unmodifiedOld = !IsAlwaysKept(rel) && oldShipped != null && oldShipped.TryGetValue(rel, out prevSha) &&
                                                 string.Equals(currentSha, prevSha, StringComparison.OrdinalIgnoreCase);
                            if (!unmodifiedOld)
                            {
                                kept.Add(rel);
                                Log("kept user file: " + rel);
                                doneBytes += entry.Length;
                                continue;
                            }
                        }

                        Directory.CreateDirectory(LP(Path.GetDirectoryName(target)));
                        string tmp = LP(target + TmpSuffix);
                        string sha;
                        long written = 0;
                        using (var sha256 = SHA256.Create())
                        using (Stream src = entry.Open())
                        using (var dst = new FileStream(tmp, FileMode.Create, FileAccess.Write, FileShare.None, 1 << 20))
                        {
                            int n;
                            while ((n = src.Read(buffer, 0, buffer.Length)) > 0)
                            {
                                sha256.TransformBlock(buffer, 0, n, null, 0);
                                dst.Write(buffer, 0, n);
                                written += n;
                            }
                            sha256.TransformFinalBlock(buffer, 0, 0);
                            sha = Hex(sha256.Hash);
                        }
                        if (written != entry.Length ||
                            (inManifest && (written != expected.Size ||
                                            (expected.Sha256 != null && !string.Equals(sha, expected.Sha256, StringComparison.OrdinalIgnoreCase)))))
                        {
                            File.Delete(tmp);
                            throw new InstallException(Text("Plik niezgodny z manifestem: {0} (rozmiar: {1}, SHA-256: {2})",
                                "File does not match the manifest: {0} (size: {1}, SHA-256: {2})", rel, written, sha));
                        }
                        newShipped[rel] = sha;
                        try
                        {
                            if (File.Exists(lt))
                            {
                                File.SetAttributes(lt, FileAttributes.Normal);
                                File.Delete(lt);
                            }
                            File.Move(tmp, lt);
                        }
                        catch (Exception ex)
                        {
                            try { File.Delete(tmp); } catch { }
                            if (ex is IOException || ex is UnauthorizedAccessException)
                                throw new InstallException(Text(
                                    "Nie można zastąpić pliku {0}. Zamknij działający SportCamHUD i uruchom ponownie.\n\n{1}",
                                    "Could not replace {0}. Close SportCamHUD and run the launcher again.\n\n{1}", rel, ex.Message));
                            throw;
                        }
                        try { File.SetLastWriteTime(lt, entry.LastWriteTime.DateTime); } catch { }
                        doneBytes += written;
                        fileCount++;
                        if ((fileCount & 31) == 0 && totalBytes > 0)
                            Report(report, Text("Rozpakowywanie aplikacji (pierwsze uruchomienie)…",
                                "Extracting the application (first run)…"), 15 + (int)(doneBytes * 85 / Math.Max(1, totalBytes)));
                    }

                    // Remove files that belonged to the previous build only (never user-modified ones).
                    int removed = 0;
                    if (oldShipped != null)
                    {
                        foreach (var kv in oldShipped)
                        {
                            if (newShipped.ContainsKey(kv.Key) || IsAlwaysKept(kv.Key)) continue;
                            string p = LP(Path.Combine(installDir, kv.Key.Replace('/', '\\')));
                            if (!File.Exists(p)) continue;
                            if (!string.Equals(HashFile(p), kv.Value, StringComparison.OrdinalIgnoreCase)) { Log("stale file kept (modified): " + kv.Key); continue; }
                            File.Delete(p);
                            removed++;
                        }
                    }

                    var record = new Dictionary<string, object>();
                    record["build_id"] = BuildInfo.BuildId;
                    record["files"] = newShipped;
                    var recSer = new JavaScriptSerializer();
                    recSer.MaxJsonLength = int.MaxValue;
                    File.WriteAllText(Path.Combine(installDir, FilesRecordName), recSer.Serialize(record), new UTF8Encoding(false));

                    var markerData = new Dictionary<string, object>();
                    markerData["build_id"] = BuildInfo.BuildId;
                    markerData["app_version"] = BuildInfo.AppVersion;
                    markerData["source_commit"] = BuildInfo.SourceCommit;
                    markerData["payload_sha256"] = payloadSha;
                    markerData["installed_utc"] = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ");
                    markerData["files_written"] = fileCount;
                    markerData["files_kept_user"] = kept;
                    markerData["stale_files_removed"] = removed;
                    File.WriteAllText(marker, new JavaScriptSerializer().Serialize(markerData), new UTF8Encoding(false));
                    Log("install done files_written=" + fileCount + " kept=" + kept.Count + " stale_removed=" + removed +
                        " seconds=" + sw.Elapsed.TotalSeconds.ToString("F1", System.Globalization.CultureInfo.InvariantCulture));
                    Report(report, Text("Uruchamianie SportCamHUD…", "Starting SportCamHUD…"), 100);
                }
            }
        }

        static bool IsAlwaysKept(string rel)
        {
            foreach (string k in AlwaysKeepIfPresent) if (string.Equals(rel, k, StringComparison.OrdinalIgnoreCase)) return true;
            return false;
        }

        // Shipped content hash of a ZIP entry (small user-owned files only), checked against the manifest.
        static string HashEntry(ZipArchiveEntry entry, ManifestEntry expected, string rel)
        {
            string sha;
            using (Stream s = entry.Open())
            using (var h = SHA256.Create())
                sha = Hex(h.ComputeHash(s));
            if (expected != null && expected.Sha256 != null && !string.Equals(sha, expected.Sha256, StringComparison.OrdinalIgnoreCase))
                throw new InstallException(Text("Plik niezgodny z manifestem: {0}", "File does not match the manifest: {0}", rel));
            return sha;
        }

        static Dictionary<string, string> LoadFilesRecord(string installDir)
        {
            string p = Path.Combine(installDir, FilesRecordName);
            if (!File.Exists(p)) return null;
            try
            {
                var ser = new JavaScriptSerializer();
                ser.MaxJsonLength = int.MaxValue;
                var root = ser.Deserialize<Dictionary<string, object>>(File.ReadAllText(p, Encoding.UTF8));
                var files = (Dictionary<string, object>)root["files"];
                var result = new Dictionary<string, string>(StringComparer.Ordinal);
                foreach (var kv in files) result[kv.Key] = (string)kv.Value;
                return result;
            }
            catch (Exception ex) { Log("files record unreadable: " + ex.Message); return null; }
        }

        // Every manifest file must exist with the manifest size; its SHA-256 must equal the manifest
        // SHA-256 (binaries) or, where the manifest lists only a size, the hash recorded at extraction
        // (computed from the payload whose SHA-256 equals the published portable ZIP).
        static int VerifyInstalled(string installDir, string reportPath)
        {
            var manifest = ParseManifest(File.ReadAllText(Path.Combine(installDir, "portable_manifest.json"), Encoding.UTF8));
            Dictionary<string, string> record = LoadFilesRecord(installDir) ?? new Dictionary<string, string>();
            var missing = new List<string>();
            var mismatch = new List<string>();
            var userPreserved = new List<string>();
            int ok = 0, shaManifest = 0, shaRecord = 0, sizeOnly = 0;
            long bytes = 0;
            foreach (var kv in manifest)
            {
                string p = LP(Path.Combine(installDir, kv.Key.Replace('/', '\\')));
                if (!File.Exists(p)) { missing.Add(kv.Key); continue; }
                string expectedSha = kv.Value.Sha256;
                bool fromManifest = expectedSha != null;
                if (expectedSha == null) record.TryGetValue(kv.Key, out expectedSha);
                bool good = new FileInfo(p).Length == kv.Value.Size;
                if (good && expectedSha != null) good = string.Equals(HashFile(p), expectedSha, StringComparison.OrdinalIgnoreCase);
                if (good)
                {
                    ok++; bytes += kv.Value.Size;
                    if (fromManifest) shaManifest++; else if (expectedSha != null) shaRecord++; else sizeOnly++;
                }
                else if (IsAlwaysKept(kv.Key) || kv.Key.StartsWith("presets/", StringComparison.OrdinalIgnoreCase)) userPreserved.Add(kv.Key);
                else mismatch.Add(kv.Key);
            }
            var leftovers = new List<string>();
            foreach (string f in Directory.GetFiles(LP(installDir), "*" + TmpSuffix, SearchOption.AllDirectories)) leftovers.Add(f);
            int rc = (missing.Count == 0 && mismatch.Count == 0 && leftovers.Count == 0) ? 0 : 3;
            var result = new Dictionary<string, object>();
            result["build_id"] = BuildInfo.BuildId;
            result["install_dir"] = installDir;
            result["manifest_files"] = manifest.Count;
            result["verified_ok"] = ok;
            result["verified_bytes"] = bytes;
            result["sha256_vs_manifest"] = shaManifest;
            result["sha256_vs_extraction_record"] = shaRecord;
            result["size_only"] = sizeOnly;
            result["missing"] = missing;
            result["mismatch"] = mismatch;
            result["user_preserved"] = userPreserved;
            result["tmp_leftovers"] = leftovers;
            result["rc"] = rc;
            string json = new JavaScriptSerializer().Serialize(result);
            if (!string.IsNullOrEmpty(reportPath)) File.WriteAllText(reportPath, json, new UTF8Encoding(false));
            Log("verify: " + json.Substring(0, Math.Min(json.Length, 600)));
            return rc;
        }

        // ---------------------------------------------------------------- launch

        static int LaunchApp(string installDir, List<string> forward)
        {
            string python = Path.Combine(installDir, "python", "python.exe");
            string script = Path.Combine(installDir, "SportCamHUD.py");
            var cmd = new StringBuilder();
            cmd.Append(Quote(python)).Append(" -s -E ").Append(Quote(script));
            foreach (string a in forward) cmd.Append(' ').Append(Quote(a));

            // Give Python and native libraries valid streams without a console or a persistent log.
            Environment.SetEnvironmentVariable("SPORTCAMHUD_SFX_SILENT", "1");
            var sa = new Native.SECURITY_ATTRIBUTES();
            sa.nLength = Marshal.SizeOf(typeof(Native.SECURITY_ATTRIBUTES));
            sa.bInheritHandle = 1;
            IntPtr nul = Native.CreateFileW("NUL", Native.GENERIC_READ | Native.GENERIC_WRITE, Native.FILE_SHARE_READ | Native.FILE_SHARE_WRITE, ref sa, Native.OPEN_EXISTING, 0, IntPtr.Zero);
            if (nul == new IntPtr(-1))
                throw new InstallException(Text("Nie można przygotować strumieni aplikacji (błąd Windows {0}).",
                    "Could not prepare application streams (Windows error {0}).", Marshal.GetLastWin32Error()));

            var si = new Native.STARTUPINFO();
            si.cb = Marshal.SizeOf(typeof(Native.STARTUPINFO));
            si.dwFlags = Native.STARTF_USESTDHANDLES;
            si.hStdOutput = nul;
            si.hStdError = nul;
            si.hStdInput = nul;
            Native.PROCESS_INFORMATION pi;
            Log("launch: " + cmd);
            bool ok = Native.CreateProcessW(python, cmd, IntPtr.Zero, IntPtr.Zero, true, Native.CREATE_NO_WINDOW, IntPtr.Zero, installDir, ref si, out pi);
            int err = Marshal.GetLastWin32Error();
            Native.CloseHandle(nul);
            if (!ok) throw new InstallException(Text("Nie można uruchomić {0} (błąd Windows {1}).",
                "Could not start {0} (Windows error {1}).", python, err));
            Native.CloseHandle(pi.hThread);
            Log("app pid=" + pi.dwProcessId);
            Native.WaitForSingleObject(pi.hProcess, Native.INFINITE);
            uint code;
            Native.GetExitCodeProcess(pi.hProcess, out code);
            Native.CloseHandle(pi.hProcess);
            Log("app exit code=" + code + " (0x" + code.ToString("X8") + ")");

            bool testRun = false;
            foreach (string a in forward) if (a.StartsWith("--test", StringComparison.Ordinal) || a == "-test") testRun = true;
            if (code != 0 && !testRun)
                ShowError(Text("SportCamHUD zakończył działanie z kodem {0} (0x{0:X8}).",
                    "SportCamHUD exited with code {0} (0x{0:X8}).", code));
            return unchecked((int)code);
        }

        static string Quote(string arg)
        {
            if (arg.Length > 0 && arg.IndexOfAny(new[] { ' ', '\t', '\n', '\v', '"' }) < 0) return arg;
            var sb = new StringBuilder("\"");
            int backslashes = 0;
            foreach (char c in arg)
            {
                if (c == '\\') { backslashes++; continue; }
                if (c == '"') { sb.Append('\\', backslashes * 2 + 1); sb.Append('"'); }
                else { sb.Append('\\', backslashes); sb.Append(c); }
                backslashes = 0;
            }
            sb.Append('\\', backslashes * 2);
            sb.Append('"');
            return sb.ToString();
        }

        // ---------------------------------------------------------------- helpers

        static void LocatePayload(FileStream fs, out long offset, out long length)
        {
            long end = UnsignedImageEnd(fs);
            if (end < 24) throw new InstallException(Text("Brak pakietu aplikacji w pliku EXE.",
                "The EXE is missing the application package."));
            var trailer = new byte[24];
            fs.Position = end - 24;
            ReadExact(fs, trailer, 24);
            for (int i = 0; i < 16; i++)
                if (trailer[8 + i] != Magic[i]) throw new InstallException(Text("Brak pakietu aplikacji w pliku EXE (uszkodzony plik?).",
                    "The EXE is missing the application package. The file may be corrupt."));
            length = BitConverter.ToInt64(trailer, 0);
            offset = end - 24 - length;
            if (length <= 0 || offset <= 0) throw new InstallException(Text("Nieprawidłowy rozmiar pakietu aplikacji w pliku EXE.",
                "The application package in the EXE has an invalid size."));
        }

        // End of the file before an Authenticode signature (PE security directory), or the file length.
        static long UnsignedImageEnd(FileStream fs)
        {
            long len = fs.Length;
            try
            {
                var hdr = new byte[4096];
                fs.Position = 0;
                int n = fs.Read(hdr, 0, hdr.Length);
                int peOff = BitConverter.ToInt32(hdr, 0x3C);
                if (peOff <= 0 || peOff + 24 + 0xA0 > n) return len;
                int opt = peOff + 24;
                ushort magic = BitConverter.ToUInt16(hdr, opt);
                int dirBase = magic == 0x20B ? opt + 112 : opt + 96;
                int secOff = BitConverter.ToInt32(hdr, dirBase + 4 * 8);
                int secSize = BitConverter.ToInt32(hdr, dirBase + 4 * 8 + 4);
                if (secOff > 0 && secSize > 0 && secOff + (long)secSize <= len) return secOff;
            }
            catch { }
            return len;
        }

        static void ReadExact(Stream s, byte[] buf, int count)
        {
            int got = 0;
            while (got < count)
            {
                int n = s.Read(buf, got, count - got);
                if (n <= 0) throw new EndOfStreamException();
                got += n;
            }
        }

        static Dictionary<string, ManifestEntry> ParseManifest(string json)
        {
            var ser = new JavaScriptSerializer();
            ser.MaxJsonLength = int.MaxValue;
            var root = ser.Deserialize<Dictionary<string, object>>(json);
            var files = root["files"] as System.Collections.ArrayList;
            if (files == null) throw new InstallException(Text("portable_manifest.json: brak listy plików.",
                "portable_manifest.json has no file list."));
            var result = new Dictionary<string, ManifestEntry>(StringComparer.Ordinal);
            foreach (object o in files)
            {
                var d = (Dictionary<string, object>)o;
                var e = new ManifestEntry();
                e.Size = Convert.ToInt64(d["size"]);
                object sha;
                e.Sha256 = d.TryGetValue("sha256", out sha) ? sha as string : null;  // the manifest hashes binaries; text files carry a size only
                result[((string)d["path"]).Replace('\\', '/')] = e;
            }
            return result;
        }

        // Extended-length path: extraction must work for >260-character paths even when the
        // LongPathsEnabled policy is off (deep PySide6 paths under a long user profile path).
        static string LP(string p)
        {
            if (p.StartsWith(@"\\?\", StringComparison.Ordinal)) return p;
            if (p.StartsWith(@"\\", StringComparison.Ordinal)) return @"\\?\UNC\" + p.Substring(2);
            return @"\\?\" + p;
        }

        static string HashFile(string path)
        {
            using (var fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete, 1 << 20))
            using (var sha = SHA256.Create())
                return Hex(sha.ComputeHash(fs));
        }

        static string HashStream(Stream s, long length, Action<int> progress)
        {
            using (var sha = SHA256.Create())
            {
                var buf = new byte[4 << 20];
                long done = 0;
                int n, lastPct = -1;
                while ((n = s.Read(buf, 0, buf.Length)) > 0)
                {
                    sha.TransformBlock(buf, 0, n, null, 0);
                    done += n;
                    int pct = (int)(done * 100 / Math.Max(1, length));
                    if (pct != lastPct && progress != null) { progress(pct); lastPct = pct; }
                }
                sha.TransformFinalBlock(buf, 0, 0);
                return Hex(sha.Hash);
            }
        }

        static string Hex(byte[] b)
        {
            var sb = new StringBuilder(b.Length * 2);
            foreach (byte x in b) sb.Append(x.ToString("x2"));
            return sb.ToString();
        }

        static void CheckFreeSpace(string dir, long needed)
        {
            try
            {
                var drive = new DriveInfo(Path.GetPathRoot(dir));
                long margin = 256L * 1024 * 1024;
                if (drive.AvailableFreeSpace < needed + margin)
                    throw new InstallException(Text("Za mało miejsca na dysku {0}. Potrzeba ok. {1} MB, dostępne {2} MB.",
                        "Insufficient space on {0}. About {1} MB required, {2} MB available.",
                        drive.Name, (needed + margin) / (1024 * 1024), drive.AvailableFreeSpace / (1024 * 1024)));
            }
            catch (InstallException) { throw; }
            catch { }
        }

        static void Report(Action<string, int> report, string text, int pct)
        {
            if (report != null) report(text, Math.Max(0, Math.Min(100, pct)));
        }

        static void RotateIfLarge(string path, long limit)
        {
            if (File.Exists(path) && new FileInfo(path).Length > limit) File.Copy(path, path + ".1", true);
            if (File.Exists(path) && new FileInfo(path).Length > limit) File.Delete(path);
        }

        static void Log(string msg)
        {
            if (_logPath == null) return;
            try { File.AppendAllText(_logPath, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss.fff") + " [" + Process.GetCurrentProcess().Id + "] " + msg + "\r\n", Encoding.UTF8); }
            catch { }
        }

        static void ShowError(string msg)
        {
            if (_quiet) return;
            try { MessageBox.Show(msg, "SportCamHUD " + BuildInfo.AppVersion, MessageBoxButtons.OK, MessageBoxIcon.Error); } catch { }
        }
    }

    sealed class ProgressForm : Form
    {
        readonly Label _label;
        readonly ProgressBar _bar;
        public bool Done;

        public ProgressForm()
        {
            Text = "SportCamHUD " + BuildInfo.AppVersion;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            MinimizeBox = true;
            StartPosition = FormStartPosition.CenterScreen;
            AutoScaleMode = AutoScaleMode.Dpi;
            ClientSize = new Size(460, 96);
            try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
            _label = new Label { Left = 16, Top = 16, Width = 428, Height = 22,
                Text = Program.Text("Przygotowywanie SportCamHUD…", "Preparing SportCamHUD…") };
            _bar = new ProgressBar { Left = 16, Top = 48, Width = 428, Height = 22, Minimum = 0, Maximum = 100 };
            Controls.Add(_label);
            Controls.Add(_bar);
        }

        public void Report(string text, int pct)
        {
            if (!IsHandleCreated) return;
            try
            {
                BeginInvoke((MethodInvoker)delegate
                {
                    _label.Text = text;
                    _bar.Value = pct;
                });
            }
            catch { }
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            // Closing is driven by the installer thread; ignore the user's close request mid-extraction.
            if (!Done) { e.Cancel = true; return; }
            base.OnFormClosing(e);
        }
    }
}
