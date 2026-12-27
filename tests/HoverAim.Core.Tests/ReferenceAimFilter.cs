// Frozen copy of AimFilter as it was before the stream-detection rewrite. Test-only: StreamDetectorGoldenTests
// checks the real filter against it bit for bit. Do not "improve" this file.
using System.Numerics;

namespace HoverAim.Core.Tests;

using HoverAim.Core.Filter;

/// <summary>
/// Speed-adaptive smoothing ("One Euro" style) with braking weight, sideways stream steadiness,
/// optional prediction and upsampling. Input is only the pen's own positions (tablet mm).
/// It never moves the cursor toward anything: every step is a weighted move toward the latest real pen position.
/// </summary>
public sealed class ReferenceAimFilter
{
    private const double VelocityCutoffHz = 12.0;
    private const double MovingSpeedMmS = 20.0;
    private const double StreamWindowS = 0.30;
    private const double StreamSpanMm = 15.0;
    private const double SteadyWindowS = 0.15;
    private const double SteadyMinSpeed = 30.0;
    private const double AxisCutoffHz = 4.0;

    private readonly FilterParams _p;

    private bool _started;
    private double _tLast;
    private Vector2 _xLast;
    private Vector2 _pos;          // filtered position
    private Vector2 _vel;          // smoothed velocity, mm/s
    private Vector2 _posVel;       // velocity of the filtered position itself (used between reports)
    private double _speedPrev;
    private double _accel;         // smoothed d|v|/dt, mm/s²
    private double _interval = 1.0 / 133.0;
    private Vector2 _glideFrom;    // where the cursor was when the latest report arrived
    // Glide a little longer than the average report gap so a late report never leaves the cursor waiting.
    private const double GlideStretch = 1.15;
    private double _mxx, _mxy, _myy;  // smoothed motion orientation tensor (sign-free: reversals keep the same axis)
    private readonly Queue<(double T, Vector2 Dir, Vector2 Pos, double Speed)> _hist = new();

    public ReferenceAimFilter(FilterParams p) => _p = p;

    /// <summary>Diagnostics: cutoff used for the last report (along the motion).</summary>
    public double LastCutoffHz { get; private set; }
    public double LastSpeedMmS { get; private set; }
    public double LastStreamLikeness { get; private set; }

    public void Reset() => _started = false;

    private static double Alpha(double fc, double dt) => 1.0 / (1.0 + 1.0 / (2 * Math.PI * Math.Max(fc, 1e-6) * dt));

    public void Push(double t, Vector2 x)
    {
        var dt = t - _tLast;
        if (!_started || dt * 1000 > _p.GapResetMs || dt <= 0)
        {
            _started = true;
            _pos = x;
            _vel = Vector2.Zero;
            _posVel = Vector2.Zero;
            _speedPrev = 0;
            _accel = 0;
            _hist.Clear();
            _mxx = _mxy = _myy = 0;
            _tLast = t;
            _xLast = x;
            _glideFrom = x;
            LastCutoffHz = _p.ShakeSmoothingHz;
            LastSpeedMmS = 0;
            return;
        }

        _glideFrom = Glide(t);
        _interval += (dt - _interval) * 0.05;

        var av = (float)Alpha(VelocityCutoffHz, dt);
        var vRaw = (x - _xLast) / (float)dt;
        _vel += av * (vRaw - _vel);
        var s = (double)_vel.Length();
        _accel += av * ((s - _speedPrev) / dt - _accel);
        _speedPrev = s;

        var fc = _p.ShakeSmoothingHz + _p.SpeedRelease * s;
        if (_accel < 0)
        {
            fc /= 1 + _p.BrakingWeight * Math.Clamp(-_accel / _p.BrakingRefAccel, 0, 1);
        }

        var k = StreamLikeness(t, x, s);
        double fcAcross;

        var am = Alpha(AxisCutoffHz, dt);
        _mxx += am * (_vel.X * _vel.X - _mxx);
        _mxy += am * (_vel.X * _vel.Y - _mxy);
        _myy += am * (_vel.Y * _vel.Y - _myy);
        var (axis, coherence) = MotionAxis();
        fcAcross = fc * (1 - _p.StreamSteadiness * k * coherence);

        var posPrev = _pos;
        var d = x - _pos;
        var along = Vector2.Dot(d, axis) * axis;
        var across = d - along;
        _pos += (float)Alpha(fc, dt) * along + (float)Alpha(fcAcross, dt) * across;
        _posVel = (_pos - posPrev) / (float)dt;

        LastCutoffHz = fc;
        LastSpeedMmS = s;
        LastStreamLikeness = k;
        _tLast = t;
        _xLast = x;
    }

    /// <summary>Principal axis of recent motion and how one-directional it is (0 = no clear axis, 1 = a line).</summary>
    private (Vector2 Axis, double Coherence) MotionAxis()
    {
        var tr = _mxx + _myy;
        if (tr < 1e-9) return (Vector2.UnitX, 0);
        var diff = _mxx - _myy;
        var root = Math.Sqrt(diff * diff + 4 * _mxy * _mxy);
        var theta = 0.5 * Math.Atan2(2 * _mxy, diff);
        return (new Vector2((float)Math.Cos(theta), (float)Math.Sin(theta)), root / tr);
    }

    /// <summary>0..1: small back-and-forth movement (reversals) or steady-speed movement both count as stream-like.</summary>
    private double StreamLikeness(double t, Vector2 x, double s)
    {
        if (s >= MovingSpeedMmS) _hist.Enqueue((t, _vel / (float)s, x, s));
        while (_hist.Count > 0 && t - _hist.Peek().T > StreamWindowS) _hist.Dequeue();
        if (_hist.Count < 3) return 0;

        int reversals = 0;
        Vector2? prev = null;
        float minX = float.MaxValue, minY = float.MaxValue, maxX = float.MinValue, maxY = float.MinValue;
        var steadySpeeds = new List<double>();
        foreach (var h in _hist)
        {
            if (prev is { } p && Vector2.Dot(p, h.Dir) < -0.5f) reversals++;
            prev = h.Dir;
            minX = Math.Min(minX, h.Pos.X); maxX = Math.Max(maxX, h.Pos.X);
            minY = Math.Min(minY, h.Pos.Y); maxY = Math.Max(maxY, h.Pos.Y);
            if (t - h.T <= SteadyWindowS) steadySpeeds.Add(h.Speed);
        }
        var span = Math.Max(maxX - minX, maxY - minY);
        var zig = Math.Clamp(reversals / 2.0, 0, 1) * Math.Clamp(1 - (span - StreamSpanMm) / StreamSpanMm, 0, 1);

        double steady = 0;
        if (steadySpeeds.Count >= 5 && s >= SteadyMinSpeed)
        {
            var mean = steadySpeeds.Average();
            var cv = Math.Sqrt(steadySpeeds.Select(v => (v - mean) * (v - mean)).Average()) / Math.Max(mean, 1e-6);
            steady = Math.Clamp(1 - (cv - 0.15) / 0.25, 0, 1);
        }
        return Math.Max(zig, steady);
    }

    /// <summary>
    /// Position at time T between reports: the filtered position carried on by its own velocity, for at most
    /// one report interval, and never past the latest real pen position along the direction of travel.
    /// </summary>
    /// <summary>
    /// Output between reports: glide in a straight line from where the cursor was when the latest report
    /// arrived to the new filtered point, over about one report gap. Never overshoots and never stops dead
    /// mid-move; costs about half a report gap of delay compared with jumping to each report.
    /// </summary>
    /// <summary>The smoothed point at the latest report (what the glide heads to). For tests and diagnostics.</summary>
    public Vector2 FilteredPosition => _pos;

    public Vector2 Sample(double t)
    {
        if (!_started) return Vector2.Zero;
        var outp = Glide(t);
        if (_p.PredictionEnabled && _p.PredictionMs > 0)
            outp += _posVel * (float)(Math.Clamp(_p.PredictionMs, 0, 10) / 1000.0);
        return outp;
    }

    private Vector2 Glide(double t)
    {
        var e = (float)Math.Clamp((t - _tLast) / (GlideStretch * _interval), 0, 1);
        return Vector2.Lerp(_glideFrom, _pos, e);
    }
}
