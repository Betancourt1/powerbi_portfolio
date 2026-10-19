using System.Diagnostics;

namespace VinosAmerica.PowerBiCli;

internal static class ExternalTools
{
    public static Task<int> InspectAsync(string project, CliArguments arguments)
    {
        var root = FindRepositoryRoot();
        var script = Path.Combine(root, "skills", "pbip-dashboard-context", "scripts", "powerbi_dashboard_context.py");
        var commandArguments = new List<string> { script, project, "--root", root };
        if (arguments.Has("node"))
        {
            commandArguments.AddRange(["--node", arguments.Required("node")]);
        }
        else
        {
            commandArguments.Add("--map");
        }
        return RunPythonAsync(commandArguments);
    }

    public static Task<int> DesktopAsync(CliArguments arguments)
    {
        var root = FindRepositoryRoot();
        var script = Path.Combine(root, "skills", "pbip-dashboard-context", "scripts", "reload_powerbi_desktop.py");
        var commandArguments = new List<string> { script };
        var action = arguments.Optional("action", "manifest")!.ToLowerInvariant();
        if (action == "manifest")
        {
            commandArguments.Add("--manifest");
        }
        else if (action == "reload" && arguments.Has("model"))
        {
            commandArguments.AddRange(["--method", "file.reload/v1", "--args-json", "{\"reloadModelDefinition\":true}"]);
        }
        else if (action != "reload")
        {
            throw new CliException("--action debe ser manifest o reload.");
        }
        return RunPythonAsync(commandArguments);
    }

    private static async Task<int> RunPythonAsync(IReadOnlyList<string> arguments)
    {
        var executable = OperatingSystem.IsWindows() ? "python" : "python3";
        var startInfo = new ProcessStartInfo(executable)
        {
            UseShellExecute = false
        };
        foreach (var argument in arguments)
        {
            startInfo.ArgumentList.Add(argument);
        }
        using var process = Process.Start(startInfo)
            ?? throw new CliException($"No se pudo iniciar {executable}.");
        await process.WaitForExitAsync();
        return process.ExitCode;
    }

    private static string FindRepositoryRoot()
    {
        for (var directory = new DirectoryInfo(Environment.CurrentDirectory); directory is not null; directory = directory.Parent)
        {
            if (File.Exists(Path.Combine(directory.FullName, "skills", "pbip-dashboard-context", "SKILL.md")))
            {
                return directory.FullName;
            }
        }
        throw new CliException("No se encontró la raíz del repositorio con skills/pbip-dashboard-context.");
    }
}
