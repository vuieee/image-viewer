using System.IO;
using System.Reflection;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Xml.Linq;
using Viewer;

internal static class Program
{
    private static int _passed;
    private static int _failed;

    [STAThread]
    private static int Main()
    {
        RenderOptions.ProcessRenderMode = RenderMode.SoftwareOnly;

        string repoRoot = FindRepoRoot();
        Console.WriteLine($"Running wimgv QA checks (repo: {repoRoot})");

        Run("AppPrefs defaults", TestAppPrefsDefaults);
        Run("Supported extensions & directory scan", TestSupportedExtensionsAndScan);
        Run("Bitmap load, edit, save, and metadata round-trip", TestMediaPipeline);
        Run("Package manifest & StoreAssets integrity", () => TestManifestAndAssets(repoRoot));
        Run("MainWindow XAML syntax & unique x:Name", () => TestMainWindowXaml(repoRoot));
        Run("WPF themes, styles, and DynamicResource coverage", () => TestWpfThemesAndTemplates(repoRoot));

        Console.WriteLine($"QA summary: {_passed} passed, {_failed} failed.");
        return _failed == 0 ? 0 : 1;
    }

    private static void Run(string name, Action test)
    {
        try
        {
            test();
            _passed++;
            Console.WriteLine($"[PASS] {name}");
        }
        catch (Exception ex)
        {
            _failed++;
            Console.Error.WriteLine($"[FAIL] {name}: {ex.Message}");
        }
    }

    private static void Assert(bool condition, string message)
    {
        if (!condition)
            throw new InvalidOperationException(message);
    }

    private static string FindRepoRoot()
    {
        var dir = new DirectoryInfo(AppContext.BaseDirectory);
        while (dir is not null)
        {
            if (File.Exists(Path.Combine(dir.FullName, "src", "Viewer", "Viewer.csproj")))
                return dir.FullName;
            dir = dir.Parent;
        }
        throw new DirectoryNotFoundException("Could not locate repository root containing src/Viewer/Viewer.csproj.");
    }

    private static void TestAppPrefsDefaults()
    {
        var prefs = new AppPrefs();
        Assert(prefs.Theme == "dark", $"Expected default Theme 'dark', got '{prefs.Theme}'.");
        Assert(prefs.Transparency, "Expected default Transparency to be true.");
        Assert(prefs.ConfirmDelete, "Expected default ConfirmDelete to be true.");
        Assert(prefs.TitleMode == "minimal", $"Expected default TitleMode 'minimal', got '{prefs.TitleMode}'.");
        Assert(prefs.AskDefaultApp, "Expected default AskDefaultApp to be true.");
        Assert(prefs.AllowMultipleInstances, "Expected default AllowMultipleInstances to be true.");
    }

    private static void TestSupportedExtensionsAndScan()
    {
        string[] expected =
        [
            ".jpg", ".jpeg", ".jfif", ".png", ".gif", ".bmp", ".webp", ".ico",
            ".tif", ".tiff", ".heic", ".heif", ".avif",
            ".cr2", ".cr3", ".nef", ".arw", ".dng", ".orf", ".rw2", ".raf"
        ];
        foreach (string ext in expected)
            Assert(MediaHelper.SupportedExtensions.Contains(ext), $"Missing supported extension '{ext}'.");

        string tmp = Path.Combine(Path.GetTempPath(), $"wimgv_qa_scan_{Guid.NewGuid():N}");
        Directory.CreateDirectory(tmp);
        try
        {
            File.WriteAllBytes(Path.Combine(tmp, "b.png"), []);
            File.WriteAllBytes(Path.Combine(tmp, "A.JPG"), []);
            File.WriteAllBytes(Path.Combine(tmp, "notes.txt"), []);
            var found = MediaHelper.ScanDirectory(tmp).Select(Path.GetFileName).ToArray();
            Assert(found.Length == 2, $"Expected 2 scanned files, got {found.Length}.");
            Assert(found[0] == "A.JPG" && found[1] == "b.png", $"Unexpected scan order: {string.Join(", ", found)}.");
        }
        finally
        {
            Directory.Delete(tmp, true);
        }
    }

    private static void TestMediaPipeline()
    {
        string tmp = Path.Combine(Path.GetTempPath(), $"wimgv_qa_media_{Guid.NewGuid():N}");
        Directory.CreateDirectory(tmp);
        try
        {
            string srcPath = Path.Combine(tmp, "input.png");
            string outPng = Path.Combine(tmp, "edited.png");
            string outJpg = Path.Combine(tmp, "edited.jpg");

            var pixels = new byte[40 * 20 * 4];
            for (int i = 0; i < pixels.Length; i += 4)
            {
                pixels[i] = 200;
                pixels[i + 1] = 120;
                pixels[i + 2] = 40;
                pixels[i + 3] = 255;
            }
            var created = BitmapSource.Create(40, 20, 96, 96, PixelFormats.Bgra32, null, pixels, 40 * 4);
            created.Freeze();
            MediaHelper.SaveBitmap(created, srcPath);

            var (loaded, rw, rh, reduced) = MediaHelper.LoadBitmap(srcPath, 0);
            Assert(loaded is not null, "LoadBitmap returned null.");
            Assert(rw == 40 && rh == 20 && !reduced, $"Unexpected loaded dimensions {rw}x{rh}, reduced={reduced}.");

            var edited = MediaHelper.ApplyEdit(loaded!, 90, true, false, new Rect(0, 0, 1, 1), 30, 60);
            Assert(edited.PixelWidth == 30 && edited.PixelHeight == 60,
                $"Expected edited size 30x60, got {edited.PixelWidth}x{edited.PixelHeight}.");

            MediaHelper.SaveBitmap(edited, outPng);
            MediaHelper.SaveBitmap(edited, outJpg);
            Assert(new FileInfo(outPng).Length > 0, "Saved PNG is empty.");
            Assert(new FileInfo(outJpg).Length > 0, "Saved JPEG is empty.");

            var meta = MediaHelper.ReadMetadata(outPng, 30, 60);
            Assert(meta.Any(s => s.Section == "File"), "Metadata missing 'File' section.");
            Assert(meta.Any(s => s.Section == "Image" && s.Rows.Any(r => r.Key == "Dimensions" && r.Value == "30 × 60 px")),
                "Metadata missing expected '30 × 60 px' Dimensions row.");
        }
        finally
        {
            Directory.Delete(tmp, true);
        }
    }

    private static void TestManifestAndAssets(string repoRoot)
    {
        string viewerDir = Path.Combine(repoRoot, "src", "Viewer");
        string manifestPath = Path.Combine(viewerDir, "Package.appxmanifest");
        Assert(File.Exists(manifestPath), "Package.appxmanifest is missing.");

        var doc = XDocument.Load(manifestPath);
        XNamespace pkgNs = "http://schemas.microsoft.com/appx/manifest/foundation/windows10";
        XNamespace uapNs = "http://schemas.microsoft.com/appx/manifest/uap/windows10";

        var identity = doc.Root?.Element(pkgNs + "Identity");
        Assert(identity is not null, "Manifest missing Identity element.");
        Assert(identity!.Attribute("Name")?.Value == "vuieee.Viewerbyvuieee",
            "Manifest Identity/Name must preserve Store identity 'vuieee.Viewerbyvuieee'.");

        string? displayName = doc.Root?.Element(pkgNs + "Properties")?.Element(pkgNs + "DisplayName")?.Value;
        Assert(displayName == "wimgv", $"Expected manifest DisplayName 'wimgv', got '{displayName}'.");

        string? appExe = doc.Descendants(pkgNs + "Application").FirstOrDefault()?.Attribute("Executable")?.Value;
        Assert(appExe == "wimgv.exe", $"Expected manifest Application Executable 'wimgv.exe', got '{appExe}'.");

        var tdf = doc.Root?.Element(pkgNs + "Dependencies")?.Element(pkgNs + "TargetDeviceFamily");
        string? minVerStr = tdf?.Attribute("MinVersion")?.Value;
        Assert(Version.TryParse(minVerStr, out var minVer) && minVer >= new Version(10, 0, 17763, 0),
            $"Invalid TargetDeviceFamily MinVersion '{minVerStr}'.");

        string[] referenced =
        [
            doc.Root?.Element(pkgNs + "Properties")?.Element(pkgNs + "Logo")?.Value ?? "",
            doc.Descendants(uapNs + "VisualElements").FirstOrDefault()?.Attribute("Square150x150Logo")?.Value ?? "",
            doc.Descendants(uapNs + "VisualElements").FirstOrDefault()?.Attribute("Square44x44Logo")?.Value ?? "",
            doc.Descendants(uapNs + "DefaultTile").FirstOrDefault()?.Attribute("Wide310x150Logo")?.Value ?? "",
            doc.Descendants(uapNs + "DefaultTile").FirstOrDefault()?.Attribute("Square310x310Logo")?.Value ?? ""
        ];
        foreach (string rel in referenced)
        {
            Assert(!string.IsNullOrWhiteSpace(rel), "Manifest contains an empty logo attribute.");
            Assert(File.Exists(Path.Combine(viewerDir, rel)), $"Manifest asset missing on disk: {rel}");
        }

        string storeAssets = Path.Combine(viewerDir, "StoreAssets");
        foreach (int sz in new[] { 16, 24, 32, 48, 256 })
        {
            foreach (string suffix in new[] { "", "_altform-unplated", "_altform-lightunplated" })
            {
                string file = $"Square44x44Logo.targetsize-{sz}{suffix}.png";
                Assert(File.Exists(Path.Combine(storeAssets, file)), $"Missing unplated/targetsize asset: {file}");
            }
        }
    }

    private static void TestMainWindowXaml(string repoRoot)
    {
        string xamlPath = Path.Combine(repoRoot, "src", "Viewer", "MainWindow.xaml");
        var doc = XDocument.Load(xamlPath);
        XNamespace xNs = "http://schemas.microsoft.com/winfx/2006/xaml";

        var names = new HashSet<string>(StringComparer.Ordinal);
        foreach (var el in doc.Descendants())
        {
            string? name = el.Attribute(xNs + "Name")?.Value;
            if (!string.IsNullOrEmpty(name))
                Assert(names.Add(name), $"Duplicate x:Name '{name}' in MainWindow.xaml.");
        }
        Assert(names.Contains("RootGrid") && names.Contains("PhotoImage") && names.Contains("MainContextMenu"),
            "MainWindow.xaml is missing expected core elements.");
    }

    private static void TestWpfThemesAndTemplates(string repoRoot)
    {
        string xamlText = File.ReadAllText(Path.Combine(repoRoot, "src", "Viewer", "MainWindow.xaml"));
        var dynamicKeys = Regex.Matches(xamlText, @"\{DynamicResource\s+([A-Za-z0-9_]+)\}")
            .Select(m => m.Groups[1].Value)
            .Distinct(StringComparer.Ordinal)
            .ToArray();
        Assert(dynamicKeys.Length > 0, "No DynamicResource references found in MainWindow.xaml.");

        string originalTheme = AppPrefs.Current.Theme;
        var win = new MainWindow(null);
        try
        {
            var applyTheme = typeof(MainWindow).GetMethod("ApplyTheme", BindingFlags.Instance | BindingFlags.NonPublic)
                ?? throw new MissingMethodException("MainWindow.ApplyTheme not found.");

            foreach (string theme in new[] { "dark", "light" })
            {
                AppPrefs.Current.Theme = theme;
                applyTheme.Invoke(win, [false]);

                foreach (string key in dynamicKeys)
                    Assert(win.Resources.Contains(key), $"Theme '{theme}' is missing DynamicResource '{key}'.");

                Assert(win.Resources[typeof(ComboBox)] is Style, $"Theme '{theme}' missing ComboBox Style.");
                Assert(win.Resources[typeof(ScrollBar)] is Style, $"Theme '{theme}' missing ScrollBar Style.");
                Assert(win.Resources[MenuItem.SeparatorStyleKey] is Style, $"Theme '{theme}' missing MenuItem Separator Style.");
                Assert(win.Resources["FluentContextMenuStyle"] is Style, $"Theme '{theme}' missing FluentContextMenuStyle.");
                Assert(win.Resources["FluentCardStyle"] is Style, $"Theme '{theme}' missing FluentCardStyle.");
            }
        }
        finally
        {
            AppPrefs.Current.Theme = originalTheme;
            win.Close();
        }
    }
}
