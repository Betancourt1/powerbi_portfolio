using System.Text.Json.Nodes;

namespace VinosAmerica.PowerBiCli;

internal sealed record ModelField(string Table, string Property, bool IsMeasure)
{
    public static ModelField Parse(string value, bool measure)
    {
        var separator = value.IndexOf('.');
        if (separator <= 0 || separator == value.Length - 1)
        {
            throw new CliException($"Referencia inválida '{value}'. Use Tabla.Campo.");
        }
        return new ModelField(value[..separator], value[(separator + 1)..], measure);
    }
}

internal static class ReportEditor
{
    public static string AddPage(PbipProject project, string displayName, int width, int height)
    {
        if (FindPages(project).Any(page => page.DisplayName.Equals(displayName, StringComparison.OrdinalIgnoreCase)))
        {
            throw new CliException($"La página ya existe: {displayName}");
        }

        var id = PbipProject.NewObjectId();
        ProjectGenerator.WritePage(project.PagesDirectory, id, displayName, width, height);
        var pagesMetadataPath = Path.Combine(project.PagesDirectory, "pages.json");
        var metadata = JsonFiles.Read(pagesMetadataPath);
        var order = metadata["pageOrder"]?.AsArray()
            ?? throw new CliException("pages.json no contiene pageOrder.");
        order.Add(id);
        JsonFiles.Write(pagesMetadataPath, metadata);
        return id;
    }

    public static string AddVisual(
        PbipProject project,
        string pageName,
        string type,
        IReadOnlyList<ModelField> fields,
        double x,
        double y,
        double width,
        double height)
    {
        var page = FindPages(project).SingleOrDefault(item =>
            item.Id.Equals(pageName, StringComparison.OrdinalIgnoreCase)
            || item.DisplayName.Equals(pageName, StringComparison.OrdinalIgnoreCase));
        if (string.IsNullOrEmpty(page.Id))
        {
            throw new CliException($"No se encontró la página: {pageName}");
        }
        ValidateVisualFields(type, fields);

        var id = PbipProject.NewObjectId();
        var visualDirectory = Path.Combine(project.PagesDirectory, page.Id, "visuals", id);
        var existingVisuals = Directory.Exists(Path.Combine(project.PagesDirectory, page.Id, "visuals"))
            ? Directory.GetDirectories(Path.Combine(project.PagesDirectory, page.Id, "visuals")).Length
            : 0;
        var queryState = BuildQueryState(type, fields);
        var visual = new JsonObject
        {
            ["$schema"] = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/visualContainer/2.2.0/schema.json",
            ["name"] = id,
            ["position"] = new JsonObject
            {
                ["x"] = x,
                ["y"] = y,
                ["z"] = existingVisuals * 1000,
                ["height"] = height,
                ["width"] = width,
                ["tabOrder"] = existingVisuals * 1000
            },
            ["visual"] = new JsonObject
            {
                ["visualType"] = MapVisualType(type),
                ["query"] = new JsonObject { ["queryState"] = queryState },
                ["drillFilterOtherVisuals"] = true
            }
        };
        JsonFiles.Write(Path.Combine(visualDirectory, "visual.json"), visual);
        return id;
    }

    internal static IReadOnlyList<(string Id, string DisplayName)> FindPages(PbipProject project)
    {
        var pages = new List<(string, string)>();
        foreach (var path in Directory.EnumerateFiles(project.PagesDirectory, "page.json", SearchOption.AllDirectories))
        {
            var page = JsonFiles.Read(path);
            pages.Add((
                page["name"]?.GetValue<string>() ?? Path.GetFileName(Path.GetDirectoryName(path)) ?? "",
                page["displayName"]?.GetValue<string>() ?? ""));
        }
        return pages;
    }

    private static JsonObject BuildQueryState(string type, IReadOnlyList<ModelField> fields)
    {
        var normalizedType = type.ToLowerInvariant();
        if (normalizedType is "bar" or "clusteredbar")
        {
            return new JsonObject
            {
                ["Category"] = Role([fields[0]]),
                ["Y"] = Role([fields[1]])
            };
        }

        return new JsonObject
        {
            ["Values"] = Role(fields)
        };
    }

    private static JsonObject Role(IEnumerable<ModelField> fields) => new()
    {
        ["projections"] = new JsonArray(fields.Select(Projection).ToArray())
    };

    private static JsonNode Projection(ModelField field)
    {
        var fieldKind = field.IsMeasure ? "Measure" : "Column";
        return new JsonObject
        {
            ["field"] = new JsonObject
            {
                [fieldKind] = new JsonObject
                {
                    ["Expression"] = new JsonObject
                    {
                        ["SourceRef"] = new JsonObject { ["Entity"] = field.Table }
                    },
                    ["Property"] = field.Property
                }
            },
            ["queryRef"] = $"{field.Table}.{field.Property}",
            ["nativeQueryRef"] = field.Property
        };
    }

    private static string MapVisualType(string type) => type.ToLowerInvariant() switch
    {
        "card" => "card",
        "slicer" => "slicer",
        "table" => "tableEx",
        "bar" or "clusteredbar" => "clusteredBarChart",
        _ => throw new CliException($"Visual no soportado: {type}")
    };

    private static void ValidateVisualFields(string type, IReadOnlyList<ModelField> fields)
    {
        var normalizedType = type.ToLowerInvariant();
        if (normalizedType is "card" or "slicer" && fields.Count != 1)
        {
            throw new CliException($"El visual {type} requiere exactamente un campo.");
        }
        if (normalizedType is "bar" or "clusteredbar" && fields.Count != 2)
        {
            throw new CliException("El visual bar requiere --category y --value.");
        }
        if (normalizedType == "table" && fields.Count == 0)
        {
            throw new CliException("El visual table requiere al menos un campo.");
        }
        _ = MapVisualType(type);
    }
}
