#!/bin/sh
# make_demos.sh: a short demo of each plugin in the pack, rendered offline on the S-4 through pdtest.py (the S-4
# app's own libpd; nothing plays aloud and the S-4 app keeps running). Copy pdtest.py, this script and the pack's
# plugins/ folder to a folder in /tmp on the S-4 and run it there: the WAVs land in that folder's demo/.
# tools/demo_ogg.html turns them into the Ogg files the Plugins view plays (plugins/demos/).
#
# 120 BPM, a bar is 2 s. The instruments make the material, and the effects play it dry for 4 s and then wet.
cd "$(dirname "$0")" && mkdir -p demo && cd demo || exit 1
T="python3 ../pdtest.py"
P=../plugins
q() { "$@" > /dev/null 2>&1 || { echo "FAILED: $*"; "$@" | tail -5; }; }

# DRUM: kick, snare, hats with an open one
q $T $P/S4T_DRUM.torsoplugin --input silence --seconds 8 --out drums.wav \
  --note 36@0+0.1 --note 36@1.0+0.1 --note 36@1.25+0.1 --note 38@0.5+0.1 --note 38@1.5+0.1 \
  --note 42@0+0.05 --note 42@0.25+0.05 --note 42@0.5+0.05 --note 42@0.75+0.05 --note 42@1.0+0.05 --note 42@1.25+0.05 --note 42@1.5+0.05 --note 46@1.75+0.2 \
  --loop 2
# the same at Level 0.55, 3 dB down, for IRROOM: its early reflections land on the hits, and on drums.wav they clip
q $T $P/S4T_DRUM.torsoplugin --input silence --seconds 8 --out drums_q.wav --set Level=0.55 \
  --note 36@0+0.1 --note 36@1.0+0.1 --note 36@1.25+0.1 --note 38@0.5+0.1 --note 38@1.5+0.1 \
  --note 42@0+0.05 --note 42@0.25+0.05 --note 42@0.5+0.05 --note 42@0.75+0.05 --note 42@1.0+0.05 --note 42@1.25+0.05 --note 42@1.5+0.05 --note 46@1.75+0.2 \
  --loop 2
# SYNTH: Am F C G
q $T $P/S4T_SYNTH.torsoplugin --input silence --seconds 8.5 --out synth.wav \
  --note 45@0+1.9 --note 57@0+1.9 --note 60@0+1.9 --note 64@0+1.9 \
  --note 41@2+1.9 --note 57@2+1.9 --note 60@2+1.9 --note 65@2+1.9 \
  --note 48@4+1.9 --note 55@4+1.9 --note 60@4+1.9 --note 64@4+1.9 \
  --note 43@6+1.9 --note 55@6+1.9 --note 59@6+1.9 --note 62@6+1.9
# WAVE: two long chords while Position sweeps through the bank
q $T $P/S4T_WAVE.torsoplugin --input silence --seconds 8.5 --out wave.wav \
  --note 48@0+3.9 --note 55@0+3.9 --note 63@0+3.9 --note 70@0+3.9 --note 44@4+3.9 --note 51@4+3.9 --note 60@4+3.9 --note 67@4+3.9 \
  --set Position=0@0.1 --set Position=0.15@1 --set Position=0.3@2 --set Position=0.45@3 --set Position=0.6@4 --set Position=0.75@5 --set Position=0.9@6 --set Position=1@7
# FM: a bell line, also the material for some of the effects
q $T $P/S4T_FM.torsoplugin --input silence --seconds 8.5 --out fm.wav --set Ratio=4@0.1 --set Index=0.5@0.1 \
  --note 69@0+0.2 --note 72@0.5+0.2 --note 76@1.0+0.2 --note 79@1.5+0.2 --note 76@2.25+0.2 --note 72@2.75+0.2 --note 74@3.5+0.2 \
  --loop 4
# STEPS makes no sound of its own: it moves other devices' knobs

# the effects: dry for 4 s, then wet. Mix=0 is set at 0.1 s, as a stored value at its minimum when the plugin
# loads is taken for a fresh pick and dropped (plugins/README.md, known issues).
fx() {   # NAME INPUT.wav "WET SETTINGS..." [extra pdtest arguments]
  n=$1; in=$2; wet=$3; shift 3
  args=""
  for s in $wet; do args="$args --set $s@4"; done
  q $T $P/S4T_$n.torsoplugin --in-wav $in --seconds 8.5 --out $(echo $n | tr A-Z a-z).wav --set Mix=0@0.1 $args "$@"
}
# TREMOLO has no Mix: Depth 0 is dry
q $T $P/S4T_TREMOLO.torsoplugin --in-wav synth.wav --seconds 8.5 --out tremolo.wav --set Depth=0@0.1 --set Depth=1@4 --set Rate=6@4
fx CRUSH drums.wav "Mix=1 Bits=5 Down=6 Drive=6"
# COMB rings on the chords, its note played from MIDI with the bass
fx COMB synth.wav "Mix=0.8 Feedback=0.95 Damp=0.15" --note 48@4+1.9 --note 43@6+1.9
fx FREEZE drums.wav "Mix=1 Length=125" --action Freeze=1@5 --action Freeze=0@7
fx TAPE synth.wav "Mix=1 Wow=0.7 Flutter=0.5 Drive=0.6 Tone=0.4"
fx RING fm.wav "Mix=0.8 Note=50"
fx CHORUS synth.wav "Mix=0.6 Rate=0.8 Depth=0.8"
fx SHIFT fm.wav "Mix=0.6 Pitch=12 Feedback=0.6 Window=80"
fx VERB fm.wav "Mix=0.45 Size=0.85 Damp=0.4"
fx DELAY fm.wav "Mix=0.45 Div=3 Feedback=0.6 Ping=1"
fx CLOUD synth.wav "Mix=0.8 Density=25 Size=180 Spray=0.5 Pitch=12 Width=1"
# the convolution reverbs: a patch around a compiled external that builds its IR on a thread of its own, so they run
# in real time (--realtime) as in the app. Mix starts at 0.001, not 0: a first value at its minimum is taken for a
# fresh pick and dropped, and 0.001 leaves the wet sound 54 dB down.
rv() {   # NAME INPUT.wav MIX
  q $T $P/S4T_$1.torsoplugin --realtime --in-wav $2 --seconds 8.5 --out $(echo $1 | tr A-Z a-z).wav \
    --set Mix=0.001@0.1 --set Mix=$3@4
}
rv IRROOM drums_q.wav 0.4
rv IRHALL fm.wav 0.45
rv IRPLATE drums.wav 0.35
rv IRSWELL fm.wav 0.6
rv IRVAST synth.wav 0.4
ls -l
