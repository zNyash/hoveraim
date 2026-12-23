namespace HoverAim.Core.Log;

public sealed record LogHeader(
    int Version,
    string TabletName,
    float DigitizerWidthMm,
    float DigitizerHeightMm,
    float DigitizerMaxX,
    float DigitizerMaxY,
    long StartUtcTicks,
    string OtdSettingsJson)
{
    public const int CurrentVersion = 1;
    public static ReadOnlySpan<byte> Magic => "HAIM"u8;
}
