using System.IO;
using System.Windows;
using System.Windows.Interop;
using System.Windows.Media;

namespace Viewer;

public partial class App : Application
{
    private readonly CancellationTokenSource _ipcCts = new();

    protected override void OnStartup(StartupEventArgs e)
    {
        // Software rendering avoids creating a hardware DirectX swapchain -> ZERO NVIDIA Overlay prompts
        RenderOptions.ProcessRenderMode = RenderMode.SoftwareOnly;

        string? initialPath = e.Args.Length > 0 && File.Exists(e.Args[0])
            ? Path.GetFullPath(e.Args[0])
            : null;

        if (SingleInstance.TryForward(initialPath))
        {
            Shutdown(0);
            return;
        }

        NativeMethods.SetCurrentProcessExplicitAppUserModelID("vuieee.Viewer");
        base.OnStartup(e);

        var win = new MainWindow(initialPath);
        MainWindow = win;
        win.Show();

        // Start IPC listener after first window show so it doesn't compete with startup rendering
        win.Dispatcher.BeginInvoke(() =>
        {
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
        }, System.Windows.Threading.DispatcherPriority.Background);
    }

    protected override void OnExit(ExitEventArgs e)
    {
        _ipcCts.Cancel();
        _ipcCts.Dispose();
        base.OnExit(e);
    }
}
