using System.Text.Json.Nodes;

namespace VinosAmerica.PowerBiCli;

internal static class ProjectGenerator
{
    public static PbipProject Create(string output, string name, string culture, int compatibilityLevel)
    {
        ValidateName(name);
        var root = Path.GetFullPath(output);
        if (Directory.Exists(root) && Directory.EnumerateFileSystemEntries(root).Any())
        {
            throw new CliException($"La carpeta de salida no está vacía: {root}");
        }

        Directory.CreateDirectory(root);
        var reportName = $"{name}.Report";
        var modelName = $"{name}.SemanticModel";
        var reportDirectory = Path.Combine(root, reportName);
        var modelDirectory = Path.Combine(root, modelName);
        var pagesDirectory = Path.Combine(reportDirectory, "definition", "pages");
        var modelDefinitionDirectory = Path.Combine(modelDirectory, "definition");
        Directory.CreateDirectory(pagesDirectory);
        Directory.CreateDirectory(modelDefinitionDirectory);

        var pbipPath = Path.Combine(root, $"{name}.pbip");
        JsonFiles.Write(pbipPath, new JsonObject
        {
            ["$schema"] = "https://developer.microsoft.com/json-schemas/fabric/pbip/pbipProperties/1.0.0/schema.json",
            ["version"] = "1.0",
            ["artifacts"] = new JsonArray(new JsonObject
            {
                ["report"] = new JsonObject { ["path"] = reportName }
            }),
            ["settings"] = new JsonObject { ["enableAutoRecovery"] = true }
        });

        JsonFiles.Write(Path.Combine(reportDirectory, "definition.pbir"), new JsonObject
        {
            ["$schema"] = "https://developer.microsoft.com/json-schemas/fabric/item/report/definitionProperties/2.0.0/schema.json",
            ["version"] = "4.0",
            ["datasetReference"] = new JsonObject
            {
                ["byPath"] = new JsonObject { ["path"] = $"../{modelName}" }
            }
        });
        WritePlatform(reportDirectory, "Report", name);

        var defaultPageId = PbipProject.NewObjectId();
        JsonFiles.Write(Path.Combine(reportDirectory, "definition", "version.json"), new JsonObject
        {
            ["$schema"] = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/versionMetadata/1.0.0/schema.json",
            ["version"] = "2.0.0"
        });
        JsonFiles.Write(Path.Combine(reportDirectory, "definition", "report.json"), new JsonObject
        {
            ["$schema"] = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/report/3.0.0/schema.json",
            ["themeCollection"] = new JsonObject(),
            ["settings"] = new JsonObject
            {
                ["useStylableVisualContainerHeader"] = true,
                ["exportDataMode"] = "AllowSummarized",
                ["defaultDrillFilterOtherVisuals"] = true,
                ["useEnhancedTooltips"] = true
            }
        });
        JsonFiles.Write(Path.Combine(pagesDirectory, "pages.json"), new JsonObject
        {
            ["$schema"] = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/pagesMetadata/1.0.0/schema.json",
            ["pageOrder"] = new JsonArray(defaultPageId),
            ["activePageName"] = defaultPageId
        });
        WritePage(pagesDirectory, defaultPageId, "Report", 1920, 1080);

        JsonFiles.Write(Path.Combine(modelDirectory, "definition.pbism"), new JsonObject
        {
            ["$schema"] = "https://developer.microsoft.com/json-schemas/fabric/item/semanticModel/definitionProperties/1.0.0/schema.json",
            ["version"] = "4.2",
            ["settings"] = new JsonObject()
        });
        WritePlatform(modelDirectory, "SemanticModel", name);
        SemanticModelEditor.CreateEmpty(modelDefinitionDirectory, culture, compatibilityLevel);

        JsonFiles.WriteText(Path.Combine(root, ".gitignore"), "**/.pbi/localSettings.json\n**/.pbi/cache.abf\n");
        return PbipProject.Open(pbipPath);
    }

    internal static void WritePage(string pagesDirectory, string id, string displayName, int width, int height)
    {
        JsonFiles.Write(Path.Combine(pagesDirectory, id, "page.json"), new JsonObject
        {
            ["$schema"] = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/page/2.0.0/schema.json",
            ["name"] = id,
            ["displayName"] = displayName,
            ["displayOption"] = "FitToPage",
            ["height"] = height,
            ["width"] = width
        });
    }

    private static void WritePlatform(string directory, string type, string displayName)
    {
        JsonFiles.Write(Path.Combine(directory, ".platform"), new JsonObject
        {
            ["$schema"] = "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
            ["metadata"] = new JsonObject
            {
                ["type"] = type,
                ["displayName"] = displayName
            },
            ["config"] = new JsonObject
            {
                ["version"] = "2.0",
                ["logicalId"] = Guid.NewGuid().ToString()
            }
        });
    }

    private static void ValidateName(string name)
    {
        if (string.IsNullOrWhiteSpace(name) || name.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0)
        {
            throw new CliException($"Nombre de proyecto inválido: {name}");
        }
    }
}
