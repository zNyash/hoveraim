"""hoveraim presets: the saved presets as a table, and the text shared with tune."""
from __future__ import annotations

from ..settings import METRIC_ROWS, PRESET_ROWS


def format_presets(presets: dict) -> str:
    """Plain-text table: one column per preset, slider values first, then what they measured."""
    names = list(presets)
    w = 24
    lines = ["".ljust(w) + "".join(n.ljust(w) for n in names)]
    for rows, src in ((PRESET_ROWS, 0), (METRIC_ROWS, 1)):
        for key, label, fmt in rows:
            cells = []
            for n in names:
                params, metrics = presets[n]
                if params is None:
                    cells.append("–*".ljust(w))
                    continue
                v = (params, metrics)[src].get(key)
                ok = isinstance(v, (int, float)) and v == v
                cells.append((fmt.format(v) if ok else "–").ljust(w))
            lines.append(label.ljust(w) + "".join(cells))
        if src == 0:
            lines.append("")
    if any(p is None for p, _ in presets.values()):
        lines += ["", "* no setting met this budget"]
    return "\n".join(lines)


def _preset_values(params: dict | None) -> str:
    if params is None:
        return "–"
    return "/".join(fmt.format(params[k]) if isinstance(params.get(k), (int, float)) else "–"
                    for k, _, fmt in PRESET_ROWS)


def _notes_text(notes: dict[str, list[str]]) -> str:
    lines = [f"  {name}: {n}" for name, ns in notes.items() for n in ns]
    return ("Notes:\n" + "\n".join(lines)) if lines else ""


def _apply_hint(names: list[str]) -> str:
    """"To use one: hoveraim apply balanced (or responsive, stable)" for the presets that have a setting."""
    if not names:
        return "No preset met its lag budget, so there is nothing to apply."
    first = "balanced" if "balanced" in names else names[0]
    others = [n for n in names if n != first]
    return f"To use one: hoveraim apply {first}" + (f" (or {', '.join(others)})" if others else "")


def presets(args) -> int:
    from .. import history
    from ..history import as_presets, latest_presets, load_fits, play_entries, when_label

    fits = load_fits(args.fits_dir or history.DEFAULT_FITS)
    if not fits:
        print("No tunes yet: run hoveraim tune first.")
        return 0
    if args.all:
        for f in fits:
            cells = "  ".join(f"{name} {_preset_values(p)}" for name, (p, _) in as_presets(f).items())
            print(f"{when_label(f)}  {len(play_entries(f))} plays  {cells}")
        return 0
    latest = latest_presets(fits)
    if not latest:
        f = fits[-1]
        print(f"Tune from {when_label(f)} on {len(play_entries(f))} plays:\n")
        print(format_presets(as_presets(f)))
        return 0
    sources = {f["path"]: f for _, _, _, f in latest.values()}
    if len(sources) == 1:
        (f,) = sources.values()
        print(f"Tune from {when_label(f)} on {len(play_entries(f))} plays:\n")
    else:
        print("Each preset comes from the newest tune that has it:")
        for name, (_, _, _, f) in latest.items():
            print(f"  {name}: tune from {when_label(f)} on {len(play_entries(f))} plays")
        print()
    print(format_presets({n: (p, m) for n, (p, m, _, _) in latest.items()}))
    notes = _notes_text({n: ns for n, (_, _, ns, _) in latest.items()})
    if notes:
        print("\n" + notes)
    print("\n" + _apply_hint(list(latest)))
    return 0
