using System.IO;
using System.Windows;
using System.Windows.Interop;
using System.Windows.Media;

namespace Viewer;

public partial class App : Application
{
    private CancellationTokenSource? _ipcCts;

    protected override void OnStartup(StartupEventArgs e)
    {
        // Software rendering avoids creating a hardware DirectX swapchain -> ZERO NVIDIA Overlay prompts
        RenderOptions.ProcessRenderMode = RenderMode.SoftwareOnly;

        string? initialPath = e.Args.Length > 0 && File.Exists(e.Args[0])
            ? Path.GetFullPath(e.Args[0])
            : null;

        if (!AppPrefs.Current.AllowMultipleInstances && SingleInstance.TryForward(initialPath))
        {
            Shutdown(0);
            return;
        }

        NativeMethods.SetCurrentProcessExplicitAppUserModelID("vuieee.wimgv");
        base.OnStartup(e);

        var win = new MainWindow(initialPath);
        MainWindow = win;
        win.Show();

        // Start IPC listener after first window show when single-instance mode is active
        if (!AppPrefs.Current.AllowMultipleInstances)
        {
            win.Dispatcher.BeginInvoke(() => StartIpcServer(win),
                System.Windows.Threading.DispatcherPriority.Background);
        }
    }

    public void UpdateInstanceMode(bool allowMultiple)
    {
        if (allowMultiple)
        {
            _ipcCts?.Cancel();
            _ipcCts?.Dispose();
            _ipcCts = null;
        }
        else if (_ipcCts is null && MainWindow is MainWindow win)
        {
            StartIpcServer(win);
        }
    }

    private void StartIpcServer(MainWindow win)
    {
        _ipcCts?.Cancel();
        _ipcCts?.Dispose();
        _ipcCts = new CancellationTokenSource();
        SingleInstance.StartServer(_ipcCts.Token, path =>
        {
            win.Dispatcher.BeginInvoke(() =>
            {
                if (!string.IsNullOrEmpty(path) && File.Exists(path))
                    win.OpenFile(Path.GetFullPath(path));
                if (win.WindowState == WindowState.Minimized)
                    win.WindowState = WindowState.Normal;
                win.Activate();
            });
        });
    }

    protected override void OnExit(ExitEventArgs e)
    {
        _ipcCts?.Cancel();
        _ipcCts?.Dispose();
        _ipcCts = null;
        base.OnExit(e);
    }
}
