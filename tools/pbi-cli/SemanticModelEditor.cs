using System.Text.Json;
using Microsoft.AnalysisServices.Tabular;

namespace VinosAmerica.PowerBiCli;

internal sealed record ColumnSpec(
    string Name,
    string Type,
    string? Source = null,
    string? FormatString = null,
    bool Nullable = true);

internal static class SemanticModelEditor
{
    public static void CreateEmpty(string definitionDirectory, string culture, int compatibilityLevel)
    {
        var model = new Model
        {
            Name = "Model",
            Culture = culture
        };
        var database = new Database
        {
            Name = "Model",
            CompatibilityLevel = compatibilityLevel,
            Model = model
        };
        TmdlSerializer.SerializeDatabaseToFolder(database, definitionDirectory);
        var modelPath = Path.Combine(definitionDirectory, "model.tmdl");
        if (!File.Exists(modelPath))
        {
            JsonFiles.WriteText(
                modelPath,
                $"model Model{Environment.NewLine}\tculture: {culture}{Environment.NewLine}");
        }
    }

    public static void AddTable(
        PbipProject project,
        string tableName,
        string sql,
        IReadOnlyList<ColumnSpec> columns,
        string connector,
        string server,
        string? database,
        string mode)
    {
        if (columns.Count == 0)
        {
            throw new CliException("La tabla necesita al menos una columna.");
        }

        var model = TmdlSerializer.DeserializeModelFromFolder(project.ModelDefinitionDirectory);
        if (model.Tables.Any(table => table.Name.Equals(tableName, StringComparison.OrdinalIgnoreCase)))
        {
            throw new CliException($"La tabla ya existe: {tableName}");
        }

        var table = new Table
        {
            Name = tableName,
            LineageTag = Guid.NewGuid().ToString()
        };

        foreach (var specification in columns)
        {
            var column = new DataColumn
            {
                Name = specification.Name,
                SourceColumn = specification.Source ?? specification.Name,
                DataType = ParseDataType(specification.Type),
                IsNullable = specification.Nullable,
                LineageTag = Guid.NewGuid().ToString()
            };
            if (!string.IsNullOrWhiteSpace(specification.FormatString))
            {
                column.FormatString = specification.FormatString;
            }
            table.Columns.Add(column);
        }

        table.Partitions.Add(new Partition
        {
            Name = tableName,
            Mode = ParseMode(mode),
            Source = new MPartitionSource
            {
                Expression = BuildMExpression(connector, server, database, sql)
            }
        });
        model.Tables.Add(table);
        SerializeAtomically(model, project.ModelDefinitionDirectory);
    }

    public static IReadOnlyList<ColumnSpec> ReadColumns(string path)
    {
        var columns = System.Text.Json.JsonSerializer.Deserialize<List<ColumnSpec>>(
            File.ReadAllText(path),
            new JsonSerializerOptions { PropertyNameCaseInsensitive = true });
        return columns ?? throw new CliException($"No se pudieron leer columnas desde {path}.");
    }

    private static DataType ParseDataType(string value) => value.ToLowerInvariant() switch
    {
        "string" => DataType.String,
        "int64" or "integer" => DataType.Int64,
        "double" or "number" => DataType.Double,
        "decimal" => DataType.Decimal,
        "datetime" or "date" => DataType.DateTime,
        "boolean" or "bool" => DataType.Boolean,
        "binary" => DataType.Binary,
        _ => throw new CliException($"Tipo de columna no soportado: {value}")
    };

    private static ModeType ParseMode(string value) => value.ToLowerInvariant() switch
    {
        "import" => ModeType.Import,
        "directquery" or "direct-query" => ModeType.DirectQuery,
        _ => throw new CliException($"Modo no soportado: {value}")
    };

    private static string BuildMExpression(string connector, string server, string? database, string sql)
    {
        var escapedSql = EscapeMText(sql);
        var escapedServer = EscapeMText(server);
        var escapedDatabase = EscapeMText(database ?? string.Empty);
        return connector.ToLowerInvariant() switch
        {
            "sqlserver" or "sql-server" => string.IsNullOrWhiteSpace(database)
                ? throw new CliException("El conector sqlserver requiere --database.")
                : $"let\n    Source = Sql.Database(\"{escapedServer}\", \"{escapedDatabase}\"),\n    Result = Value.NativeQuery(Source, \"{escapedSql}\")\nin\n    Result",
            "hana" or "saphana" => $"SapHana.Database(\"{escapedServer}\", [Query=\"{escapedSql}\"])",
            _ => throw new CliException($"Conector no soportado: {connector}")
        };
    }

    private static string EscapeMText(string value) => value
        .Replace("\"", "\"\"")
        .Replace("\r\n", "\n")
        .Replace("\r", "\n")
        .Replace("\t", "#(tab)")
        .Replace("\n", "#(lf)");

    private static void SerializeAtomically(Model model, string destination)
    {
        var temporaryDirectory = Path.Combine(Path.GetTempPath(), $"pbi-cli-tmdl-{Guid.NewGuid():N}");
        Directory.CreateDirectory(temporaryDirectory);
        try
        {
            TmdlSerializer.SerializeModelToFolder(model, temporaryDirectory);
            foreach (var source in Directory.EnumerateFiles(temporaryDirectory, "*.tmdl", SearchOption.AllDirectories))
            {
                var relativePath = Path.GetRelativePath(temporaryDirectory, source);
                JsonFiles.CopyAtomically(source, Path.Combine(destination, relativePath));
            }
        }
        finally
        {
            Directory.Delete(temporaryDirectory, true);
        }
    }
}
