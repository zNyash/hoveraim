using System.Numerics;
using HoverAim.Core.Log;

namespace HoverAim.Core;

/// <summary>The digitizer: its size in mm and its largest coordinate in tablet units. The one place units become mm and back.</summary>
public readonly record struct TabletGeometry(float WidthMm, float HeightMm, float MaxX, float MaxY)
{
    /// <summary>Tablet units per mm along each axis.</summary>
    public float UnitsPerMmX => MaxX / WidthMm;
    public float UnitsPerMmY => MaxY / HeightMm;

    public Vector2 ToMm(Vector2 units) => new(units.X / UnitsPerMmX, units.Y / UnitsPerMmY);

    public Vector2 ToUnits(Vector2 mm) => new(mm.X * UnitsPerMmX, mm.Y * UnitsPerMmY);

    public static TabletGeometry FromHeader(LogHeader h) =>
        new(h.DigitizerWidthMm, h.DigitizerHeightMm, h.DigitizerMaxX, h.DigitizerMaxY);
}
