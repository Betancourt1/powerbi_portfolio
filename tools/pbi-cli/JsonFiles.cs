using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Json.Serialization.Metadata;

namespace VinosAmerica.PowerBiCli;

internal static class JsonFiles
{
    private static readonly JsonSerializerOptions Options = new()
    {
        WriteIndented = true,
        TypeInfoResolver = new DefaultJsonTypeInfoResolver()
    };

    public static JsonNode Read(string path) =>
        JsonNode.Parse(File.ReadAllText(path, Encoding.UTF8))
        ?? throw new CliException($"JSON vacío: {path}");

    public static void Write(string path, JsonNode value)
    {
        var text = value.ToJsonString(Options) + Environment.NewLine;
        WriteText(path, text);
    }

    public static void WriteText(string path, string text)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        var temporaryPath = path + $".{Guid.NewGuid():N}.tmp";
        File.WriteAllText(temporaryPath, text, new UTF8Encoding(false));
        File.Move(temporaryPath, path, true);
    }

    public static void CopyAtomically(string source, string destination)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(destination)!);
        var temporaryPath = destination + $".{Guid.NewGuid():N}.tmp";
        File.Copy(source, temporaryPath, true);
        File.Move(temporaryPath, destination, true);
    }
}
