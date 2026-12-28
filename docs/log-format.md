# HoverAim log format (`.haim`, version 1)

All numbers little-endian.

| Offset | Type | Meaning |
|---|---|---|
| 0 | 4 bytes ASCII | magic `HAIM` |
| 4 | uint16 | version = 1 |
| 6 | uint32 | header JSON length N |
| 10 | N bytes UTF-8 | header JSON (PascalCase keys): `Version, TabletName, DigitizerWidthMm, DigitizerHeightMm, DigitizerMaxX, DigitizerMaxY, StartUtcTicks, OtdSettingsJson, FilterParamsJson` |
| 10+N | 20-byte records | until end of file; a partial last record is ignored |

`FilterParamsJson` is the live settings of this tablet's filter while it is sending reports (seen within the last minute); otherwise it is read from OTD's settings (`null` if the filter is off there too).

`TabletName` and the digitizer fields are those of the tablet reporting when the file started.

Record (20 bytes):

| Offset | Type | Field |
|---|---|---|
| 0 | int64 | UTC time in .NET ticks (100 ns since 0001-01-01) |
| 8 | float32 | x, tablet units |
| 12 | float32 | y, tablet units |
| 16 | uint16 | pressure |
| 18 | uint8 | flags: 1 NearProximity, 2 Tip, 4 Button1, 8 Button2, 16 FilterInput, 128 FilteredOutput |
| 19 | uint8 | hover distance, 255 = unknown |

Raw records are those without `FilteredOutput`. While a HoverAim filter is running it writes them itself (flag `FilterInput`: the report as the filter received it, every report) and the logger writes none for that tablet; otherwise the logger writes them. Before the 0.2.6 plugin the logger always wrote them, so with the filter listed before the logger in OTD they are the filter's output. `FilteredOutput` records come from the HoverAim filter (its output position, still in tablet units).
