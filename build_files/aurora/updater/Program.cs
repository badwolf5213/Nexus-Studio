// SPDX-License-Identifier: GPL-2.0-or-later
// Aurora Systems updater bootstrap. Production packages remain locked until a trusted key is provisioned.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO.Compression;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Windows.Forms;

namespace AuroraNexusUpdater;

internal static class Program
{
    private const long MaxPackageBytes = 4L * 1024 * 1024 * 1024;
    private const long MaxExpandedBytes = 12L * 1024 * 1024 * 1024;
    private const int MaxFiles = 100_000;
    // Release engineering must replace this with the production public key before packaging.
    // The matching private key must remain outside source control and release artifacts.
    private const string TrustedPublicKeyPem = "";
    private static readonly string[] ProtectedRoots = [
        "config", "projects", "assets", "recovery", "alice", "credentials", "user-data", "portable-user-resources", "AuroraNexus.portable-test"
    ];

    [STAThread]
    private static int Main(string[] args)
    {
        try
        {
            var options = Options.Parse(args);
            Apply(options);
            return 0;
        }
        catch (Exception ex)
        {
            Log("FAILED: " + ex.Message);
            MessageBox.Show("Nexus Studio update was not applied.\n\n" + ex.Message,
                "Nexus Studio Update", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    private static void Apply(Options options)
    {
        if (string.IsNullOrWhiteSpace(TrustedPublicKeyPem))
            throw new InvalidOperationException("No production update signing identity is configured.");
        var install = Path.GetFullPath(options.InstallDirectory);
        if (!string.Equals(options.RestartExecutable, "AuroraNexus.exe", StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("Only the Nexus Studio launcher may be restarted.");
        ValidateInstall(install);
        var installedVersion = FileVersionInfo.GetVersionInfo(Path.Combine(install, "AuroraNexus.exe")).ProductVersion;
        if (!TryVersion(installedVersion, out var current) || !TryVersion(options.Version, out var candidate) ||
            CompareVersion(candidate, current) <= 0)
            throw new InvalidDataException("Update version is invalid or would downgrade this installation.");
        var package = Path.GetFullPath(options.PackagePath);
        if (!File.Exists(package) || new FileInfo(package).Length > MaxPackageBytes)
            throw new InvalidDataException("Update package is missing or exceeds the package size limit.");
        if (options.ProcessId > 0) WaitForApplication(options.ProcessId, install);
        foreach (var name in new[] { "AuroraNexus", "blender" })
            foreach (var process in Process.GetProcessesByName(name))
                using (process)
                {
                    string? executable;
                    try { executable = process.MainModule?.FileName; }
                    catch { throw new InvalidOperationException("Cannot verify application shutdown. Close other modeling processes before updating."); }
                    if (executable is not null && string.Equals(Path.GetDirectoryName(executable), install, StringComparison.OrdinalIgnoreCase))
                        throw new InvalidOperationException("Nexus Studio is still running. Close all instances before updating.");
                }
        var stagingRoot = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "Aurora Systems", "Aurora Nexus", "updates");
        Directory.CreateDirectory(stagingRoot);
        var stage = Path.Combine(stagingRoot, Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(stage);
        var backup = Path.Combine(stage, "rollback");
        Directory.CreateDirectory(backup);
        var changed = new List<(string Target, string? Backup)>();
        try
        {
            var packageContents = ReadAndVerifyPackage(package, stage, options.Version, installedVersion);
            var entries = packageContents.Files;
            var total = entries.Sum(item => item.Size);
            if (total > MaxExpandedBytes) throw new InvalidDataException("Expanded update exceeds the size limit.");
            foreach (var item in entries)
            {
                var target = ResolveUnder(install, item.Path);
                var staged = ResolveUnder(Path.Combine(stage, "files"), item.Path);
                var parent = Path.GetDirectoryName(target)!;
                EnsureNoReparsePoints(install, parent);
                Directory.CreateDirectory(parent);
                if (File.Exists(target) && (File.GetAttributes(target) & FileAttributes.ReparsePoint) != 0)
                    throw new InvalidDataException("Installation contains a linked file targeted by this update.");
                var backupPath = File.Exists(target) ? ResolveUnder(backup, item.Path) : null;
                if (backupPath is not null)
                {
                    Directory.CreateDirectory(Path.GetDirectoryName(backupPath)!);
                    File.Copy(target, backupPath, false);
                }
                changed.Add((target, backupPath));
                var replacement = target + ".aurora-new-" + Guid.NewGuid().ToString("N");
                File.Copy(staged, replacement, false);
                if (File.Exists(target)) File.Replace(replacement, target, null, true);
                else File.Move(replacement, target);
            }
            foreach (var relative in packageContents.Delete)
            {
                var target = ResolveUnder(install, relative);
                EnsureNoReparsePoints(install, Path.GetDirectoryName(target)!);
                if (!File.Exists(target)) continue;
                if ((File.GetAttributes(target) & FileAttributes.ReparsePoint) != 0)
                    throw new InvalidDataException("Installation contains a linked file targeted by this update.");
                var backupPath = ResolveUnder(backup, relative);
                Directory.CreateDirectory(Path.GetDirectoryName(backupPath)!);
                File.Copy(target, backupPath, false);
                changed.Add((target, backupPath));
                File.Delete(target);
            }
            var restart = ResolveUnder(install, options.RestartExecutable);
            if (!File.Exists(restart)) throw new IOException("Updated application executable was not found.");
            Log("Installed update " + options.Version + " with " + entries.Count + " verified files.");
            if (!string.IsNullOrWhiteSpace(options.RestartExecutable))
            {
                Process.Start(new ProcessStartInfo(restart) { WorkingDirectory = install, UseShellExecute = true });
            }
            try { Directory.Delete(stage, true); }
            catch (Exception cleanupError) { Log("Staging cleanup deferred: " + cleanupError.Message); }
        }
        catch
        {
            for (var index = changed.Count - 1; index >= 0; --index)
            {
                var item = changed[index];
                try
                {
                    if (item.Backup is not null && File.Exists(item.Backup))
                    {
                        var rollback = item.Target + ".aurora-rollback-" + Guid.NewGuid().ToString("N");
                        File.Copy(item.Backup, rollback, false);
                        if (File.Exists(item.Target)) File.Replace(rollback, item.Target, null, true);
                        else File.Move(rollback, item.Target);
                    }
                    else if (File.Exists(item.Target)) File.Delete(item.Target);
                }
                catch (Exception rollbackError) { Log("ROLLBACK ERROR: " + rollbackError.Message); }
            }
            throw;
        }
    }

    private static PackageContents ReadAndVerifyPackage(string package, string stage,
        string expectedVersion, string installedVersion)
    {
        using var archive = ZipFile.OpenRead(package);
        if (archive.Entries.Count > MaxFiles + 2) throw new InvalidDataException("Update contains too many entries.");
        var manifestEntry = archive.GetEntry("aurora-update-manifest.json")
            ?? throw new InvalidDataException("Signed update manifest is missing.");
        var signatureEntry = archive.GetEntry("aurora-update-manifest.sig")
            ?? throw new InvalidDataException("Detached update signature is missing.");
        if (archive.Entries.Count(entry => entry.FullName == "aurora-update-manifest.json") != 1 ||
            archive.Entries.Count(entry => entry.FullName == "aurora-update-manifest.sig") != 1)
            throw new InvalidDataException("Package contains duplicate signature metadata.");
        if (manifestEntry.Length > 1_000_000 || signatureEntry.Length > 4096)
            throw new InvalidDataException("Update manifest or signature exceeds its limit.");
        var manifestBytes = ReadEntry(manifestEntry, 1_000_000);
        var signature = Convert.FromBase64String(Encoding.ASCII.GetString(ReadEntry(signatureEntry, 4096)).Trim());
        using (var rsa = RSA.Create())
        {
            rsa.ImportFromPem(TrustedPublicKeyPem);
            if (!rsa.VerifyData(manifestBytes, signature, HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1))
                throw new CryptographicException("Update manifest signature is invalid.");
        }
        using var document = JsonDocument.Parse(manifestBytes, new JsonDocumentOptions { MaxDepth = 12 });
        var root = document.RootElement;
        if (root.GetProperty("format").GetString() != "aurora-update-v1")
            throw new InvalidDataException("Unsupported update manifest format.");
        var version = root.GetProperty("version").GetString() ?? "";
        if (version != expectedVersion || !Regex.IsMatch(version, @"^\d+\.\d+\.\d+(?:-alpha\.\d+)?$"))
            throw new InvalidDataException("Invalid update version.");
        string? baseVersion = null;
        if (root.TryGetProperty("base_version", out var baseNode) && baseNode.ValueKind != JsonValueKind.Null)
            baseVersion = baseNode.GetString();
        if (baseVersion is not null)
        {
            if (!TryVersion(baseVersion, out var packageBase) || !TryVersion(installedVersion, out var installed) ||
                CompareVersion(packageBase, installed) != 0)
                throw new InvalidDataException("Incremental update does not match the installed base version.");
        }
        var files = new List<ManifestFile>();
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        long expanded = 0;
        foreach (var node in root.GetProperty("files").EnumerateArray())
        {
            if (files.Count >= MaxFiles) throw new InvalidDataException("Update contains too many files.");
            var path = node.GetProperty("path").GetString() ?? "";
            var size = node.GetProperty("size").GetInt64();
            var hash = node.GetProperty("sha256").GetString() ?? "";
            ValidateRelativePath(path);
            if (ProtectedRoots.Any(prefix => path.StartsWith(prefix + "/", StringComparison.OrdinalIgnoreCase) ||
                                               string.Equals(path, prefix, StringComparison.OrdinalIgnoreCase)))
                throw new InvalidDataException("Update manifest targets protected user data.");
            if (size < 0 || size > MaxExpandedBytes || !Regex.IsMatch(hash, "^[0-9a-f]{64}$"))
                throw new InvalidDataException("Invalid file size or checksum in update manifest.");
            if (!seen.Add(path)) throw new InvalidDataException("Duplicate update file path.");
            expanded = checked(expanded + size);
            files.Add(new ManifestFile(path, size, hash));
        }
        if (files.Count == 0 || expanded > MaxExpandedBytes) throw new InvalidDataException("Update file set is empty or too large.");
        if (!seen.Contains("AuroraNexus.exe")) throw new InvalidDataException("Update package does not contain the Nexus Studio executable.");
        var deleted = new List<string>();
        var deleteSeen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        if (root.TryGetProperty("delete", out var deleteNode))
        {
            if (deleteNode.ValueKind != JsonValueKind.Array || deleteNode.GetArrayLength() > MaxFiles)
                throw new InvalidDataException("Update deletion list is invalid or too large.");
            foreach (var item in deleteNode.EnumerateArray())
            {
                var path = item.GetString() ?? "";
                ValidateRelativePath(path);
                if (ProtectedRoots.Any(prefix => path.StartsWith(prefix + "/", StringComparison.OrdinalIgnoreCase) ||
                                                   string.Equals(path, prefix, StringComparison.OrdinalIgnoreCase)))
                    throw new InvalidDataException("Update deletion targets protected user data.");
                if (seen.Contains(path) || !deleteSeen.Add(path))
                    throw new InvalidDataException("Update contains a conflicting or duplicate file deletion.");
                deleted.Add(path);
            }
        }
        var allowed = new HashSet<string>(files.Select(file => file.Path), StringComparer.OrdinalIgnoreCase)
        { "aurora-update-manifest.json", "aurora-update-manifest.sig" };
        foreach (var entry in archive.Entries)
        {
            var entryPath = entry.FullName.EndsWith("/", StringComparison.Ordinal)
                ? entry.FullName[..^1] : entry.FullName;
            ValidateRelativePath(entryPath);
            if (entry.FullName.EndsWith("/", StringComparison.Ordinal)) continue;
            if (!allowed.Contains(entryPath)) throw new InvalidDataException("Package contains an unlisted file.");
            var item = files.FirstOrDefault(file => string.Equals(file.Path, entryPath, StringComparison.OrdinalIgnoreCase));
            if (item is null) continue;
            if (entry.Length != item.Size) throw new InvalidDataException("Package file size does not match its manifest.");
            var destination = ResolveUnder(Path.Combine(stage, "files"), item.Path);
            Directory.CreateDirectory(Path.GetDirectoryName(destination)!);
            using var input = entry.Open();
            using var output = new FileStream(destination, FileMode.CreateNew, FileAccess.Write, FileShare.None);
            using var sha = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
            var buffer = new byte[1024 * 1024];
            long written = 0;
            int read;
            while ((read = input.Read(buffer, 0, buffer.Length)) > 0)
            {
                written += read;
                if (written > item.Size) throw new InvalidDataException("Package entry expanded beyond its declared size.");
                sha.AppendData(buffer, 0, read);
                output.Write(buffer, 0, read);
            }
            var actual = Convert.ToHexString(sha.GetHashAndReset()).ToLowerInvariant();
            if (written != item.Size || actual != item.Sha256) throw new CryptographicException("Package file checksum failed.");
        }
        return new PackageContents(files, deleted);
    }

    private static byte[] ReadEntry(ZipArchiveEntry entry, int limit)
    {
        using var source = entry.Open();
        using var result = new MemoryStream();
        var buffer = new byte[8192];
        int read;
        while ((read = source.Read(buffer, 0, buffer.Length)) > 0)
        {
            if (result.Length + read > limit) throw new InvalidDataException("Archive metadata exceeds limit.");
            result.Write(buffer, 0, read);
        }
        return result.ToArray();
    }

    private static void ValidateInstall(string install)
    {
        var root = Path.GetPathRoot(install);
        if (string.IsNullOrEmpty(root) || string.Equals(install.TrimEnd(Path.DirectorySeparatorChar),
            root.TrimEnd(Path.DirectorySeparatorChar), StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("Installation directory is unsafe.");
        EnsureNoReparsePoints(root!, install);
        var executable = Path.Combine(install, "AuroraNexus.exe");
        if (!File.Exists(executable)) throw new InvalidDataException("Nexus Studio installation was not found at the selected directory.");
        if ((File.GetAttributes(install) & FileAttributes.ReparsePoint) != 0)
            throw new InvalidDataException("Installation path may not be a symbolic link or reparse point.");
    }

    private static string ResolveUnder(string root, string relative)
    {
        ValidateRelativePath(relative);
        var fullRoot = Path.GetFullPath(root).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
        var fullPath = Path.GetFullPath(Path.Combine(fullRoot, relative.Replace('/', Path.DirectorySeparatorChar)));
        if (!fullPath.StartsWith(fullRoot, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("Path escapes its permitted directory.");
        return fullPath;
    }

    private static void EnsureNoReparsePoints(string root, string directory)
    {
        var current = Path.GetFullPath(root);
        var relative = Path.GetRelativePath(current, directory);
        foreach (var segment in relative.Split(Path.DirectorySeparatorChar, StringSplitOptions.RemoveEmptyEntries))
        {
            current = Path.Combine(current, segment);
            if (Directory.Exists(current) && (File.GetAttributes(current) & FileAttributes.ReparsePoint) != 0)
                throw new InvalidDataException("Installation contains a symbolic link or reparse point.");
        }
    }

    private static void ValidateRelativePath(string path)
    {
        if (string.IsNullOrWhiteSpace(path) || path.Length > 240 || path.Contains('\\') || path.Contains(':') ||
            Path.IsPathRooted(path) || path.Split('/').Any(segment => segment is "" or "." or ".."))
            throw new InvalidDataException("Unsafe update path.");
    }

    private static bool TryVersion(string? value, out ReleaseVersion version)
    {
        var match = Regex.Match(value ?? "", @"^(\d+)\.(\d+)\.(\d+)(?:-alpha\.(\d+))?(?:\.0)?$");
        if (!match.Success || !int.TryParse(match.Groups[1].Value, NumberStyles.None, CultureInfo.InvariantCulture, out var major) ||
            !int.TryParse(match.Groups[2].Value, NumberStyles.None, CultureInfo.InvariantCulture, out var minor) ||
            !int.TryParse(match.Groups[3].Value, NumberStyles.None, CultureInfo.InvariantCulture, out var patch) ||
            !int.TryParse(match.Groups[4].Success ? match.Groups[4].Value : "0", NumberStyles.None,
                CultureInfo.InvariantCulture, out var alpha))
        {
            version = default;
            return false;
        }
        version = new ReleaseVersion(major, minor, patch, match.Groups[4].Success, alpha);
        return true;
    }

    private static int CompareVersion(ReleaseVersion left, ReleaseVersion right)
    {
        var comparison = left.Major.CompareTo(right.Major);
        if (comparison == 0) comparison = left.Minor.CompareTo(right.Minor);
        if (comparison == 0) comparison = left.Patch.CompareTo(right.Patch);
        if (comparison == 0) comparison = right.IsAlpha.CompareTo(left.IsAlpha);
        if (comparison == 0 && left.IsAlpha) comparison = left.Alpha.CompareTo(right.Alpha);
        return comparison;
    }

    private static void WaitForApplication(int processId, string install)
    {
        if (processId == Environment.ProcessId || processId < 1) throw new InvalidDataException("Invalid application process identifier.");
        try
        {
            using var process = Process.GetProcessById(processId);
            var executable = process.MainModule?.FileName;
            var expected = Path.Combine(install, "AuroraNexus.exe");
            if (string.IsNullOrEmpty(executable) || !string.Equals(Path.GetFullPath(executable), expected,
                    StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("Requested process is not Nexus Studio from this installation.");
            if (!process.WaitForExit(120_000)) throw new TimeoutException("Nexus Studio did not close within two minutes.");
        }
        catch (ArgumentException) { }
    }

    private static void Log(string message)
    {
        try
        {
            var directory = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "Aurora Systems", "Aurora Nexus", "logs");
            Directory.CreateDirectory(directory);
            File.AppendAllText(Path.Combine(directory, "updater.log"), DateTimeOffset.UtcNow.ToString("O") + " " + message + Environment.NewLine);
        }
        catch { }
    }

    private sealed record ManifestFile(string Path, long Size, string Sha256);
    private sealed record PackageContents(List<ManifestFile> Files, List<string> Delete);
    private readonly record struct ReleaseVersion(int Major, int Minor, int Patch, bool IsAlpha, int Alpha);

    private sealed record Options(string InstallDirectory, string PackagePath, string Version,
        int ProcessId, string RestartExecutable)
    {
        public static Options Parse(string[] args)
        {
            var values = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            for (var index = 0; index < args.Length; index += 2)
            {
                if (!args[index].StartsWith("--", StringComparison.Ordinal) || index + 1 >= args.Length ||
                    !values.TryAdd(args[index], args[index + 1])) throw new ArgumentException("Invalid updater arguments.");
            }
            string Require(string key) => values.TryGetValue(key, out var value) && !string.IsNullOrWhiteSpace(value)
                ? value : throw new ArgumentException("Missing updater argument " + key + ".");
            if (!int.TryParse(values.GetValueOrDefault("--pid", "0"), out var processId) || processId < 0)
                throw new ArgumentException("Invalid Nexus Studio process identifier.");
            var version = Require("--version");
            if (!Regex.IsMatch(version, @"^\d+\.\d+\.\d+(?:-alpha\.\d+)?$")) throw new ArgumentException("Invalid update version.");
            return new Options(Require("--install-dir"), Require("--package"), version,
                processId, values.GetValueOrDefault("--restart", "AuroraNexus.exe"));
        }
    }
}
