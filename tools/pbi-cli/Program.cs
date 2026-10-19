namespace VinosAmerica.PowerBiCli;

internal static class Program
{
    private static async Task<int> Main(string[] args)
    {
        Console.OutputEncoding = new System.Text.UTF8Encoding(false);

        try
        {
            if (args.Length == 0 || args[0] is "help" or "--help" or "-h")
            {
                PrintHelp();
                return 0;
            }

            var command = args[0].ToLowerInvariant();
            var arguments = CliArguments.Parse(args.Skip(1));
            return command switch
            {
                "init" => Initialize(arguments),
                "add-table" => AddTable(arguments),
                "add-page" => AddPage(arguments),
                "add-visual" => AddVisual(arguments),
                "validate" => await ValidateAsync(arguments),
                "inspect" => await ExternalTools.InspectAsync(arguments.Required("project"), arguments),
                "desktop" => await ExternalTools.DesktopAsync(arguments),
                "query" or "dax" => DesktopQuery.Execute(arguments),
                "refresh" => DesktopRefresh.Execute(arguments),
                _ => throw new CliException($"Comando no soportado: {command}")
            };
        }
        catch (CliException exception)
        {
            Console.Error.WriteLine($"Error: {exception.Message}");
            return 2;
        }
        catch (Exception exception)
        {
            Console.Error.WriteLine(exception);
            return 1;
        }
    }

    private static int Initialize(CliArguments arguments)
    {
        var project = ProjectGenerator.Create(
            arguments.Required("output"),
            arguments.Required("name"),
            arguments.Optional("culture", "es-MX")!,
            arguments.Integer("compatibility", 1600));
        Console.WriteLine(project.PbipPath);
        return 0;
    }

    private static int AddTable(CliArguments arguments)
    {
        var project = PbipProject.Open(arguments.Required("project"));
        var sql = File.ReadAllText(arguments.Required("sql-file"));
        var columns = SemanticModelEditor.ReadColumns(arguments.Required("columns-file"));
        SemanticModelEditor.AddTable(
            project,
            arguments.Required("name"),
            sql,
            columns,
            arguments.Required("connector"),
            arguments.Required("server"),
            arguments.Optional("database"),
            arguments.Optional("mode", "import")!);
        Console.WriteLine($"Tabla creada: {arguments.Required("name")}");
        return 0;
    }

    private static int AddPage(CliArguments arguments)
    {
        var project = PbipProject.Open(arguments.Required("project"));
        var pageId = ReportEditor.AddPage(
            project,
            arguments.Required("name"),
            arguments.Integer("width", 1920),
            arguments.Integer("height", 1080));
        Console.WriteLine($"Página creada: {pageId}");
        return 0;
    }

    private static int AddVisual(CliArguments arguments)
    {
        var project = PbipProject.Open(arguments.Required("project"));
        var type = arguments.Required("type");
        var fields = new List<ModelField>();
        if (type.Equals("bar", StringComparison.OrdinalIgnoreCase)
            || type.Equals("clusteredbar", StringComparison.OrdinalIgnoreCase))
        {
            fields.Add(ModelField.Parse(arguments.Required("category"), false));
            fields.Add(ModelField.Parse(
                arguments.Required("value"),
                !arguments.Optional("value-kind", "measure")!.Equals("column", StringComparison.OrdinalIgnoreCase)));
        }
        else
        {
            fields.AddRange(arguments.Many("field").Select(value => ModelField.Parse(value, false)));
            fields.AddRange(arguments.Many("measure").Select(value => ModelField.Parse(value, true)));
        }

        var visualId = ReportEditor.AddVisual(
            project,
            arguments.Required("page"),
            type,
            fields,
            arguments.Number("x", 40),
            arguments.Number("y", 40),
            arguments.Number("width", 480),
            arguments.Number("height", 240));
        Console.WriteLine($"Visual creado: {visualId}");
        return 0;
    }

    private static async Task<int> ValidateAsync(CliArguments arguments)
    {
        var project = PbipProject.Open(arguments.Required("project"));
        var errors = await new ProjectValidator().ValidateAsync(project, !arguments.Has("offline"));
        if (errors.Count == 0)
        {
            Console.WriteLine("Proyecto válido.");
            return 0;
        }

        foreach (var error in errors)
        {
            Console.Error.WriteLine(error);
        }
        return 1;
    }

    private static void PrintHelp()
    {
        Console.WriteLine("""
            pbi init --name NAME --output DIR [--culture es-MX] [--compatibility 1600]
            pbi add-table --project PBIP --name TABLE --sql-file FILE --columns-file FILE --connector sqlserver|hana --server HOST [--database DB] [--mode import|directQuery]
            pbi add-page --project PBIP --name NAME [--width 1920] [--height 1080]
            pbi add-visual --project PBIP --page PAGE --type card|slicer|table --field TABLE.COLUMN [--measure TABLE.MEASURE]
            pbi add-visual --project PBIP --page PAGE --type bar --category TABLE.COLUMN --value TABLE.MEASURE [--value-kind measure|column]
            pbi validate --project PBIP [--offline]
            pbi inspect --project PBIP [--node NODE]
            pbi desktop --action manifest|reload [--model]
            pbi query --query DAX [--format table|json] [--port PORT] [--database DATABASE] [--timeout 120]
            pbi query --file FILE [--format table|json] [--port PORT] [--database DATABASE] [--timeout 120]
            pbi dax --query DAX [--format table|json] [--port PORT] [--database DATABASE] [--timeout 120]
            pbi dax --file FILE [--format table|json] [--port PORT] [--database DATABASE] [--timeout 120]
            pbi refresh [--port PORT] [--database DATABASE]
            """);
    }
}
