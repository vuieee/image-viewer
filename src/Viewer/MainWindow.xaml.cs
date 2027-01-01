using System.Collections.Concurrent;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Documents;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Media.Imaging;
using System.Windows.Navigation;
using System.Windows.Shapes;
using System.Windows.Threading;
using Microsoft.Win32;
using Windows.Storage;
using Windows.System.UserProfile;

namespace Viewer;

public partial class MainWindow : Window
{
    private static readonly (string Name, double? Ratio)[] AspectPresetList =
    [
        ("Free", null),
        ("Original", -1.0), // sentinel: matches image's own aspect ratio
        ("Square", 1.0),
        ("9:16", 9.0 / 16.0),
        ("16:9", 16.0 / 9.0),
        ("4:5", 4.0 / 5.0),
        ("5:4", 5.0 / 4.0),
        ("3:4", 3.0 / 4.0),
        ("4:3", 4.0 / 3.0),
        ("2:3", 2.0 / 3.0),
        ("3:2", 3.0 / 2.0),
        ("5:7", 5.0 / 7.0),
        ("7:5", 7.0 / 5.0),
        ("1:2", 1.0 / 2.0),
        ("2:1", 2.0 / 1.0),
    ];
    private string _selectedPreset = "Free";
    private bool _presetsBarOpen;
    private readonly Dictionary<string, Button> _presetButtons = new();

    private List<string> _files = [];
    private int _index;
    private int _scanGen;
    private int _loadGen;
    private readonly ConcurrentDictionary<string, (BitmapSource Bitmap, int RealW, int RealH, bool Reduced)> _prefetchCache = new(StringComparer.OrdinalIgnoreCase);
    private int _realW;
    private int _realH;
    private bool _isReduced;

    private double _zoomExp;
    private double _targetZoomExp;
    private double _panX;
    private double _panY;
    private double _targetPanX;
    private double _targetPanY;
    private bool _zoomAnimating;
    private bool _draggingPan;
    private Point _lastPanPt;
    private readonly DispatcherTimer _hqTimer;

    private bool _isFullscreen;
    private WindowState _preFullState = WindowState.Normal;
    private bool _menuOpen;
    private bool _pointerInside;
    private bool _chromeVisible = true;
    private readonly DispatcherTimer _idleTimer;
    private readonly DispatcherTimer _toastTimer;

    // Edit state
    private BitmapSource? _editSrc;
    private int _editRot;
    private bool _editFlipH;
    private bool _editFlipV;
    private double? _editAspect;
    private Rect _normCrop = new(0, 0, 1, 1);
    private string? _cropDragCorner;
    private bool _updatingDims;

    private string? CurrentPath => _index >= 0 && _index < _files.Count ? _files[_index] : null;

    public MainWindow(string? initialPath)
    {
        InitializeComponent();

        _idleTimer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(1800) };
        _idleTimer.Tick += (_, _) =>
        {
            _idleTimer.Stop();
            if (!_menuOpen && CurrentPath is not null && IsActiveViewerPage() && (!_pointerInside || IsMaxOrFull()))
                SetChromeVisible(false);
        };

        _toastTimer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(1200) };
        _toastTimer.Tick += (_, _) =>
        {
            _toastTimer.Stop();
            ToastOverlay.BeginAnimation(OpacityProperty, new DoubleAnimation(0, TimeSpan.FromMilliseconds(180)));
        };

        _hqTimer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(180) };
        _hqTimer.Tick += (_, _) =>
        {
            _hqTimer.Stop();
            RenderOptions.SetBitmapScalingMode(PhotoImage, BitmapScalingMode.Linear);
        };

        SourceInitialized += (_, _) =>
        {
            IntPtr hwnd = new WindowInteropHelper(this).Handle;
            NativeMethods.InitWindowFrame(this);
            NativeMethods.ApplyMica(this, AppPrefs.Current.Theme == "dark", AppPrefs.Current.Transparency);
            if (HwndSource.FromHwnd(hwnd) is { } src)
                src.AddHook(WndProc);
        };
        // WindowChrome (GlassFrameThickness=0) resets DWM frame margins after SourceInitialized,
        // and Win11 DWM skips Mica until the window has completed its first paint.
        // Defer CycleMica (1 -> 2) + SWP_FRAMECHANGED to ApplicationIdle so it always activates on launch.
        ContentRendered += (_, _) =>
        {
            Dispatcher.BeginInvoke(() =>
            {
                NativeMethods.InitWindowFrame(this);
                if (AppPrefs.Current.Transparency)
                    NativeMethods.CycleMica(this, AppPrefs.Current.Theme == "dark");
                else
                    NativeMethods.ApplyMica(this, AppPrefs.Current.Theme == "dark", false);

                if (AppPrefs.Current.AskDefaultApp && !NativeMethods.IsDefaultImageViewer())
                    ShowDefaultAppPrompt();
            }, DispatcherPriority.ApplicationIdle);
        };
        ApplyTheme(includeNativeMica: false);

        VersionText.Text = $"Version {MediaHelper.AppVersion}";
        ThemeCombo.SelectedIndex = AppPrefs.Current.Theme == "dark" ? 0 : 1;
        SyncFontCombo();
        TitleModeCombo.SelectedIndex = AppPrefs.Current.TitleMode switch { "full" => 1, "app" => 2, _ => 0 };
        TransToggle.IsChecked = AppPrefs.Current.Transparency;
        TransLabel.Text = AppPrefs.Current.Transparency ? "On" : "Off";
        DelToggle.IsChecked = AppPrefs.Current.ConfirmDelete;
        DelLabel.Text = AppPrefs.Current.ConfirmDelete ? "On" : "Off";

        if (!string.IsNullOrEmpty(initialPath))
            OpenFile(initialPath);
        else
            ShowEmptyState();
    }

    private bool IsActiveViewerPage() => ViewerPage.Visibility == Visibility.Visible;
    private bool IsMaxOrFull() => _isFullscreen || WindowState == WindowState.Maximized;

    private void ShowEmptyState()
    {
        PhotoImage.Source = null;
        HomeLinks.Visibility = Visibility.Visible;
        TitleLabel.Text = "Viewer";
        MetaLabel.Text = "";
        Title = "Viewer";
        UpdateMenuEnabled();
        SetChromeVisible(true);
    }

    private void UpdateMenuEnabled()
    {
        bool has = CurrentPath is not null;
        MiSaveAs.IsEnabled = has;
        MiPrint.IsEnabled = has;
        MiCopy.IsEnabled = has;
        MiCopyPath.IsEnabled = has;
        MiSetAs.IsEnabled = has;
        MiFileInfo.IsEnabled = has;
        MiEdit.IsEnabled = has;
        MiOpenWith.IsEnabled = has;
        MiOpenExplorer.IsEnabled = has;
        MiDelete.IsEnabled = has;
    }

    public void OpenFile(string path)
    {
        _scanGen++;
        int gen = _scanGen;
        _files = [path];
        _index = 0;
        ViewerPage.Visibility = Visibility.Visible;
        SettingsPage.Visibility = Visibility.Collapsed;
        EditPage.Visibility = Visibility.Collapsed;
        LoadCurrentImage();

        string? dir = System.IO.Path.GetDirectoryName(path);
        if (!string.IsNullOrEmpty(dir))
        {
            _ = Task.Run(() =>
            {
                var found = MediaHelper.ScanDirectory(dir);
                Dispatcher.BeginInvoke(() =>
                {
                    if (gen != _scanGen || found.Count == 0) return;
                    string active = CurrentPath ?? path;
                    _files = found;
                    int idx = found.FindIndex(f => string.Equals(f, active, StringComparison.OrdinalIgnoreCase));
                    _index = idx >= 0 ? idx : 0;
                    UpdateTitleMeta();
                    PrefetchNeighbors((int)Math.Max(SystemParameters.PrimaryScreenWidth, SystemParameters.PrimaryScreenHeight));
                });
            });
        }
    }

    private void LoadCurrentImage()
    {
        _loadGen++;
        int gen = _loadGen;
        string? path = CurrentPath;
        if (path is null) { ShowEmptyState(); return; }

        HomeLinks.Visibility = Visibility.Collapsed;
        ResetZoom();
        TitleLabel.Text = System.IO.Path.GetFileName(path);
        Title = TitleLabel.Text;
        UpdateTitleMeta();
        UpdateMenuEnabled();

        int maxDim = (int)Math.Max(SystemParameters.PrimaryScreenWidth, SystemParameters.PrimaryScreenHeight);

        // Instant hit if this neighbor was already preloaded
        if (_prefetchCache.TryGetValue(path, out var cached))
        {
            ApplyLoadedBitmap(cached.Bitmap, cached.RealW, cached.RealH, cached.Reduced);
            PrefetchNeighbors(maxDim);
            return;
        }

        try
        {
            var fi = new FileInfo(path);
            if (fi.Length > 4 * 1024 * 1024)
            {
                _ = Task.Run(() =>
                {
                    try
                    {
                        var res = MediaHelper.LoadBitmap(path, maxDim);
                        if (res.Bitmap is not null)
                        {
                            CachePrefetch(path, res.Bitmap, res.RealWidth, res.RealHeight, res.Reduced);
                            Dispatcher.BeginInvoke(() =>
                            {
                                if (gen != _loadGen) return;
                                ApplyLoadedBitmap(res.Bitmap, res.RealWidth, res.RealHeight, res.Reduced);
                                PrefetchNeighbors(maxDim);
                            });
                        }
                    }
                    catch (Exception ex)
                    {
                        Dispatcher.BeginInvoke(() => { if (gen == _loadGen) MessageBox.Show(this, ex.Message, "Viewer"); });
                    }
                });
                return;
            }
            var loaded = MediaHelper.LoadBitmap(path, maxDim);
            if (loaded.Bitmap is not null)
            {
                CachePrefetch(path, loaded.Bitmap, loaded.RealWidth, loaded.RealHeight, loaded.Reduced);
                ApplyLoadedBitmap(loaded.Bitmap, loaded.RealWidth, loaded.RealHeight, loaded.Reduced);
                PrefetchNeighbors(maxDim);
            }
        }
        catch (Exception ex)
        {
            MessageBox.Show(this, ex.Message, "Viewer");
        }
    }

    private void CachePrefetch(string path, BitmapSource bmp, int rw, int rh, bool reduced)
    {
        if (_prefetchCache.Count > 6)
            _prefetchCache.Clear();
        _prefetchCache[path] = (bmp, rw, rh, reduced);
    }

    private void PrefetchNeighbors(int maxDim)
    {
        if (_files.Count <= 1) return;
        int nextIdx = (_index + 1) % _files.Count;
        int prevIdx = (_index - 1 + _files.Count) % _files.Count;
        string[] targets = nextIdx == prevIdx ? [_files[nextIdx]] : [_files[nextIdx], _files[prevIdx]];

        foreach (string target in targets)
        {
            if (_prefetchCache.ContainsKey(target)) continue;
            _ = Task.Run(() =>
            {
                try
                {
                    var res = MediaHelper.LoadBitmap(target, maxDim);
                    if (res.Bitmap is not null)
                        CachePrefetch(target, res.Bitmap, res.RealWidth, res.RealHeight, res.Reduced);
                }
                catch { }
            });
        }
    }

    private void ApplyLoadedBitmap(BitmapSource? bmp, int rw, int rh, bool reduced)
    {
        if (bmp is null) return;
        _realW = rw;
        _realH = rh;
        _isReduced = reduced;
        PhotoImage.Source = bmp;
        UpdateTitleMeta();
        FitWindowToImage(rw, rh);
    }

    private void FitWindowToImage(int imgW, int imgH)
    {
        if (!IsActiveViewerPage() || IsMaxOrFull() || imgW <= 0 || imgH <= 0) return;
        var work = SystemParameters.WorkArea;
        double maxScale = Math.Min(work.Width * 0.85 / imgW, work.Height * 0.85 / imgH);
        double minScale = Math.Max(320.0 / imgW, 200.0 / imgH);
        double scale = Math.Min(maxScale, Math.Max(1.0, minScale));
        Width = Math.Round(imgW * scale);
        Height = Math.Round(imgH * scale);
        Left = work.Left + (work.Width - Width) / 2;
        Top = work.Top + (work.Height - Height) / 2;
    }

    private void UpdateTitleMeta()
    {
        string? path = CurrentPath;
        if (path is null || !IsActiveViewerPage())
        {
            TitleLabel.Text = "Viewer";
            MetaLabel.Text = "";
            Title = "Viewer";
            return;
        }

        string mode = AppPrefs.Current.TitleMode ?? "minimal";
        if (mode == "app")
        {
            TitleLabel.Text = "Viewer";
            MetaLabel.Text = "";
            Title = "Viewer";
            return;
        }

        string name = System.IO.Path.GetFileName(path);
        TitleLabel.Text = name;
        Title = name;

        var parts = new List<string>();
        if (_files.Count > 1)
            parts.Add($"{_index + 1}/{_files.Count}");

        if (mode == "full")
        {
            if (_realW > 0 && _realH > 0)
                parts.Add($"{_realW}×{_realH}");
            try
            {
                long bytes = new FileInfo(path).Length;
                parts.Add(bytes >= 1048576 ? $"{bytes / 1048576.0:F2} MB" : $"{bytes / 1024.0:F1} KB");
            }
            catch { }
        }

        MetaLabel.Text = string.Join("  ·  ", parts);
    }

    private void Step(int delta)
    {
        if (_files.Count <= 1 || !IsActiveViewerPage()) return;
        _index = (_index + delta + _files.Count) % _files.Count;
        LoadCurrentImage();
    }

    // ---- Zoom & Pan (fast lerp via CompositionTarget.Rendering + LowQuality during motion) ----
    private void SetFastScaling()
    {
        // Keep Linear bilinear filtering continuously so zooming/maximizing never shimmers or snaps
        _hqTimer.Stop();
    }

    private void StartZoomLoop()
    {
        SetFastScaling();
        if (!_zoomAnimating)
        {
            _zoomAnimating = true;
            CompositionTarget.Rendering += OnZoomFrame;
        }
    }

    private void StopZoomLoop()
    {
        if (_zoomAnimating)
        {
            _zoomAnimating = false;
            CompositionTarget.Rendering -= OnZoomFrame;
        }
    }

    private void OnZoomFrame(object? sender, EventArgs e)
    {
        const double lerp = 0.34;
        _zoomExp += (_targetZoomExp - _zoomExp) * lerp;
        _panX += (_targetPanX - _panX) * lerp;
        _panY += (_targetPanY - _panY) * lerp;

        bool done = Math.Abs(_targetZoomExp - _zoomExp) < 0.005
                 && Math.Abs(_targetPanX - _panX) < 0.5
                 && Math.Abs(_targetPanY - _panY) < 0.5;
        if (done)
        {
            _zoomExp = _targetZoomExp;
            _panX = _targetPanX;
            _panY = _targetPanY;
            StopZoomLoop();
        }
        ApplyTransformImmediate();
    }

    private void ResetZoom(bool animate = false)
    {
        _targetZoomExp = 0;
        _targetPanX = 0;
        _targetPanY = 0;
        if (animate)
        {
            StartZoomLoop();
        }
        else
        {
            StopZoomLoop();
            _zoomExp = 0;
            _panX = 0;
            _panY = 0;
            ApplyTransformImmediate();
        }
    }

    private void ClampPanTargets(ref double px, ref double py, double zoomExp)
    {
        double vw = Viewport.ActualWidth;
        double vh = Viewport.ActualHeight;
        double iw = PhotoImage.ActualWidth;
        double ih = PhotoImage.ActualHeight;
        if (vw <= 0 || vh <= 0 || iw <= 0 || ih <= 0) { px = py = 0; return; }
        double s = Math.Pow(2, zoomExp);
        double maxX = Math.Max(0, (iw * s - vw) / 2);
        double maxY = Math.Max(0, (ih * s - vh) / 2);
        px = Math.Clamp(px, -maxX, maxX);
        py = Math.Clamp(py, -maxY, maxY);
    }

    private void ApplyTransformImmediate()
    {
        double s = Math.Pow(2, _zoomExp);
        ClampPanTargets(ref _panX, ref _panY, _zoomExp);
        ZoomScale.ScaleX = s;
        ZoomScale.ScaleY = s;
        PanTranslate.X = _panX;
        PanTranslate.Y = _panY;
    }

    private void Viewport_MouseWheel(object sender, MouseWheelEventArgs e)
    {
        if (CurrentPath is null) return;
        if (e.Delta > 0 && _isReduced)
        {
            _isReduced = false;
            var (full, _, _, _) = MediaHelper.LoadBitmap(CurrentPath, 0);
            if (full is not null) PhotoImage.Source = full;
        }
        double next = Math.Clamp(_targetZoomExp + e.Delta / 480.0, 0.0, 5.0);
        if (Math.Abs(next) < 0.08) next = 0;
        _targetZoomExp = next;
        ClampPanTargets(ref _targetPanX, ref _targetPanY, _targetZoomExp);
        StartZoomLoop();
        ShowToast("\uE71E", next == 0 ? "Original view" : $"{Math.Pow(2, next):P0} of original");
        e.Handled = true;
    }

    private void Viewport_MouseLeftButtonDown(object sender, MouseButtonEventArgs e)
    {
        if (e.ClickCount == 2) { ResetZoom(animate: true); ShowToast("\uE71E", "Original view"); return; }
        if (_targetZoomExp > 0)
        {
            StopZoomLoop();
            _zoomExp = _targetZoomExp;
            _draggingPan = true;
            _lastPanPt = e.GetPosition(Viewport);
            SetFastScaling();
            Viewport.CaptureMouse();
        }
    }

    private void Viewport_MouseMove(object sender, MouseEventArgs e)
    {
        if (!_draggingPan) return;
        var pt = e.GetPosition(Viewport);
        _panX += pt.X - _lastPanPt.X;
        _panY += pt.Y - _lastPanPt.Y;
        _targetPanX = _panX;
        _targetPanY = _panY;
        _lastPanPt = pt;
        SetFastScaling();
        ApplyTransformImmediate();
    }

    private void Viewport_MouseLeftButtonUp(object sender, MouseButtonEventArgs e)
    {
        if (_draggingPan)
        {
            _draggingPan = false;
            Viewport.ReleaseMouseCapture();
        }
    }

    private void Viewport_SizeChanged(object sender, SizeChangedEventArgs e)
    {
        SetFastScaling();
        ClampPanTargets(ref _targetPanX, ref _targetPanY, _targetZoomExp);
        ApplyTransformImmediate();
    }

    // ---- Titlebar & Chrome ----
    private void SetChromeVisible(bool visible)
    {
        if (_chromeVisible == visible) return;
        _chromeVisible = visible;
        TopBar.BeginAnimation(OpacityProperty, new DoubleAnimation(visible ? 1 : 0, TimeSpan.FromMilliseconds(140)));
    }

    private void WakeChrome()
    {
        SetChromeVisible(true);
        _idleTimer.Stop();
        if (CurrentPath is not null && !_menuOpen && IsActiveViewerPage() && IsMaxOrFull())
            _idleTimer.Start();
    }

    private void Window_MouseEnter(object sender, MouseEventArgs e) { _pointerInside = true; WakeChrome(); }
    private void Window_MouseLeave(object sender, MouseEventArgs e)
    {
        _pointerInside = false;
        if (CurrentPath is not null && !_menuOpen && IsActiveViewerPage())
        {
            _idleTimer.Stop();
            SetChromeVisible(false);
        }
    }
    private void Window_MouseMove(object sender, MouseEventArgs e) => WakeChrome();

    private void TopBar_MouseLeftButtonDown(object sender, MouseButtonEventArgs e)
    {
        if (e.ClickCount == 2) ToggleMaximize();
        else if (e.ButtonState == MouseButtonState.Pressed) DragMove();
    }

    private void Minimize_Click(object sender, RoutedEventArgs e) => SystemCommands.MinimizeWindow(this);
    private void Maximize_Click(object sender, RoutedEventArgs e) => ToggleMaximize();
    private void ToggleMaximize()
    {
        if (WindowState == WindowState.Maximized) SystemCommands.RestoreWindow(this);
        else SystemCommands.MaximizeWindow(this);
    }
    private void Close_Click(object sender, RoutedEventArgs e) => SystemCommands.CloseWindow(this);

    private void Window_StateChanged(object sender, EventArgs e)
    {
        MaxGlyph.Text = WindowState == WindowState.Maximized ? "\uE923" : "\uE922";
        RootGrid.Margin = WindowState == WindowState.Maximized ? new Thickness(7, 7, 7, 7) : new Thickness(0);
        SetFastScaling();
    }

    private void ToggleFullscreen()
    {
        if (!_isFullscreen)
        {
            _preFullState = WindowState;
            _isFullscreen = true;
            WindowState = WindowState.Maximized;
        }
        else
        {
            _isFullscreen = false;
            WindowState = _preFullState;
        }
    }

    private void ShowToast(string glyph, string text)
    {
        ToastGlyph.Text = ToastGlyphS1.Text = ToastGlyphS2.Text = ToastGlyphS3.Text = ToastGlyphS4.Text = glyph;
        ToastText.Text = ToastTextS1.Text = ToastTextS2.Text = ToastTextS3.Text = ToastTextS4.Text = text;
        if (ToastOverlay.Opacity < 0.99)
            ToastOverlay.BeginAnimation(OpacityProperty, new DoubleAnimation(1, TimeSpan.FromMilliseconds(100)));
        _toastTimer.Stop();
        _toastTimer.Start();
    }

    // ---- Drag & Drop ----
    private void Window_DragOver(object sender, DragEventArgs e)
    {
        if (e.Data.GetDataPresent(DataFormats.FileDrop) &&
            e.Data.GetData(DataFormats.FileDrop) is string[] files &&
            files.Any(f => MediaHelper.SupportedExtensions.Contains(System.IO.Path.GetExtension(f))))
        {
            e.Effects = DragDropEffects.Copy;
        }
        else
        {
            e.Effects = DragDropEffects.None;
        }
        e.Handled = true;
    }

    private void Window_Drop(object sender, DragEventArgs e)
    {
        if (e.Data.GetData(DataFormats.FileDrop) is string[] files)
        {
            string? match = files.FirstOrDefault(f => File.Exists(f) && MediaHelper.SupportedExtensions.Contains(System.IO.Path.GetExtension(f)));
            if (match is not null) OpenFile(System.IO.Path.GetFullPath(match));
        }
    }

    // ---- Keyboard Shortcuts ----
    private void Window_KeyDown(object sender, KeyEventArgs e)
    {
        bool ctrl = (Keyboard.Modifiers & ModifierKeys.Control) != 0;
        bool shift = (Keyboard.Modifiers & ModifierKeys.Shift) != 0;
        bool alt = (Keyboard.Modifiers & ModifierKeys.Alt) != 0;

        if (ctrl && !shift)
        {
            switch (e.Key)
            {
                case Key.O: Open_Click(this, e); e.Handled = true; return;
                case Key.S:
                    if (EditPage.Visibility == Visibility.Visible) EditSave_Click(this, e);
                    else SaveAs_Click(this, e);
                    e.Handled = true; return;
                case Key.R:
                    if (EditPage.Visibility == Visibility.Visible) { EditRotateRight_Click(this, e); e.Handled = true; }
                    return;
                case Key.C: Copy_Click(this, e); e.Handled = true; return;
                case Key.E: Edit_Click(this, e); e.Handled = true; return;
                case Key.B: Wallpaper_Click(this, e); e.Handled = true; return;
                case Key.L: LockScreen_Click(this, e); e.Handled = true; return;
            }
        }
        else if (ctrl && shift && e.Key == Key.C) { CopyPath_Click(this, e); e.Handled = true; return; }
        else if (alt && e.SystemKey == Key.Enter) { FileInfo_Click(this, e); e.Handled = true; return; }

        switch (e.Key)
        {
            case Key.Left: Step(-1); e.Handled = true; break;
            case Key.Right: Step(1); e.Handled = true; break;
            case Key.F:
            case Key.F11: ToggleFullscreen(); e.Handled = true; break;
            case Key.Escape:
                if (SettingsPage.Visibility == Visibility.Visible) CloseSettings_Click(this, e);
                else if (EditPage.Visibility == Visibility.Visible) CloseEdit_Click(this, e);
                else if (_isFullscreen) ToggleFullscreen();
                e.Handled = true; break;
            case Key.Delete:
                if (IsActiveViewerPage() && CurrentPath is not null) { Delete_Click(this, e); e.Handled = true; }
                break;
        }
    }

    // ---- Theme & Resources ----
    private void ApplyTheme(bool includeNativeMica = true)
    {
        var p = AppPrefs.Current;
        bool dark = p.Theme == "dark";
        bool trans = p.Transparency;

        if (includeNativeMica)
            NativeMethods.ApplyMica(this, dark, trans);
        RootGrid.Background = trans
            ? Brushes.Transparent
            : new SolidColorBrush(dark ? Color.FromRgb(32, 32, 32) : Color.FromRgb(243, 243, 243));

        var fg = new SolidColorBrush(dark ? Colors.White : Color.FromRgb(27, 27, 27));
        var sub = new SolidColorBrush(dark ? Color.FromRgb(181, 181, 181) : Color.FromRgb(95, 95, 95));
        var acc = new SolidColorBrush(dark ? Color.FromRgb(76, 194, 255) : Color.FromRgb(0, 103, 192));
        var accFg = new SolidColorBrush(dark ? Colors.Black : Colors.White);
        var cardBg = new SolidColorBrush(trans
            ? (dark ? Color.FromArgb(16, 255, 255, 255) : Color.FromArgb(170, 255, 255, 255))
            : (dark ? Color.FromRgb(43, 43, 43) : Colors.White));
        var bd = new SolidColorBrush(dark ? Color.FromArgb(20, 255, 255, 255) : Color.FromArgb(18, 0, 0, 0));
        var hv = new SolidColorBrush(dark ? Color.FromArgb(24, 255, 255, 255) : Color.FromArgb(16, 0, 0, 0));
        var menuBg = new SolidColorBrush(dark ? Color.FromArgb(245, 34, 34, 38) : Color.FromArgb(245, 249, 249, 249));
        var menuBorder = new SolidColorBrush(dark ? Color.FromArgb(36, 255, 255, 255) : Color.FromArgb(28, 0, 0, 0));

        Resources["FgBrush"] = fg;
        Resources["SubBrush"] = sub;
        Resources["AccentBrush"] = acc;
        Resources["AccentFgBrush"] = accFg;
        Resources["CardBgBrush"] = cardBg;
        Resources["BorderBrushSoft"] = bd;
        Resources["HoverBrush"] = hv;
        Resources["MenuBgBrush"] = menuBg;
        Resources["MenuBorderBrush"] = menuBorder;
        Resources[SystemParameters.MenuPopupAnimationKey] = System.Windows.Controls.Primitives.PopupAnimation.None;

        ApplyFont();

        SettingsHeader.Foreground = fg;
        SecPersonalization.Foreground = fg;
        CropPresetsBar.Background = new SolidColorBrush(dark ? Color.FromArgb(220, 32, 32, 36) : Color.FromArgb(235, 245, 245, 245));
        CropPresetsBar.BorderBrush = bd;
        BuildFluentStyles(dark);
    }

    private void BuildFluentStyles(bool dark)
    {
        var fg = (Brush)Resources["FgBrush"];
        var sub = (Brush)Resources["SubBrush"];
        var acc = (Brush)Resources["AccentBrush"];
        var accFg = (Brush)Resources["AccentFgBrush"];
        var cardBg = (Brush)Resources["CardBgBrush"];
        var bd = (Brush)Resources["BorderBrushSoft"];
        var hv = (Brush)Resources["HoverBrush"];
        var menuBg = (Brush)Resources["MenuBgBrush"];

        // Card style
        var card = new Style(typeof(Border));
        card.Setters.Add(new Setter(Border.BackgroundProperty, cardBg));
        card.Setters.Add(new Setter(Border.BorderBrushProperty, bd));
        card.Setters.Add(new Setter(Border.BorderThicknessProperty, new Thickness(1)));
        card.Setters.Add(new Setter(Border.CornerRadiusProperty, new CornerRadius(8)));
        card.Setters.Add(new Setter(Border.PaddingProperty, new Thickness(18, 14, 18, 14)));
        Resources["FluentCardStyle"] = card;

        // Hover-color Hyperlink style (About links in Settings)
        var hl = new Style(typeof(Hyperlink));
        hl.Setters.Add(new Setter(TextElement.ForegroundProperty, fg));
        hl.Setters.Add(new Setter(Inline.TextDecorationsProperty, null));
        var hlOver = new Trigger { Property = ContentElement.IsMouseOverProperty, Value = true };
        hlOver.Setters.Add(new Setter(TextElement.ForegroundProperty, acc));
        hl.Triggers.Add(hlOver);
        Resources["HoverLinkStyle"] = hl;

        // Frameless home link style (accent color on hover, no underline)
        var home = new Style(typeof(Button));
        home.Setters.Add(new Setter(Control.ForegroundProperty, fg));
        home.Setters.Add(new Setter(Control.BackgroundProperty, Brushes.Transparent));
        home.Setters.Add(new Setter(Control.BorderThicknessProperty, new Thickness(0)));
        home.Setters.Add(new Setter(Control.PaddingProperty, new Thickness(6, 5, 8, 5)));
        home.Setters.Add(new Setter(Control.CursorProperty, Cursors.Hand));
        home.Setters.Add(new Setter(Control.HorizontalContentAlignmentProperty, HorizontalAlignment.Left));
        var hTpl = new ControlTemplate(typeof(Button));
        var hCp = new FrameworkElementFactory(typeof(ContentPresenter));
        hTpl.VisualTree = hCp;
        var hTr = new Trigger { Property = UIElement.IsMouseOverProperty, Value = true };
        hTr.Setters.Add(new Setter(Control.ForegroundProperty, acc));
        hTpl.Triggers.Add(hTr);
        home.Setters.Add(new Setter(Control.TemplateProperty, hTpl));
        Resources["HomeLinkStyle"] = home;

        // Caption button styles
        Style MakeCap(Brush hoverBg)
        {
            var st = new Style(typeof(Button));
            st.Setters.Add(new Setter(Control.FontFamilyProperty, new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets")));
            st.Setters.Add(new Setter(Control.FontSizeProperty, 10.0));
            st.Setters.Add(new Setter(Control.ForegroundProperty, Brushes.White));
            st.Setters.Add(new Setter(Control.BackgroundProperty, Brushes.Transparent));
            st.Setters.Add(new Setter(Control.BorderThicknessProperty, new Thickness(0)));
            var tpl = new ControlTemplate(typeof(Button));
            var bdr = new FrameworkElementFactory(typeof(Border));
            bdr.SetValue(Border.BackgroundProperty, new TemplateBindingExtension(Control.BackgroundProperty));
            var cp = new FrameworkElementFactory(typeof(ContentPresenter));
            cp.SetValue(FrameworkElement.HorizontalAlignmentProperty, HorizontalAlignment.Center);
            cp.SetValue(FrameworkElement.VerticalAlignmentProperty, VerticalAlignment.Center);
            bdr.AppendChild(cp);
            tpl.VisualTree = bdr;
            var tr = new Trigger { Property = UIElement.IsMouseOverProperty, Value = true };
            tr.Setters.Add(new Setter(Control.BackgroundProperty, hoverBg));
            tpl.Triggers.Add(tr);
            st.Setters.Add(new Setter(Control.TemplateProperty, tpl));
            return st;
        }
        Resources["CaptionBtnStyle"] = MakeCap(new SolidColorBrush(Color.FromArgb(64, 0, 0, 0)));
        Resources["CloseBtnStyle"] = MakeCap(new SolidColorBrush(Color.FromRgb(232, 17, 35)));

        // Icon button style
        var ib = new Style(typeof(Button));
        ib.Setters.Add(new Setter(Control.FontFamilyProperty, new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets")));
        ib.Setters.Add(new Setter(Control.FontSizeProperty, 14.0));
        ib.Setters.Add(new Setter(Control.ForegroundProperty, fg));
        ib.Setters.Add(new Setter(Control.BackgroundProperty, Brushes.Transparent));
        ib.Setters.Add(new Setter(Control.CursorProperty, Cursors.Hand));
        var ibTpl = new ControlTemplate(typeof(Button));
        var ibBdr = new FrameworkElementFactory(typeof(Border));
        ibBdr.SetValue(Border.BackgroundProperty, new TemplateBindingExtension(Control.BackgroundProperty));
        ibBdr.SetValue(Border.CornerRadiusProperty, new CornerRadius(6));
        var ibCp = new FrameworkElementFactory(typeof(ContentPresenter));
        ibCp.SetValue(FrameworkElement.HorizontalAlignmentProperty, HorizontalAlignment.Center);
        ibCp.SetValue(FrameworkElement.VerticalAlignmentProperty, VerticalAlignment.Center);
        ibBdr.AppendChild(ibCp);
        ibTpl.VisualTree = ibBdr;
        var ibTr = new Trigger { Property = UIElement.IsMouseOverProperty, Value = true };
        ibTr.Setters.Add(new Setter(Control.BackgroundProperty, hv));
        ibTpl.Triggers.Add(ibTr);
        ib.Setters.Add(new Setter(Control.TemplateProperty, ibTpl));
        Resources["IconBtnStyle"] = ib;

        // Primary / Secondary button styles with clear Fluent hover & pressed feedback
        Style MakeBtn(Brush bg, Brush hoverBg, Brush pressedBg, Brush textFg, Brush? borderBrush, Brush? hoverBorderBrush)
        {
            var st = new Style(typeof(Button));
            st.Setters.Add(new Setter(Control.BackgroundProperty, bg));
            st.Setters.Add(new Setter(Control.ForegroundProperty, textFg));
            st.Setters.Add(new Setter(Control.BorderBrushProperty, borderBrush ?? Brushes.Transparent));
            st.Setters.Add(new Setter(Control.BorderThicknessProperty, new Thickness(borderBrush is null ? 0 : 1)));
            st.Setters.Add(new Setter(Control.PaddingProperty, new Thickness(16, 6, 16, 6)));
            st.Setters.Add(new Setter(Control.FontSizeProperty, 13.0));
            st.Setters.Add(new Setter(Control.CursorProperty, Cursors.Hand));
            var tpl = new ControlTemplate(typeof(Button));
            var bdr = new FrameworkElementFactory(typeof(Border));
            bdr.Name = "BtnBdr";
            bdr.SetValue(Border.BackgroundProperty, new TemplateBindingExtension(Control.BackgroundProperty));
            bdr.SetValue(Border.BorderBrushProperty, new TemplateBindingExtension(Control.BorderBrushProperty));
            bdr.SetValue(Border.BorderThicknessProperty, new TemplateBindingExtension(Control.BorderThicknessProperty));
            bdr.SetValue(Border.CornerRadiusProperty, new CornerRadius(6));
            bdr.SetValue(Border.PaddingProperty, new TemplateBindingExtension(Control.PaddingProperty));
            var cp = new FrameworkElementFactory(typeof(ContentPresenter));
            cp.SetValue(FrameworkElement.HorizontalAlignmentProperty, HorizontalAlignment.Center);
            cp.SetValue(FrameworkElement.VerticalAlignmentProperty, VerticalAlignment.Center);
            bdr.AppendChild(cp);
            tpl.VisualTree = bdr;
            var tr = new Trigger { Property = UIElement.IsMouseOverProperty, Value = true };
            tr.Setters.Add(new Setter(Border.BackgroundProperty, hoverBg, "BtnBdr"));
            if (hoverBorderBrush is not null)
                tr.Setters.Add(new Setter(Border.BorderBrushProperty, hoverBorderBrush, "BtnBdr"));
            tpl.Triggers.Add(tr);
            var trPress = new Trigger { Property = System.Windows.Controls.Primitives.ButtonBase.IsPressedProperty, Value = true };
            trPress.Setters.Add(new Setter(Border.BackgroundProperty, pressedBg, "BtnBdr"));
            tpl.Triggers.Add(trPress);
            st.Setters.Add(new Setter(Control.TemplateProperty, tpl));
            return st;
        }
        var primaryHover = new SolidColorBrush(dark ? Color.FromRgb(108, 208, 255) : Color.FromRgb(26, 120, 204));
        var primaryPress = new SolidColorBrush(dark ? Color.FromRgb(56, 176, 240) : Color.FromRgb(0, 86, 162));
        var secHover = new SolidColorBrush(dark ? Color.FromArgb(42, 255, 255, 255) : Color.FromArgb(24, 0, 0, 0));
        var secPress = new SolidColorBrush(dark ? Color.FromArgb(22, 255, 255, 255) : Color.FromArgb(38, 0, 0, 0));
        var secHoverBd = new SolidColorBrush(dark ? Color.FromArgb(65, 255, 255, 255) : Color.FromArgb(48, 0, 0, 0));
        Resources["PrimaryBtnStyle"] = MakeBtn(acc, primaryHover, primaryPress, accFg, null, null);
        Resources["SecondaryBtnStyle"] = MakeBtn(cardBg, secHover, secPress, fg, bd, secHoverBd);

        // ToggleSwitch style
        var ts = new Style(typeof(CheckBox));
        ts.Setters.Add(new Setter(Control.CursorProperty, Cursors.Hand));
        var tsTpl = new ControlTemplate(typeof(CheckBox));
        var track = new FrameworkElementFactory(typeof(Border));
        track.Name = "Track";
        track.SetValue(FrameworkElement.WidthProperty, 44.0);
        track.SetValue(FrameworkElement.HeightProperty, 22.0);
        track.SetValue(Border.CornerRadiusProperty, new CornerRadius(11));
        track.SetValue(Border.BorderThicknessProperty, new Thickness(1.2));
        track.SetValue(Border.BorderBrushProperty, sub);
        track.SetValue(Border.BackgroundProperty, Brushes.Transparent);
        var thumb = new FrameworkElementFactory(typeof(Ellipse));
        thumb.Name = "Thumb";
        thumb.SetValue(FrameworkElement.WidthProperty, 13.0);
        thumb.SetValue(FrameworkElement.HeightProperty, 13.0);
        thumb.SetValue(Shape.FillProperty, sub);
        thumb.SetValue(FrameworkElement.HorizontalAlignmentProperty, HorizontalAlignment.Left);
        thumb.SetValue(FrameworkElement.VerticalAlignmentProperty, VerticalAlignment.Center);
        thumb.SetValue(FrameworkElement.MarginProperty, new Thickness(4, 0, 0, 0));
        track.AppendChild(thumb);
        tsTpl.VisualTree = track;
        var tsChk = new Trigger { Property = System.Windows.Controls.Primitives.ToggleButton.IsCheckedProperty, Value = true };
        tsChk.Setters.Add(new Setter(Border.BackgroundProperty, acc, "Track"));
        tsChk.Setters.Add(new Setter(Border.BorderBrushProperty, acc, "Track"));
        tsChk.Setters.Add(new Setter(Shape.FillProperty, accFg, "Thumb"));
        tsChk.Setters.Add(new Setter(FrameworkElement.HorizontalAlignmentProperty, HorizontalAlignment.Right, "Thumb"));
        tsChk.Setters.Add(new Setter(FrameworkElement.MarginProperty, new Thickness(0, 0, 4, 0), "Thumb"));
        tsTpl.Triggers.Add(tsChk);
        ts.Setters.Add(new Setter(Control.TemplateProperty, tsTpl));
        Resources["ToggleSwitchStyle"] = ts;

        // FluentCheckBox style (rounded box + crisp checkmark)
        var fc = new Style(typeof(CheckBox));
        fc.Setters.Add(new Setter(Control.ForegroundProperty, fg));
        fc.Setters.Add(new Setter(Control.FontSizeProperty, 12.0));
        fc.Setters.Add(new Setter(Control.CursorProperty, Cursors.Hand));
        var fcTpl = new ControlTemplate(typeof(CheckBox));
        var fcRow = new FrameworkElementFactory(typeof(StackPanel));
        fcRow.SetValue(StackPanel.OrientationProperty, Orientation.Horizontal);
        var fcBox = new FrameworkElementFactory(typeof(Border));
        fcBox.Name = "Box";
        fcBox.SetValue(FrameworkElement.WidthProperty, 16.0);
        fcBox.SetValue(FrameworkElement.HeightProperty, 16.0);
        fcBox.SetValue(Border.CornerRadiusProperty, new CornerRadius(4));
        fcBox.SetValue(Border.BorderThicknessProperty, new Thickness(1.0));
        fcBox.SetValue(Border.BorderBrushProperty, sub);
        fcBox.SetValue(Border.BackgroundProperty, Brushes.Transparent);
        var fcChk = new FrameworkElementFactory(typeof(System.Windows.Shapes.Path));
        fcChk.Name = "Check";
        fcChk.SetValue(System.Windows.Shapes.Path.DataProperty, Geometry.Parse("M 0,3.5 L 3,6.5 L 8.5,0.5"));
        fcChk.SetValue(Shape.StrokeProperty, accFg);
        fcChk.SetValue(Shape.StrokeThicknessProperty, 1.7);
        fcChk.SetValue(Shape.StrokeStartLineCapProperty, PenLineCap.Round);
        fcChk.SetValue(Shape.StrokeEndLineCapProperty, PenLineCap.Round);
        fcChk.SetValue(Shape.StrokeLineJoinProperty, PenLineJoin.Round);
        fcChk.SetValue(FrameworkElement.HorizontalAlignmentProperty, HorizontalAlignment.Center);
        fcChk.SetValue(FrameworkElement.VerticalAlignmentProperty, VerticalAlignment.Center);
        fcChk.SetValue(UIElement.VisibilityProperty, Visibility.Collapsed);
        fcBox.AppendChild(fcChk);
        fcRow.AppendChild(fcBox);
        var fcCp = new FrameworkElementFactory(typeof(ContentPresenter));
        fcCp.SetValue(FrameworkElement.MarginProperty, new Thickness(8, 0, 0, 0));
        fcCp.SetValue(FrameworkElement.VerticalAlignmentProperty, VerticalAlignment.Center);
        fcRow.AppendChild(fcCp);
        fcTpl.VisualTree = fcRow;
        var fcOn = new Trigger { Property = System.Windows.Controls.Primitives.ToggleButton.IsCheckedProperty, Value = true };
        fcOn.Setters.Add(new Setter(Border.BackgroundProperty, acc, "Box"));
        fcOn.Setters.Add(new Setter(Border.BorderBrushProperty, acc, "Box"));
        fcOn.Setters.Add(new Setter(UIElement.VisibilityProperty, Visibility.Visible, "Check"));
        fcTpl.Triggers.Add(fcOn);
        fc.Setters.Add(new Setter(Control.TemplateProperty, fcTpl));
        Resources["FluentCheckStyle"] = fc;

        // TextBox style (rounded corners!)
        var tb = new Style(typeof(TextBox));
        tb.Setters.Add(new Setter(Control.BackgroundProperty, cardBg));
        tb.Setters.Add(new Setter(Control.ForegroundProperty, fg));
        tb.Setters.Add(new Setter(Control.BorderBrushProperty, bd));
        tb.Setters.Add(new Setter(Control.BorderThicknessProperty, new Thickness(1)));
        tb.Setters.Add(new Setter(System.Windows.Controls.Primitives.TextBoxBase.CaretBrushProperty, fg));
        var tbTpl = new ControlTemplate(typeof(TextBox));
        var tbBdr = new FrameworkElementFactory(typeof(Border));
        tbBdr.SetValue(Border.BackgroundProperty, new TemplateBindingExtension(Control.BackgroundProperty));
        tbBdr.SetValue(Border.BorderBrushProperty, new TemplateBindingExtension(Control.BorderBrushProperty));
        tbBdr.SetValue(Border.BorderThicknessProperty, new TemplateBindingExtension(Control.BorderThicknessProperty));
        tbBdr.SetValue(Border.CornerRadiusProperty, new CornerRadius(6));
        var tbScroll = new FrameworkElementFactory(typeof(ScrollViewer));
        tbScroll.Name = "PART_ContentHost";
        tbScroll.SetValue(FrameworkElement.VerticalAlignmentProperty, VerticalAlignment.Center);
        tbBdr.AppendChild(tbScroll);
        tbTpl.VisualTree = tbBdr;
        tb.Setters.Add(new Setter(Control.TemplateProperty, tbTpl));
        Resources["FluentTextBoxStyle"] = tb;

        // Win11 Fluent dark/light ComboBox & ComboBoxItem (chevron + left accent pill)
        var popBg = new SolidColorBrush(dark ? Color.FromRgb(44, 44, 46) : Colors.White);
        var cbSubtleBorder = new SolidColorBrush(dark ? Color.FromArgb(26, 255, 255, 255) : Color.FromArgb(22, 0, 0, 0));
        var cbItemStyle = new Style(typeof(ComboBoxItem));
        cbItemStyle.Setters.Add(new Setter(Control.ForegroundProperty, fg));
        cbItemStyle.Setters.Add(new Setter(Control.BackgroundProperty, Brushes.Transparent));
        cbItemStyle.Setters.Add(new Setter(FrameworkElement.MinHeightProperty, 32.0));
        cbItemStyle.Setters.Add(new Setter(Control.PaddingProperty, new Thickness(12, 0, 12, 0)));
        cbItemStyle.Setters.Add(new Setter(Control.CursorProperty, Cursors.Hand));
        var cbiTpl = new ControlTemplate(typeof(ComboBoxItem));
        var cbiBdr = new FrameworkElementFactory(typeof(Border));
        cbiBdr.Name = "Bd";
        cbiBdr.SetValue(Border.BackgroundProperty, new TemplateBindingExtension(Control.BackgroundProperty));
        cbiBdr.SetValue(Border.CornerRadiusProperty, new CornerRadius(4));
        cbiBdr.SetValue(Border.MarginProperty, new Thickness(4, 1, 4, 1));
        var cbiGrid = new FrameworkElementFactory(typeof(Grid));
        var cbiPill = new FrameworkElementFactory(typeof(Border));
        cbiPill.Name = "SelPill";
        cbiPill.SetValue(FrameworkElement.WidthProperty, 3.0);
        cbiPill.SetValue(FrameworkElement.HeightProperty, 16.0);
        cbiPill.SetValue(Border.CornerRadiusProperty, new CornerRadius(1.5));
        cbiPill.SetValue(Border.BackgroundProperty, acc);
        cbiPill.SetValue(FrameworkElement.HorizontalAlignmentProperty, HorizontalAlignment.Left);
        cbiPill.SetValue(FrameworkElement.VerticalAlignmentProperty, VerticalAlignment.Center);
        cbiPill.SetValue(UIElement.VisibilityProperty, Visibility.Collapsed);
        cbiGrid.AppendChild(cbiPill);
        var cbiCp = new FrameworkElementFactory(typeof(ContentPresenter));
        cbiCp.SetValue(FrameworkElement.MarginProperty, new TemplateBindingExtension(Control.PaddingProperty));
        cbiCp.SetValue(FrameworkElement.HorizontalAlignmentProperty, new TemplateBindingExtension(Control.HorizontalContentAlignmentProperty));
        cbiCp.SetValue(FrameworkElement.VerticalAlignmentProperty, VerticalAlignment.Center);
        cbiGrid.AppendChild(cbiCp);
        cbiBdr.AppendChild(cbiGrid);
        cbiTpl.VisualTree = cbiBdr;
        var cbiHv = new Trigger { Property = UIElement.IsMouseOverProperty, Value = true };
        cbiHv.Setters.Add(new Setter(Border.BackgroundProperty, hv, "Bd"));
        cbiTpl.Triggers.Add(cbiHv);
        var cbiSel = new Trigger { Property = ComboBoxItem.IsSelectedProperty, Value = true };
        cbiSel.Setters.Add(new Setter(Border.BackgroundProperty, hv, "Bd"));
        cbiSel.Setters.Add(new Setter(UIElement.VisibilityProperty, Visibility.Visible, "SelPill"));
        cbiTpl.Triggers.Add(cbiSel);
        cbItemStyle.Setters.Add(new Setter(Control.TemplateProperty, cbiTpl));
        Resources[typeof(ComboBoxItem)] = cbItemStyle;

        var cbStyle = new Style(typeof(ComboBox));
        cbStyle.Setters.Add(new Setter(Control.BackgroundProperty, cardBg));
        cbStyle.Setters.Add(new Setter(Control.ForegroundProperty, fg));
        cbStyle.Setters.Add(new Setter(Control.BorderBrushProperty, cbSubtleBorder));
        cbStyle.Setters.Add(new Setter(Control.BorderThicknessProperty, new Thickness(1)));
        cbStyle.Setters.Add(new Setter(Control.FontSizeProperty, 13.0));
        cbStyle.Setters.Add(new Setter(Control.CursorProperty, Cursors.Hand));
        var cbTpl = new ControlTemplate(typeof(ComboBox));
        var cbRoot = new FrameworkElementFactory(typeof(Grid));
        var cbToggle = new FrameworkElementFactory(typeof(System.Windows.Controls.Primitives.ToggleButton));
        cbToggle.Name = "ToggleButton";
        cbToggle.SetValue(System.Windows.Controls.Primitives.ToggleButton.IsCheckedProperty,
            new System.Windows.Data.Binding("IsDropDownOpen") { RelativeSource = System.Windows.Data.RelativeSource.TemplatedParent, Mode = System.Windows.Data.BindingMode.TwoWay });
        cbToggle.SetValue(Control.FocusableProperty, false);
        cbToggle.SetValue(System.Windows.Controls.Primitives.ButtonBase.ClickModeProperty, ClickMode.Press);
        var tglTpl = new ControlTemplate(typeof(System.Windows.Controls.Primitives.ToggleButton));
        var tglBdr = new FrameworkElementFactory(typeof(Border));
        tglBdr.Name = "MainBdr";
        tglBdr.SetValue(Border.BackgroundProperty, cardBg);
        tglBdr.SetValue(Border.BorderBrushProperty, cbSubtleBorder);
        tglBdr.SetValue(Border.BorderThicknessProperty, new Thickness(1));
        tglBdr.SetValue(Border.CornerRadiusProperty, new CornerRadius(6));
        tglTpl.VisualTree = tglBdr;
        var tglHv = new Trigger { Property = UIElement.IsMouseOverProperty, Value = true };
        tglHv.Setters.Add(new Setter(Border.BackgroundProperty, hv, "MainBdr"));
        tglTpl.Triggers.Add(tglHv);
        cbToggle.SetValue(Control.TemplateProperty, tglTpl);
        cbRoot.AppendChild(cbToggle);

        var cbContent = new FrameworkElementFactory(typeof(ContentPresenter));
        cbContent.Name = "ContentSite";
        cbContent.SetValue(UIElement.IsHitTestVisibleProperty, false);
        cbContent.SetValue(ContentPresenter.ContentProperty, new TemplateBindingExtension(ComboBox.SelectionBoxItemProperty));
        cbContent.SetValue(ContentPresenter.ContentTemplateProperty, new TemplateBindingExtension(ComboBox.SelectionBoxItemTemplateProperty));
        cbContent.SetValue(FrameworkElement.HorizontalAlignmentProperty, new TemplateBindingExtension(Control.HorizontalContentAlignmentProperty));
        cbContent.SetValue(FrameworkElement.VerticalAlignmentProperty, VerticalAlignment.Center);
        cbContent.SetValue(FrameworkElement.MarginProperty, new Thickness(12, 0, 28, 0));
        cbRoot.AppendChild(cbContent);

        var cbArrow = new FrameworkElementFactory(typeof(TextBlock));
        cbArrow.Name = "CbArrow";
        cbArrow.SetValue(TextBlock.TextProperty, "\uE70D");
        cbArrow.SetValue(TextBlock.FontFamilyProperty, new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets"));
        cbArrow.SetValue(TextBlock.FontSizeProperty, 10.0);
        cbArrow.SetValue(TextBlock.ForegroundProperty, sub);
        cbArrow.SetValue(FrameworkElement.HorizontalAlignmentProperty, HorizontalAlignment.Right);
        cbArrow.SetValue(FrameworkElement.VerticalAlignmentProperty, VerticalAlignment.Center);
        cbArrow.SetValue(FrameworkElement.MarginProperty, new Thickness(0, 0, 10, 0));
        cbArrow.SetValue(UIElement.IsHitTestVisibleProperty, false);
        cbRoot.AppendChild(cbArrow);

        var cbPopup = new FrameworkElementFactory(typeof(System.Windows.Controls.Primitives.Popup));
        cbPopup.Name = "Popup";
        cbPopup.SetValue(System.Windows.Controls.Primitives.Popup.PlacementProperty, System.Windows.Controls.Primitives.PlacementMode.Bottom);
        cbPopup.SetValue(System.Windows.Controls.Primitives.Popup.IsOpenProperty, new TemplateBindingExtension(ComboBox.IsDropDownOpenProperty));
        cbPopup.SetValue(System.Windows.Controls.Primitives.Popup.AllowsTransparencyProperty, true);
        cbPopup.SetValue(Control.FocusableProperty, false);
        cbPopup.SetValue(System.Windows.Controls.Primitives.Popup.PopupAnimationProperty, System.Windows.Controls.Primitives.PopupAnimation.Slide);
        var popBdr = new FrameworkElementFactory(typeof(Border));
        popBdr.Name = "PopBorder";
        popBdr.SetValue(FrameworkElement.MinWidthProperty, new TemplateBindingExtension(FrameworkElement.ActualWidthProperty));
        popBdr.SetValue(Border.BackgroundProperty, popBg);
        popBdr.SetValue(Border.BorderBrushProperty, cbSubtleBorder);
        popBdr.SetValue(Border.BorderThicknessProperty, new Thickness(1));
        popBdr.SetValue(Border.CornerRadiusProperty, new CornerRadius(8));
        popBdr.SetValue(Border.PaddingProperty, new Thickness(0, 3, 0, 3));
        popBdr.SetValue(FrameworkElement.MarginProperty, new Thickness(0, 2, 0, 0));
        var popItems = new FrameworkElementFactory(typeof(StackPanel));
        popItems.SetValue(Panel.IsItemsHostProperty, true);
        popBdr.AppendChild(popItems);
        cbPopup.AppendChild(popBdr);
        cbRoot.AppendChild(cbPopup);
        cbTpl.VisualTree = cbRoot;
        var cbOpenArrow = new Trigger { Property = ComboBox.IsDropDownOpenProperty, Value = true };
        cbOpenArrow.Setters.Add(new Setter(TextBlock.TextProperty, "\uE70E", "CbArrow"));
        cbTpl.Triggers.Add(cbOpenArrow);
        cbStyle.Setters.Add(new Setter(Control.TemplateProperty, cbTpl));
        Resources[typeof(ComboBox)] = cbStyle;

        // Clean Fluent ContextMenu, MenuItem, & Separator (native acrylic + zero white gutter)
        var menuBorder = (Brush)Resources["MenuBorderBrush"];
        var cm = new Style(typeof(ContextMenu));
        var cmTpl = new ControlTemplate(typeof(ContextMenu));
        var cmBdr = new FrameworkElementFactory(typeof(Border));
        cmBdr.Name = "MenuBorder";
        cmBdr.SetValue(Border.BackgroundProperty, menuBg);
        cmBdr.SetValue(Border.BorderBrushProperty, menuBorder);
        cmBdr.SetValue(Border.BorderThicknessProperty, new Thickness(1));
        cmBdr.SetValue(Border.CornerRadiusProperty, new CornerRadius(8));
        cmBdr.SetValue(Border.PaddingProperty, new Thickness(4));
        var cmItems = new FrameworkElementFactory(typeof(StackPanel));
        cmItems.SetValue(Panel.IsItemsHostProperty, true);
        cmBdr.AppendChild(cmItems);
        cmTpl.VisualTree = cmBdr;
        cm.Setters.Add(new Setter(Control.TemplateProperty, cmTpl));
        cm.Setters.Add(new Setter(Control.ForegroundProperty, fg));
        cm.Setters.Add(new Setter(Control.FontSizeProperty, 13.0));
        cm.Setters.Add(new Setter(TextOptions.TextFormattingModeProperty, TextFormattingMode.Display));
        cm.Setters.Add(new Setter(FrameworkElement.UseLayoutRoundingProperty, true));
        Resources["FluentContextMenuStyle"] = cm;

        var sepStyle = new Style(typeof(Separator));
        var sepTpl = new ControlTemplate(typeof(Separator));
        var sepRect = new FrameworkElementFactory(typeof(Border));
        sepRect.SetValue(FrameworkElement.HeightProperty, 1.0);
        sepRect.SetValue(Border.BackgroundProperty, bd);
        sepRect.SetValue(FrameworkElement.MarginProperty, new Thickness(8, 4, 8, 4));
        sepTpl.VisualTree = sepRect;
        sepStyle.Setters.Add(new Setter(Control.TemplateProperty, sepTpl));
        Resources[typeof(Separator)] = sepStyle;
        Resources[MenuItem.SeparatorStyleKey] = sepStyle;

        var miStyle = new Style(typeof(MenuItem));
        miStyle.Setters.Add(new Setter(Control.ForegroundProperty, fg));
        miStyle.Setters.Add(new Setter(Control.BackgroundProperty, Brushes.Transparent));
        miStyle.Setters.Add(new Setter(Control.PaddingProperty, new Thickness(10, 8, 16, 9)));
        miStyle.Setters.Add(new Setter(Control.CursorProperty, Cursors.Hand));
        var miTpl = new ControlTemplate(typeof(MenuItem));
        var miBdr = new FrameworkElementFactory(typeof(Border));
        miBdr.Name = "Bd";
        miBdr.SetValue(Border.BackgroundProperty, new SolidColorBrush(Color.FromArgb(1, 0, 0, 0)));
        miBdr.SetValue(Border.CornerRadiusProperty, new CornerRadius(4));
        miBdr.SetValue(Border.MarginProperty, new Thickness(1));
        miBdr.SetValue(Border.PaddingProperty, new TemplateBindingExtension(Control.PaddingProperty));
        var miGrid = new FrameworkElementFactory(typeof(Grid));
        var colIcon = new FrameworkElementFactory(typeof(ColumnDefinition));
        colIcon.SetValue(ColumnDefinition.WidthProperty, new GridLength(24));
        var colTxt = new FrameworkElementFactory(typeof(ColumnDefinition));
        colTxt.SetValue(ColumnDefinition.WidthProperty, new GridLength(1, GridUnitType.Star));
        var colArr = new FrameworkElementFactory(typeof(ColumnDefinition));
        colArr.SetValue(ColumnDefinition.WidthProperty, GridLength.Auto);
        miGrid.AppendChild(colIcon); miGrid.AppendChild(colTxt); miGrid.AppendChild(colArr);
        var miIcon = new FrameworkElementFactory(typeof(ContentPresenter));
        miIcon.SetValue(ContentPresenter.ContentSourceProperty, "Icon");
        miIcon.SetValue(Grid.ColumnProperty, 0);
        miIcon.SetValue(FrameworkElement.HorizontalAlignmentProperty, HorizontalAlignment.Left);
        miIcon.SetValue(FrameworkElement.VerticalAlignmentProperty, VerticalAlignment.Center);
        miGrid.AppendChild(miIcon);
        var miHeader = new FrameworkElementFactory(typeof(ContentPresenter));
        miHeader.SetValue(ContentPresenter.ContentSourceProperty, "Header");
        miHeader.SetValue(Grid.ColumnProperty, 1);
        miHeader.SetValue(FrameworkElement.MarginProperty, new Thickness(6, 0, 12, 2));
        miHeader.SetValue(FrameworkElement.VerticalAlignmentProperty, VerticalAlignment.Center);
        miGrid.AppendChild(miHeader);
        var miArr = new FrameworkElementFactory(typeof(TextBlock));
        miArr.Name = "SubArrow";
        miArr.SetValue(TextBlock.TextProperty, "\uE76C");
        miArr.SetValue(TextBlock.FontFamilyProperty, new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets"));
        miArr.SetValue(TextBlock.FontSizeProperty, 10.0);
        miArr.SetValue(TextBlock.ForegroundProperty, sub);
        miArr.SetValue(Grid.ColumnProperty, 2);
        miArr.SetValue(FrameworkElement.VerticalAlignmentProperty, VerticalAlignment.Center);
        miArr.SetValue(UIElement.VisibilityProperty, Visibility.Collapsed);
        miGrid.AppendChild(miArr);
        var miSub = new FrameworkElementFactory(typeof(System.Windows.Controls.Primitives.Popup));
        miSub.Name = "PART_Popup";
        miSub.SetValue(System.Windows.Controls.Primitives.Popup.PlacementProperty, System.Windows.Controls.Primitives.PlacementMode.Right);
        miSub.SetValue(System.Windows.Controls.Primitives.Popup.IsOpenProperty, new TemplateBindingExtension(MenuItem.IsSubmenuOpenProperty));
        miSub.SetValue(System.Windows.Controls.Primitives.Popup.AllowsTransparencyProperty, true);
        miSub.SetValue(System.Windows.Controls.Primitives.Popup.PopupAnimationProperty, System.Windows.Controls.Primitives.PopupAnimation.None);
        miSub.SetValue(Control.FocusableProperty, false);
        var subBdr = new FrameworkElementFactory(typeof(Border));
        subBdr.Name = "SubMenuBorder";
        subBdr.SetValue(Border.BackgroundProperty, menuBg);
        subBdr.SetValue(Border.BorderBrushProperty, menuBorder);
        subBdr.SetValue(Border.BorderThicknessProperty, new Thickness(1));
        subBdr.SetValue(Border.CornerRadiusProperty, new CornerRadius(8));
        subBdr.SetValue(Border.PaddingProperty, new Thickness(4));
        var subStack = new FrameworkElementFactory(typeof(StackPanel));
        subStack.SetValue(Panel.IsItemsHostProperty, true);
        subBdr.AppendChild(subStack);
        miSub.AppendChild(subBdr);
        miGrid.AppendChild(miSub);
        miBdr.AppendChild(miGrid);
        miTpl.VisualTree = miBdr;
        var miHv = new Trigger { Property = MenuItem.IsHighlightedProperty, Value = true };
        miHv.Setters.Add(new Setter(Border.BackgroundProperty, hv, "Bd"));
        miTpl.Triggers.Add(miHv);
        var miOver = new Trigger { Property = UIElement.IsMouseOverProperty, Value = true };
        miOver.Setters.Add(new Setter(Border.BackgroundProperty, hv, "Bd"));
        miTpl.Triggers.Add(miOver);
        var miHasSub = new Trigger { Property = MenuItem.RoleProperty, Value = MenuItemRole.SubmenuHeader };
        miHasSub.Setters.Add(new Setter(UIElement.VisibilityProperty, Visibility.Visible, "SubArrow"));
        miTpl.Triggers.Add(miHasSub);
        var miDis = new Trigger { Property = UIElement.IsEnabledProperty, Value = false };
        miDis.Setters.Add(new Setter(UIElement.OpacityProperty, 0.45));
        miTpl.Triggers.Add(miDis);
        miStyle.Setters.Add(new Setter(Control.TemplateProperty, miTpl));
        Resources[typeof(MenuItem)] = miStyle;

        // Sleek 6px Fluent pill ScrollBar (replaces default bright white Aero scrollbar)
        string thumbHex = dark ? "#5FFFFFFF" : "#5A000000";
        string thumbHoverHex = dark ? "#91FFFFFF" : "#87000000";
        string sbXaml = $@"
<Style xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation' TargetType='ScrollBar'>
  <Setter Property='Width' Value='8'/>
  <Setter Property='MinWidth' Value='8'/>
  <Setter Property='Background' Value='Transparent'/>
  <Setter Property='Template'>
    <Setter.Value>
      <ControlTemplate TargetType='ScrollBar'>
        <Grid Background='Transparent'>
          <Track Name='PART_Track' IsDirectionReversed='True'>
            <Track.Thumb>
              <Thumb>
                <Thumb.Template>
                  <ControlTemplate TargetType='Thumb'>
                    <Border Name='Tb' Background='{thumbHex}' CornerRadius='3' Margin='1,2,1,2'/>
                    <ControlTemplate.Triggers>
                      <Trigger Property='IsMouseOver' Value='True'>
                        <Setter TargetName='Tb' Property='Background' Value='{thumbHoverHex}'/>
                      </Trigger>
                    </ControlTemplate.Triggers>
                  </ControlTemplate>
                </Thumb.Template>
              </Thumb>
            </Track.Thumb>
          </Track>
        </Grid>
      </ControlTemplate>
    </Setter.Value>
  </Setter>
</Style>";
        Resources[typeof(System.Windows.Controls.Primitives.ScrollBar)] =
            (Style)System.Windows.Markup.XamlReader.Parse(sbXaml);
    }

    // ---- Window Hook (keep maximize above taskbar) ----
    private IntPtr WndProc(IntPtr hwnd, int msg, IntPtr wParam, IntPtr lParam, ref bool handled)
    {
        if (msg == NativeMethods.WM_GETMINMAXINFO)
        {
            NativeMethods.ApplyMaximizeWorkArea(hwnd, lParam, _isFullscreen);
            handled = true;
        }
        return IntPtr.Zero;
    }

    // ---- Context Menu Events ----
    private void RootGrid_ContextMenuOpening(object sender, ContextMenuEventArgs e)
    {
        if (!IsActiveViewerPage()) e.Handled = true;
    }

    private void MainContextMenu_Opened(object sender, RoutedEventArgs e)
    {
        _menuOpen = true;
        _idleTimer.Stop();
        SetChromeVisible(true);
        bool dark = AppPrefs.Current.Theme == "dark";
        bool trans = AppPrefs.Current.Transparency;
        bool nativeAcrylic = NativeMethods.ApplyAcrylic(MainContextMenu, dark, trans);
        if (MainContextMenu.Template.FindName("MenuBorder", MainContextMenu) is Border bdr)
        {
            bdr.Background = nativeAcrylic
                ? new SolidColorBrush(dark ? Color.FromArgb(165, 32, 32, 36) : Color.FromArgb(190, 249, 249, 249))
                : (Brush)Resources["MenuBgBrush"];
        }
    }

    private void MiSetAs_SubmenuOpened(object sender, RoutedEventArgs e)
    {
        bool dark = AppPrefs.Current.Theme == "dark";
        bool trans = AppPrefs.Current.Transparency;
        Dispatcher.BeginInvoke(() =>
        {
            if (MiSetAs.Template.FindName("PART_Popup", MiSetAs) is System.Windows.Controls.Primitives.Popup pop && pop.Child is Border bdr)
            {
                bool nativeAcrylic = NativeMethods.ApplyAcrylic(bdr, dark, trans);
                bdr.Background = nativeAcrylic
                    ? new SolidColorBrush(dark ? Color.FromArgb(165, 32, 32, 36) : Color.FromArgb(190, 249, 249, 249))
                    : (Brush)Resources["MenuBgBrush"];
            }
        }, DispatcherPriority.Loaded);
    }

    private void MainContextMenu_Closed(object sender, RoutedEventArgs e) { _menuOpen = false; if (!_pointerInside && CurrentPath is not null) SetChromeVisible(false); }

    // ---- Menu Actions ----
    private void Open_Click(object sender, RoutedEventArgs e)
    {
        var dlg = new OpenFileDialog
        {
            Title = "Open image",
            Filter = "Images|*.jpg;*.jpeg;*.jfif;*.png;*.gif;*.bmp;*.webp;*.ico;*.tif;*.tiff;*.heic;*.heif;*.avif;*.cr2;*.cr3;*.nef;*.arw;*.dng;*.orf;*.rw2;*.raf|All files|*.*",
            InitialDirectory = Directory.Exists(AppPrefs.Current.LastDir) ? AppPrefs.Current.LastDir : ""
        };
        if (dlg.ShowDialog(this) == true)
        {
            AppPrefs.Current.LastDir = System.IO.Path.GetDirectoryName(dlg.FileName) ?? "";
            AppPrefs.Current.Save();
            OpenFile(System.IO.Path.GetFullPath(dlg.FileName));
        }
    }

    private void SaveAs_Click(object sender, RoutedEventArgs e)
    {
        if (CurrentPath is not { } path) return;
        var dlg = new SaveFileDialog
        {
            Title = "Save as",
            FileName = System.IO.Path.GetFileName(path),
            Filter = "PNG|*.png|JPEG|*.jpg|BMP|*.bmp|TIFF|*.tif|All files|*.*",
            InitialDirectory = System.IO.Path.GetDirectoryName(path) ?? ""
        };
        if (dlg.ShowDialog(this) != true) return;
        try
        {
            if (string.Equals(System.IO.Path.GetExtension(dlg.FileName), System.IO.Path.GetExtension(path), StringComparison.OrdinalIgnoreCase))
                File.Copy(path, dlg.FileName, overwrite: true);
            else if (PhotoImage.Source is BitmapSource bs)
                MediaHelper.SaveBitmap(bs, dlg.FileName);
            AppPrefs.Current.LastDir = System.IO.Path.GetDirectoryName(dlg.FileName) ?? "";
            AppPrefs.Current.Save();
            ShowToast("\uE73E", "Saved");
        }
        catch (Exception ex) { MessageBox.Show(this, ex.Message, "Viewer"); }
    }

    private void Print_Click(object sender, RoutedEventArgs e)
    {
        if (PhotoImage.Source is not BitmapSource bs) return;
        var dlg = new PrintDialog();
        if (dlg.ShowDialog() == true)
        {
            var img = new Image { Source = bs, Stretch = Stretch.Uniform, Width = dlg.PrintableAreaWidth, Height = dlg.PrintableAreaHeight };
            dlg.PrintVisual(img, System.IO.Path.GetFileName(CurrentPath) ?? "Image");
        }
    }

    private void Copy_Click(object sender, RoutedEventArgs e)
    {
        if (PhotoImage.Source is not BitmapSource bs || CurrentPath is null) return;
        var data = new DataObject();
        data.SetImage(bs);
        data.SetFileDropList([CurrentPath]);
        Clipboard.SetDataObject(data, true);
        ShowToast("\uE73E", "Copied");
    }

    private void CopyPath_Click(object sender, RoutedEventArgs e)
    {
        if (CurrentPath is null) return;
        Clipboard.SetText($"\"{CurrentPath}\"");
        ShowToast("\uE73E", "Path copied");
    }

    private async void Wallpaper_Click(object sender, RoutedEventArgs e)
    {
        if (CurrentPath is not { } path) return;
        try
        {
            string compatible = MediaHelper.EnsureWindowsCompatible(path);
            await Task.Run(() => NativeMethods.SetWallpaper(compatible));
            ShowToast("\uE73E", "Background set");
        }
        catch (Exception ex) { MessageBox.Show(this, ex.Message, "Viewer"); }
    }

    private async void LockScreen_Click(object sender, RoutedEventArgs e)
    {
        if (CurrentPath is not { } path) return;
        try
        {
            string compatible = MediaHelper.EnsureWindowsCompatible(path);
            StorageFile sf = await StorageFile.GetFileFromPathAsync(compatible);
            bool ok = await UserProfilePersonalizationSettings.Current.TrySetLockScreenImageAsync(sf);
            ShowToast(ok ? "\uE73E" : "\uE783", ok ? "Lock screen set" : "Windows rejected the lock screen");
        }
        catch (Exception ex) { MessageBox.Show(this, ex.Message, "Viewer"); }
    }

    private void FileInfo_Click(object sender, RoutedEventArgs e)
    {
        if (CurrentPath is not { } path) return;
        var sections = MediaHelper.ReadMetadata(path, _realW, _realH);
        bool dark = AppPrefs.Current.Theme == "dark";
        bool trans = AppPrefs.Current.Transparency;

        var dlg = new Window
        {
            Owner = this,
            Title = "File info",
            Width = 480,
            SizeToContent = SizeToContent.Height,
            MaxHeight = SystemParameters.WorkArea.Height * 0.8,
            WindowStartupLocation = WindowStartupLocation.CenterOwner,
            Background = Brushes.Transparent,
            ResizeMode = ResizeMode.NoResize,
            Icon = Icon
        };
        dlg.SourceInitialized += (_, _) =>
        {
            NativeMethods.InitWindowFrame(dlg);
            NativeMethods.ApplyMica(dlg, dark, trans);
        };

        var outer = new StackPanel { Margin = new Thickness(18, 14, 18, 16) };
        var allLines = new List<string>();

        foreach (var (secTitle, rows) in sections)
        {
            allLines.Add($"[{secTitle}]");
            outer.Children.Add(new TextBlock
            {
                Text = secTitle,
                FontSize = 12,
                FontWeight = FontWeights.SemiBold,
                Foreground = (Brush)Resources["FgBrush"],
                Margin = new Thickness(2, 6, 0, 5)
            });
            var card = new Border { Style = (Style)Resources["FluentCardStyle"], Padding = new Thickness(14, 10, 14, 10) };
            var grid = new Grid();
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(110) });
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            for (int r = 0; r < rows.Count; r++)
            {
                grid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
                var (k, v) = rows[r];
                allLines.Add($"{k}: {v}");
                var kl = new TextBlock { Text = k, FontSize = 12, Foreground = (Brush)Resources["SubBrush"], Margin = new Thickness(0, 2, 12, 2) };
                var vl = new TextBox
                {
                    Text = v, FontSize = 12, IsReadOnly = true, BorderThickness = new Thickness(0),
                    Background = Brushes.Transparent, Foreground = (Brush)Resources["FgBrush"],
                    TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 2, 0, 2), Padding = new Thickness(0)
                };
                Grid.SetRow(kl, r); Grid.SetColumn(kl, 0);
                Grid.SetRow(vl, r); Grid.SetColumn(vl, 1);
                grid.Children.Add(kl);
                grid.Children.Add(vl);
            }
            card.Child = grid;
            outer.Children.Add(card);
            allLines.Add("");
        }

        var btnRow = new DockPanel { Margin = new Thickness(0, 14, 0, 0) };
        var copyAll = new Button { Content = "Copy all", Style = (Style)Resources["SecondaryBtnStyle"] };
        copyAll.Click += (_, _) => { Clipboard.SetText(string.Join("\n", allLines).Trim()); ShowToast("\uE73E", "Info copied"); };
        DockPanel.SetDock(copyAll, Dock.Left);
        var closeBtn = new Button { Content = "Close", IsDefault = true, IsCancel = true, Style = (Style)Resources["SecondaryBtnStyle"], HorizontalAlignment = HorizontalAlignment.Right };
        closeBtn.Click += (_, _) => dlg.Close();
        btnRow.Children.Add(copyAll);
        btnRow.Children.Add(closeBtn);
        outer.Children.Add(btnRow);

        dlg.Content = new ScrollViewer { VerticalScrollBarVisibility = ScrollBarVisibility.Auto, HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled, Content = outer };
        dlg.ShowDialog();
    }

    private void OpenWith_Click(object sender, RoutedEventArgs e)
    {
        if (CurrentPath is { } path)
            Process.Start(new ProcessStartInfo("rundll32", $"shell32.dll,OpenAs_RunDLL \"{path}\"") { UseShellExecute = true });
    }

    private void OpenExplorer_Click(object sender, RoutedEventArgs e)
    {
        if (CurrentPath is { } path)
            Process.Start(new ProcessStartInfo("explorer.exe", $"/select,\"{path}\"") { UseShellExecute = true });
    }

    private void Delete_Click(object sender, RoutedEventArgs e)
    {
        if (CurrentPath is not { } path) return;
        if (AppPrefs.Current.ConfirmDelete &&
            MessageBox.Show(this, $"Move {System.IO.Path.GetFileName(path)} to the Recycle Bin?", "Delete", MessageBoxButton.YesNo, MessageBoxImage.Question) != MessageBoxResult.Yes)
            return;

        if (NativeMethods.MoveToRecycleBin(path))
        {
            _files.RemoveAt(_index);
            _index = _files.Count == 0 ? 0 : Math.Min(_index, _files.Count - 1);
            LoadCurrentImage();
        }
    }

    private void FadeInPage(UIElement target, params UIElement[] hideOthers)
    {
        foreach (var el in hideOthers)
        {
            el.BeginAnimation(OpacityProperty, null);
            el.Visibility = Visibility.Collapsed;
        }
        target.BeginAnimation(OpacityProperty, null);
        target.Opacity = 0;
        if (target.RenderTransform is TranslateTransform tt)
        {
            tt.BeginAnimation(TranslateTransform.YProperty, null);
            tt.Y = 16;
        }
        target.Visibility = Visibility.Visible;

        // Start animation after layout/decode completes so the first frame doesn't eat the fade
        Dispatcher.BeginInvoke(() =>
        {
            var ease = new CubicEase { EasingMode = EasingMode.EaseOut };
            var dur = TimeSpan.FromMilliseconds(220);
            target.BeginAnimation(OpacityProperty, new DoubleAnimation(0, 1, dur) { EasingFunction = ease });
            if (target.RenderTransform is TranslateTransform slide)
                slide.BeginAnimation(TranslateTransform.YProperty, new DoubleAnimation(16, 0, dur) { EasingFunction = ease });
        }, DispatcherPriority.Loaded);
    }

    private static void ShowPageInstant(UIElement target, params UIElement[] hideOthers)
    {
        foreach (var el in hideOthers)
        {
            el.BeginAnimation(OpacityProperty, null);
            el.Visibility = Visibility.Collapsed;
        }
        target.BeginAnimation(OpacityProperty, null);
        target.Opacity = 1;
        if (target.RenderTransform is TranslateTransform tt)
        {
            tt.BeginAnimation(TranslateTransform.YProperty, null);
            tt.Y = 0;
        }
        target.Visibility = Visibility.Visible;
    }

    // ---- Settings Page ----
    private void OpenSettings_Click(object sender, RoutedEventArgs e)
    {
        bool dark = AppPrefs.Current.Theme == "dark";
        bool trans = AppPrefs.Current.Transparency;
        RootGrid.Background = trans
            ? Brushes.Transparent
            : new SolidColorBrush(dark ? Color.FromRgb(32, 32, 32) : Color.FromRgb(243, 243, 243));
        if (trans) NativeMethods.ApplyMica(this, dark, true);
        FadeInPage(SettingsPage, ViewerPage, EditPage);
        UpdateTitleMeta();
        SetChromeVisible(true);
    }

    private void CloseSettings_Click(object sender, RoutedEventArgs e)
    {
        ShowPageInstant(ViewerPage, SettingsPage);
        UpdateTitleMeta();
        FitWindowToImage(_realW, _realH);
    }

    private bool _updatingFontCombo;

    private FontFamily ResolveFontFamily()
    {
        string name = AppPrefs.Current.FontFamily?.Trim() ?? "";
        if (string.IsNullOrEmpty(name))
            return SystemFonts.MessageFontFamily;

        // Supports either an installed font name (e.g. "Inter") or a .ttf/.otf file path
        if (File.Exists(name))
        {
            try
            {
                var gt = new GlyphTypeface(new Uri(name));
                string family = gt.FamilyNames.Values.FirstOrDefault() ?? "";
                string dir = System.IO.Path.GetDirectoryName(name)!;
                if (!string.IsNullOrEmpty(family))
                    return new FontFamily(new Uri(dir + System.IO.Path.DirectorySeparatorChar), $"./#{family}");
            }
            catch { }
        }
        return new FontFamily(name);
    }

    private void ApplyFont()
    {
        var ff = ResolveFontFamily();
        FontFamily = ff;
        MainContextMenu.FontFamily = ff;
        TitleLabel.DisplayFontFamily = ff;
        MetaLabel.DisplayFontFamily = ff;
    }

    private void SyncFontCombo()
    {
        _updatingFontCombo = true;
        string saved = AppPrefs.Current.FontFamily?.Trim() ?? "";
        int match = saved switch
        {
            "" => 0,
            "Segoe UI" => 1,
            "Segoe UI Variable Text" => 2,
            "Arial" => 3,
            "Consolas" => 4,
            _ => 5
        };
        FontCombo.SelectedIndex = match;
        _updatingFontCombo = false;
    }

    private void FontCombo_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!IsLoaded || _updatingFontCombo) return;
        int idx = FontCombo.SelectedIndex;
        if (idx == 5)
        {
            var dlg = new OpenFileDialog
            {
                Title = "Select a font file",
                Filter = "Font files|*.ttf;*.otf|All files|*.*"
            };
            if (dlg.ShowDialog(this) == true)
            {
                AppPrefs.Current.FontFamily = dlg.FileName;
                AppPrefs.Current.Save();
                ApplyFont();
            }
            else
            {
                SyncFontCombo();
            }
            return;
        }

        AppPrefs.Current.FontFamily = idx switch
        {
            1 => "Segoe UI",
            2 => "Segoe UI Variable Text",
            3 => "Arial",
            4 => "Consolas",
            _ => ""
        };
        AppPrefs.Current.Save();
        ApplyFont();
    }

    private void TitleModeCombo_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!IsLoaded) return;
        AppPrefs.Current.TitleMode = TitleModeCombo.SelectedIndex switch { 1 => "full", 2 => "app", _ => "minimal" };
        AppPrefs.Current.Save();
        UpdateTitleMeta();
    }

    private void ThemeCombo_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!IsLoaded) return;
        AppPrefs.Current.Theme = ThemeCombo.SelectedIndex == 0 ? "dark" : "light";
        AppPrefs.Current.Save();
        ApplyTheme();
    }

    private void TransToggle_Click(object sender, RoutedEventArgs e)
    {
        AppPrefs.Current.Transparency = TransToggle.IsChecked == true;
        TransLabel.Text = AppPrefs.Current.Transparency ? "On" : "Off";
        AppPrefs.Current.Save();
        ApplyTheme();
    }

    private void DelToggle_Click(object sender, RoutedEventArgs e)
    {
        AppPrefs.Current.ConfirmDelete = DelToggle.IsChecked == true;
        DelLabel.Text = AppPrefs.Current.ConfirmDelete ? "On" : "Off";
        AppPrefs.Current.Save();
    }

    private void SetDefaultApp_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            Process.Start(new ProcessStartInfo("ms-settings:defaultapps") { UseShellExecute = true });
        }
        catch (Exception ex)
        {
            MessageBox.Show(this, ex.Message, "Viewer");
        }
    }

    private void ShowDefaultAppPrompt()
    {
        bool dark = AppPrefs.Current.Theme == "dark";
        bool trans = AppPrefs.Current.Transparency;

        var dlg = new Window
        {
            Owner = this,
            Title = "Set default viewer",
            Width = 420,
            SizeToContent = SizeToContent.Height,
            WindowStartupLocation = WindowStartupLocation.CenterOwner,
            Background = Brushes.Transparent,
            ResizeMode = ResizeMode.NoResize,
            Icon = Icon
        };
        dlg.SourceInitialized += (_, _) =>
        {
            NativeMethods.InitWindowFrame(dlg);
            NativeMethods.ApplyMica(dlg, dark, trans);
        };

        var panel = new StackPanel { Margin = new Thickness(22, 18, 22, 18) };
        panel.Children.Add(new TextBlock
        {
            Text = "Make Viewer your default image viewer?",
            FontSize = 15,
            FontWeight = FontWeights.SemiBold,
            Foreground = (Brush)Resources["FgBrush"],
            TextWrapping = TextWrapping.Wrap
        });
        panel.Children.Add(new TextBlock
        {
            Text = "Windows will open Default apps so you can choose Viewer for your image types. You can change this anytime in Settings.",
            FontSize = 12.5,
            Foreground = (Brush)Resources["SubBrush"],
            TextWrapping = TextWrapping.Wrap,
            Margin = new Thickness(0, 8, 0, 14)
        });

        var dontAsk = new CheckBox
        {
            Content = "Don't ask again",
            Style = (Style)Resources["FluentCheckStyle"],
            Margin = new Thickness(0, 0, 0, 16)
        };
        panel.Children.Add(dontAsk);

        var btns = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Right };
        var openBtn = new Button
        {
            Content = "Open Default apps",
            Style = (Style)Resources["PrimaryBtnStyle"],
            Margin = new Thickness(0, 0, 8, 0)
        };
        openBtn.Click += (_, _) =>
        {
            if (dontAsk.IsChecked == true)
            {
                AppPrefs.Current.AskDefaultApp = false;
                AppPrefs.Current.Save();
            }
            dlg.Close();
            SetDefaultApp_Click(this, new RoutedEventArgs());
        };
        var skipBtn = new Button
        {
            Content = "Not now",
            IsCancel = true,
            Style = (Style)Resources["SecondaryBtnStyle"]
        };
        skipBtn.Click += (_, _) =>
        {
            if (dontAsk.IsChecked == true)
            {
                AppPrefs.Current.AskDefaultApp = false;
                AppPrefs.Current.Save();
            }
            dlg.Close();
        };
        btns.Children.Add(openBtn);
        btns.Children.Add(skipBtn);
        panel.Children.Add(btns);

        dlg.Content = panel;
        dlg.ShowDialog();
    }

    private void Hyperlink_RequestNavigate(object sender, RequestNavigateEventArgs e)
    {
        Process.Start(new ProcessStartInfo(e.Uri.AbsoluteUri) { UseShellExecute = true });
        e.Handled = true;
    }

    // ---- In-Window Edit Page (with draggable 4-corner crop brackets) ----
    private void Edit_Click(object sender, RoutedEventArgs e)
    {
        if (CurrentPath is not { } path) return;
        if (string.Equals(System.IO.Path.GetExtension(path), ".gif", StringComparison.OrdinalIgnoreCase))
        {
            MessageBox.Show(this, "Editing works on still images only.", "Viewer");
            return;
        }

        // Reuse the already-decoded BitmapSource immediately (zero UI-thread decode stall)
        if (PhotoImage.Source is not BitmapSource existing)
        {
            var (loaded, _, _, _) = MediaHelper.LoadBitmap(path, 0);
            if (loaded is null) return;
            existing = loaded;
        }

        _editSrc = existing;
        _editRot = 0;
        _editFlipH = false;
        _editFlipV = false;
        _editAspect = null;
        _selectedPreset = "Free";
        _presetsBarOpen = false;
        CropPresetsBar.Visibility = Visibility.Collapsed;
        CropPresetsBar.Opacity = 0;
        CropPreviewScale.BeginAnimation(ScaleTransform.ScaleXProperty, null);
        CropPreviewScale.BeginAnimation(ScaleTransform.ScaleYProperty, null);
        CropPreviewSlide.BeginAnimation(TranslateTransform.YProperty, null);
        CropPreviewScale.ScaleX = CropPreviewScale.ScaleY = 1;
        CropPreviewSlide.Y = 0;
        PresetToggleText.Text = "Free";
        if (_presetButtons.Count == 0)
            BuildCropPresetStrip();
        _normCrop = new Rect(0, 0, 1, 1);
        FadeInPage(EditPage, ViewerPage, SettingsPage);
        UpdateTitleMeta();
        SetChromeVisible(true);
        RefreshEditPreview(resetCrop: true);

        // If viewing a screen-reduced preview, upgrade _editSrc to full resolution in the background
        if (_isReduced)
        {
            string editPath = path;
            _ = Task.Run(() =>
            {
                try
                {
                    var (full, _, _, _) = MediaHelper.LoadBitmap(editPath, 0);
                    if (full is not null)
                        Dispatcher.BeginInvoke(() => { if (EditPage.Visibility == Visibility.Visible) _editSrc = full; });
                }
                catch { }
            });
        }
    }

    private void CloseEdit_Click(object sender, RoutedEventArgs e)
    {
        ShowPageInstant(ViewerPage, EditPage);
        UpdateTitleMeta();
        FitWindowToImage(_realW, _realH);
    }

    private void RefreshEditPreview(bool resetCrop = false)
    {
        if (_editSrc is null) return;
        BitmapSource oriented = (_editRot == 0 && !_editFlipH && !_editFlipV)
            ? _editSrc
            : MediaHelper.ApplyEdit(_editSrc, _editRot, _editFlipH, _editFlipV, new Rect(0, 0, 1, 1), 0, 0);
        EditPreviewImage.Source = oriented;
        if (resetCrop) _normCrop = new Rect(0, 0, 1, 1);
        UpdateEditDims(oriented);
        Dispatcher.BeginInvoke(UpdateCropVisuals, DispatcherPriority.Loaded);
    }

    private void UpdateEditDims(BitmapSource oriented)
    {
        _updatingDims = true;
        int w = Math.Max(1, (int)Math.Round(_normCrop.Width * oriented.PixelWidth));
        int h = Math.Max(1, (int)Math.Round(_normCrop.Height * oriented.PixelHeight));
        WidthBox.Text = w.ToString();
        HeightBox.Text = h.ToString();
        _updatingDims = false;
    }

    private Rect GetPreviewImageRect()
    {
        if (EditPreviewImage.ActualWidth <= 0 || EditPreviewImage.ActualHeight <= 0) return Rect.Empty;
        var tl = EditPreviewImage.TranslatePoint(new Point(0, 0), CropPreviewGroup);
        return new Rect(tl.X, tl.Y, EditPreviewImage.ActualWidth, EditPreviewImage.ActualHeight);
    }

    private void UpdateCropVisuals()
    {
        var r = GetPreviewImageRect();
        if (r.IsEmpty) return;
        double cx = r.Left + _normCrop.X * r.Width;
        double cy = r.Top + _normCrop.Y * r.Height;
        double cw = _normCrop.Width * r.Width;
        double ch = _normCrop.Height * r.Height;

        bool cropped = _normCrop.X > 0.001 || _normCrop.Y > 0.001 || _normCrop.Width < 0.999 || _normCrop.Height < 0.999;
        bool showGrid = _cropDragCorner is not null || cropped;
        var dimVis = cropped ? Visibility.Visible : Visibility.Collapsed;
        var gridVis = showGrid ? Visibility.Visible : Visibility.Collapsed;
        DimTop.Visibility = DimBottom.Visibility = DimLeft.Visibility = DimRight.Visibility = CropOutline.Visibility = dimVis;
        GridV1.Visibility = GridV2.Visibility = GridH1.Visibility = GridH2.Visibility = gridVis;

        Canvas.SetLeft(DimTop, r.Left); Canvas.SetTop(DimTop, r.Top); DimTop.Width = r.Width; DimTop.Height = Math.Max(0, cy - r.Top);
        Canvas.SetLeft(DimBottom, r.Left); Canvas.SetTop(DimBottom, cy + ch); DimBottom.Width = r.Width; DimBottom.Height = Math.Max(0, r.Bottom - (cy + ch));
        Canvas.SetLeft(DimLeft, r.Left); Canvas.SetTop(DimLeft, cy); DimLeft.Width = Math.Max(0, cx - r.Left); DimLeft.Height = ch;
        Canvas.SetLeft(DimRight, cx + cw); Canvas.SetTop(DimRight, cy); DimRight.Width = Math.Max(0, r.Right - (cx + cw)); DimRight.Height = ch;
        Canvas.SetLeft(CropOutline, cx); Canvas.SetTop(CropOutline, cy); CropOutline.Width = cw; CropOutline.Height = ch;

        // Rule-of-thirds grid lines
        double gx1 = cx + cw / 3.0, gx2 = cx + cw * 2.0 / 3.0;
        double gy1 = cy + ch / 3.0, gy2 = cy + ch * 2.0 / 3.0;
        GridV1.X1 = GridV1.X2 = gx1; GridV1.Y1 = cy; GridV1.Y2 = cy + ch;
        GridV2.X1 = GridV2.X2 = gx2; GridV2.Y1 = cy; GridV2.Y2 = cy + ch;
        GridH1.Y1 = GridH1.Y2 = gy1; GridH1.X1 = cx; GridH1.X2 = cx + cw;
        GridH2.Y1 = GridH2.Y2 = gy2; GridH2.X1 = cx; GridH2.X2 = cx + cw;

        // Live ratio badge above crop box + pixel resolution centered inside
        if (_cropDragCorner is not null && EditPreviewImage.Source is BitmapSource src)
        {
            int pw = Math.Max(1, (int)Math.Round(_normCrop.Width * src.PixelWidth));
            int ph = Math.Max(1, (int)Math.Round(_normCrop.Height * src.PixelHeight));
            string ratioLabel = DetectRatioName((double)pw / ph);

            CropBadgeText.Text = $"{pw} × {ph}";
            CropBadge.Visibility = Visibility.Visible;
            CropBadge.Measure(new Size(double.PositiveInfinity, double.PositiveInfinity));
            Canvas.SetLeft(CropBadge, cx + (cw - CropBadge.DesiredSize.Width) / 2);
            Canvas.SetTop(CropBadge, cy + (ch - CropBadge.DesiredSize.Height) / 2);

            if (!string.IsNullOrEmpty(ratioLabel))
            {
                CropRatioBadgeText.Text = ratioLabel;
                CropRatioBadge.Visibility = Visibility.Visible;
            }
            else
            {
                CropRatioBadge.Visibility = Visibility.Collapsed;
            }
        }
        else
        {
            CropBadge.Visibility = Visibility.Collapsed;
            CropRatioBadge.Visibility = Visibility.Collapsed;
        }

        double bl = Math.Min(22, Math.Min(cw, ch) * 0.22);
        const double inset = 1.5; // half of 3px stroke so brackets never clip outside image edges
        double lx = cx + inset, rx = cx + cw - inset;
        double ty = cy + inset, by = cy + ch - inset;
        CornerTL.Data = Geometry.Parse($"M {lx},{ty + bl} L {lx},{ty} L {lx + bl},{ty}");
        CornerTR.Data = Geometry.Parse($"M {rx - bl},{ty} L {rx},{ty} L {rx},{ty + bl}");
        CornerBL.Data = Geometry.Parse($"M {lx},{by - bl} L {lx},{by} L {lx + bl},{by}");
        CornerBR.Data = Geometry.Parse($"M {rx - bl},{by} L {rx},{by} L {rx},{by - bl}");
    }

    private void Crop_SizeChanged(object sender, SizeChangedEventArgs e) => UpdateCropVisuals();

    private string? HitCorner(Point p)
    {
        var r = GetPreviewImageRect();
        if (r.IsEmpty) return null;
        double cx = r.Left + _normCrop.X * r.Width;
        double cy = r.Top + _normCrop.Y * r.Height;
        double cw = _normCrop.Width * r.Width;
        double ch = _normCrop.Height * r.Height;
        const double tol = 18;
        if (Math.Abs(p.X - cx) <= tol && Math.Abs(p.Y - cy) <= tol) return "tl";
        if (Math.Abs(p.X - (cx + cw)) <= tol && Math.Abs(p.Y - cy) <= tol) return "tr";
        if (Math.Abs(p.X - cx) <= tol && Math.Abs(p.Y - (cy + ch)) <= tol) return "bl";
        if (Math.Abs(p.X - (cx + cw)) <= tol && Math.Abs(p.Y - (cy + ch)) <= tol) return "br";
        return null;
    }

    private void Crop_MouseDown(object sender, MouseButtonEventArgs e)
    {
        var corner = HitCorner(e.GetPosition(CropPreviewGroup));
        if (corner is not null)
        {
            _cropDragCorner = corner;
            CropHost.CaptureMouse();
            UpdateCropVisuals();
        }
    }

    private void Crop_MouseMove(object sender, MouseEventArgs e)
    {
        var p = e.GetPosition(CropPreviewGroup);
        if (_cropDragCorner is null)
        {
            var c = HitCorner(p);
            CropHost.Cursor = c is "tl" or "br" ? Cursors.SizeNWSE : c is "tr" or "bl" ? Cursors.SizeNESW : Cursors.Arrow;
            return;
        }
        var r = GetPreviewImageRect();
        if (r.IsEmpty || EditPreviewImage.Source is not BitmapSource oriented) return;
        double nx = Math.Clamp((p.X - r.Left) / r.Width, 0, 1);
        double ny = Math.Clamp((p.Y - r.Top) / r.Height, 0, 1);
        double x1 = _normCrop.Left, y1 = _normCrop.Top, x2 = _normCrop.Right, y2 = _normCrop.Bottom;
        const double minSz = 0.05;
        if (_cropDragCorner == "tl") { x1 = Math.Min(nx, x2 - minSz); y1 = Math.Min(ny, y2 - minSz); }
        else if (_cropDragCorner == "tr") { x2 = Math.Max(nx, x1 + minSz); y1 = Math.Min(ny, y2 - minSz); }
        else if (_cropDragCorner == "bl") { x1 = Math.Min(nx, x2 - minSz); y2 = Math.Max(ny, y1 + minSz); }
        else if (_cropDragCorner == "br") { x2 = Math.Max(nx, x1 + minSz); y2 = Math.Max(ny, y1 + minSz); }

        if (_editAspect is double aspect)
        {
            double nh = ((x2 - x1) * oriented.PixelWidth / aspect) / oriented.PixelHeight;
            if (_cropDragCorner is "tl" or "tr") y1 = Math.Max(0, y2 - nh);
            else y2 = Math.Min(1, y1 + nh);
        }
        _normCrop = new Rect(x1, y1, Math.Max(minSz, x2 - x1), Math.Max(minSz, y2 - y1));
        UpdateCropVisuals();
        UpdateEditDims(oriented);
    }

    private static string DetectRatioName(double ratio)
    {
        foreach (var (name, r) in AspectPresetList)
        {
            if (r is double target && target > 0 && Math.Abs(ratio - target) / target <= 0.025)
                return name;
        }
        return "";
    }

    private void Crop_MouseUp(object sender, MouseButtonEventArgs e)
    {
        if (_cropDragCorner is not null)
        {
            _cropDragCorner = null;
            CropHost.ReleaseMouseCapture();
            UpdateCropVisuals();
        }
    }

    private void EditRotateLeft_Click(object sender, RoutedEventArgs e) { _editRot = (_editRot + 270) % 360; RefreshEditPreview(resetCrop: true); }
    private void EditRotateRight_Click(object sender, RoutedEventArgs e) { _editRot = (_editRot + 90) % 360; RefreshEditPreview(resetCrop: true); }
    private void EditFlipH_Click(object sender, RoutedEventArgs e) { _editFlipH = !_editFlipH; RefreshEditPreview(resetCrop: false); }
    private void EditFlipV_Click(object sender, RoutedEventArgs e) { _editFlipV = !_editFlipV; RefreshEditPreview(resetCrop: false); }
    private void EditReset_Click(object sender, RoutedEventArgs e)
    {
        _editRot = 0; _editFlipH = false; _editFlipV = false; _editAspect = null;
        _selectedPreset = "Free";
        PresetToggleText.Text = "Free";
        UpdatePresetButtonHighlight();
        RefreshEditPreview(resetCrop: true);
    }

    private void BuildCropPresetStrip()
    {
        CropPresetsPanel.Children.Clear();
        _presetButtons.Clear();
        var fg = (Brush)Resources["FgBrush"];
        var hv = (Brush)Resources["HoverBrush"];

        foreach (var (name, ratio) in AspectPresetList)
        {
            UIElement icon;
            if (name == "Free")
            {
                icon = new TextBlock
                {
                    Text = "\uE7A8",
                    FontFamily = new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets"),
                    FontSize = 15,
                    Foreground = fg,
                    HorizontalAlignment = HorizontalAlignment.Center,
                    VerticalAlignment = VerticalAlignment.Center
                };
            }
            else if (name == "Original")
            {
                icon = new TextBlock
                {
                    Text = "\uEB9F",
                    FontFamily = new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets"),
                    FontSize = 15,
                    Foreground = fg,
                    HorizontalAlignment = HorizontalAlignment.Center,
                    VerticalAlignment = VerticalAlignment.Center
                };
            }
            else
            {
                double r = ratio ?? 1.0;
                double w = r >= 1.0 ? 18 : 18 * r;
                double h = r >= 1.0 ? 18 / r : 18;
                icon = new Border
                {
                    Width = Math.Max(7, w),
                    Height = Math.Max(7, h),
                    CornerRadius = new CornerRadius(2),
                    BorderBrush = fg,
                    BorderThickness = new Thickness(1.3),
                    HorizontalAlignment = HorizontalAlignment.Center,
                    VerticalAlignment = VerticalAlignment.Center
                };
            }

            var content = new StackPanel { HorizontalAlignment = HorizontalAlignment.Center };
            content.Children.Add(new Grid { Width = 24, Height = 22, Children = { icon } });
            content.Children.Add(new TextBlock
            {
                Text = name,
                FontSize = 11,
                Foreground = fg,
                HorizontalAlignment = HorizontalAlignment.Center,
                Margin = new Thickness(0, 4, 0, 0)
            });

            var btn = new Button
            {
                Content = content,
                Width = 54,
                Height = 52,
                Margin = new Thickness(2, 0, 2, 0),
                Cursor = Cursors.Hand,
                Background = Brushes.Transparent,
                BorderThickness = new Thickness(0)
            };
            var tpl = new ControlTemplate(typeof(Button));
            var bdr = new FrameworkElementFactory(typeof(Border));
            bdr.SetValue(Border.BackgroundProperty, new TemplateBindingExtension(Control.BackgroundProperty));
            bdr.SetValue(Border.CornerRadiusProperty, new CornerRadius(6));
            var cp = new FrameworkElementFactory(typeof(ContentPresenter));
            cp.SetValue(FrameworkElement.HorizontalAlignmentProperty, HorizontalAlignment.Center);
            cp.SetValue(FrameworkElement.VerticalAlignmentProperty, VerticalAlignment.Center);
            bdr.AppendChild(cp);
            tpl.VisualTree = bdr;
            var tr = new Trigger { Property = UIElement.IsMouseOverProperty, Value = true };
            tr.Setters.Add(new Setter(Control.BackgroundProperty, hv));
            tpl.Triggers.Add(tr);
            btn.Template = tpl;

            string capName = name;
            double? capRatio = ratio;
            btn.Click += (_, _) => SelectCropPreset(capName, capRatio);

            _presetButtons[name] = btn;
            CropPresetsPanel.Children.Add(btn);
        }
        UpdatePresetButtonHighlight();
    }

    private void UpdatePresetButtonHighlight()
    {
        var hv = (Brush)Resources["HoverBrush"];
        foreach (var (name, btn) in _presetButtons)
            btn.Background = name == _selectedPreset ? hv : Brushes.Transparent;
    }

    private void PresetToggleBtn_Click(object sender, RoutedEventArgs e)
    {
        _presetsBarOpen = !_presetsBarOpen;
        var ease = new CubicEase { EasingMode = EasingMode.EaseOut };
        var dur = TimeSpan.FromMilliseconds(200);

        if (_presetsBarOpen)
        {
            CropPresetsBar.Visibility = Visibility.Visible;
            CropPresetsBar.BeginAnimation(OpacityProperty, new DoubleAnimation(0, 1, dur) { EasingFunction = ease });
            CropPresetsSlide.BeginAnimation(TranslateTransform.YProperty, new DoubleAnimation(14, 0, dur) { EasingFunction = ease });
            // Smooth transform-only scale + shift upward (zero layout reflow, full space when closed)
            CropPreviewScale.BeginAnimation(ScaleTransform.ScaleXProperty, new DoubleAnimation(0.84, dur) { EasingFunction = ease });
            CropPreviewScale.BeginAnimation(ScaleTransform.ScaleYProperty, new DoubleAnimation(0.84, dur) { EasingFunction = ease });
            CropPreviewSlide.BeginAnimation(TranslateTransform.YProperty, new DoubleAnimation(-6, dur) { EasingFunction = ease });
        }
        else
        {
            var fade = new DoubleAnimation(CropPresetsBar.Opacity, 0, TimeSpan.FromMilliseconds(150)) { EasingFunction = ease };
            fade.Completed += (_, _) => { if (!_presetsBarOpen) CropPresetsBar.Visibility = Visibility.Collapsed; };
            CropPresetsBar.BeginAnimation(OpacityProperty, fade);
            CropPresetsSlide.BeginAnimation(TranslateTransform.YProperty, new DoubleAnimation(0, 14, TimeSpan.FromMilliseconds(150)) { EasingFunction = ease });
            CropPreviewScale.BeginAnimation(ScaleTransform.ScaleXProperty, new DoubleAnimation(1.0, dur) { EasingFunction = ease });
            CropPreviewScale.BeginAnimation(ScaleTransform.ScaleYProperty, new DoubleAnimation(1.0, dur) { EasingFunction = ease });
            CropPreviewSlide.BeginAnimation(TranslateTransform.YProperty, new DoubleAnimation(0, dur) { EasingFunction = ease });
        }
    }

    private void SelectCropPreset(string name, double? ratio)
    {
        if (_editSrc is null) return;
        _selectedPreset = name;
        PresetToggleText.Text = name;
        UpdatePresetButtonHighlight();

        var oriented = MediaHelper.ApplyEdit(_editSrc, _editRot, _editFlipH, _editFlipV, new Rect(0, 0, 1, 1), 0, 0);
        if (ratio is double r)
        {
            double target = r < 0 ? (double)oriented.PixelWidth / Math.Max(1, oriented.PixelHeight) : r;
            _editAspect = r < 0 ? target : r;
            double iw = oriented.PixelWidth, ih = oriented.PixelHeight;
            if (iw / ih > target)
            {
                double nw = ih * target / iw;
                _normCrop = new Rect((1 - nw) / 2, 0, nw, 1);
            }
            else
            {
                double nh = iw / target / ih;
                _normCrop = new Rect(0, (1 - nh) / 2, 1, nh);
            }
        }
        else
        {
            _editAspect = null;
            _normCrop = new Rect(0, 0, 1, 1);
        }
        UpdateCropVisuals();
        UpdateEditDims(oriented);
    }

    private void WidthBox_TextChanged(object sender, TextChangedEventArgs e)
    {
        if (_updatingDims || LockRatioCheck.IsChecked != true || _editSrc is null || !int.TryParse(WidthBox.Text, out int w) || w <= 0) return;
        _updatingDims = true;
        var oriented = MediaHelper.ApplyEdit(_editSrc, _editRot, _editFlipH, _editFlipV, new Rect(0, 0, 1, 1), 0, 0);
        double cw = _normCrop.Width * oriented.PixelWidth;
        double ch = _normCrop.Height * oriented.PixelHeight;
        HeightBox.Text = Math.Max(1, (int)Math.Round(ch * w / Math.Max(1, cw))).ToString();
        _updatingDims = false;
    }

    private void HeightBox_TextChanged(object sender, TextChangedEventArgs e)
    {
        if (_updatingDims || LockRatioCheck.IsChecked != true || _editSrc is null || !int.TryParse(HeightBox.Text, out int h) || h <= 0) return;
        _updatingDims = true;
        var oriented = MediaHelper.ApplyEdit(_editSrc, _editRot, _editFlipH, _editFlipV, new Rect(0, 0, 1, 1), 0, 0);
        double cw = _normCrop.Width * oriented.PixelWidth;
        double ch = _normCrop.Height * oriented.PixelHeight;
        WidthBox.Text = Math.Max(1, (int)Math.Round(cw * h / Math.Max(1, ch))).ToString();
        _updatingDims = false;
    }

    private void EditSave_Click(object sender, RoutedEventArgs e)
    {
        if (_editSrc is null || CurrentPath is not { } path) return;
        int tw = int.TryParse(WidthBox.Text, out int pw) && pw > 0 ? pw : 0;
        int th = int.TryParse(HeightBox.Text, out int ph) && ph > 0 ? ph : 0;
        var dlg = new SaveFileDialog
        {
            Title = "Save edited copy",
            FileName = System.IO.Path.GetFileNameWithoutExtension(path) + "_edited.png",
            Filter = "PNG|*.png|JPEG|*.jpg|BMP|*.bmp|TIFF|*.tif",
            InitialDirectory = System.IO.Path.GetDirectoryName(path) ?? ""
        };
        if (dlg.ShowDialog(this) != true) return;
        try
        {
            var result = MediaHelper.ApplyEdit(_editSrc, _editRot, _editFlipH, _editFlipV, _normCrop, tw, th);
            MediaHelper.SaveBitmap(result, dlg.FileName);
            CloseEdit_Click(this, e);
            ShowToast("\uE73E", "Edited copy saved");
        }
        catch (Exception ex) { MessageBox.Show(this, ex.Message, "Viewer"); }
    }
}

/// <summary>Vector-stroked outlined text matching viewer.py's QPainterPath titlebar style.</summary>
public sealed class OutlinedText : FrameworkElement
{
    public static readonly DependencyProperty TextProperty =
        DependencyProperty.Register(nameof(Text), typeof(string), typeof(OutlinedText),
            new FrameworkPropertyMetadata("", FrameworkPropertyMetadataOptions.AffectsMeasure | FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty FontSizeProperty =
        DependencyProperty.Register(nameof(FontSize), typeof(double), typeof(OutlinedText),
            new FrameworkPropertyMetadata(13.0, FrameworkPropertyMetadataOptions.AffectsMeasure | FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty FillBrushProperty =
        DependencyProperty.Register(nameof(FillBrush), typeof(Brush), typeof(OutlinedText),
            new FrameworkPropertyMetadata(Brushes.White, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty OutlineBrushProperty =
        DependencyProperty.Register(nameof(OutlineBrush), typeof(Brush), typeof(OutlinedText),
            new FrameworkPropertyMetadata(Brushes.Black, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty OutlineThicknessProperty =
        DependencyProperty.Register(nameof(OutlineThickness), typeof(double), typeof(OutlinedText),
            new FrameworkPropertyMetadata(2.2, FrameworkPropertyMetadataOptions.AffectsMeasure | FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty DisplayFontFamilyProperty =
        DependencyProperty.Register(nameof(DisplayFontFamily), typeof(FontFamily), typeof(OutlinedText),
            new FrameworkPropertyMetadata(SystemFonts.MessageFontFamily, FrameworkPropertyMetadataOptions.AffectsMeasure | FrameworkPropertyMetadataOptions.AffectsRender));

    public string Text { get => (string)GetValue(TextProperty); set => SetValue(TextProperty, value); }
    public double FontSize { get => (double)GetValue(FontSizeProperty); set => SetValue(FontSizeProperty, value); }
    public Brush FillBrush { get => (Brush)GetValue(FillBrushProperty); set => SetValue(FillBrushProperty, value); }
    public Brush OutlineBrush { get => (Brush)GetValue(OutlineBrushProperty); set => SetValue(OutlineBrushProperty, value); }
    public double OutlineThickness { get => (double)GetValue(OutlineThicknessProperty); set => SetValue(OutlineThicknessProperty, value); }
    public FontFamily DisplayFontFamily { get => (FontFamily)GetValue(DisplayFontFamilyProperty); set => SetValue(DisplayFontFamilyProperty, value); }

    private FormattedText BuildFormattedText()
    {
        double dpi = VisualTreeHelper.GetDpi(this).PixelsPerDip;
        var tf = new Typeface(DisplayFontFamily ?? SystemFonts.MessageFontFamily, FontStyles.Normal, FontWeights.Medium, FontStretches.Normal);
        return new FormattedText(Text ?? "", CultureInfo.CurrentUICulture, FlowDirection.LeftToRight, tf, FontSize, FillBrush, dpi);
    }

    protected override Size MeasureOverride(Size availableSize)
    {
        if (string.IsNullOrEmpty(Text)) return new Size(0, 0);
        var ft = BuildFormattedText();
        double pad = Math.Ceiling(OutlineThickness);
        return new Size(Math.Ceiling(ft.WidthIncludingTrailingWhitespace) + pad * 2, Math.Ceiling(ft.Height) + pad * 2);
    }

    protected override void OnRender(DrawingContext dc)
    {
        if (string.IsNullOrEmpty(Text)) return;
        var ft = BuildFormattedText();
        double pad = Math.Ceiling(OutlineThickness);
        var geom = ft.BuildGeometry(new Point(pad, pad));
        var pen = new Pen(OutlineBrush, OutlineThickness) { LineJoin = PenLineJoin.Round, StartLineCap = PenLineCap.Round, EndLineCap = PenLineCap.Round };
        pen.Freeze();
        dc.DrawGeometry(null, pen, geom);
        dc.DrawGeometry(FillBrush, null, geom);
    }
}
