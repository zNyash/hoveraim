using System.Text.Json;

namespace HoverAim.Core.Filter;

/// <summary>All filter settings. Property names are the JSON names in the log header and the simulator config.</summary>
public sealed record FilterParams
{
    /// <summary>Smoothing cutoff when the pen is still (Hz). Lower = heavier.</summary>
    public double ShakeSmoothingHz { get; init; } = 6.0;
    /// <summary>Cutoff added per mm/s of pen speed (Hz per mm/s). Higher = smoothing gets out of the way sooner.</summary>
    public double SpeedRelease { get; init; } = 0.2;
    /// <summary>Extra heaviness while decelerating, at full braking strength.</summary>
    public double BrakingWeight { get; init; } = 0.0;
    /// <summary>Deceleration (mm/s²) that counts as full braking strength.</summary>
    public double BrakingRefAccel { get; init; } = 20000;
    /// <summary>0..1, extra sideways smoothing during stream-like movement.</summary>
    public double StreamSteadiness { get; init; } = 0.0;
    public bool PredictionEnabled { get; init; } = false;
    /// <summary>0..10 ms.</summary>
    public double PredictionMs { get; init; } = 0;
    /// <summary>A gap longer than this (pen out of range) restarts the filter at the new position.</summary>
    public double GapResetMs { get; init; } = 25;
    public double OutputHz { get; init; } = 1000;

    /// <summary>The OTD UI controls, clamped the way the filter uses them.</summary>
    public static FilterParams FromSliders(double shakeSmoothingHz, double speedRelease, double brakingWeight,
        double streamSteadiness, bool predictionEnabled, double predictionMs) => new()
    {
        ShakeSmoothingHz = shakeSmoothingHz,
        SpeedRelease = speedRelease,
        BrakingWeight = brakingWeight,
        StreamSteadiness = Math.Clamp(streamSteadiness, 0, 1),
        PredictionEnabled = predictionEnabled,
        PredictionMs = Math.Clamp(predictionMs, 0, 10),
    };

    /// <summary>
    /// The settings as OTD stores them. The plugin's float properties widen what the user typed (0.2 becomes
    /// 0.20000000298023224); this turns each slider back into the shortest decimal that is the same float, so a header
    /// written from live settings reads the same as one parsed from settings.json. For the header only: the filter
    /// keeps running with the widened values.
    /// </summary>
    public static FilterParams AsWrittenInOtd(FilterParams p)
    {
        static double Back(double v) =>
            double.Parse(((float)v).ToString("R", System.Globalization.CultureInfo.InvariantCulture),
                System.Globalization.CultureInfo.InvariantCulture);
        return p with
        {
            ShakeSmoothingHz = Back(p.ShakeSmoothingHz),
            SpeedRelease = Back(p.SpeedRelease),
            BrakingWeight = Back(p.BrakingWeight),
            StreamSteadiness = Back(p.StreamSteadiness),
            PredictionMs = Back(p.PredictionMs),
        };
    }

    public const string OtdFilterPath = "HoverAim.Plugin.HoverAimFilter";

    /// <summary>
    /// What the HoverAim filter runs with under these OTD settings (settings.json) for this tablet, or null if
    /// the filter isn't enabled there. Entries with no matching slider are ignored.
    /// </summary>
    public static FilterParams? FromOtdSettings(string settingsJson, string tabletName)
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
                return FromSliders(Num("ShakeSmoothingHz", d.ShakeSmoothingHz), Num("SpeedRelease", d.SpeedRelease),
                    Num("BrakingWeight", d.BrakingWeight), Num("StreamSteadiness", d.StreamSteadiness),
                    Flag("PredictionEnabled", d.PredictionEnabled), Num("PredictionMs", d.PredictionMs));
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
}
