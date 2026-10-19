using System.Text;
using System.Text.Json.Nodes;
using Json.Schema;
using Microsoft.AnalysisServices.Tabular;

namespace VinosAmerica.PowerBiCli;

internal sealed class ProjectValidator
{
    private readonly HttpClient httpClient = new();
    private readonly Dictionary<Uri, JsonSchema> schemas = [];

    public async Task<IReadOnlyList<string>> ValidateAsync(PbipProject project, bool onlineSchemas)
    {
        var errors = new List<string>();
        var requiredFiles = new[]
        {
            project.PbipPath,
            Path.Combine(project.ReportDirectory, "definition.pbir"),
            Path.Combine(project.ReportDefinitionDirectory, "report.json"),
            Path.Combine(project.PagesDirectory, "pages.json"),
            Path.Combine(project.SemanticModelDirectory, "definition.pbism"),
            Path.Combine(project.ModelDefinitionDirectory, "database.tmdl"),
            Path.Combine(project.ModelDefinitionDirectory, "model.tmdl")
        };
        errors.AddRange(requiredFiles.Where(path => !File.Exists(path)).Select(path => $"Falta {path}"));

        foreach (var path in EnumerateJsonFiles(project.Root))
        {
            try
            {
                ValidateEncoding(path, errors);
                var document = JsonFiles.Read(path);
                var schemaUrl = document["$schema"]?.GetValue<string>();
                if (schemaUrl is null)
                {
                    errors.Add($"{path}: falta $schema.");
                    continue;
                }

                if (onlineSchemas)
                {
                    await ValidateJsonSchemaAsync(path, document, new Uri(schemaUrl), errors);
                }
            }
            catch (Exception exception)
            {
                errors.Add($"{path}: {exception.Message}");
            }
        }

        Model? model = null;
        try
        {
            model = TmdlSerializer.DeserializeModelFromFolder(project.ModelDefinitionDirectory);
        }
        catch (Exception exception)
        {
            errors.Add($"TMDL inválido: {exception.Message}");
        }

        ValidatePages(project, errors);
        if (model is not null)
        {
            ValidateVisualReferences(project, model, errors);
        }
        return errors;
    }

    private async Task ValidateJsonSchemaAsync(string path, JsonNode document, Uri schemaUri, List<string> errors)
    {
        var schema = await LoadSchemaAsync(schemaUri);
        var options = new EvaluationOptions
        {
            OutputFormat = OutputFormat.List
        };
        SchemaRegistry.Global.Fetch = (uri, _) => LoadSchemaAsync(uri).GetAwaiter().GetResult();
        var element = System.Text.Json.JsonSerializer.SerializeToElement(document);
        var result = schema.Evaluate(element, options);
        if (!result.IsValid)
        {
            errors.Add($"{path}: no cumple {schemaUri}.");
        }
    }

    private async Task<JsonSchema> LoadSchemaAsync(Uri uri)
    {
        if (schemas.TryGetValue(uri, out var existing))
        {
            return existing;
        }

        var text = await httpClient.GetStringAsync(uri);
        var schema = JsonSchema.FromText(text);
        schemas[uri] = schema;
        return schema;
    }

    private static IEnumerable<string> EnumerateJsonFiles(string root) =>
        Directory.EnumerateFiles(root, "*", SearchOption.AllDirectories)
            .Where(path => new[] { ".json", ".pbip", ".pbir", ".pbism", ".platform" }
                .Contains(Path.GetExtension(path), StringComparer.OrdinalIgnoreCase));

    private static void ValidateEncoding(string path, List<string> errors)
    {
        var bytes = File.ReadAllBytes(path);
        if (bytes.Length >= 3 && bytes[0] == 0xef && bytes[1] == 0xbb && bytes[2] == 0xbf)
        {
            errors.Add($"{path}: debe usar UTF-8 sin BOM.");
        }
        _ = new UTF8Encoding(false, true).GetString(bytes);
    }

    private static void ValidatePages(PbipProject project, List<string> errors)
    {
        var metadataPath = Path.Combine(project.PagesDirectory, "pages.json");
        if (!File.Exists(metadataPath))
        {
            return;
        }

        var metadata = JsonFiles.Read(metadataPath);
        var pageOrder = metadata["pageOrder"]?.AsArray()
            .Select(node => node?.GetValue<string>() ?? "")
            .ToHashSet(StringComparer.OrdinalIgnoreCase) ?? [];
        var actualPages = ReportEditor.FindPages(project)
            .Select(page => page.Id)
            .ToHashSet(StringComparer.OrdinalIgnoreCase);
        foreach (var missing in pageOrder.Except(actualPages))
        {
            errors.Add($"pages.json referencia una página inexistente: {missing}");
        }
        var activePage = metadata["activePageName"]?.GetValue<string>();
        if (activePage is not null && !actualPages.Contains(activePage))
        {
            errors.Add($"activePageName no existe: {activePage}");
        }
    }

    private static void ValidateVisualReferences(PbipProject project, Model model, List<string> errors)
    {
        var tables = model.Tables.ToDictionary(table => table.Name, StringComparer.OrdinalIgnoreCase);
        foreach (var path in Directory.EnumerateFiles(project.PagesDirectory, "visual.json", SearchOption.AllDirectories))
        {
            var visual = JsonFiles.Read(path);
            Visit(visual, field =>
            {
                if (!tables.TryGetValue(field.Table, out var table))
                {
                    errors.Add($"{path}: tabla inexistente {field.Table}.");
                    return;
                }

                var exists = field.IsMeasure
                    ? table.Measures.Any(item => item.Name.Equals(field.Property, StringComparison.OrdinalIgnoreCase))
                    : table.Columns.Any(item => item.Name.Equals(field.Property, StringComparison.OrdinalIgnoreCase));
                if (!exists)
                {
                    errors.Add($"{path}: {(field.IsMeasure ? "medida" : "columna")} inexistente {field.Table}.{field.Property}.");
                }
            });
        }
    }

    private static void Visit(JsonNode? node, Action<ModelField> visit)
    {
        if (node is JsonObject obj)
        {
            foreach (var kind in new[] { "Column", "Measure" })
            {
                if (obj[kind] is JsonObject field
                    && field["Expression"]?["SourceRef"]?["Entity"]?.GetValue<string>() is { } table
                    && field["Property"]?.GetValue<string>() is { } property)
                {
                    visit(new ModelField(table, property, kind == "Measure"));
                }
            }
            foreach (var child in obj)
            {
                Visit(child.Value, visit);
            }
        }
        else if (node is JsonArray array)
        {
            foreach (var child in array)
            {
                Visit(child, visit);
            }
        }
    }
}
