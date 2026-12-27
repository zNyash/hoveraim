using System.Numerics;
using HoverAim.Core.Log;

namespace HoverAim.Core.Tests;

public class TabletGeometryTests
{
    public static readonly TheoryData<float, float, float, float> Tablets = new()
    {
        { 152f, 95f, 15200f, 9500f },
        { 216f, 135f, 21600f, 13500f },
        { 224f, 148f, 22400f, 14800f },
        { 157.3f, 98.7f, 31496f, 19731f },
    };

    [Theory, MemberData(nameof(Tablets))]
    public void ToMmIsTheOldDivision(float w, float h, float maxX, float maxY)
    {
        var g = new TabletGeometry(w, h, maxX, maxY);
        var rng = new Random(7);
        for (var i = 0; i < 100_000; i++)
        {
            var u = new Vector2((float)(rng.NextDouble() * maxX), (float)(rng.NextDouble() * maxY));
            var got = g.ToMm(u);
            var ex = new Vector2(u.X / (maxX / w), u.Y / (maxY / h));
            Assert.Equal(BitConverter.SingleToInt32Bits(ex.X), BitConverter.SingleToInt32Bits(got.X));
            Assert.Equal(BitConverter.SingleToInt32Bits(ex.Y), BitConverter.SingleToInt32Bits(got.Y));
        }
    }

    [Theory, MemberData(nameof(Tablets))]
    public void ToUnitsIsTheOldProduct(float w, float h, float maxX, float maxY)
    {
        var g = new TabletGeometry(w, h, maxX, maxY);
        var rng = new Random(8);
        for (var i = 0; i < 100_000; i++)
        {
            var mm = new Vector2((float)(rng.NextDouble() * w), (float)(rng.NextDouble() * h));
            var got = g.ToUnits(mm);
            float ex = mm.X * (maxX / w), ey = mm.Y * (maxY / h);
            Assert.Equal(BitConverter.SingleToInt32Bits(ex), BitConverter.SingleToInt32Bits(got.X));
            Assert.Equal(BitConverter.SingleToInt32Bits(ey), BitConverter.SingleToInt32Bits(got.Y));
        }
    }

    [Fact]
    public void FromHeaderReadsTheDigitizer()
    {
        var h = new LogHeader(1, "t", 152f, 95f, 15200f, 9500f, 0, "", "");
        Assert.Equal(new TabletGeometry(152f, 95f, 15200f, 9500f), TabletGeometry.FromHeader(h));
    }
}
