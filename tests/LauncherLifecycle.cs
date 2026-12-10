using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Reflection;
using System.Threading;
using System.Windows.Forms;

// Compile together with portable/Launcher.cs, choosing LauncherLifecycle.Main.
// Real tray/message-loop/server lifecycle; the browser opener is replaced so
// verification does not open tabs or change the user's playback session.
internal static class LauncherLifecycle
{
    private static T Field<T>(object target, string name)
    {
        return (T)target.GetType().GetField(name, BindingFlags.Instance | BindingFlags.NonPublic).GetValue(target);
    }

    private static void Require(bool condition, string message)
    {
        if (!condition) throw new Exception(message);
    }

    private static void Run(string directory, string mode)
    {
        int opened = 0;
        string url = null;
        Exception failure = null;
        var errors = new List<string>();
        RadioTrayContext context = null;
        using (var signal = new EventWaitHandle(false, EventResetMode.AutoReset)) {
            Action<string> browser = delegate(string value) {
                try {
                    url = value; opened++;
                    Require(Application.OpenForms.Count == 0, "Launcher must not create a Form");
                    Require(Field<NotifyIcon>(context, "tray").Visible, "Tray icon must remain available");
                    if (mode == "crash") {
                        Field<Process>(Field<RadioSession>(context, "session"), "process").Kill();
                    } else if (opened == 1) {
                        signal.Set(); // The same signal sent by a second EXE launch.
                    } else if (opened == 2) {
                        Field<ContextMenuStrip>(context, "menu").Items[0].PerformClick();
                    } else {
                        Field<ContextMenuStrip>(context, "menu").Items[2].PerformClick();
                    }
                } catch (Exception ex) { failure = ex; context.ExitThread(); }
            };
            using (context = new RadioTrayContext(signal, directory, browser, errors.Add))
            using (var watchdog = new System.Windows.Forms.Timer()) {
                watchdog.Interval = 20000;
                watchdog.Tick += delegate {
                    watchdog.Stop(); failure = new Exception("Launcher lifecycle timeout"); context.ExitThread();
                };
                watchdog.Start();
                if (mode == "early-exit") context.ExitThread();
                Application.Run(context);
                url = url ?? Field<RadioSession>(context, "session").Url;
                Require(!Field<NotifyIcon>(context, "tray").Visible, "Exit must remove the tray icon");
                Require(Application.OpenForms.Count == 0, "No persistent launcher window");
            }
        }
        if (failure != null) throw failure;
        if (mode == "normal") { Require(opened == 3, "Launch, duplicate launch and tray Open must share the session"); Require(errors.Count == 0, "Unexpected error"); }
        if (mode == "early-exit") { Require(opened == 0, "Exit during startup must not open the browser"); Require(errors.Count == 0, "Unexpected startup exit error"); }
        if (mode == "missing") { Require(opened == 0, "Missing files must not open the browser"); Require(errors.Count == 1, "Missing files must report one error"); }
        if (mode == "crash") { Require(opened == 1, "Server failure must not reopen the browser"); Require(errors.Count == 1, "Server failure must report one error and exit"); }
        if (url != null) {
            bool stopped = false;
            try {
                var request = (HttpWebRequest)WebRequest.Create(url); request.Proxy = null; request.Timeout = 1500;
                using (request.GetResponse()) { }
            } catch (WebException) { stopped = true; }
            Require(stopped, "Exit must stop the owned server");
        }
    }

    [STAThread]
    private static int Main(string[] args)
    {
        try {
            Application.EnableVisualStyles(); Application.SetCompatibleTextRenderingDefault(false);
            Run(args[0], "normal");
            Run(args[0], "early-exit");
            Run(Path.Combine(args[0], "missing-package"), "missing");
            Run(args[0], "crash");
            Console.WriteLine("PASS: no launcher Form; tray Open/Exit; duplicate reopen; startup exit; missing files; server failure; owned server cleanup");
            return 0;
        } catch (Exception ex) { Console.Error.WriteLine(ex); return 1; }
    }
}
