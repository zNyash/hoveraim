namespace HoverAim.Core.Filter;

/// <summary>
/// The settings the running HoverAim filters were set up with, shared with the Logger so the log header records what
/// the filter really ran with (OTD's settings.json can be stale after Apply, and its profile lookup can pick the wrong
/// profile). One slot per filter instance, found by the tablet it is sending reports for, and trusted only while it
/// keeps sending them, so a filter OTD turned off without disposing it cannot leave its settings behind.
/// </summary>
public sealed class ActiveFilterParams
{
    /// <summary>How long after its last report a filter's settings still count as live.</summary>
    public static readonly long Window = TimeSpan.TicksPerSecond * 60;

    /// <summary>A beat this far after the header's clock read still counts (the filter beat in between).</summary>
    public static readonly long FutureSkew = TimeSpan.TicksPerSecond;

    private readonly object _lock = new();
    private readonly List<Slot> _slots = new();

    /// <summary>One filter's published settings. The filter keeps it and beats on every report.</summary>
    public sealed class Slot
    {
        private const long Never = long.MinValue;
        private long _lastBeat = Never;
        private volatile FilterParams _params;
        private volatile string? _tablet;

        internal Slot(FilterParams p) => _params = p;

        internal FilterParams Params => _params;
        internal string? Tablet => _tablet;
        internal long LastBeat => Volatile.Read(ref _lastBeat);

        /// <summary>The filter's settings changed (before it started).</summary>
        public void Update(FilterParams p) => _params = p;

        /// <summary>The filter handled a report for this tablet at this time.</summary>
        public void Beat(string tablet, long ticks)
        {
            _tablet = tablet;
            Volatile.Write(ref _lastBeat, ticks);
        }
    }

    /// <summary>A filter starts publishing. Not matched to any tablet until its first beat.</summary>
    public Slot Register(FilterParams p)
    {
        var slot = new Slot(p);
        lock (_lock) _slots.Add(slot);
        return slot;
    }

    /// <summary>The filter was disposed.</summary>
    public void Release(Slot slot)
    {
        lock (_lock) _slots.Remove(slot);
    }

    /// <summary>The live settings for this tablet: the most recently beating filter, if it beat within the window.</summary>
    public FilterParams? LiveFor(string tabletName, long nowTicks)
    {
        Slot? best = null;
        lock (_lock)
        {
            foreach (var s in _slots)
            {
                if (s.Tablet != tabletName) continue;
                var last = s.LastBeat;
                if (last == long.MinValue || last > nowTicks + FutureSkew || nowTicks - last > Window) continue;
                if (best == null || last > best.LastBeat) best = s;
            }
        }
        return best == null ? null : FilterParams.AsWrittenInOtd(best.Params);
    }

    /// <summary>The header's FilterParamsJson: the live settings when this tablet's filter is on, otherwise read
    /// from OTD's settings (null if the filter isn't enabled there either).</summary>
    public string? HeaderJson(string otdSettingsJson, string tabletName, long nowTicks) =>
        (LiveFor(tabletName, nowTicks) ?? FilterParams.FromOtdSettings(otdSettingsJson, tabletName))?.ToJson();
}
