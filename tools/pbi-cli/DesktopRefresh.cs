using Microsoft.AnalysisServices.Tabular;

namespace VinosAmerica.PowerBiCli;

internal static class DesktopRefresh
{
    public static int Execute(CliArguments arguments)
    {
        if (!OperatingSystem.IsWindows())
        {
            throw new CliException("La actualización del modelo local de Power BI Desktop solo está disponible en Windows.");
        }

        var requestedPort = arguments.Integer("port", 0);
        if (arguments.Has("port") && requestedPort is < 1 or > 65535)
        {
            throw new CliException("--port debe estar entre 1 y 65535.");
        }

        var endpoint = DesktopQuery.ResolveEndpoint(requestedPort, arguments.Optional("database"));
        var server = new Server();
        try
        {
            server.Connect($"Data Source=localhost:{endpoint.Port}");
            var database = server.Databases.FindByName(endpoint.Database)
                ?? throw new CliException($"No se encontró el catálogo local {endpoint.Database}.");

            database.Model.RequestRefresh(RefreshType.Full);
            database.Model.SaveChanges();
            Console.WriteLine($"Modelo actualizado: {endpoint.Database} (puerto {endpoint.Port}).");
            return 0;
        }
        catch (CliException)
        {
            throw;
        }
        catch (Exception exception)
        {
            throw new CliException($"No se pudo actualizar el modelo local: {exception.Message}");
        }
        finally
        {
            if (server.Connected)
            {
                server.Disconnect();
            }
        }
    }
}
