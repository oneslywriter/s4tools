#!/usr/bin/env python3
"""Build the S-4's CLAP plugins and the clapcheck test host with zig, for aarch64 Linux (the S-4: glibc 2.41).

    python build_clap.py [--zig ZIG] [--clap CLAP_INCLUDE] [--out DIR]

ZIG is the zig binary (default: $ZIG, else zig on the PATH). CLAP_INCLUDE is the CLAP SDK's include folder
(github.com/free-audio/clap, MIT; default: $CLAP_INCLUDE). Writes each plugin as <OUT>/<NAME>.torsoplugin/<NAME>.clap
with a metadata.json, and the host as clap/clapcheck. OUT defaults to device/user-plugins.

zig bundles the C library headers and stubs for every glibc version, so no Linux toolchain is needed. The target is
glibc 2.36, older than the S-4's, so a newer OS keeps working.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = 'aarch64-linux-gnu.2.36'
PLUGINS = [
    ('S4T_CLAPPROBE', 's4t_clapprobe.c', 'S4T CLAPPROBE',
     'Synced tremolo (1 Rate, 2 Depth, 3 Sync, 4 Gain) and a probe of the S-4 CLAP host: logs to /tmp/s4t_clapprobe.log.'),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--zig', default=os.environ.get('ZIG') or shutil.which('zig'))
    ap.add_argument('--clap', default=os.environ.get('CLAP_INCLUDE'))
    ap.add_argument('--out', default=os.path.dirname(HERE))
    o = ap.parse_args()
    if not o.zig or not o.clap:
        sys.exit('needs zig (--zig or $ZIG) and the CLAP SDK include folder (--clap or $CLAP_INCLUDE)')
    common = [o.zig, 'cc', '-target', TARGET, '-O2', '-std=c11', '-D_GNU_SOURCE', '-Wall', '-Wextra',
              '-Wno-unused-parameter', '-I', o.clap]

    for name, src, title, desc in PLUGINS:
        folder = os.path.join(o.out, f'{name}.torsoplugin')
        os.makedirs(folder, exist_ok=True)
        lib = os.path.join(folder, f'{name}.clap')
        subprocess.run(common + ['-shared', '-fPIC', '-fvisibility=hidden', '-s', '-o', lib,
                                 os.path.join(HERE, src), '-lm'], check=True)
        with open(os.path.join(folder, 'metadata.json'), 'w', newline='\n') as f:
            json.dump({'name': title, 'creator': 's4tools', 'description': desc, 'main_plugin_file': f'{name}.clap'},
                      f, indent=2)
            f.write('\n')
        for junk in ('.so.o', '.lib', '.pdb'):
            if os.path.exists(lib + junk):
                os.remove(lib + junk)
        print(lib, os.path.getsize(lib), 'bytes')

    host = os.path.join(HERE, 'clapcheck')
    subprocess.run(common + ['-s', '-o', host, os.path.join(HERE, 'clapcheck.c'), '-lm', '-ldl'], check=True)
    print(host, os.path.getsize(host), 'bytes')


if __name__ == '__main__':
    main()
