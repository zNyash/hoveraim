namespace HoverAim.Core.Log;

public sealed record LogHeader(
    int Version,
    string TabletName,
    float DigitizerWidthMm,
    float DigitizerHeightMm,
    float DigitizerMaxX,
    float DigitizerMaxY,
    long StartUtcTicks,
    string OtdSettingsJson,
    // What the filter actually ran with at the log's start: sliders with params.json applied (null = filter off/unknown)
    string? FilterParamsJson = null)
{
    public const int CurrentVersion = 1;
    public static ReadOnlySpan<byte> Magic => "HAIM"u8;
}
