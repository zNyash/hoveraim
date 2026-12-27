using System.Numerics;

namespace HoverAim.Core.Filter;

/// <summary>
/// Speed-adaptive smoothing ("One Euro" style) with braking weight, sideways stream steadiness,
/// optional prediction and upsampling. Input is only the pen's own positions (tablet mm).
/// It never moves the cursor toward anything: every step is a weighted move toward the latest real pen position.
/// </summary>
public sealed class AimFilter
{
    private const double VelocityCutoffHz = 12.0;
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
    private readonly StreamDetector _stream = new();

    public AimFilter(FilterParams p) => _p = p;

    /// <summary>Diagnostics: cutoff used for the last report (along the motion).</summary>
    public double LastCutoffHz { get; private set; }
    public double LastSpeedMmS { get; private set; }
    public double LastStreamLikeness { get; private set; }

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
            _stream.Clear();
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
    private double StreamLikeness(double t, Vector2 x, double s) => _stream.Evaluate(t, _vel, x, s);

    /// <summary>
    /// Output between reports: glide in a straight line from where the cursor was when the latest report
    /// arrived to the new filtered point, over about one report gap. Never overshoots and never stops dead
    /// mid-move; costs about half a report gap of delay compared with jumping to each report.
    /// </summary>
    /// <remarks>FilteredPosition, below, is the smoothed point at the latest report (what the glide heads to).</remarks>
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

/// <summary>
/// The stream-likeness measure over the last 0.3 s of moving reports, kept incrementally: a ring buffer of the
/// window, a running count of direction reversals, monotonic deques for the x/y extremes, and an index to the
/// start of the 0.15 s steady-speed part. Gives exactly what re-walking the whole window each report gave, with
/// no allocation per report.
/// </summary>
internal sealed class StreamDetector
{
    private const double MovingSpeedMmS = 20.0;
    private const double StreamWindowS = 0.30;
    private const double StreamSpanMm = 15.0;
    private const double SteadyWindowS = 0.15;
    private const double SteadyMinSpeed = 30.0;

    private double[] _t = new double[64];
    private double[] _speed = new double[64];
    private Vector2[] _dir = new Vector2[64];
    private Vector2[] _pos = new Vector2[64];
    private int _mask = 63;
    private long _head;   // sequence number of the oldest entry in the window
    private long _tail;   // one past the newest
    private long _steady; // first entry within SteadyWindowS of the latest report
    private int _reversals;

    // x/y minima and maxima over the window: sequence numbers whose values only ever go one way
    private readonly MonoDeque _minX = new(), _maxX = new(), _minY = new(), _maxY = new();

    public void Clear()
    {
        _head = _tail = _steady = 0;
        _reversals = 0;
        _minX.Clear(); _maxX.Clear(); _minY.Clear(); _maxY.Clear();
    }

    private static bool Reverses(Vector2 a, Vector2 b) => Vector2.Dot(a, b) < -0.5f;

    public double Evaluate(double t, Vector2 vel, Vector2 x, double s)
    {
        if (s >= MovingSpeedMmS) Enqueue(t, vel / (float)s, x, s);
        while (_head < _tail && t - _t[(int)_head & _mask] > StreamWindowS) Dequeue();
        var count = (int)(_tail - _head);
        if (count < 3) return 0;

        var span = Math.Max(_maxX.Value(_pos, _mask, true) - _minX.Value(_pos, _mask, true),
                            _maxY.Value(_pos, _mask, false) - _minY.Value(_pos, _mask, false));
        var zig = Math.Clamp(_reversals / 2.0, 0, 1) * Math.Clamp(1 - (span - StreamSpanMm) / StreamSpanMm, 0, 1);

        while (_steady < _tail && t - _t[(int)_steady & _mask] > SteadyWindowS) _steady++;
        var n = (int)(_tail - _steady);
        double steady = 0;
        if (n >= 5 && s >= SteadyMinSpeed)
        {
            double sum = 0;
            for (var q = _steady; q < _tail; q++) sum += _speed[(int)q & _mask];
            var mean = sum / n;
            double sq = 0;
            for (var q = _steady; q < _tail; q++)
            {
                var v = _speed[(int)q & _mask] - mean;
                sq += v * v;
            }
            var cv = Math.Sqrt(sq / n) / Math.Max(mean, 1e-6);
            steady = Math.Clamp(1 - (cv - 0.15) / 0.25, 0, 1);
        }
        return Math.Max(zig, steady);
    }

    private void Enqueue(double t, Vector2 dir, Vector2 pos, double speed)
    {
        if (_tail - _head == _t.Length) Grow();
        if (_tail > _head && Reverses(_dir[(int)(_tail - 1) & _mask], dir)) _reversals++;
        var i = (int)_tail & _mask;
        _t[i] = t; _speed[i] = speed; _dir[i] = dir; _pos[i] = pos;
        _minX.Push(_tail, pos.X, _pos, _mask, true, less: true);
        _maxX.Push(_tail, pos.X, _pos, _mask, true, less: false);
        _minY.Push(_tail, pos.Y, _pos, _mask, false, less: true);
        _maxY.Push(_tail, pos.Y, _pos, _mask, false, less: false);
        _tail++;
    }

    private void Dequeue()
    {
        if (_tail - _head >= 2 && Reverses(_dir[(int)_head & _mask], _dir[(int)(_head + 1) & _mask])) _reversals--;
        _head++;
        if (_steady < _head) _steady = _head;
        _minX.Expire(_head); _maxX.Expire(_head); _minY.Expire(_head); _maxY.Expire(_head);
    }

    private void Grow()
    {
        var size = _t.Length * 2;
        var t = new double[size]; var sp = new double[size];
        var d = new Vector2[size]; var p = new Vector2[size];
        for (var q = _head; q < _tail; q++)
        {
            var from = (int)q & _mask;
            var to = (int)q & (size - 1);
            t[to] = _t[from]; sp[to] = _speed[from]; d[to] = _dir[from]; p[to] = _pos[from];
        }
        _t = t; _speed = sp; _dir = d; _pos = p;
        _mask = size - 1;
    }

    /// <summary>Sequence numbers of window entries whose coordinate is a running min or max, oldest first.</summary>
    private sealed class MonoDeque
    {
        private long[] _q = new long[16];
        private int _first, _count;

        public void Clear() { _first = 0; _count = 0; }

        private long At(int i) => _q[(_first + i) & (_q.Length - 1)];

        public void Push(long seq, float v, Vector2[] pos, int mask, bool isX, bool less)
        {
            // drop entries the new value makes irrelevant (equal values too: any of them is the same extreme)
            while (_count > 0)
            {
                var p = pos[(int)At(_count - 1) & mask];
                var last = isX ? p.X : p.Y;
                if (less ? last >= v : last <= v) _count--; else break;
            }
            if (_count == _q.Length)
            {
                var bigger = new long[_q.Length * 2];
                for (var i = 0; i < _count; i++) bigger[i] = At(i);
                _q = bigger;
                _first = 0;
            }
            _q[(_first + _count) & (_q.Length - 1)] = seq;
            _count++;
        }

        public void Expire(long head)
        {
            while (_count > 0 && At(0) < head) { _first = (_first + 1) & (_q.Length - 1); _count--; }
        }

        public float Value(Vector2[] pos, int mask, bool isX)
        {
            var p = pos[(int)At(0) & mask];
            return isX ? p.X : p.Y;
        }
    }
}
