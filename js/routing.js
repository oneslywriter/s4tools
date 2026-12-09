'use strict';
// Audio routing on the S-4 (Settings › Experimental): which S-4 signal each of its ten USB audio channels sends to
// this computer, and where each channel from the computer goes in the S-4. MIDI feedback 1.2.0 on the S-4
// (device/midi-bridge) keeps the table there, also after a restart; s4tools sends it as register writes on channel
// 14 and shows what the S-4 reports (js/midi.js). Untested on the S-4 (S4.midi.ROUTE_UNTESTED).
// A channel's value is an index into SOURCES (USB out 1-10, channels 0-9) or DESTS (USB in 1-10, channels 10-19):
// 0 leaves it as the S-4 app connects it, 1 is silent / nowhere.
//
// The source and destination lists, their names and the presets are ported from Audio Routing in s4launcher by
// desolationjones (https://github.com/desolationjones/s4launcher), under the MIT License:
//
// MIT License
//
// Copyright (c) 2026 desolationjones
//
// Permission is hereby granted, free of charge, to any person obtaining a copy
// of this software and associated documentation files (the "Software"), to deal
// in the Software without restriction, including without limitation the rights
// to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
// copies of the Software, and to permit persons to whom the Software is
// furnished to do so, subject to the following conditions:
//
// The above copyright notice and this permission notice shall be included in all
// copies or substantial portions of the Software.
//
// THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
// IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
// FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
// AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
// LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
// OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
// SOFTWARE.
(function (S4) {
  const M = S4.midi;
  const R = S4.route = {
    WAIT: 5000, // ms to wait for the S-4's answer (CC 115) to an apply
    applying: null, // { values, timer } while an apply waits for its answer
  };

  // [JACK port, name, group]; the index is the value on the wire
  const list = rows => rows.map(([port, name, group], v) => ({ v, port, name, group }));
  const MAIN = 'Main out', AFTER = 'Tracks, after the mixer', BEFORE = 'Tracks, before the mixer', INPUT = 'S-4 input';
  R.SOURCES = list([
    [null, 'Factory', null], ['-', 'Silent', null],
    ['mix:out_1', 'Main L', MAIN], ['mix:out_2', 'Main R', MAIN],
    ['mix:out_3', 'T1 L', AFTER], ['mix:out_4', 'T1 R', AFTER], ['mix:out_5', 'T2 L', AFTER], ['mix:out_6', 'T2 R', AFTER],
    ['mix:out_7', 'T3 L', AFTER], ['mix:out_8', 'T3 R', AFTER], ['mix:out_9', 'T4 L', AFTER], ['mix:out_10', 'T4 R', AFTER],
    ['track1:out_1', 'T1 L, before the mixer', BEFORE], ['track1:out_2', 'T1 R, before the mixer', BEFORE],
    ['track2:out_1', 'T2 L, before the mixer', BEFORE], ['track2:out_2', 'T2 R, before the mixer', BEFORE],
    ['track3:out_1', 'T3 L, before the mixer', BEFORE], ['track3:out_2', 'T3 R, before the mixer', BEFORE],
    ['track4:out_1', 'T4 L, before the mixer', BEFORE], ['track4:out_2', 'T4 R, before the mixer', BEFORE],
    ['system:capture_2', 'Input L', INPUT], ['system:capture_1', 'Input R', INPUT], // the codec is crossed: capture_2 is the left jack
  ]);
  const USB = 'A track\'s USB input', MIX = 'Straight into the main mix', AUDIO = 'A track\'s audio input';
  R.DESTS = list([
    [null, 'Factory', null], ['-', 'Nowhere', null],
    ['track1:in_3', 'T1 USB in L', USB], ['track1:in_4', 'T1 USB in R', USB], ['track2:in_3', 'T2 USB in L', USB], ['track2:in_4', 'T2 USB in R', USB],
    ['track3:in_3', 'T3 USB in L', USB], ['track3:in_4', 'T3 USB in R', USB], ['track4:in_3', 'T4 USB in L', USB], ['track4:in_4', 'T4 USB in R', USB],
    ['mix:in_11', 'Main mix L', MIX], ['mix:in_12', 'Main mix R', MIX],
    ['track1:in_1', 'T1 input L', AUDIO], ['track1:in_2', 'T1 input R', AUDIO], ['track2:in_1', 'T2 input L', AUDIO], ['track2:in_2', 'T2 input R', AUDIO],
    ['track3:in_1', 'T3 input L', AUDIO], ['track3:in_2', 'T3 input R', AUDIO], ['track4:in_1', 'T4 input L', AUDIO], ['track4:in_2', 'T4 input R', AUDIO],
  ]);
  R.GROUPS_OUT = [MAIN, AFTER, BEFORE, INPUT];
  R.GROUPS_IN = [USB, MIX, AUDIO];

  // s4tools' own; the S-4 knows none. Tracks first and Main first set the USB outs and leave the USB ins.
  R.PRESETS = [
    { id: 'tracks', label: 'Tracks first', out: [4, 5, 6, 7, 8, 9, 10, 11, 2, 3] }, // T1-T4 on USB out 1-8, the main out on 9-10
    { id: 'main', label: 'Main first', out: [2, 3, 4, 5, 6, 7, 8, 9, 10, 11] }, // the S-4's own layout, kept in place
    { id: 'factory', label: 'Factory', out: Array(10).fill(0), in: Array(10).fill(0) }, // every channel as the S-4 app connects it
  ];
  // a new table: values with the preset's outs, and its ins if it has them
  R.preset = function (id, values) {
    const v = Array.from({ length: 20 }, (_, i) => (values && Number.isInteger(values[i]) ? values[i] : 0));
    const p = R.PRESETS.find(x => x.id === id);
    if (!p) return v;
    return [...p.out, ...(p.in || v.slice(10))];
  };

  // the S-4 app's own connection of channel i (S4-DEVICE-MAP §8): USB out N gets mix:out_N; USB in 1-8 go to the
  // tracks' USB inputs and 9-10 into the main mix
  R.factoryValue = i => (i % 10) + 2;
  R.channelLabel = i => (i < 10 ? 'USB out ' + (i + 1) : 'USB in ' + (i - 9));
  R.optionName = (i, v) => {
    const l = i < 10 ? R.SOURCES : R.DESTS;
    return v === 0 ? 'Factory: ' + l[R.factoryValue(i)].name : l[v].name;
  };

  // the S-4 said hello with protocol 2 or more (MIDI feedback 1.2.0): it can route
  R.supported = () => M.fbOn() && M.fb.version >= 2;
  // a routing is set on the S-4 but nothing keeps it now (state 0: its helper failed, and MIDI feedback starts it
  // again later). Its connections may still be in place; an apply starts the helper at once, so Factory puts them back.
  R.stalled = () => R.supported() && M.fb.route === 0 && Array.isArray(M.fb.routeTable) && M.fb.routeTable.some(v => v !== 0);
  // its table can be changed now: it reported the whole table, and keeps or could keep one
  R.usable = () => R.supported() && ([3, 4, 5, 6].includes(M.fb.route) || R.stalled()) && Array.isArray(M.fb.routeTable) && !R.applying;
  // a routing is set on the S-4, kept or about to be
  R.active = () => R.supported() && [4, 5, 6].includes(M.fb.route) && Array.isArray(M.fb.routeTable);
  // A hello (CC 106) clears the routing M.fb holds, and the rest of its block (CC 111 last) comes a few ms later as
  // separate MIDI messages. Until then what shows the routing keeps what it showed: a picker disabled for those ms
  // would lose its focus, and the recorder's bar would flicker. Not for longer than R.HOLD: a block that doesn't come
  // in full then shows as such.
  R.HOLD = 1000; // ms
  R.settling = () => R.supported() && M.fb.route == null && performance.now() - M.fb.helloAt < R.HOLD;
  // what USB out 1/2 (all the recorder gets) carry, when a routing makes it something other than the main out; null
  // otherwise
  R.heard = function () {
    if (!R.active()) return null;
    const t = M.fb.routeTable;
    if ((t[0] === 0 || t[0] === 2) && (t[1] === 0 || t[1] === 3)) return null;
    const name = (v, i) => (v === 0 ? R.SOURCES[i + 2].name : v === 1 ? 'silence' : R.SOURCES[v].name);
    return { l: name(t[0], 0), r: name(t[1], 1) };
  };
  // a routing sends some USB in elsewhere than the S-4 app does (Play on and the pre-click's click assume it doesn't)
  R.inMoved = function () {
    if (!R.active()) return false;
    const t = M.fb.routeTable;
    for (let i = 10; i < 20; i++) if (t[i] !== 0 && t[i] !== R.factoryValue(i)) return true;
    return false;
  };
  R.same = (a, b) => Array.isArray(a) && Array.isArray(b) && a.length === 20 && b.length === 20 && a.every((v, i) => v === b[i]);

  // Sends the whole table (20 values) to the S-4; its answer (CC 115) comes back as 's4-route-event'. False, and
  // nothing sent, unless the S-4 can route.
  R.apply = function (values) {
    if (!M.routeApply(values)) return false;
    if (R.applying) clearTimeout(R.applying.timer);
    R.applying = { values: values.slice(), timer: setTimeout(timeout, R.WAIT) };
    S4.emit('s4-route');
    return true;
  };
  function timeout() {
    R.applying = null;
    S4.toast('The S-4 didn\'t answer, so the routing may not be applied. Check asks it.', 'err');
    S4.emit('s4-route');
  }

  // what the S-4 says about an apply (or, for 20, about its routing helper at any time)
  const LOG = 'Its log there: /tmp/s4-midi-bridge.log';
  const EVENTS = {
    1: 'Audio routing applied on the S-4. It stays after a restart.',
    10: 'The S-4 didn\'t apply the routing: part of it was lost on the way. Apply again.',
    11: 'The S-4 didn\'t apply the routing: the Launcher\'s own Audio Routing service is running there. Settings › Experimental says what to do.',
    12: 'The S-4 didn\'t apply the routing: audio routing is switched off there (/persistent/s4-routing.off).',
    13: 'The S-4 couldn\'t save the routing, so nothing changed. ' + LOG,
    14: 'Audio routing can\'t run on this S-4. ' + LOG,
    15: 'The S-4 is still applying another routing. Apply again in a moment.',
    20: 'Audio routing on the S-4 stopped unexpectedly. MIDI feedback starts it again in a moment. ' + LOG,
  };
  S4.on('s4-route-event', code => {
    if (R.applying) clearTimeout(R.applying.timer);
    R.applying = null;
    if (EVENTS[code]) S4.toast(EVENTS[code], code === 1 ? undefined : 'err');
    S4.emit('s4-route');
  });
})(window.S4);
