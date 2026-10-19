using System.Text.Json.Nodes;

namespace VinosAmerica.PowerBiCli;

internal sealed record PbipProject(
    string Root,
    string PbipPath,
    string ReportDirectory,
    string SemanticModelDirectory)
{
    public string ReportDefinitionDirectory => Path.Combine(ReportDirectory, "definition");
    public string PagesDirectory => Path.Combine(ReportDefinitionDirectory, "pages");
    public string ModelDefinitionDirectory => Path.Combine(SemanticModelDirectory, "definition");

    public static PbipProject Open(string inputPath)
    {
        var absolutePath = Path.GetFullPath(inputPath);
        var pbipPath = Directory.Exists(absolutePath)
            ? Directory.GetFiles(absolutePath, "*.pbip", SearchOption.TopDirectoryOnly).SingleOrDefault()
            : absolutePath;

        if (pbipPath is null || !File.Exists(pbipPath) || !pbipPath.EndsWith(".pbip", StringComparison.OrdinalIgnoreCase))
        {
            throw new CliException($"No se encontró un único archivo .pbip en {inputPath}.");
        }

        var root = Path.GetDirectoryName(pbipPath)!;
        var pbip = JsonFiles.Read(pbipPath);
        var reportRelativePath = pbip["artifacts"]?[0]?["report"]?["path"]?.GetValue<string>()
            ?? throw new CliException("El .pbip no contiene artifacts[0].report.path.");
        var reportDirectory = Path.GetFullPath(Path.Combine(root, reportRelativePath));
        var pbirPath = Path.Combine(reportDirectory, "definition.pbir");
        var pbir = JsonFiles.Read(pbirPath);
        var modelRelativePath = pbir["datasetReference"]?["byPath"]?["path"]?.GetValue<string>()
            ?? throw new CliException("definition.pbir no contiene datasetReference.byPath.path.");
        var modelDirectory = Path.GetFullPath(Path.Combine(reportDirectory, modelRelativePath));

        return new PbipProject(root, pbipPath, reportDirectory, modelDirectory);
    }

    public static string NewObjectId() => Guid.NewGuid().ToString("N")[..20];
}
