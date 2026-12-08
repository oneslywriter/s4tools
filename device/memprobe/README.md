# Memory probes for the S-4 app

Read-only scripts used to find the S-4 app's parameter objects in memory (OS 2.2.0). Run them on the S-4 as root while the app runs. They read `/proc/<pid>/mem` and never write to it. The findings are in [docs/S4-DEVICE-MAP.md](../../docs/S4-DEVICE-MAP.md) §9.

- `memscan.py`: Cheat-Engine-style value search (`find`, `keep`, `show`). It can also send a CC into the app through MIDI feedback's bridge (`cc CH CC VAL`), which changes the sound. Search for an odd value (set it with a CC first, like 1.044 dB), not 0 or 1: those match millions of words. Past 100 000 hits `find` stops and deletes `/tmp/cand.json`, so the search can't fill the S-4's RAM and `keep` can't go on from an earlier search.
- `runs.py`: finds every parameter object by its type pointer, prints its `project.json` key and value, and groups the objects into runs.
- `refs.py`: finds each device object and what points to it, to tell which track a device belongs to. It is slow (about 5 minutes).

The type-pointer offsets are for OS 2.2.0. Another OS version may need them found again; the map says how.
