namespace HoverAim.Core;

/// <summary>Where HoverAim keeps its files: logs and the habit curve `hoveraim fit` saves.</summary>
public static class HoverAimPaths
{
    public static string DataDirectory =>
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".local", "share", "hoveraim");

    public static string HabitFile => Path.Combine(DataDirectory, "params.json");

    /// <summary>The habit file's text, or null when it is missing or can't be read.</summary>
    public static string? ReadHabitFile()
    {
        try
        {
            return File.Exists(HabitFile) ? File.ReadAllText(HabitFile) : null;
        }
        catch
        {
            return null;
        }
    }
}
