#!/bin/sh
# tapetest.sh N BUILD DELAY_MS: one track's threshold-REC test on the S-4, with no cable and no one at the S-4
# (once a project with an empty TAPE on track N is loaded and playing; S4T THRESH4 has one on every track).
#   1. one hit into the empty TAPE, held 20 s, which sets the tape's length
#   2. six hits over a -45 dB noise bed, 2.2 s apart, each 37 frames further into its period
#   3. track N's output while the tape plays them back, for thresh_check.py --find on a computer
# BUILD is py (s4-thresh.py) or c (the s4-thresh binary); DELAY_MS 0 or a pre-roll, e.g. 42. Copy this folder's
# tools and device/user-plugins/jackrec.py to one folder on the S-4 and run it there:
#   sh tapetest.sh 4 c 42
# It writes tNe.wav, tNa1-6.wav (the kept input) and tNp.wav (the playback), about 15 MB in all: /tmp is RAM,
# so copy them off and delete them. jackhit takes a few seconds to build its noise bed, so the six hits land
# about 10 s into the tape's loop, and the last one's tail can cover the first hit: use thresh_check --near.
N=$1; B=$2; D=${3:-0}
cd "$(dirname "$0")" || exit 1
if [ "$B" = c ]; then T=./s4-thresh; else T="python3 s4-thresh.py"; fi
DL=""; [ "$D" != 0 ] && DL="--delay $D"
TO=track$N:in_1,track$N:in_2
IN=jackhit:out_1,jackhit:out_2
waithit() {  # jackhit's ports exist before it activates: wait for its line instead
    i=0
    until grep -q "hit(s) from" hit.log 2>/dev/null; do
        i=$((i + 1)); [ $i -gt 300 ] && { echo "jackhit did not start"; cat hit.log; exit 1; }; sleep 0.1
    done
    cat hit.log
}
tapelog() {
    grep -E "jack_track$N |\[Track $((N - 1))\]" /tmp/torso/latest/torso.log | grep -vE "Changing to scene|Clear|xrun" |
        tail -"${1:-4}" | cut -c1-16,60-200
}

echo "== T$N, $B build, delay $D: empty tape"
rm -f hit.log; (python3 jackhit.py --to "$TO" --at 3 --count 1 --seed $((N * 10)) --seconds 5 > hit.log 2>&1 &)
waithit
$T --target t"$N" --in $IN --thresh -20 --hold 20 --once --keep "$PWD/t${N}e.wav" --seconds 40 $DL
tapelog 6

echo "== T$N: six takes"
rm -f hit.log
(python3 jackhit.py --to "$TO" --at 3 --count 6 --every 2.2 --step 37 --seed $((N * 10 + 1)) --bed -45 --seconds 18 \
    > hit.log 2>&1 &)
waithit
$T --target t"$N" --in $IN --thresh -20 --hold 1 --keep "$PWD/t${N}a{n}.wav" --seconds 17 $DL
sleep 1.5
tapelog 14

echo "== T$N: playback"
python3 jackrec.py --ports track"$N":out_1 --seconds 23 --out "$PWD/t${N}p.wav" | tail -1
free -m | sed -n 2p
