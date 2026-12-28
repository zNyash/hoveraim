# How it works (for nerds)

This page is for people who want to know what's actually going on inside HoverAim. How each setting does its thing,
in what order, and how the log files are saved, so you can read them yourself if you want.

I'm keeping it simple. You don't need to know any math to follow it. When there's a proper name for something, it's
in parentheses, so you can look it up and learn more if you're curious.

## What goes in and what comes out

The filter only gets one thing: **where your pen is on the tablet, many times per second.** Each one of those is a
"report" (OpenTabletDriver calls it a device report). A Wacom CTL-472, for example, sends about 133 of them per
second, so one every 7.5 ms or so.

That's it. It doesn't get anything from osu!. No circles, no map, no replay, nothing. It turns the position into
millimeters on your tablet, and works with that.

What comes out is **where the cursor should be**, sent to OTD 1000 times per second (that's the Frequency field).
OTD then turns that into your screen position, with your tablet area, like it always does.

## What a report actually looks like

Your tablet sends a small bunch of bytes over USB each time. OpenTabletDriver reads those bytes and turns them into
a report with a few fields. These are the ones that matter here:

| Field           | What it is                                                                     |
| --------------- | ------------------------------------------------------------------------------ |
| `Position`      | where the pen is, as X and Y, in the tablet's own units                        |
| `Pressure`      | how hard the tip is pressed, 0 when it's not touching                          |
| `PenButtons`    | which pen buttons are pressed, one true/false for each                         |
| `NearProximity` | true when the pen is close enough to the tablet to be read                     |
| `HoverDistance` | how close the pen is to the tablet, if your tablet tells (not all of them do). On a CTL-472, higher means closer: about 11 at the edge of range, about 31 right above the tablet |
| `Raw`           | the original bytes from the tablet, before OTD read them                       |

The "tablet's own units" are just tiny steps the tablet counts in. On a CTL-472 the tablet is 152 mm wide and
counts up to 15200, so 100 units is 1 mm. Every tablet is different, so the filter asks OTD for the size and works
it out (OTD calls this the digitizer's specifications).

So a real report from my pen, hovering over the tablet during a play, looks like this:

```
Position      = (10434.4, 5637.5)   → about 104.3 mm from the left, 56.4 mm from the top
Pressure      = 0                   → tip not touching (I hover)
PenButtons    = [false, false]
NearProximity = true
HoverDistance = 26                  → pen close to the tablet (higher means closer)
```

### Grabbing it yourself

If you want these reports in your own program, you make an OTD plugin. It's a small C# program that OTD puts in its
chain of filters (the pipeline). It works like this:

1. **You tell OTD where in the chain you want to be.** At the very start, before any filter touches the report, or
   later, after other filters. The HoverAim Logger asks for the very start and HoverAim Filter for a bit later.
   But careful: on OTD 0.6.8.1 those two spots are the same one, so filters there run in the order of your list.
2. **OTD hands you every report,** one by one, as they come in from the tablet.
3. **You check what's in it.** Not every report has every field. Most pen reports have the position, the pressure
   and buttons, and the hover info all together, but you check first.
4. **You do your thing with it,** like writing it down (the Logger) or changing the position (the filter).
5. **You pass it on to the next step of the chain.** This part is important: if you don't pass it on, it never
   reaches the cursor, and the cursor stops moving.

The plugin is a .NET 8 project that uses OTD's `OpenTabletDriver.Plugin` package. The HoverAim Logger is a good
first example to read, it's really short: `src/HoverAim.Plugin/HoverAimLogger.cs`. And
[Building from source](building.md) shows how the project is set up.

But if you just want your pen data, you don't need to make any of this. The HoverAim Logger already saves every
report into its log files (the `.haim` files), so you can just read those instead. How to read them is at the end,
in [the .haim file format](#the-haim-file-format).

## The basic idea: following your pen

Think of the cursor as following your pen on a rubber band. Each time a new pen position comes in, the cursor moves
**part of the way** toward it, not all the way. That's what smooths out the shake: tiny wiggles back and forth
mostly cancel out before the cursor catches up, but a real movement keeps pulling, so the cursor gets there.

How big that "part of the way" is depends on one number, the **cutoff** (in Hz). A high cutoff means the cursor
moves most of the way each time, so it's close to raw. A low cutoff means it only moves a little each time, so it's
heavier and smoother but further behind.

Here's an example. Say your pen jumps 10 mm and stops there, and the cutoff is 6 Hz. On each report, the cursor
closes 22% of the gap that's left. So after the first report it's at 2.2 mm, then 3.9 mm, then 5.3 mm, and so on.
Each step is smaller than the last, because the gap keeps getting smaller. After 10 reports (75 ms) it's at 9.2 mm,
almost there.

![The cursor catching up to a 10 mm pen jump at 6 Hz](img/following.svg)

With a higher cutoff, each step closes more of the gap, so the cursor gets there sooner.

(This kind of smoothing is called a first-order low-pass filter, or exponential smoothing. The "part of the way" is
alpha = 1 / (1 + 1 / (2π × cutoff × time between reports)). How far behind it ends up is about 1 / (2π × cutoff).)

The whole trick of HoverAim is **changing that cutoff all the time**, depending on what your pen is doing. That's
what the settings are for.

## The order, step by step

Every time a new pen position comes in, the filter does this, in this order:

1. **Checks for a gap.** If more than 25 ms passed since the last report (you lifted the pen out of range), it just
   starts over at the new position, so the cursor doesn't slide over from where you left it.
2. **Works out your pen speed.** From how far the pen moved since the last report. That raw speed is jumpy, so it's
   smoothed a little too (with a fixed 12 Hz cutoff).
3. **Works out if you're speeding up or slowing down** (acceleration), smoothed the same way.
4. **Shake smoothing + Speed release** give the cutoff for this moment.
5. **Braking weight** lowers it, if you're slowing down.
6. **Stream steadiness** checks if you're moving like in a stream, and if so, lowers the cutoff sideways only.
7. **Moves the cursor** part of the way toward your pen, using those cutoffs.

Then between reports it fills in the in-between positions (the glide), and **Prediction** goes last, on top of
everything.

So to answer the "which one comes first" question: Speed release and Shake smoothing make the base cutoff, Braking
goes on top of that, Stream steadiness goes on top of that, and Prediction is the very last thing before the cursor
moves.

## Shake smoothing and Speed release

These two work together, so they're easier to explain together. The cutoff is:

```
cutoff = Shake smoothing + Speed release × your pen speed (in mm per second)
```

- **Shake smoothing** is the cutoff when your pen is still. So it's how heavy the cursor feels when you're holding
  on a circle or barely moving.
- **Speed release** is how much the cutoff goes up for every mm/s of speed. So the faster you move, the less
  smoothing there is.

That's why it feels steady when you're still but doesn't drag behind on jumps. When you're holding still, any
shake gets smoothed heavily. When you jump, the cutoff shoots up, so the cursor keeps up with you.

With 6 Hz and 0.2, a jump at 250 mm/s gives 6 + 0.2 × 250 = 56 Hz, so the cursor is only about 3 ms behind on the
jump.

(This idea, smoothing more when slow and less when fast, comes from a filter called the One Euro filter. HoverAim's
is in the same family.)

## Braking weight

This one only does anything while you're **slowing down**, like the end of a jump, right before you land on the
circle.

When the filter sees you're slowing down, it divides the cutoff:

```
cutoff = cutoff / (1 + Braking weight × how hard you're braking)
```

"How hard you're braking" goes from 0 to 1. It's 1 when you're slowing down really hard (20,000 mm/s², which is
like going from 200 mm/s to 0 in 10 ms), and less than that for softer stops.

So with Braking weight at 2 and a hard stop, the cutoff gets cut to a third. The cursor gets heavier right as you
land, which keeps it from sliding past the circle.

The catch is that heavier means more lag, right at the moment you land. That's why if you don't overshoot circles,
it's better to leave it at 0, which is off. The tool only picks it if it actually makes your landings better.

## Stream steadiness

This one sounds like magic but it's not that bad. It has two parts: **noticing a stream**, and **smoothing only
sideways**.

### Noticing a stream

The filter keeps a short memory of your last 0.3 seconds of movement (only the parts where you're moving faster than
20 mm/s). Then it asks two questions:

- **Are you going back and forth in a small area?** This is the quick back and forth of a stream between two
  spots. It gives you a stream score from 0 (not a stream) to 1 (definitely a stream), from two things:
  - **Flips.** A flip is when you turn around, like going right and then coming back left (your direction turns
    more than 120°). Two flips or more gives the full score of 1, and one flip gives half. A corner, like in a
    square-shaped stream, is only a 90° turn, so it's not a flip.
  - **How big the movement is.** It draws a box around those 0.3 seconds of movement. If the box is 15 mm or
    smaller, the score stays as it is. From 15 to 30 mm the score gets smaller and smaller, and past 30 mm it's 0.
    So big back-and-forth jumps don't count as a stream, but small ones do.

  ![How Stream steadiness notices back-and-forth movement](img/stream-flips.svg)

- **Are you moving at a steady speed?** This is the even flow of a stream that goes along a line or a curve, with
  no turning around. It looks at your speed over the last 0.15 seconds (only if you're moving at least 30 mm/s), and
  checks how much it wobbles around its average:
  - If it wobbles by 15% of your average speed or less, the score is 1, it counts fully.
  - From 15% to 40%, the score gets smaller and smaller.
  - 40% or more, the score is 0. That's not steady, more like jumping around.

  It's "compared to your average" on purpose. A wobble of 20 mm/s is a lot when you're moving at 50 mm/s, but
  nothing when you're moving at 300 mm/s.

  A stream that speeds up still counts, because 0.15 seconds is really short, so your speed barely changes in that
  time. Going from 100 to 150 mm/s in those 0.15 seconds is only a 12% wobble. If you suddenly switch to another
  speed, the score drops for a moment, then comes back once you're steady again.

  ![Stream steadiness: is your speed steady?](img/stream-steady.svg)

  (The wobble is measured with the standard deviation, the same thing osu!'s unstable rate uses for your hit timing.
  Dividing it by the average speed gives the coefficient of variation.)

The two checks catch different streams. A back-and-forth stream slows down at every turnaround, so its speed
isn't steady, but the flips catch it. A stream along a line or a curve has no turnarounds, but its speed is steady.
So the filter takes whichever of the two scores is higher, and that's your stream score, from 0 to 1.

### Smoothing only sideways

The filter also keeps track of **the line you're moving along**. Going back and forth on the same line still counts
as the same line, it doesn't care about the direction. It also knows how clearly you're moving along one line
(1 means a perfect line, 0 means all over the place).

(This is done with something called an orientation tensor, smoothed at 4 Hz. The main line is its principal axis,
and "how clearly" is called coherence.)

Then, when the cursor moves toward your pen, the movement gets split in two:

- **Along the line you're moving.** This uses the normal cutoff. So your spacing and rhythm are exactly the same as
  without Stream steadiness.
- **Sideways from that line.** This uses a lower cutoff:

```
sideways cutoff = cutoff × (1 − Stream steadiness × stream score × how clearly you're on a line)
```

So when you're clearly streaming, the sideways wobble gets smoothed more, and the part that matters for hitting the
notes in time doesn't change at all. When you're not streaming, the score is 0, so it does nothing.

![Stream steadiness: sideways wobble smoothed, along the stream kept](img/stream-steadiness.svg)

## Between reports: the glide

Your tablet sends maybe 133 positions per second, but the cursor gets updated 1000 times per second. So what happens
in between?

The cursor glides in a straight line, from where it was when the latest report came in, to the new smoothed
position. It takes a little longer than the usual time between reports (1.15 times as long), so if a report comes in
a bit late, the cursor doesn't just stop and wait. It never goes past the new point.

This adds about half a report's worth of delay (around 4 ms on a 133 Hz tablet), but it makes the cursor move
smoothly instead of jumping 133 times per second. (This is called linear interpolation, or upsampling.)

## Prediction

Prediction is the last step. It takes how fast the smoothed cursor itself is moving right now, and pushes the cursor
ahead by that much, for the number of milliseconds you set (0 to 10 ms).

```
cursor = glide position + cursor speed × Prediction (ms)
```

So if the cursor is moving at 200 mm/s and Prediction is 5 ms, it gets pushed 1 mm ahead in the direction it's
already going. That hides some of the lag the smoothing adds.

It only ever uses your own movement. It doesn't know where you're going, it just guesses you'll keep going the same
way. That's why too much makes the cursor run past where you stop: when you stop, it takes a moment to notice.
(This is called linear extrapolation.)

Prediction is off by default, and a tune never changes it.

## Where your area should sit

This one isn't the filter, it's the [hoveraim tool](tool.md) looking at your plays. Besides the size of your area,
it also checks where the area sits on your tablet.

Basically it cuts the osu! playfield into 3 × 3 spots and sorts every jump by where its circle was. For each spot
it takes how far you went on those jumps, in mm on your tablet: minus means you stopped short, plus means you
overshot. Then it compares the top row with the bottom row, and the left column with the right one.

Why? Because if your area sits too high on the tablet, the top of it ends up somewhere your hand doesn't like to
go, and you stop short up there. So if you stop short on the top row more than on the bottom, it says to move the
area down, by the difference. Same thing for left and right.

It only says that when it's pretty sure:

- both sides need at least 50 jumps
- the difference has to be at least 0.5 mm
- and at least 3 times bigger than the noise (3 standard errors), so a few bad jumps can't do it. The noise comes
  from how much your plays differ from each other, not single jumps, since jumps in one play go together (same map,
  same day). So it also needs jumps from at least 2 plays on each side.

A move is never more than 5 mm, and the suggested box always stays on the tablet, at the size it's drawn with (the
size your jumps suggest). If it hits the edge, it tells you it moved less. If your area is already against the edge
on that side, it doesn't move it at all, and just says so. It never pushes it the other way. Up, down, left and right are as you hold the tablet (so a tablet turned 180° works the right way round), and
it gives you the new X and Y to type into OTD.

Honest bit: your maps can cause this too. If the maps you play put their hardest jumps at the top, the top looks
worse even with a perfect area. So take it as a hint, try it, and see how it feels. Once you have 10 or more plays on
two different placements, the report also shows how you aimed on each one, so you can check if the move helped.

## The Logger

The Logger is a separate part from the filter. It saves **your raw pen** and passes every report on unchanged.

Well, when HoverAim Filter is running, the filter is the one that writes your raw pen down, as it comes in, and the
Logger leaves that part to it. Why? Because if the filter is above the Logger in OTD's list, the Logger only sees what
the filter already smoothed. Logs from before the 0.2.6 plugin with that order have the filter's output as "raw", so
the tool skips them (it doesn't delete them).

Some things to know:

- It only saves while osu! is running. It checks every 2 seconds if a program named `osu!` is running, by name only.
- A new log file starts when you start moving the pen again after 5 seconds or more of nothing.
- Logs go in `%LOCALAPPDATA%\HoverAim\logs` (Windows) or `~/.local/share/hoveraim/logs` (Linux).
- The file name is when the log started, in UTC time, like `2026-12-26_123007.haim`.
- If **Log filtered output** is on in the filter, the filter also saves what it sent to the cursor into the same
  log, at most 250 times per second. Those records are marked with a flag (see below), so you can tell them apart
  from the raw pen.

## The .haim file format

If you want to read the logs yourself, this is everything you need. Everything is **little-endian** (the normal
byte order on PCs).

### The header

| Bytes  | Type             | What it is                                |
| ------ | ---------------- | ----------------------------------------- |
| 4      | text             | `HAIM`, so you know it's a HoverAim log    |
| 2      | unsigned 16-bit  | format version, currently `1`             |
| 4      | unsigned 32-bit  | how many bytes of JSON come next          |
| that   | UTF-8 JSON       | the header info, below                    |

The JSON has these fields:

| Field               | What it is                                                                        |
| ------------------- | --------------------------------------------------------------------------------- |
| `Version`           | same as the version above                                                         |
| `TabletName`        | your tablet, like `Wacom CTL-472`                                                 |
| `DigitizerWidthMm`  | the tablet's full width in mm                                                     |
| `DigitizerHeightMm` | the tablet's full height in mm                                                    |
| `DigitizerMaxX`     | the tablet's full width in its own units                                          |
| `DigitizerMaxY`     | the tablet's full height in its own units                                         |
| `StartUtcTicks`     | when the log started (same kind of time as the records, see below)                |
| `OtdSettingsJson`   | your whole OTD settings when the log started, as one JSON text inside the JSON    |
| `FilterParamsJson`  | the HoverAim Filter settings it ran with, as JSON text, or `null` if it was off   |

### The records

After the header, it's just records, one after another, 20 bytes each, until the end of the file.

| Offset | Bytes | Type             | What it is                                              |
| ------ | ----- | ---------------- | ------------------------------------------------------- |
| 0      | 8     | signed 64-bit    | time, in .NET ticks (see below)                         |
| 8      | 4     | 32-bit float     | X, in tablet units                                      |
| 12     | 4     | 32-bit float     | Y, in tablet units                                      |
| 16     | 2     | unsigned 16-bit  | pen pressure (0 when the pen isn't touching)            |
| 18     | 1     | flags            | see below                                               |
| 19     | 1     | unsigned 8-bit   | hover distance, if the tablet reports it; 255 = unknown |

The flags byte is a few on/off bits added together:

| Value | Means                                                           |
| ----- | --------------------------------------------------------------- |
| 1     | the pen is near the tablet (in range)                           |
| 2     | the pen tip is touching (pressure above 0)                      |
| 4     | pen button 1 is pressed                                         |
| 8     | pen button 2 is pressed                                         |
| 16    | raw pen, written by the filter as it came in                    |
| 128   | this record is the **filter's output**, not your raw pen        |

Some tips for reading them:

- **Time:** .NET ticks are 100-nanosecond steps since the year 1, in UTC. To get normal Unix time in seconds:
  `(ticks − 621355968000000000) / 10000000`.
- **Millimeters:** `X mm = X / (DigitizerMaxX / DigitizerWidthMm)`, and the same for Y with the height.
- **The last record** might be cut in half if OTD crashed while writing. If there are fewer than 20 bytes left at
  the end, just ignore them.
- **Check the version.** If it's not one you know, don't guess. Future versions may add things to the header.

### Reading one in Python

```python
import json, struct

with open("2026-12-26_123007.haim", "rb") as f:
    data = f.read()

assert data[:4] == b"HAIM"
version, json_len = struct.unpack_from("<HI", data, 4)
header = json.loads(data[10:10 + json_len])

units_per_mm = header["DigitizerMaxX"] / header["DigitizerWidthMm"]
pos = 10 + json_len
while pos + 20 <= len(data):
    ticks, x, y, pressure, flags, hover = struct.unpack_from("<qffHBB", data, pos)
    pos += 20
    unix_seconds = (ticks - 621355968000000000) / 10_000_000
    raw = not (flags & 128)
    print(unix_seconds, x / units_per_mm, pressure, "raw" if raw else "filtered")
```
