using System.IO;
using System.IO.Pipes;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using System.Windows;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace Viewer;

public sealed class AppPrefs
{
    public string Theme { get; set; } = "dark";
    public bool Transparency { get; set; } = true;
    public bool ConfirmDelete { get; set; } = true;
    public string LastDir { get; set; } = "";
    public string TitleMode { get; set; } = "minimal"; // "minimal" | "full" | "app"
    public bool AskDefaultApp { get; set; } = true;
    public bool AllowMultipleInstances { get; set; } = true;

    private static readonly string PrefsPath = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "wimgv", "settings.json");

    private static readonly string LegacyPrefsPath = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "Viewer", "settings.json");

    private static AppPrefs? _cached;
    public static AppPrefs Current => _cached ??= Load();

    private static AppPrefs Load()
    {
        try
        {
            string path = File.Exists(PrefsPath) ? PrefsPath : LegacyPrefsPath;
            if (File.Exists(path))
            {
                var p = JsonSerializer.Deserialize<AppPrefs>(File.ReadAllText(path));
                if (p is not null)
                {
                    if (p.Theme is not ("dark" or "light")) p.Theme = "dark";
                    if (path == LegacyPrefsPath) p.Save();
                    return p;
                }
            }
        }
        catch { }
        return new AppPrefs();
    }

    public void Save()
    {
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(PrefsPath)!);
            File.WriteAllText(PrefsPath, JsonSerializer.Serialize(this, new JsonSerializerOptions { WriteIndented = true }));
        }
        catch { }
    }
}

public static class NativeMethods
{
    public const int DWMWA_USE_IMMERSIVE_DARK_MODE = 20;
    public const int DWMWA_WINDOW_CORNER_PREFERENCE = 33;
    public const int DWMWA_BORDER_COLOR = 34;
    public const int DWMWA_SYSTEMBACKDROP_TYPE = 38;

    [StructLayout(LayoutKind.Sequential)]
    public struct MARGINS { public int Left, Right, Top, Bottom; }

    [DllImport("dwmapi.dll")]
    public static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int value, int size);

    [DllImport("dwmapi.dll")]
    public static extern int DwmExtendFrameIntoClientArea(IntPtr hwnd, ref MARGINS margins);

    [DllImport("user32.dll")]
    private static extern bool SetWindowPos(IntPtr hwnd, IntPtr hwndInsertAfter, int x, int y, int cx, int cy, uint flags);

    [DllImport("shell32.dll", CharSet = CharSet.Unicode)]
    public static extern int SetCurrentProcessExplicitAppUserModelID(string appID);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    public static extern bool SystemParametersInfoW(uint uiAction, uint uiParam, string pvParam, uint fWinIni);

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct SHFILEOPSTRUCT
    {
        public IntPtr hwnd;
        public uint wFunc;
        public string pFrom;
        public string? pTo;
        public ushort fFlags;
        public bool fAnyOperationsAborted;
        public IntPtr hNameMappings;
        public string? lpszProgressTitle;
    }

    [DllImport("shell32.dll", CharSet = CharSet.Unicode)]
    private static extern int SHFileOperationW(ref SHFILEOPSTRUCT op);

    public static bool MoveToRecycleBin(string path)
    {
        var op = new SHFILEOPSTRUCT
        {
            wFunc = 3, // FO_DELETE
            pFrom = path + "\0\0",
            fFlags = 0x0040 | 0x0010 | 0x0400 // FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_NOERRORUI
        };
        return SHFileOperationW(ref op) == 0 && !op.fAnyOperationsAborted;
    }

    public static void InitWindowFrame(Window window)
    {
        IntPtr hwnd = new WindowInteropHelper(window).EnsureHandle();
        int corner = 2; // DWMWCP_ROUND
        int border = unchecked((int)0xFFFFFFFE); // DWMWA_COLOR_NONE
        DwmSetWindowAttribute(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ref corner, sizeof(int));
        DwmSetWindowAttribute(hwnd, DWMWA_BORDER_COLOR, ref border, sizeof(int));
        var margins = new MARGINS { Left = -1, Right = -1, Top = -1, Bottom = -1 };
        DwmExtendFrameIntoClientArea(hwnd, ref margins);
    }

    /// <summary>Cycles DWMWA_SYSTEMBACKDROP_TYPE (1 -> 2) once visible so Win11 DWM composites Mica without needing minimize/restore.</summary>
    public static void CycleMica(Window window, bool dark)
    {
        IntPtr hwnd = new WindowInteropHelper(window).EnsureHandle();
        int dm = dark ? 1 : 0;
        int off = 1;
        int mica = 2;
        DwmSetWindowAttribute(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, ref dm, sizeof(int));
        DwmSetWindowAttribute(hwnd, DWMWA_SYSTEMBACKDROP_TYPE, ref off, sizeof(int));
        DwmSetWindowAttribute(hwnd, DWMWA_SYSTEMBACKDROP_TYPE, ref mica, sizeof(int));
        if (HwndSource.FromHwnd(hwnd)?.CompositionTarget is { } target)
            target.BackgroundColor = Colors.Transparent;
        SetWindowPos(hwnd, IntPtr.Zero, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0020);
    }

    public static void ApplyMica(Window window, bool dark, bool transparency)
    {
        IntPtr hwnd = new WindowInteropHelper(window).EnsureHandle();
        int dm = dark ? 1 : 0;
        int backdrop = transparency ? 2 : 1; // 2 = True Mica (DWMSBT_MAINWINDOW), 1 = None
        var target = HwndSource.FromHwnd(hwnd)?.CompositionTarget;
        Color solid = dark ? Color.FromRgb(32, 32, 32) : Color.FromRgb(243, 243, 243);

        DwmSetWindowAttribute(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, ref dm, sizeof(int));
        if (transparency)
        {
            DwmSetWindowAttribute(hwnd, DWMWA_SYSTEMBACKDROP_TYPE, ref backdrop, sizeof(int));
            if (target is not null) target.BackgroundColor = Colors.Transparent;
            // Force DWM to composite Mica immediately on first launch (prevents needing minimize/restore)
            SetWindowPos(hwnd, IntPtr.Zero, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0020);
        }
        else
        {
            // Keep target opaque and wait for WPF to present the solid frame before turning off Mica
            if (target is not null) target.BackgroundColor = solid;
            window.Dispatcher.BeginInvoke(() =>
            {
                int off = 1;
                DwmSetWindowAttribute(hwnd, DWMWA_SYSTEMBACKDROP_TYPE, ref off, sizeof(int));
            }, System.Windows.Threading.DispatcherPriority.Render);
        }
    }

    public static bool SetWallpaper(string path) =>
        SystemParametersInfoW(20, 0, path, 3);

    public static bool IsDefaultImageViewer()
    {
        try
        {
            foreach (string ext in new[] { ".jpg", ".png" })
            {
                using var key = Microsoft.Win32.Registry.CurrentUser.OpenSubKey(
                    $@"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\{ext}\UserChoice");
                string? progId = key?.GetValue("ProgId") as string;
                if (progId is not null &&
                    (progId.Contains("wimgv.File", StringComparison.OrdinalIgnoreCase) ||
                     progId.Contains("Viewer.File", StringComparison.OrdinalIgnoreCase) ||
                     progId.Contains("vuieee.Viewerbyvuieee", StringComparison.OrdinalIgnoreCase)))
                {
                    return true;
                }
            }
        }
        catch { }
        return false;
    }

    public const int WM_GETMINMAXINFO = 0x0024;
    private const uint MONITOR_DEFAULTTONEAREST = 2;

    [StructLayout(LayoutKind.Sequential)]
    public struct POINT { public int x, y; }

    [StructLayout(LayoutKind.Sequential)]
    public struct MINMAXINFO
    {
        public POINT ptReserved;
        public POINT ptMaxSize;
        public POINT ptMaxPosition;
        public POINT ptMinTrackSize;
        public POINT ptMaxTrackSize;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct RECT { public int left, top, right, bottom; }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Auto)]
    public struct MONITORINFO
    {
        public int cbSize;
        public RECT rcMonitor;
        public RECT rcWork;
        public uint dwFlags;
    }

    [DllImport("user32.dll")]
    private static extern IntPtr MonitorFromWindow(IntPtr hwnd, uint dwFlags);

    [DllImport("user32.dll", CharSet = CharSet.Auto)]
    private static extern bool GetMonitorInfo(IntPtr hMonitor, ref MONITORINFO lpmi);

    public static void ApplyMaximizeWorkArea(IntPtr hwnd, IntPtr lParam, bool fullscreen)
    {
        IntPtr monitor = MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST);
        if (monitor == IntPtr.Zero) return;
        var mi = new MONITORINFO { cbSize = Marshal.SizeOf<MONITORINFO>() };
        if (!GetMonitorInfo(monitor, ref mi)) return;

        var mmi = Marshal.PtrToStructure<MINMAXINFO>(lParam);
        RECT target = fullscreen ? mi.rcMonitor : mi.rcWork;
        mmi.ptMaxPosition.x = Math.Abs(target.left - mi.rcMonitor.left);
        mmi.ptMaxPosition.y = Math.Abs(target.top - mi.rcMonitor.top);
        mmi.ptMaxSize.x = Math.Abs(target.right - target.left);
        mmi.ptMaxSize.y = Math.Abs(target.bottom - target.top);
        Marshal.StructureToPtr(mmi, lParam, true);
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct ACCENT_POLICY
    {
        public int AccentState;
        public int AccentFlags;
        public uint GradientColor;
        public int AnimationId;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct WINDOWCOMPOSITIONATTRIBDATA
    {
        public int Attribute;
        public IntPtr Data;
        public int SizeOfData;
    }

    [DllImport("user32.dll")]
    private static extern int SetWindowCompositionAttribute(IntPtr hwnd, ref WINDOWCOMPOSITIONATTRIBDATA data);

    public static bool ApplyAcrylic(Visual visual, bool dark, bool transparency)
    {
        if (PresentationSource.FromVisual(visual) is not HwndSource source || source.Handle == IntPtr.Zero)
            return false;

        IntPtr hwnd = source.Handle;
        int dm = dark ? 1 : 0;
        int corner = 2; // DWMWCP_ROUND
        DwmSetWindowAttribute(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, ref dm, sizeof(int));
        DwmSetWindowAttribute(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ref corner, sizeof(int));

        if (!transparency) return false;

        // ACCENT_ENABLE_BLURBEHIND (3) gives frosted blur without Win11's
        // ACCENT_ENABLE_ACRYLICBLURBEHIND (4) mouse/hover stall bug on WPF popups.
        uint tint = dark ? 0xB8202024u : 0xCCF5F5F5u;
        var accent = new ACCENT_POLICY
        {
            AccentState = 3, // ACCENT_ENABLE_BLURBEHIND
            AccentFlags = 0,
            GradientColor = tint,
            AnimationId = 0
        };
        int size = Marshal.SizeOf<ACCENT_POLICY>();
        IntPtr ptr = Marshal.AllocHGlobal(size);
        try
        {
            Marshal.StructureToPtr(accent, ptr, false);
            var data = new WINDOWCOMPOSITIONATTRIBDATA
            {
                Attribute = 19, // WCA_ACCENT_POLICY
                Data = ptr,
                SizeOfData = size
            };
            return SetWindowCompositionAttribute(hwnd, ref data) != 0;
        }
        catch
        {
            return false;
        }
        finally
        {
            Marshal.FreeHGlobal(ptr);
        }
    }

    public static async Task<bool> SetLockScreenAsync(string filePath)
    {
        // Uses Windows' built-in WinRT LockScreen.SetImageFileAsync (works for both packaged
        // and unpackaged desktop apps from any path, unlike UserProfilePersonalizationSettings).
        string escaped = filePath.Replace("'", "''");
        string script =
            "$ErrorActionPreference='Stop';" +
            "Add-Type -AssemblyName System.Runtime.WindowsRuntime;" +
            "[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]|Out-Null;" +
            "[Windows.System.UserProfile.LockScreen,Windows.System.UserProfile,ContentType=WindowsRuntime]|Out-Null;" +
            "$asTaskGeneric=([System.WindowsRuntimeSystemExtensions].GetMethods()|Where-Object{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'})[0];" +
            "$asTaskAction=([System.WindowsRuntimeSystemExtensions].GetMethods()|Where-Object{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction'})[0];" +
            $"$sf=$asTaskGeneric.MakeGenericMethod([Windows.Storage.StorageFile]).Invoke($null,@([Windows.Storage.StorageFile]::GetFileFromPathAsync('{escaped}'))).GetAwaiter().GetResult();" +
            "$asTaskAction.Invoke($null,@([Windows.System.UserProfile.LockScreen]::SetImageFileAsync($sf))).GetAwaiter().GetResult();" +
            "exit 0";

        var psi = new System.Diagnostics.ProcessStartInfo("powershell.exe")
        {
            CreateNoWindow = true,
            UseShellExecute = false,
            WindowStyle = System.Diagnostics.ProcessWindowStyle.Hidden
        };
        psi.ArgumentList.Add("-NoProfile");
        psi.ArgumentList.Add("-NonInteractive");
        psi.ArgumentList.Add("-Command");
        psi.ArgumentList.Add(script);

        using var proc = System.Diagnostics.Process.Start(psi);
        if (proc is null) return false;
        await proc.WaitForExitAsync();
        return proc.ExitCode == 0;
    }
}

public static class SingleInstance
{
    public const string PipeName = "vuieee_wimgv_IPC";

    public static bool TryForward(string? filePath)
    {
        try
        {
            using var client = new NamedPipeClientStream(".", PipeName, PipeDirection.Out);
            client.Connect(80);
            if (!string.IsNullOrEmpty(filePath))
            {
                byte[] data = Encoding.UTF8.GetBytes(filePath);
                client.Write(data, 0, data.Length);
                client.Flush();
            }
            return true;
        }
        catch
        {
            return false;
        }
    }

    public static void StartServer(CancellationToken ct, Action<string> onPathReceived)
    {
        _ = Task.Run(async () =>
        {
            while (!ct.IsCancellationRequested)
            {
                try
                {
                    using var server = new NamedPipeServerStream(PipeName, PipeDirection.In, 1, PipeTransmissionMode.Byte, PipeOptions.Asynchronous);
                    await server.WaitForConnectionAsync(ct);
                    using var ms = new MemoryStream();
                    await server.CopyToAsync(ms, ct);
                    string path = Encoding.UTF8.GetString(ms.ToArray()).Trim();
                    onPathReceived(path);
                }
                catch (OperationCanceledException) { break; }
                catch { }
            }
        }, ct);
    }
}

public static class MediaHelper
{
    public static readonly HashSet<string> SupportedExtensions = new(StringComparer.OrdinalIgnoreCase)
    {
        ".jpg", ".jpeg", ".jfif", ".png", ".gif", ".bmp", ".webp", ".ico",
        ".tif", ".tiff", ".heic", ".heif", ".avif",
        ".cr2", ".cr3", ".nef", ".arw", ".dng", ".orf", ".rw2", ".raf"
    };

    public static string AppVersion =>
        typeof(MediaHelper).Assembly.GetName().Version is { } v
            ? $"{v.Major}.{v.Minor}.{v.Build}"
            : "1.0.0";

    public static List<string> ScanDirectory(string folder)
    {
        var list = new List<string>();
        try
        {
            foreach (string file in Directory.EnumerateFiles(folder))
            {
                if (SupportedExtensions.Contains(Path.GetExtension(file)))
                    list.Add(file);
            }
            list.Sort((a, b) => string.Compare(Path.GetFileName(a), Path.GetFileName(b), StringComparison.OrdinalIgnoreCase));
        }
        catch { }
        return list;
    }

    public static (BitmapSource? Bitmap, int RealWidth, int RealHeight, bool Reduced) LoadBitmap(string path, int maxDim)
    {
        using var fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete, 65536);
        var decoder = BitmapDecoder.Create(fs, BitmapCreateOptions.IgnoreColorProfile | BitmapCreateOptions.DelayCreation, BitmapCacheOption.None);
        var frame = decoder.Frames[0];
        int rw = frame.PixelWidth;
        int rh = frame.PixelHeight;
        bool reduced = maxDim > 0 && Math.Max(rw, rh) > maxDim;

        if (!reduced)
        {
            // Fast path: decode directly from the already-opened frame into native Pbgra32
            // so WPF's software renderer never converts formats during zoom/pan
            var converted = new FormatConvertedBitmap(frame, PixelFormats.Pbgra32, null, 0);
            var wb = new WriteableBitmap(converted);
            wb.Freeze();
            return (wb, rw, rh, false);
        }

        fs.Position = 0;
        var bi = new BitmapImage();
        bi.BeginInit();
        bi.CreateOptions = BitmapCreateOptions.IgnoreColorProfile;
        bi.CacheOption = BitmapCacheOption.OnLoad;
        bi.StreamSource = fs;
        if (rw >= rh) bi.DecodePixelWidth = maxDim;
        else bi.DecodePixelHeight = maxDim;
        bi.EndInit();
        bi.Freeze();
        return (bi, rw, rh, true);
    }

    public static BitmapSource ApplyEdit(BitmapSource src, int rotDeg, bool flipH, bool flipV, Rect normCrop, int targetW, int targetH)
    {
        BitmapSource cur = src;
        if (rotDeg != 0 || flipH || flipV)
        {
            var tg = new TransformGroup();
            if (rotDeg != 0) tg.Children.Add(new RotateTransform(rotDeg));
            if (flipH || flipV) tg.Children.Add(new ScaleTransform(flipH ? -1 : 1, flipV ? -1 : 1));
            var tb = new TransformedBitmap(cur, tg);
            tb.Freeze();
            cur = tb;
        }
        if (normCrop.X > 0.0005 || normCrop.Y > 0.0005 || normCrop.Width < 0.9995 || normCrop.Height < 0.9995)
        {
            int cw = cur.PixelWidth;
            int ch = cur.PixelHeight;
            int x = Math.Clamp((int)Math.Round(normCrop.X * cw), 0, cw - 1);
            int y = Math.Clamp((int)Math.Round(normCrop.Y * ch), 0, ch - 1);
            int w = Math.Clamp((int)Math.Round(normCrop.Width * cw), 1, cw - x);
            int h = Math.Clamp((int)Math.Round(normCrop.Height * ch), 1, ch - y);
            var cb = new CroppedBitmap(cur, new Int32Rect(x, y, w, h));
            cb.Freeze();
            cur = cb;
        }
        if (targetW > 0 && targetH > 0 && (targetW != cur.PixelWidth || targetH != cur.PixelHeight))
        {
            var scaled = new TransformedBitmap(cur, new ScaleTransform(
                (double)targetW / cur.PixelWidth,
                (double)targetH / cur.PixelHeight));
            scaled.Freeze();
            cur = scaled;
        }
        return cur;
    }

    public static void SaveBitmap(BitmapSource bitmap, string path)
    {
        BitmapEncoder encoder = Path.GetExtension(path).ToLowerInvariant() switch
        {
            ".jpg" or ".jpeg" or ".jfif" => new JpegBitmapEncoder { QualityLevel = 92 },
            ".bmp" => new BmpBitmapEncoder(),
            ".tif" or ".tiff" => new TiffBitmapEncoder(),
            _ => new PngBitmapEncoder()
        };
        encoder.Frames.Add(BitmapFrame.Create(bitmap));
        using var fs = new FileStream(path, FileMode.Create, FileAccess.Write);
        encoder.Save(fs);
    }

    public static string EnsureWindowsCompatible(string path)
    {
        string ext = Path.GetExtension(path).ToLowerInvariant();
        if (ext is ".jpg" or ".jpeg" or ".jfif" or ".png" or ".bmp") return path;
        string dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "wimgv");
        Directory.CreateDirectory(dir);
        string outPath = Path.Combine(dir, "wallpaper.png");
        var (bmp, _, _, _) = LoadBitmap(path, 0);
        if (bmp is not null) SaveBitmap(bmp, outPath);
        return outPath;
    }

    public static List<(string Section, List<(string Key, string Value)> Rows)> ReadMetadata(string path, int rw, int rh)
    {
        var fi = new FileInfo(path);
        string ext = fi.Extension.TrimStart('.').ToUpperInvariant();
        string sizeStr = fi.Length >= 1048576
            ? $"{fi.Length / 1048576.0:F2} MB ({fi.Length:N0} bytes)"
            : $"{fi.Length / 1024.0:F1} KB ({fi.Length:N0} bytes)";

        var fileRows = new List<(string, string)>
        {
            ("Name", fi.Name),
            ("Type", $"{ext} image"),
            ("Location", fi.DirectoryName ?? ""),
            ("Size", sizeStr),
            ("Created", fi.CreationTime.ToString("yyyy-MM-dd  HH:mm:ss")),
            ("Modified", fi.LastWriteTime.ToString("yyyy-MM-dd  HH:mm:ss")),
            ("Accessed", fi.LastAccessTime.ToString("yyyy-MM-dd  HH:mm:ss")),
        };

        var imgRows = new List<(string, string)>();
        if (rw > 0 && rh > 0)
        {
            int g = Gcd(rw, rh);
            imgRows.Add(("Dimensions", $"{rw} × {rh} px"));
            imgRows.Add(("Megapixels", $"{rw * (long)rh / 1_000_000.0:F2} MP"));
            imgRows.Add(("Aspect ratio", $"{rw / g}:{rh / g}"));
        }

        var exifRows = new List<(string, string)>();
        try
        {
            using var fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
            var dec = BitmapDecoder.Create(fs, BitmapCreateOptions.IgnoreColorProfile, BitmapCacheOption.None);
            var frame = dec.Frames[0];
            imgRows.Add(("Format", frame.Format.ToString()));
            if (frame.DpiX > 0 && frame.DpiY > 0)
                imgRows.Add(("DPI", $"{Math.Round(frame.DpiX)} × {Math.Round(frame.DpiY)}"));
            if (dec.Frames.Count > 1)
                imgRows.Add(("Frames", dec.Frames.Count.ToString()));

            if (frame.Metadata is BitmapMetadata md)
            {
                string? cam = string.Join(" ", new[] { md.CameraManufacturer?.Trim(), md.CameraModel?.Trim() }
                    .Where(s => !string.IsNullOrEmpty(s))).Trim();
                if (!string.IsNullOrEmpty(cam)) exifRows.Add(("Camera", cam));
                if (!string.IsNullOrEmpty(md.DateTaken)) exifRows.Add(("Date taken", md.DateTaken));
                if (!string.IsNullOrEmpty(md.ApplicationName)) exifRows.Add(("Software", md.ApplicationName));
                if (md.GetQuery("/app1/ifd/exif/{ushort=34855}") is ushort iso) exifRows.Add(("ISO", iso.ToString()));
                if (md.GetQuery("/app1/ifd/exif/{ushort=37386}") is ulong fl)
                {
                    uint num = (uint)(fl & 0xFFFFFFFF);
                    uint den = (uint)(fl >> 32);
                    if (den > 0) exifRows.Add(("Focal length", $"{(double)num / den:F1} mm"));
                }
                if (md.GetQuery("/app1/ifd/exif/{ushort=33437}") is ulong fn)
                {
                    uint num = (uint)(fn & 0xFFFFFFFF);
                    uint den = (uint)(fn >> 32);
                    if (den > 0) exifRows.Add(("Aperture", $"f/{(double)num / den:F1}"));
                }
                if (md.GetQuery("/app1/ifd/exif/{ushort=33434}") is ulong ex)
                {
                    uint num = (uint)(ex & 0xFFFFFFFF);
                    uint den = (uint)(ex >> 32);
                    if (num > 0 && den > 0)
                    {
                        double val = (double)num / den;
                        exifRows.Add(("Exposure", val < 1 ? $"1/{Math.Round(1 / val)} s" : $"{val:F2} s"));
                    }
                }
            }
        }
        catch { }

        var sections = new List<(string, List<(string, string)>)> { ("File", fileRows) };
        if (imgRows.Count > 0) sections.Add(("Image", imgRows));
        if (exifRows.Count > 0) sections.Add(("Camera & EXIF", exifRows));
        return sections;
    }

    private static int Gcd(int a, int b)
    {
        while (b != 0) (a, b) = (b, a % b);
        return Math.Max(1, a);
    }
}
