#!/usr/bin/env python3
"""Build the S-4's compiled plugins and the clapcheck test host with zig, for aarch64 Linux (the S-4: glibc 2.41).

    python build_clap.py [--zig ZIG] [--clap CLAP_INCLUDE] [--out DIR] [--clap-reverbs] [--test] [--render DIR]

ZIG is the zig binary (default: $ZIG, else zig on the PATH). CLAP_INCLUDE is the CLAP SDK's include folder
(github.com/free-audio/clap, MIT; default: $CLAP_INCLUDE). Writes:

- the S4T IR* reverbs' Pd externals, s4t_<slug>~.pd_linux (s4t_conv_pd.c), into their folders in the pack (plugins/ at
  the top of the repository), then the pack itself with make_plugins.py's writer: each reverb's patch, settings.txt,
  metadata and picture (reverbs.py), and pack.json with every file's hash;
- S4T CLAPPROBE as <OUT>/S4T_CLAPPROBE.torsoplugin/S4T_CLAPPROBE.clap, with a metadata.json (--out, default
  device/user-plugins);
- with --clap-reverbs, the reverbs' CLAP form too (s4t_conv.c), as <OUT>/S4T_IR*_CLAP.torsoplugin/S4T_IR*_CLAP.clap
  with the same settings.txt values, to compare the two (make_test_projects.py: S4T IR CLAP). OS 2.2.0 leaves a
  CLAP plugin's knobs at 0, so this form follows settings.txt only;
- the host as clap/clapcheck.

--test also builds convtest for this computer and runs it: it checks the convolution engine against direct
convolution and runs each reverb's settings. --render DIR (with --test) writes the reverbs' audio there.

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
sys.path.insert(0, os.path.dirname(HERE))
import make_plugins  # noqa: E402 (the pack writer)
import reverbs  # noqa: E402
TARGET = 'aarch64-linux-gnu.2.36'

PLUGINS = [
    dict(name='S4T_CLAPPROBE', src='s4t_clapprobe.c', title='S4T CLAPPROBE',
         desc='Synced tremolo (1 Rate, 2 Depth, 3 Sync, 4 Gain) and a probe of the S-4 CLAP host: logs to '
              '/tmp/s4t_clapprobe.log.'),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--zig', default=os.environ.get('ZIG') or shutil.which('zig'))
    ap.add_argument('--clap', default=os.environ.get('CLAP_INCLUDE'))
    ap.add_argument('--out', default=os.path.dirname(HERE),
                    help='where S4T CLAPPROBE and the reverbs\' CLAP form go (default: device/user-plugins)')
    ap.add_argument('--clap-reverbs', action='store_true',
                    help='also write the reverbs\' CLAP form, as <OUT>/S4T_IR*_CLAP.torsoplugin, to compare it '
                         'with the Pd form (make_test_projects.py: S4T IR PD and S4T IR CLAP)')
    ap.add_argument('--test', action='store_true', help='build and run convtest on this computer')
    ap.add_argument('--render', help='with --test: write the reverbs\' audio to this folder')
    o = ap.parse_args()
    if not o.zig or not o.clap:
        sys.exit('needs zig (--zig or $ZIG) and the CLAP SDK include folder (--clap or $CLAP_INCLUDE)')
    flags = ['-O2', '-std=c11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Wno-unused-parameter']
    common = [o.zig, 'cc', '-target', TARGET] + flags + ['-I', o.clap]

    def clean(lib):
        for junk in ('.so.o', '.lib', '.pdb'):
            if os.path.exists(lib + junk):
                os.remove(lib + junk)
        print(lib, os.path.getsize(lib), 'bytes')

    def write_meta(folder, title, desc, main):
        with open(os.path.join(folder, 'metadata.json'), 'w', newline='\n') as f:
            json.dump({'name': title, 'creator': 's4tools', 'description': desc, 'main_plugin_file': main}, f,
                      indent=2)
            f.write('\n')

    pack = make_plugins.RELEASE_DIR
    for tag, about, vals, decay_max, parts, line in reverbs.CONV:   # the Pd form: the externals, into the pack
        folder = os.path.join(pack, f'S4T_{tag}.torsoplugin')
        os.makedirs(folder, exist_ok=True)
        for f in os.listdir(folder):  # a .clap would be loaded before the patch
            if f.endswith('.clap'):
                os.remove(os.path.join(folder, f))
        lib = os.path.join(folder, reverbs.external(tag))
        subprocess.run(common + [f'-DCONV_SLUG={tag.lower()}', '-Wno-unused-function', '-shared', '-fPIC',
                                 '-fvisibility=hidden', '-s', '-o', lib, os.path.join(HERE, 's4t_conv_pd.c'), '-lm',
                                 '-lpthread'], check=True)
        clean(lib)
    make_plugins.write_pack(pack)  # the patches, settings, pictures, and pack.json with the hashes of it all
    settings_files = [os.path.join(pack, f'S4T_{c[0]}.torsoplugin', 'settings.txt') for c in reverbs.CONV]

    for tag, about, vals, decay_max, parts, line in (reverbs.CONV if o.clap_reverbs else []):
        name = f'S4T_{tag}_CLAP'
        folder = os.path.join(o.out, f'{name}.torsoplugin')
        os.makedirs(folder, exist_ok=True)
        lib = os.path.join(folder, f'{name}.clap')
        subprocess.run(common + [f'-DCONV_SLUG={tag.lower()}', f'-DCONV_TAG={tag}', '-Wno-unused-function',
                                 '-shared', '-fPIC', '-fvisibility=hidden', '-s', '-o', lib,
                                 os.path.join(HERE, 's4t_conv.c'), '-lm'], check=True)
        write_meta(folder, f'S4T {tag} CLAP', f'Convolution reverb. {about} OS 2.2.0 leaves a CLAP plugin\'s knobs '
                   f'at 0, so it follows settings.txt.', f'{name}.clap')
        with open(os.path.join(folder, 'settings.txt'), 'w', newline='\n') as f:
            f.write(reverbs.conv_settings(tag, about, vals, parts, False))
        clean(lib)

    for pl in PLUGINS:
        name = pl['name']
        folder = os.path.join(o.out, f'{name}.torsoplugin')
        os.makedirs(folder, exist_ok=True)
        lib = os.path.join(folder, f'{name}.clap')
        subprocess.run(common + pl.get('defines', []) + ['-shared', '-fPIC', '-fvisibility=hidden', '-s', '-o', lib,
                                                         os.path.join(HERE, pl['src']), '-lm'], check=True)
        write_meta(folder, pl['title'], pl['desc'], f'{name}.clap')
        clean(lib)

    host = os.path.join(HERE, 'clapcheck')
    subprocess.run(common + ['-s', '-o', host, os.path.join(HERE, 'clapcheck.c'), '-lm', '-ldl'], check=True)
    print(host, os.path.getsize(host), 'bytes')

    if o.test:
        exe = os.path.join(HERE, 'convtest.exe' if os.name == 'nt' else 'convtest')
        subprocess.run([o.zig, 'cc'] + flags + ['-Wno-unused-function', '-o', exe, os.path.join(HERE, 'convtest.c'),
                                                '-lm'], check=True)
        for junk in ('.pdb', '.lib'):
            if os.path.exists(exe[:-4] + junk if exe.endswith('.exe') else exe + junk):
                os.remove(exe[:-4] + junk if exe.endswith('.exe') else exe + junk)
        args = [exe]
        if o.render:
            os.makedirs(o.render, exist_ok=True)
            args += ['--out', o.render]
        sys.exit(subprocess.run(args + settings_files).returncode)


if __name__ == '__main__':
    main()
