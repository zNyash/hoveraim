using System.Text.Json;

namespace HoverAim.Core.Filter;

/// <summary>Travel distance since the movement started (mm) -> braking multiplier.</summary>
public readonly record struct HabitPoint(double TravelMm, double Multiplier);

/// <summary>All filter settings. Property names are the JSON names in params.json.</summary>
public sealed record FilterParams
{
    /// <summary>Smoothing cutoff when the pen is still (Hz). Lower = heavier.</summary>
    public double ShakeSmoothingHz { get; init; } = 4.0;
    /// <summary>Cutoff added per mm/s of pen speed (Hz per mm/s). Higher = smoothing gets out of the way sooner.</summary>
    public double SpeedRelease { get; init; } = 0.55;
    /// <summary>Extra heaviness while decelerating, at full braking strength.</summary>
    public double BrakingWeight { get; init; } = 1.5;
    /// <summary>Deceleration (mm/s²) that counts as full braking strength.</summary>
    public double BrakingRefAccel { get; init; } = 20000;
    /// <summary>0..1, extra sideways smoothing during stream-like movement.</summary>
    public double StreamSteadiness { get; init; } = 0.8;
    /// <summary>0..1, how much HabitCurve shapes braking. 0 = off.</summary>
    public double HabitStrength { get; init; } = 0.0;
    public HabitPoint[] HabitCurve { get; init; } = { new(0, 1), new(200, 1) };
    public bool PredictionEnabled { get; init; } = false;
    /// <summary>0..10 ms.</summary>
    public double PredictionMs { get; init; } = 0;
    /// <summary>A gap longer than this (pen out of range) restarts the filter at the new position.</summary>
    public double GapResetMs { get; init; } = 25;
    public double OutputHz { get; init; } = 1000;

    /// <summary>
    /// Takes the fitted values (what `hoveraim fit` tunes) from a params file and keeps the player's own
    /// controls from the UI: prediction on/off, prediction ms and habit-correction strength.
    /// </summary>
    public FilterParams WithFitted(FilterParams fitted) => this with
    {
        ShakeSmoothingHz = fitted.ShakeSmoothingHz,
        SpeedRelease = fitted.SpeedRelease,
        BrakingWeight = fitted.BrakingWeight,
        BrakingRefAccel = fitted.BrakingRefAccel,
        StreamSteadiness = fitted.StreamSteadiness,
        HabitCurve = fitted.HabitCurve,
    };

    /// <summary>The OTD UI controls, clamped the way the filter uses them.</summary>
    public static FilterParams FromSliders(double shakeSmoothingHz, double speedRelease, double brakingWeight,
        double streamSteadiness, double habitStrength, bool predictionEnabled, double predictionMs) => new()
    {
        ShakeSmoothingHz = shakeSmoothingHz,
        SpeedRelease = speedRelease,
        BrakingWeight = brakingWeight,
        StreamSteadiness = Math.Clamp(streamSteadiness, 0, 1),
        HabitStrength = Math.Clamp(habitStrength, 0, 1),
        PredictionEnabled = predictionEnabled,
        PredictionMs = Math.Clamp(predictionMs, 0, 10),
    };

    /// <summary>Applies a params file (see WithFitted). Missing, empty or broken file: keeps these values.</summary>
    public FilterParams WithParamsFile(string? path, Func<string, string?> readFile)
    {
        path = path?.Trim();
        if (string.IsNullOrEmpty(path)) return this;
        if (path.StartsWith("~/"))
            path = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), path[2..]);
        try
        {
            var json = readFile(path);
            return json == null ? this : WithFitted(FromJson(json));
        }
        catch
        {
            return this;
        }
    }

    public const string OtdFilterPath = "HoverAim.Plugin.HoverAimFilter";

    /// <summary>
    /// What the HoverAim filter runs with under these OTD settings (settings.json) for this tablet, or null if
    /// the filter isn't enabled there.
    /// </summary>
    public static FilterParams? FromOtdSettings(string settingsJson, string tabletName, Func<string, string?> readFile)
    {
        try
        {
            using var doc = JsonDocument.Parse(settingsJson);
            if (!doc.RootElement.TryGetProperty("Profiles", out var profiles)) return null;
            var all = profiles.EnumerateArray().ToList();
            var profile = all.FirstOrDefault(p => p.TryGetProperty("Tablet", out var t) && t.GetString() == tabletName);
            if (profile.ValueKind == JsonValueKind.Undefined)
            {
                if (all.Count == 0) return null;
                profile = all[0];
            }
            foreach (var f in profile.GetProperty("Filters").EnumerateArray())
            {
                if (f.GetProperty("Path").GetString() != OtdFilterPath) continue;
                if (!f.TryGetProperty("Enable", out var en) || !en.GetBoolean()) return null;
                var v = new Dictionary<string, JsonElement>();
                foreach (var s in f.GetProperty("Settings").EnumerateArray())
                    v[s.GetProperty("Property").GetString() ?? ""] = s.GetProperty("Value");
                var d = new FilterParams();
                double Num(string k, double def) => v.TryGetValue(k, out var e) && e.ValueKind == JsonValueKind.Number ? e.GetDouble() : def;
                bool Flag(string k, bool def) => v.TryGetValue(k, out var e) && e.ValueKind is JsonValueKind.True or JsonValueKind.False ? e.GetBoolean() : def;
                var sliders = FromSliders(Num("ShakeSmoothingHz", d.ShakeSmoothingHz), Num("SpeedRelease", d.SpeedRelease),
                    Num("BrakingWeight", d.BrakingWeight), Num("StreamSteadiness", d.StreamSteadiness),
                    Num("HabitStrength", d.HabitStrength), Flag("PredictionEnabled", d.PredictionEnabled),
                    Num("PredictionMs", d.PredictionMs));
                var file = v.TryGetValue("ParamsFile", out var pf) && pf.ValueKind == JsonValueKind.String ? pf.GetString() : null;
                return sliders.WithParamsFile(file, readFile);
            }
            return null;
        }
        catch
        {
            return null;
        }
    }

    public static FilterParams FromJson(string json) =>
        JsonSerializer.Deserialize<FilterParams>(json) ?? new FilterParams();

    public string ToJson() => JsonSerializer.Serialize(this, new JsonSerializerOptions { WriteIndented = true });

    public double Habit(double travelMm)
    {
        var c = HabitCurve;
        if (c.Length == 0) return 1;
        if (travelMm <= c[0].TravelMm) return c[0].Multiplier;
        for (var i = 1; i < c.Length; i++)
        {
            if (travelMm <= c[i].TravelMm)
            {
                var a = c[i - 1];
                var b = c[i];
                var u = (travelMm - a.TravelMm) / Math.Max(b.TravelMm - a.TravelMm, 1e-9);
                return a.Multiplier + u * (b.Multiplier - a.Multiplier);
            }
        }
        return c[^1].Multiplier;
    }
}
