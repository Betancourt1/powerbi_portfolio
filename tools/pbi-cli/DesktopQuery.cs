using System.Globalization;
using System.Net.NetworkInformation;
using System.Text.Json;
using System.Xml.Linq;
using Microsoft.AnalysisServices.AdomdClient;

namespace VinosAmerica.PowerBiCli;

internal static class DesktopQuery
{
    public static int Execute(CliArguments arguments)
    {
        if (!OperatingSystem.IsWindows())
        {
            throw new CliException("Las consultas al modelo local de Power BI Desktop solo están disponibles en Windows.");
        }

        var query = ReadQuery(arguments);
        var format = arguments.Optional("format", "table")!.ToLowerInvariant();
        if (format is not ("table" or "json"))
        {
            throw new CliException("--format debe ser table o json.");
        }

        var timeout = arguments.Integer("timeout", 120);
        if (timeout < 1)
        {
            throw new CliException("--timeout debe ser mayor que cero.");
        }

        var requestedPort = arguments.Integer("port", 0);
        if (arguments.Has("port") && requestedPort is < 1 or > 65535)
        {
            throw new CliException("--port debe estar entre 1 y 65535.");
        }

        var endpoint = ResolveEndpoint(requestedPort, arguments.Optional("database"));

        try
        {
            using var connection = new AdomdConnection(
                $"Data Source=localhost:{endpoint.Port};Initial Catalog={endpoint.Database};Integrated Security=SSPI;");
            connection.Open();

            using var command = connection.CreateCommand();
            command.CommandText = query;
            command.CommandTimeout = timeout;

            using var reader = command.ExecuteReader();
            if (format == "json")
            {
                WriteJson(reader);
            }
            else
            {
                WriteTable(reader);
            }
            return 0;
        }
        catch (CliException)
        {
            throw;
        }
        catch (Exception exception)
        {
            throw new CliException($"No se pudo ejecutar la consulta: {exception.Message}");
        }
    }

    private static string ReadQuery(CliArguments arguments)
    {
        var inline = arguments.Optional("query");
        var file = arguments.Optional("file");
        if (inline is not null && file is not null)
        {
            throw new CliException("Use --query o --file, no ambos.");
        }
        if (inline is null && file is null)
        {
            throw new CliException("Falta --query o --file.");
        }

        var query = inline ?? ReadQueryFile(file!);
        return string.IsNullOrWhiteSpace(query)
            ? throw new CliException("La consulta está vacía.")
            : query;
    }

    private static string ReadQueryFile(string path)
    {
        if (!File.Exists(path))
        {
            throw new CliException($"No existe el archivo de consulta: {path}");
        }
        return File.ReadAllText(path);
    }

    internal static DesktopEndpoint ResolveEndpoint(int requestedPort, string? requestedDatabase)
    {
        var endpoints = FindActiveEndpoints();
        DesktopEndpoint? endpoint;

        if (requestedPort > 0)
        {
            endpoint = endpoints.FirstOrDefault(item => item.Port == requestedPort);
            if (endpoint is null && string.IsNullOrWhiteSpace(requestedDatabase))
            {
                throw new CliException($"No se encontró el catálogo del puerto {requestedPort}; indique --database.");
            }
            endpoint ??= new DesktopEndpoint(requestedPort, requestedDatabase!);
        }
        else
        {
            endpoint = endpoints.Count switch
            {
                0 => throw new CliException("No se encontró un modelo local activo de Power BI Desktop."),
                1 => endpoints[0],
                _ => throw new CliException(
                    $"Hay varios modelos locales activos. Indique --port: {string.Join(", ", endpoints.Select(item => item.Port))}")
            };
        }

        if (!string.IsNullOrWhiteSpace(requestedDatabase))
        {
            endpoint = endpoint with { Database = requestedDatabase };
        }
        return endpoint;
    }

    private static List<DesktopEndpoint> FindActiveEndpoints()
    {
        var activePorts = IPGlobalProperties.GetIPGlobalProperties()
            .GetActiveTcpListeners()
            .Select(endpoint => endpoint.Port)
            .ToHashSet();
        var endpoints = new List<DesktopEndpoint>();

        foreach (var root in WorkspaceRoots().Distinct(StringComparer.OrdinalIgnoreCase))
        {
            if (!Directory.Exists(root))
            {
                continue;
            }

            foreach (var workspace in Directory.EnumerateDirectories(root, "AnalysisServicesWorkspace_*"))
            {
                var dataDirectory = Path.Combine(workspace, "Data");
                var port = ReadPort(Path.Combine(dataDirectory, "msmdsrv.port.txt"));
                var database = ReadDatabase(dataDirectory);
                if (port is null || database is null || !activePorts.Contains(port.Value))
                {
                    continue;
                }
                endpoints.Add(new DesktopEndpoint(port.Value, database));
            }
        }

        return endpoints
            .DistinctBy(endpoint => endpoint.Port)
            .OrderBy(endpoint => endpoint.Port)
            .ToList();
    }

    private static IEnumerable<string> WorkspaceRoots()
    {
        var userProfile = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        var localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);

        yield return Path.Combine(userProfile, "Microsoft", "Power BI Desktop Store App", "AnalysisServicesWorkspaces");
        yield return Path.Combine(localAppData, "Microsoft", "Power BI Desktop", "AnalysisServicesWorkspaces");
        yield return Path.Combine(localAppData, "Microsoft", "Power BI Desktop Store App", "AnalysisServicesWorkspaces");
    }

    private static int? ReadPort(string path)
    {
        if (!File.Exists(path))
        {
            return null;
        }
        var text = File.ReadAllText(path).Replace("\0", string.Empty).Trim();
        return int.TryParse(text, out var port) ? port : null;
    }

    private static string? ReadDatabase(string dataDirectory)
    {
        foreach (var path in Directory.EnumerateFiles(dataDirectory, "*.db.xml")
                     .OrderByDescending(File.GetLastWriteTimeUtc))
        {
            try
            {
                var database = XDocument.Load(path)
                    .Descendants()
                    .FirstOrDefault(element => element.Name.LocalName == "Database");
                var name = database?.Elements()
                    .FirstOrDefault(element => element.Name.LocalName == "Name")?
                    .Value;
                if (!string.IsNullOrWhiteSpace(name))
                {
                    return name;
                }
            }
            catch (Exception exception) when (exception is IOException or UnauthorizedAccessException or System.Xml.XmlException)
            {
                // Otro archivo del workspace puede estar cambiando mientras Desktop guarda el modelo.
            }
        }
        return null;
    }

    private static void WriteTable(AdomdDataReader reader)
    {
        Console.WriteLine(string.Join('\t', Enumerable.Range(0, reader.FieldCount).Select(reader.GetName)));
        while (reader.Read())
        {
            var values = Enumerable.Range(0, reader.FieldCount)
                .Select(index => EscapeTableValue(FormatValue(reader.GetValue(index))));
            Console.WriteLine(string.Join('\t', values));
        }
    }

    private static void WriteJson(AdomdDataReader reader)
    {
        using var writer = new Utf8JsonWriter(
            Console.OpenStandardOutput(),
            new JsonWriterOptions { Indented = true });
        writer.WriteStartArray();
        while (reader.Read())
        {
            writer.WriteStartObject();
            for (var index = 0; index < reader.FieldCount; index++)
            {
                writer.WritePropertyName(reader.GetName(index));
                WriteJsonValue(writer, reader.GetValue(index));
            }
            writer.WriteEndObject();
        }
        writer.WriteEndArray();
        writer.Flush();
    }

    private static void WriteJsonValue(Utf8JsonWriter writer, object value)
    {
        switch (value)
        {
            case DBNull:
                writer.WriteNullValue();
                break;
            case bool boolean:
                writer.WriteBooleanValue(boolean);
                break;
            case byte number:
                writer.WriteNumberValue(number);
                break;
            case short number:
                writer.WriteNumberValue(number);
                break;
            case int number:
                writer.WriteNumberValue(number);
                break;
            case long number:
                writer.WriteNumberValue(number);
                break;
            case float number:
                writer.WriteNumberValue(number);
                break;
            case double number:
                writer.WriteNumberValue(number);
                break;
            case decimal number:
                writer.WriteNumberValue(number);
                break;
            case DateTime dateTime:
                writer.WriteStringValue(dateTime.ToString("O", CultureInfo.InvariantCulture));
                break;
            default:
                writer.WriteStringValue(FormatValue(value));
                break;
        }
    }

    private static string FormatValue(object value) => value switch
    {
        DBNull => string.Empty,
        DateTime dateTime => dateTime.ToString("yyyy-MM-ddTHH:mm:ss", CultureInfo.InvariantCulture),
        IFormattable formattable => formattable.ToString(null, CultureInfo.InvariantCulture) ?? string.Empty,
        _ => value.ToString() ?? string.Empty
    };

    private static string EscapeTableValue(string value) =>
        value.Replace('\t', ' ').Replace('\r', ' ').Replace('\n', ' ');

    internal sealed record DesktopEndpoint(int Port, string Database);
}
