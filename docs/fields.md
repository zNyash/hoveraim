# What each field does

These are the fields you see in **HoverAim Filter**, in OpenTabletDriver's Filters tab. If you use the tool,
`hoveraim tune` picks the first four for you and `hoveraim apply` puts them in (see [the hoveraim tool](tool.md)).
A tune never touches Prediction, that one's up to you.

### Shake smoothing (Hz)

This is how heavy the cursor feels when you're barely moving, like when you're holding on a circle. Lower makes it
heavier and steadier, but adds lag. Higher makes it lighter and closer to your raw pen. Basically, any shake that's
faster than this many times per second gets smoothed out.

![Shake smoothing: a shaky pen held still, raw and smoothed](img/shake-smoothing.svg)

### Speed release

This is how fast the smoothing gets out of the way as you speed up. Higher makes fast movement freer, lower makes it
heavier.

The math is `Shake smoothing + Speed release × pen speed (mm/s)`. So with 6 Hz and 0.2, it looks like this:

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

Adds extra weight while you slow down at the end of a jump, so the cursor doesn't slide past the circle. But it adds
a little lag right when you land. So if you don't overshoot circles, just leave it at 0, which is off.

![Braking weight: landing with and without braking](img/braking.svg)

### Stream steadiness

Makes your cursor steadier sideways when you're moving like in streams: quick back and forth, or steady even-speed
movement. It doesn't touch the direction you're moving in, so your rhythm and spacing stay the same. 0 is off.

![Stream steadiness: sideways wobble smoothed, along the stream kept](img/stream-steadiness.svg)

### Prediction and Prediction (ms)

Looks a few milliseconds ahead along your own movement, to hide the lag the smoothing adds. It's off by default.
Prediction (ms) is how far ahead, from 0 to 10 ms. Too much and the cursor runs past where you stop, so go easy on
it.

![Prediction: lag with and without prediction](img/prediction.svg)

### Log filtered output

This also saves what the filter sent to the cursor into the log, so the tool can compare it with your raw pen. It
only works if **HoverAim Logger** is on too, otherwise it does nothing. Just leave it on.

Your raw pen gets saved either way: while the filter is running, it writes down what comes into it, so the order of
the two in OTD's list doesn't matter.

### Frequency

How many times per second the filter sends a cursor position. This one's OTD's own setting. 1000 Hz is a good value.
