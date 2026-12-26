# What each field does

These are the fields of **HoverAim Filter** in OpenTabletDriver's Filters tab. `hoveraim tune` picks the first four
for you and `hoveraim apply` types them in (see [the hoveraim tool](tool.md)). Prediction is never changed by a tune.

### Shake smoothing (Hz)

How heavy the cursor feels when you're barely moving. Lower is heavier and steadier but adds lag. Higher is lighter
and closer to raw. Movement that wobbles faster than this many times per second gets smoothed out.

![Shake smoothing: a shaky pen held still, raw and smoothed](img/shake-smoothing.svg)

### Speed release

How quickly smoothing gets out of the way as you speed up. Higher makes fast movement freer, lower makes it
heavier.

The smoothing cutoff is `Shake smoothing + Speed release × pen speed (mm/s)`. With 6 Hz and 0.2:

| You're doing        | Pen speed | Cutoff | Cursor behind your pen by about |
| ------------------- | --------- | ------ | ------------------------------- |
| Holding on a circle | 5 mm/s    | 7 Hz   | 23 ms                           |
| A slow slider       | 40 mm/s   | 14 Hz  | 11 ms                           |
| A stream            | 120 mm/s  | 30 Hz  | 5 ms                            |
| A jump              | 250 mm/s  | 56 Hz  | 3 ms                            |

![Speed release: the cutoff rises with pen speed](img/speed-release.svg)

- **Too low:** fast moves feel heavy or floaty, and you land behind the circle on jumps.
- **Too high:** slow sliders and small moves feel as shaky as raw.

### Braking weight

Extra weight while you slow down at the end of a jump, meant to keep the cursor from sliding past the circle. It
adds a little lag as you land. If you don't overshoot circles, leave it at 0. 0 is off.

![Braking weight: landing with and without braking](img/braking.svg)

### Stream steadiness

Extra sideways stability when your pen moves like it does in streams: quick back-and-forth, or steady even-speed
motion. Positions along your movement are kept, so rhythm and spacing don't change. 0 is off.

![Stream steadiness: sideways wobble smoothed, along the stream kept](img/stream-steadiness.svg)

### Prediction and Prediction (ms)

Looks a few milliseconds ahead along your own movement to hide the lag smoothing adds. Off by default. Prediction
(ms) sets how far ahead, from 0 to 10 ms. Too much makes the cursor run past where you stop.

![Prediction: lag with and without prediction](img/prediction.svg)

### Log filtered output

Also writes what the filter sent to the cursor into the log, so hoveraim can compare it with your raw pen. It only
works while **HoverAim Logger** is enabled too; with the Logger off it does nothing. Leave it on.

### Frequency

How many times per second the filter sends a cursor position (OTD's own setting). 1000 Hz is a good value.
