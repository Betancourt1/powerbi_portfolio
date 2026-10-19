namespace VinosAmerica.PowerBiCli;

internal sealed class CliArguments
{
    private readonly Dictionary<string, List<string>> values = new(StringComparer.OrdinalIgnoreCase);

    public static CliArguments Parse(IEnumerable<string> arguments)
    {
        var parsed = new CliArguments();
        var items = arguments.ToArray();

        for (var index = 0; index < items.Length; index++)
        {
            var item = items[index];
            if (!item.StartsWith("--", StringComparison.Ordinal))
            {
                throw new CliException($"Argumento inesperado: {item}");
            }

            var name = item[2..];
            var value = "true";
            if (index + 1 < items.Length && !items[index + 1].StartsWith("--", StringComparison.Ordinal))
            {
                value = items[++index];
            }

            if (!parsed.values.TryGetValue(name, out var entries))
            {
                entries = [];
                parsed.values[name] = entries;
            }

            entries.Add(value);
        }

        return parsed;
    }

    public bool Has(string name) => values.ContainsKey(name);

    public string Required(string name)
    {
        var value = Optional(name);
        return string.IsNullOrWhiteSpace(value)
            ? throw new CliException($"Falta el argumento --{name}.")
            : value;
    }

    public string? Optional(string name, string? fallback = null) =>
        values.TryGetValue(name, out var entries) ? entries[^1] : fallback;

    public IReadOnlyList<string> Many(string name) =>
        values.TryGetValue(name, out var entries) ? entries : [];

    public int Integer(string name, int fallback)
    {
        var value = Optional(name);
        return value is null
            ? fallback
            : int.TryParse(value, out var result)
                ? result
                : throw new CliException($"--{name} debe ser un entero.");
    }

    public double Number(string name, double fallback)
    {
        var value = Optional(name);
        return value is null
            ? fallback
            : double.TryParse(value, System.Globalization.CultureInfo.InvariantCulture, out var result)
                ? result
                : throw new CliException($"--{name} debe ser un número.");
    }
}

internal sealed class CliException(string message) : Exception(message);
