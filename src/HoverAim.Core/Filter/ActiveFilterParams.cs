namespace HoverAim.Core.Filter;

/// <summary>
/// The settings the running HoverAim filter was set up with, shared with the Logger so the log header records what
/// the filter really ran with (OTD's settings.json can be stale after Apply, and its profile lookup can pick the wrong profile).
/// Each filter publishes under its own identity, so an old filter being disposed after its replacement started
/// does not wipe the new settings.
/// </summary>
public sealed class ActiveFilterParams
{
    private readonly object _lock = new();
    private object? _owner;
    private FilterParams? _current;

    public FilterParams? Current { get { lock (_lock) return _current; } }

    public void Publish(object owner, FilterParams p)
    {
        lock (_lock) { _owner = owner; _current = p; }
    }

    /// <summary>Forgets the settings if this owner published them; a no-op for anyone else.</summary>
    public void Clear(object owner)
    {
        lock (_lock)
        {
            if (!ReferenceEquals(_owner, owner)) return;
            _owner = null;
            _current = null;
        }
    }

    /// <summary>The header's FilterParamsJson: the live settings when the filter is on, otherwise read from OTD's
    /// settings (null if the filter isn't enabled there either).</summary>
    public string? HeaderJson(string otdSettingsJson, string tabletName) =>
        (Current ?? FilterParams.FromOtdSettings(otdSettingsJson, tabletName))?.ToJson();
}
