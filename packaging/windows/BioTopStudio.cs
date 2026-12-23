// BioTopStudio.exe: small Windows launcher, so that Task Manager shows "BioTop Studio" with its icon.
// It runs start_windows.bat without a console window, opens the browser when the server answers and waits.
// Ending this process stops the server: start.py watches BIOTOP_LAUNCHER_PID.
// Built in .github/workflows/release.yml with the C# 5 compiler of .NET Framework 4 (part of Windows).
using System;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Net;
using System.Reflection;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("BioTop Studio")]
[assembly: AssemblyProduct("BioTop Studio")]
[assembly: AssemblyCompany("BioTop Studio")]

static class Program
{
    const string Url = "http://127.0.0.1:8080/";

    static bool Answers()
    {
        try
        {
            HttpWebRequest req = (HttpWebRequest)WebRequest.Create(Url + "api/health");
            req.Proxy = null;                       // a system proxy must not stand between the launcher and this computer
            req.Timeout = 1500;
            using (HttpWebResponse res = (HttpWebResponse)req.GetResponse())
            using (StreamReader body = new StreamReader(res.GetResponseStream()))
                return res.StatusCode == HttpStatusCode.OK && body.ReadToEnd().Contains("version_info");
        }
        catch (Exception) { return false; }
    }

    static void OpenBrowser()
    {
        if (Environment.GetEnvironmentVariable("BIOTOP_NO_BROWSER") == "1") return;
        try { Process.Start(Url); } catch (Exception) { }
    }

    static void Fail(string pl, string en)
    {
        if (Environment.GetEnvironmentVariable("BIOTOP_NO_BROWSER") == "1") return;
        bool polish = CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "pl";
        MessageBox.Show(polish ? pl : en, "BioTop Studio", MessageBoxButtons.OK, MessageBoxIcon.Warning);
    }

    [STAThread]
    static int Main()
    {
        string dir = AppDomain.CurrentDomain.BaseDirectory;
        string bat = Path.Combine(dir, "start_windows.bat");
        if (Answers()) { OpenBrowser(); return 0; } // already running: show it instead of starting a second server
        if (!File.Exists(bat))
        {
            Fail("Brakuje pliku start_windows.bat. Zainstaluj BioTop Studio ponownie.", "start_windows.bat is missing. Please reinstall BioTop Studio.");
            return 1;
        }
        ProcessStartInfo info = new ProcessStartInfo("cmd.exe", "/d /c \"\"" + bat + "\" --no-browser\"");
        info.WorkingDirectory = dir;
        info.UseShellExecute = false;
        info.CreateNoWindow = true;
        info.EnvironmentVariables["BIOTOP_NO_PAUSE"] = "1";
        info.EnvironmentVariables["BIOTOP_LAUNCHER_PID"] = Process.GetCurrentProcess().Id.ToString(CultureInfo.InvariantCulture);
        using (Process server = Process.Start(info))
        {
            bool ready = false;
            while (!server.WaitForExit(500))
                if (!ready && Answers()) { ready = true; OpenBrowser(); }
            if (server.ExitCode != 0 && !ready)
                Fail("BioTop Studio nie uruchomił się. Uruchom start_windows.bat w folderze programu, aby zobaczyć przyczynę:\n" + dir,
                     "BioTop Studio did not start. Run start_windows.bat in the program folder to see the reason:\n" + dir);
            return server.ExitCode;
        }
    }
}
