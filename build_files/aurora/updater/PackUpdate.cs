// SPDX-License-Identifier: GPL-2.0-or-later
// Creates full or base-version-specific signed update packages. Private keys are read only from an explicit path.
using System.IO.Compression;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace AuroraNexusUpdatePacker;

internal static class PackUpdate
{
    private const long MaxPackageBytes = 4L * 1024 * 1024 * 1024;
    private const long MaxExpandedBytes = 12L * 1024 * 1024 * 1024;
    private const int MaxFiles = 100_000;
    private static readonly string[] ProtectedRoots = [
        "config", "projects", "assets", "recovery", "alice", "credentials", "user-data", "portable-user-resources", "AuroraNexus.portable-test"
    ];

    public static int Main(string[] args)
    {
        string? temporary = null;
        try
        {
            var options = Options.Parse(args);
            var source = Path.GetFullPath(options.SourceDirectory);
            var output = Path.GetFullPath(options.OutputPath);
            var outputDirectory = Path.GetDirectoryName(output)
                ?? throw new ArgumentException("Output path has no parent directory.");
            if (!Directory.Exists(source)) throw new DirectoryNotFoundException("Source staging directory was not found.");
            Directory.CreateDirectory(outputDirectory);
            if (IsUnder(source, output) || (options.BaseDirectory is not null && IsUnder(Path.GetFullPath(options.BaseDirectory), output)))
                throw new InvalidDataException("Update output must be outside the source and base directories.");
            if (File.Exists(output) || Directory.Exists(output))
                throw new IOException("Update output already exists; refusing to overwrite it.");

            var sourceFiles = EnumerateFiles(source);
            if (sourceFiles.Select(item => item.Path).Distinct(StringComparer.OrdinalIgnoreCase).Count() != sourceFiles.Count)
                throw new InvalidDataException("Package source contains paths that collide on Windows.");
            var executable = sourceFiles.SingleOrDefault(item => item.Path == "AuroraNexus.exe")
                ?? throw new InvalidDataException("Source package must contain AuroraNexus.exe.");
            RequireProductVersion(Path.Combine(source, "AuroraNexus.exe"), options.Version, "Source");

            Dictionary<string, SourceFile>? baseFiles = null;
            if (options.BaseDirectory is not null)
            {
                var baseDirectory = Path.GetFullPath(options.BaseDirectory);
                if (!Directory.Exists(baseDirectory)) throw new DirectoryNotFoundException("Base-version directory was not found.");
                RequireProductVersion(Path.Combine(baseDirectory, "AuroraNexus.exe"), options.BaseVersion!, "Base");
                baseFiles = EnumerateFiles(baseDirectory).ToDictionary(item => item.Path, StringComparer.OrdinalIgnoreCase);
            }

            var packageFiles = new List<SourceFile>();
            foreach (var item in sourceFiles)
            {
                if (baseFiles is null || !baseFiles.TryGetValue(item.Path, out var oldFile) || oldFile.Size != item.Size ||
                    !CryptographicOperations.FixedTimeEquals(Convert.FromHexString(item.Sha256), Convert.FromHexString(oldFile.Sha256)))
                    packageFiles.Add(item);
            }
            if (!packageFiles.Any(item => item.Path == "AuroraNexus.exe"))
                packageFiles.Add(executable);
            var deletedFiles = baseFiles is null
                ? Array.Empty<string>()
                : baseFiles.Keys.Except(sourceFiles.Select(item => item.Path), StringComparer.OrdinalIgnoreCase)
                    .OrderBy(path => path, StringComparer.Ordinal).ToArray();
            packageFiles.Sort((left, right) => StringComparer.Ordinal.Compare(left.Path, right.Path));
            if (packageFiles.Count == 0 || packageFiles.Count > MaxFiles)
                throw new InvalidDataException("Update contains no files or exceeds the file-count limit.");
            var expanded = packageFiles.Aggregate(0L, (sum, item) => checked(sum + item.Size));
            if (expanded > MaxExpandedBytes) throw new InvalidDataException("Update exceeds the expanded-size limit.");

            var manifest = new UpdateManifest("aurora-update-v1", options.Version, options.BaseVersion,
                packageFiles.Select(item => new ManifestFile(item.Path, item.Size, item.Sha256)).ToArray(), deletedFiles);
            var manifestBytes = JsonSerializer.SerializeToUtf8Bytes(manifest, new JsonSerializerOptions
            {
                PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
            });
            byte[] signature;
            using (var rsa = RSA.Create())
            {
                rsa.ImportFromPem(File.ReadAllText(options.SigningKeyPath));
                if (rsa.KeySize < 3072 || rsa.ExportParameters(true).D is null)
                    throw new CryptographicException("Signing key must be a private RSA key of at least 3072 bits.");
                signature = rsa.SignData(manifestBytes, HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1);
            }

            temporary = output + ".tmp-" + Guid.NewGuid().ToString("N");
            using (var stream = new FileStream(temporary, FileMode.CreateNew, FileAccess.ReadWrite, FileShare.None))
            using (var archive = new ZipArchive(stream, ZipArchiveMode.Create, leaveOpen: true))
            {
                foreach (var item in packageFiles)
                {
                    var entry = archive.CreateEntry(item.Path, CompressionLevel.Optimal);
                    entry.LastWriteTime = new DateTimeOffset(2000, 1, 1, 0, 0, 0, TimeSpan.Zero);
                    using var input = new FileStream(item.FullPath, FileMode.Open, FileAccess.Read, FileShare.Read);
                    using var outputStream = entry.Open();
                    using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
                    var buffer = new byte[1024 * 1024];
                    int read;
                    long written = 0;
                    while ((read = input.Read(buffer, 0, buffer.Length)) > 0)
                    {
                        written += read;
                        if (written > item.Size) throw new IOException("Source file changed while packaging.");
                        hash.AppendData(buffer, 0, read);
                        outputStream.Write(buffer, 0, read);
                    }
                    var actual = Convert.ToHexString(hash.GetHashAndReset()).ToLowerInvariant();
                    if (written != item.Size || actual != item.Sha256)
                        throw new IOException("Source file changed during packaging: " + item.Path);
                    if (stream.Length > MaxPackageBytes) throw new InvalidDataException("Update package exceeds its size limit.");
                }
                WriteEntry(archive, "aurora-update-manifest.json", manifestBytes);
                WriteEntry(archive, "aurora-update-manifest.sig", Encoding.ASCII.GetBytes(Convert.ToBase64String(signature)));
            }
            if (new FileInfo(temporary).Length > MaxPackageBytes)
                throw new InvalidDataException("Update package exceeds its size limit.");
            File.Move(temporary, output);
            temporary = null;
            Console.WriteLine($"Created {(options.BaseVersion is null ? "full" : "incremental")} package {options.Version}: {packageFiles.Count} files, {expanded} bytes.");
            return 0;
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine("Update package was not created: " + ex.Message);
            return 1;
        }
        finally
        {
            if (temporary is not null)
            {
                try { File.Delete(temporary); }
                catch { }
            }
        }
    }

    private static List<SourceFile> EnumerateFiles(string root)
    {
        var fullRoot = Path.TrimEndingDirectorySeparator(Path.GetFullPath(root));
        if ((File.GetAttributes(fullRoot) & FileAttributes.ReparsePoint) != 0)
            throw new InvalidDataException("Package source root may not be a reparse point.");
        var result = new List<SourceFile>();
        var pending = new Stack<string>();
        pending.Push(fullRoot);
        long total = 0;
        while (pending.Count > 0)
        {
            var directory = pending.Pop();
            foreach (var entry in Directory.EnumerateFileSystemEntries(directory))
            {
                var attributes = File.GetAttributes(entry);
                if ((attributes & FileAttributes.ReparsePoint) != 0)
                    throw new InvalidDataException("Package source contains a reparse point: " + entry);
                if ((attributes & FileAttributes.Directory) != 0)
                {
                    pending.Push(entry);
                    continue;
                }
                var relative = Path.GetRelativePath(fullRoot, entry).Replace(Path.DirectorySeparatorChar, '/');
                ValidateRelativePath(relative);
                if (IsProtected(relative)) continue;
                var info = new FileInfo(entry);
                total = checked(total + info.Length);
                if (total > MaxExpandedBytes || result.Count >= MaxFiles)
                    throw new InvalidDataException("Package source exceeds file-count or expanded-size limits.");
                result.Add(new SourceFile(relative, info.Length, HashFile(entry), entry));
            }
        }
        result.Sort((left, right) => StringComparer.Ordinal.Compare(left.Path, right.Path));
        return result;
    }

    private static string HashFile(string path)
    {
        using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read);
        return Convert.ToHexString(SHA256.HashData(stream)).ToLowerInvariant();
    }

    private static bool IsProtected(string path) => ProtectedRoots.Any(root =>
        path.Equals(root, StringComparison.OrdinalIgnoreCase) ||
        path.StartsWith(root + "/", StringComparison.OrdinalIgnoreCase));

    private static bool IsUnder(string root, string candidate)
    {
        var fullRoot = Path.TrimEndingDirectorySeparator(Path.GetFullPath(root)) + Path.DirectorySeparatorChar;
        var fullCandidate = Path.GetFullPath(candidate);
        return fullCandidate.StartsWith(fullRoot, StringComparison.OrdinalIgnoreCase) ||
               string.Equals(fullCandidate, fullRoot.TrimEnd(Path.DirectorySeparatorChar), StringComparison.OrdinalIgnoreCase);
    }

    private static void ValidateRelativePath(string path)
    {
        if (string.IsNullOrWhiteSpace(path) || path.Length > 240 || path.Contains('\\') || path.Contains(':') ||
            Path.IsPathRooted(path) || path.Split('/').Any(segment => segment is "" or "." or ".."))
            throw new InvalidDataException("Unsafe package path.");
    }

    private static void RequireProductVersion(string executable, string expected, string description)
    {
        if (!File.Exists(executable)) throw new InvalidDataException(description + " application executable is missing.");
        var productVersion = System.Diagnostics.FileVersionInfo.GetVersionInfo(executable).ProductVersion;
        if (!TryVersion(productVersion, out var actual) || !TryVersion(expected, out var requested) || actual != requested)
            throw new InvalidDataException(description + " executable product version does not match the requested version.");
    }

    private static bool TryVersion(string? value, out string normalized)
    {
        var match = Regex.Match(value ?? "", @"^(\d+\.\d+\.\d+(?:-alpha\.\d+)?)(?:\.0)?$");
        normalized = match.Success ? match.Groups[1].Value : "";
        return match.Success;
    }

    private static void WriteEntry(ZipArchive archive, string name, byte[] bytes)
    {
        var entry = archive.CreateEntry(name, CompressionLevel.Optimal);
        entry.LastWriteTime = new DateTimeOffset(2000, 1, 1, 0, 0, 0, TimeSpan.Zero);
        using var output = entry.Open();
        output.Write(bytes, 0, bytes.Length);
    }

    private sealed record SourceFile(string Path, long Size, string Sha256, string FullPath);
    private sealed record ManifestFile(string Path, long Size, string Sha256);
    private sealed record UpdateManifest(string Format, string Version, string? BaseVersion,
        ManifestFile[] Files, string[] Delete);

    private sealed record Options(string SourceDirectory, string OutputPath, string Version, string SigningKeyPath,
        string? BaseDirectory, string? BaseVersion)
    {
        public static Options Parse(string[] args)
        {
            var values = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            for (var index = 0; index < args.Length; index += 2)
            {
                if (!args[index].StartsWith("--", StringComparison.Ordinal) || index + 1 >= args.Length ||
                    !values.TryAdd(args[index], args[index + 1]))
                    throw new ArgumentException("Arguments must be unique --name value pairs.");
            }
            string Require(string key) => values.TryGetValue(key, out var value) && !string.IsNullOrWhiteSpace(value)
                ? value : throw new ArgumentException("Missing argument " + key + ".");
            var baseDirectory = values.GetValueOrDefault("--base-dir");
            var baseVersion = values.GetValueOrDefault("--base-version");
            if (string.IsNullOrWhiteSpace(baseDirectory) != string.IsNullOrWhiteSpace(baseVersion))
                throw new ArgumentException("Incremental packages require both --base-dir and --base-version.");
            if (!TryVersion(Require("--version"), out _) || (baseVersion is not null && !TryVersion(baseVersion, out _)))
                throw new ArgumentException("Version must use major.minor.patch or major.minor.patch-alpha.N.");
            var allowed = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
                { "--source", "--output", "--version", "--signing-key", "--base-dir", "--base-version" };
            if (values.Keys.Any(key => !allowed.Contains(key))) throw new ArgumentException("Unknown package argument.");
            return new Options(Require("--source"), Require("--output"), Require("--version"),
                Require("--signing-key"), string.IsNullOrWhiteSpace(baseDirectory) ? null : baseDirectory,
                string.IsNullOrWhiteSpace(baseVersion) ? null : baseVersion);
        }
    }
}
