using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;

internal sealed class RadioSession : IDisposable
{
    private Process process;
    private readonly StringBuilder errors = new StringBuilder();
    internal string Url { get; private set; }

    internal void Start(string directory)
    {
        string app = Path.Combine(directory, "app");
        string runtime = Path.Combine(app, "runtime", "node.exe");
        if (!File.Exists(runtime) || !File.Exists(Path.Combine(app, "server.mjs")))
            throw new IOException("필요한 파일이 없습니다. ZIP 파일의 압축을 모두 푼 뒤 실행하세요.");
        var start = new ProcessStartInfo(runtime, "server.mjs") {
            WorkingDirectory = app, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8
        };
        // Use the bundled runtime without machine-specific Node injection settings.
        start.EnvironmentVariables.Remove("NODE_OPTIONS");
        start.EnvironmentVariables.Remove("NODE_PATH");
        process = new Process { StartInfo = start };
        var ready = new ManualResetEvent(false);
        process.OutputDataReceived += delegate(object sender, DataReceivedEventArgs e) {
            if (e.Data != null && e.Data.StartsWith("READY http://127.0.0.1:")) {
                Url = e.Data.Substring(6); ready.Set();
            }
        };
        process.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs e) {
            if (e.Data != null) lock (errors) { if (errors.Length < 4000) errors.AppendLine(e.Data); }
        };
        process.Start();
        process.BeginOutputReadLine();
        process.BeginErrorReadLine();
        for (int i = 0; i < 150 && !ready.WaitOne(100); i++) {
            if (process.HasExited) break;
        }
        if (Url == null) {
            string detail; lock (errors) detail = errors.ToString();
            Dispose();
            throw new IOException("라디오를 시작하지 못했습니다. 압축을 모두 풀었는지 확인하세요.\n\n" + detail);
        }
        Uri uri;
        if (!Uri.TryCreate(Url, UriKind.Absolute, out uri) || uri.Scheme != "http" ||
            uri.Host != "127.0.0.1" || uri.Port <= 0 || uri.AbsolutePath != "/") {
            Dispose(); throw new IOException("라디오 주소를 확인하지 못했습니다.");
        }
        var request = (HttpWebRequest)WebRequest.Create(Url);
        request.Proxy = null; request.Timeout = 5000;
        using (var response = (HttpWebResponse)request.GetResponse()) {
            if (response.StatusCode != HttpStatusCode.OK) throw new IOException("라디오 응답 오류");
        }
    }

    internal bool Running { get { return process != null && !process.HasExited; } }

    public void Dispose()
    {
        if (process == null) return;
        try {
            if (!process.HasExited) {
                process.StandardInput.WriteLine("stop"); process.StandardInput.Flush();
                if (!process.WaitForExit(2500)) process.Kill();
                process.WaitForExit(2500);
            }
        } catch (InvalidOperationException) { }
          catch (IOException) { if (!process.HasExited) process.Kill(); }
        finally { process.Dispose(); process = null; }
    }
}

internal sealed class RadioTrayContext : ApplicationContext
{
    private readonly RadioSession session = new RadioSession();
    private readonly EventWaitHandle reopen;
    private readonly NotifyIcon tray;
    private readonly ContextMenuStrip menu = new ContextMenuStrip();
    private readonly ToolStripMenuItem browser = new ToolStripMenuItem("라디오 열기");
    private readonly System.Windows.Forms.Timer monitor = new System.Windows.Forms.Timer();
    private readonly Action<string> openBrowser;
    private readonly Action<string> reportError;
    private volatile bool startFinished;
    private Exception startError;
    private bool starting = true;
    private bool exitRequested;
    private bool disposed;

    internal RadioTrayContext(EventWaitHandle signal, string directory,
        Action<string> browserOpener = null, Action<string> errorReporter = null)
    {
        reopen = signal;
        openBrowser = browserOpener ?? delegate(string url) {
            Process.Start(new ProcessStartInfo(url) { UseShellExecute = true });
        };
        reportError = errorReporter ?? delegate(string message) {
            MessageBox.Show(message, "Christmas Radio", MessageBoxButtons.OK, MessageBoxIcon.Error);
        };
        browser.Enabled = false;
        browser.Click += delegate { OpenBrowser(); };
        var exit = new ToolStripMenuItem("라디오 종료");
        exit.Click += delegate { ExitThread(); };
        menu.Items.Add(browser);
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add(exit);
        tray = new NotifyIcon {
            Text = "크리스마스 라디오 · 준비 중", Icon = SystemIcons.Application,
            ContextMenuStrip = menu, Visible = true
        };
        tray.DoubleClick += delegate { OpenBrowser(); };

        // A message loop and tray icon keep the server alive without any Form.
        // Polling completion on the UI thread also handles Exit during startup.
        monitor.Interval = 200;
        monitor.Tick += delegate { CheckSession(); };
        monitor.Start();
        ThreadPool.QueueUserWorkItem(delegate {
            try { session.Start(directory); }
            catch (Exception ex) { startError = ex; }
            finally { startFinished = true; }
        });
    }

    private void CheckSession()
    {
        if (starting) {
            if (!startFinished) return;
            starting = false;
            if (exitRequested) { ExitThread(); return; }
            if (startError != null) {
                reportError(startError.Message); ExitThread(); return;
            }
            browser.Enabled = true;
            tray.Text = "크리스마스 라디오";
            // Launching again while starting should not open two browser tabs.
            reopen.WaitOne(0);
            OpenBrowser();
        }
        if (!session.Running) {
            monitor.Stop();
            reportError("라디오가 종료되었습니다. 실행 파일을 다시 여세요.");
            ExitThread(); return;
        }
        if (reopen.WaitOne(0)) OpenBrowser();
    }

    private void OpenBrowser()
    {
        if (starting || exitRequested || !session.Running) return;
        try { openBrowser(session.Url); }
        catch (Exception) {
            reportError("브라우저에서 아래 주소를 여세요.\n\n" + session.Url);
        }
    }

    protected override void ExitThreadCore()
    {
        exitRequested = true;
        menu.Enabled = false;
        if (starting) {
            tray.Text = "크리스마스 라디오 · 종료 중";
            return;
        }
        monitor.Stop();
        tray.Visible = false;
        base.ExitThreadCore();
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing && !disposed) {
            disposed = true;
            monitor.Stop();
            tray.Visible = false;
            tray.Dispose(); menu.Dispose(); monitor.Dispose();
            session.Dispose();
        }
        base.Dispose(disposing);
    }
}

internal static class Program
{
    [STAThread]
    private static int Main(string[] args)
    {
        // The same packaged EXE can be checked without opening a browser or UI.
        if (args.Length == 2 && args[0] == "--smoke-test") {
            try {
                using (var session = new RadioSession()) {
                    session.Start(AppDomain.CurrentDomain.BaseDirectory);
                    File.WriteAllText(args[1], session.Url, Encoding.UTF8);
                    Thread.Sleep(2000);
                }
                return 0;
            } catch (Exception ex) { File.WriteAllText(args[1], ex.ToString(), Encoding.UTF8); return 1; }
        }
        Application.EnableVisualStyles(); Application.SetCompatibleTextRenderingDefault(false);
        try {
            string identity;
            using (var hash = SHA256.Create()) {
                identity = BitConverter.ToString(hash.ComputeHash(Encoding.UTF8.GetBytes(
                    Path.GetFullPath(AppDomain.CurrentDomain.BaseDirectory).ToUpperInvariant()))).Replace("-", "");
            }
            using (var signal = new EventWaitHandle(false, EventResetMode.AutoReset, "Local\\ChristmasRadioOpen-" + identity)) {
                bool first;
                using (var mutex = new Mutex(true, "Local\\ChristmasRadio-" + identity, out first)) {
                    if (!first) { signal.Set(); return 0; }
                    try {
                        using (var context = new RadioTrayContext(signal, AppDomain.CurrentDomain.BaseDirectory))
                            Application.Run(context);
                    }
                    finally { mutex.ReleaseMutex(); }
                }
            }
            return 0;
        } catch (Exception ex) {
            MessageBox.Show(ex.Message, "Christmas Radio", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
