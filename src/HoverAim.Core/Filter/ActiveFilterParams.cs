namespace HoverAim.Core.Filter;

/// <summary>
/// The settings the running HoverAim filters were set up with, shared with the Logger so the log header records what
/// the filter really ran with (OTD's settings.json can be stale after Apply, and its profile lookup can pick the wrong
/// profile). One slot per filter instance, found by the tablet it is sending reports for, and trusted only while it
/// keeps sending them, so a filter OTD turned off without disposing it cannot leave its settings behind: slots idle
/// for a whole window are dropped when the next one registers, and a filter that comes back re-registers on its next beat.
/// Filters talk to this through a <see cref="Publisher"/>.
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
        private volatile bool _removed;

        internal Slot(FilterParams p, long registeredAt)
        {
            _params = p;
            RegisteredAt = registeredAt;
        }

        internal long RegisteredAt { get; }
        internal bool Removed => _removed;
        internal void MarkRemoved() => _removed = true;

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

    /// <summary>A filter starts publishing. Not matched to any tablet until its first beat. Slots that have been
    /// idle (no beat, or no beat since registering) for longer than the window are dropped first.</summary>
    public Slot Register(FilterParams p, long nowTicks)
    {
        lock (_lock) return AddLocked(p, nowTicks);
    }

    private void Prune(long nowTicks) // called under _lock
    {
        for (var i = _slots.Count - 1; i >= 0; i--)
        {
            var s = _slots[i];
            var last = s.LastBeat == long.MinValue ? s.RegisteredAt : s.LastBeat;
            if (nowTicks - last <= Window) continue;
            s.MarkRemoved();
            _slots.RemoveAt(i);
        }
    }

    /// <summary>The filter was disposed.</summary>
    public void Release(Slot slot)
    {
        lock (_lock)
        {
            slot.MarkRemoved();
            _slots.Remove(slot);
        }
    }

    internal int SlotCount
    {
        get { lock (_lock) return _slots.Count; }
    }

    public Publisher NewPublisher() => new(this);

    /// <summary>One filter's handle: owns its slot, registers it when settings arrive or a report comes, and never
    /// registers again once released. Thread-safe; a beat on a live slot takes no lock and allocates nothing.</summary>
    public sealed class Publisher
    {
        private readonly ActiveFilterParams _owner;
        private Slot? _slot;
        private bool _released;

        internal Publisher(ActiveFilterParams owner) => _owner = owner;

        /// <summary>The filter's settings (changed before it started).</summary>
        public void Set(FilterParams p, long nowTicks)
        {
            lock (_owner._lock)
            {
                if (_released) return;
                var slot = _slot;
                if (slot == null || slot.Removed) Volatile.Write(ref _slot, _owner.AddLocked(p, nowTicks));
                else slot.Update(p);
            }
        }

        /// <summary>The filter handled a report for this tablet. p is what it runs with, for a slot that was dropped.</summary>
        public void Beat(string tablet, long ticks, FilterParams p)
        {
            var slot = Volatile.Read(ref _slot);
            if (slot != null && !slot.Removed)
            {
                slot.Beat(tablet, ticks);
                return;
            }
            lock (_owner._lock)
            {
                if (_released) return;
                slot = _slot;
                if (slot == null || slot.Removed) Volatile.Write(ref _slot, slot = _owner.AddLocked(p, ticks));
                slot.Beat(tablet, ticks);
            }
        }

        /// <summary>The filter was disposed: its slot goes, and nothing registers again.</summary>
        public void Release()
        {
            lock (_owner._lock)
            {
                _released = true;
                var slot = _slot;
                _slot = null;
                if (slot == null) return;
                slot.MarkRemoved();
                _owner._slots.Remove(slot);
            }
        }
    }

    private Slot AddLocked(FilterParams p, long nowTicks) // under _lock
    {
        Prune(nowTicks);
        var slot = new Slot(p, nowTicks);
        _slots.Add(slot);
        return slot;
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
