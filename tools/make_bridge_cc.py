"""Builds device/midi-bridge/s4cc-bridge.json from schema/s4cc.json: for each parameter MIDI feedback (the MIDI
bridge, device/midi-bridge) reads from the S-4 app's memory (device.key as s4mem names it), its CC and the stored
value at each of CC 0-127, so it can turn a value back into the nearest CC.

Parameters with modes: the row for the default mode is used (the S-4's memory doesn't say the mode). Rows
whose values depend on the sample (DISC START / LENGTH, TAPE LENGTH) are left out.

usage: python tools/make_bridge_cc.py
"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "schema", "s4cc.json")
OUT = os.path.join(ROOT, "device", "midi-bridge", "s4cc-bridge.json")

DEVICE = {"material.disc": "disc", "material.tape": "tape", "material.poly": "poly", "granular.mosaic": "mosaic",
          "filter.ring": "ring", "color.deform": "deform", "space.vast": "vast",
          "global_slots.mixer.mix.mix": "mixer"}


def default_rank(row):
    """Lower is more likely the default mode's row."""
    mode = row["mode"] or ""
    if mode == "":
        return 0
    if "default" in mode.lower() or "('')" in mode:
        return 1
    return 2


def main():
    params = json.load(open(SRC, encoding="utf-8"))["parameters"]
    best = {}
    for row in params:
        field = row["field"]
        if not field or not isinstance(row["values"], list):
            continue
        group, key = field.rsplit(".", 1)
        if field == "material.tape.length":
            continue  # its values depend on the tempo
        dev = DEVICE.get(group)
        if not dev:
            continue  # modulators and Perform: not read from memory yet
        if dev == "mixer" and "1-4" in key:
            base = key.replace("1-4", "")
            first = int(str(row["cc"]).split("-")[0])
            entries = [(f"mixer.{base}{t}", 16, first + t - 1) for t in (1, 2, 3, 4)]
        else:
            entries = [(f"{dev}.{key}", 16 if dev == "mixer" else None, int(row["cc"]))]
        for name, ch, cc in entries:
            cur = best.get(name)
            if cur is None or default_rank(row) < cur[0]:
                best[name] = (default_rank(row), {"ch": ch, "cc": cc, "values": row["values"]})
    out = {k: v for k, (_, v) in sorted(best.items())}
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"source": "schema/s4cc.json (tools/make_bridge_cc.py)", "params": out}, f, separators=(",", ":"))
        f.write("\n")
    print(f"{len(out)} parameters -> {os.path.relpath(OUT, ROOT)}")


if __name__ == "__main__":
    main()
