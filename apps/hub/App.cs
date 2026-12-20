using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;

[assembly: System.Reflection.AssemblyProduct("Ifscape Hub")]
[assembly: System.Reflection.AssemblyCompany("Ifscape")]
#if DESKTOP
[assembly: System.Reflection.AssemblyTitle("若境中心 · Ifscape Hub")]
#else
[assembly: System.Reflection.AssemblyTitle("Ifscape CLI")]
#endif

internal static class App {
    internal static readonly string Home = Path.GetDirectoryName(typeof(App).Assembly.Location);
    internal static readonly string Engine = Path.Combine(Home, "Engine");

    // Preserve arguments including embedded quotes and trailing directory separators.
    private static string Quote(string arg) {
        return "\"" + Regex.Replace(arg, @"(\\*)""", "$1$1\\\"").TrimEnd('\\')
            + new string('\\', 2 * (arg.Length - arg.TrimEnd('\\').Length)) + "\"";
    }

    internal static ProcessStartInfo Launch(string[] args, bool graphical) {
        string runtime = Path.Combine(Home, "Runtime");
        var psi = new ProcessStartInfo(Path.Combine(runtime, "python.exe")) {
            UseShellExecute = false, CreateNoWindow = graphical,
            WorkingDirectory = graphical ? Home : Environment.CurrentDirectory,
            Arguments = "-I -B -X utf8 " + Quote(Path.Combine(Engine, "ifscape.py")) + " " +
                        string.Join(" ", args.Select(Quote)),
            RedirectStandardOutput = graphical, RedirectStandardError = graphical
        };
        if (graphical) {
            psi.StandardOutputEncoding = Encoding.UTF8;
            psi.StandardErrorEncoding = Encoding.UTF8;
        }
        var env = psi.EnvironmentVariables;
        foreach (string k in new [] { "PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONUSERBASE",
                    "PYTHONPYCACHEPREFIX", "PYTHONINSPECT",
                    "EM_CONFIG", "EM_CACHE", "EMSDK", "IFSCAPE_EMSDK", "EMSDK_PYTHON", "EM_FROZEN_CACHE",
                    "IFSCAPE_BUILD_PYTHON", "TCL_LIBRARY", "TK_LIBRARY" })
            env.Remove(k);
        env["IFSCAPE_HOME"] = Home;
        env["PYTHONNOUSERSITE"] = "1";
        env["PYTHONDONTWRITEBYTECODE"] = "1";
        env["PATH"] = runtime + ";" + env["PATH"];
        return psi;
    }
#if !DESKTOP
    public static int Main(string[] args) {
        try {
            using (var p = Process.Start(Launch(args, false))) {
                p.WaitForExit();
                return p.ExitCode;
            }
        } catch (Exception e) {
            Console.Error.WriteLine("Ifscape CLI: " + e.Message);
            return 1;
        }
    }
#endif
}
