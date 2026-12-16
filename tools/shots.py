#!/usr/bin/env python3
"""Pictures of s4tools for the README and the link preview, taken by headless Chrome (or Edge) through its DevTools
protocol, from the repository served by tools/devserver.py:

    python tools/shots.py [--url http://localhost:8765/] [--out docs/img] [--browser PATH] [--only view|card]

  plugins-view.jpg  the Plugins view at 1600 x 900 in the Black theme, from the top (the README's first picture)
  card.png          the link picture, 1200 x 630 (deploy/README.md, "The link picture"): six cards' pictures and
                    names under the app's mark, its name and one line, laid out from the Plugins view itself

The browser gets a profile of its own (deleted afterwards) with MIDI granted to the page, so no notice covers the
view. Pictures draw with WebGL; the script gives them 3 s before each capture (look at the result: on a slow computer,
software WebGL may need longer).
"""
import argparse
import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request

BROWSERS = [r'C:\Program Files\Google\Chrome\Application\chrome.exe',
            r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
            '/usr/bin/google-chrome', '/usr/bin/chromium', '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome']


class Page:
    """One page's DevTools WebSocket: call(method, **params) -> result."""

    def __init__(self, ws_url):
        hostport, path = ws_url[len('ws://'):].split('/', 1)
        host, port = hostport.rsplit(':', 1)
        self.s = socket.create_connection((host, int(port)), timeout=60)
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f'GET /{path} HTTP/1.1\r\nHost: {hostport}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
                        f'Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n').encode())
        head = b''
        while b'\r\n\r\n' not in head:
            got = self.s.recv(4096)
            if not got:
                raise RuntimeError('the browser closed the connection')
            head += got
        head, self.buf = head.split(b'\r\n\r\n', 1)
        if b' 101 ' not in head.split(b'\r\n', 1)[0]:
            raise RuntimeError('no WebSocket: ' + head.decode(errors='replace')[:200])
        self.n = 0

    def _read(self, n):
        while len(self.buf) < n:
            got = self.s.recv(1 << 20)
            if not got:
                raise RuntimeError('the browser closed the connection')
            self.buf += got
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _frame(self):
        b0, b1 = self._read(2)
        n = b1 & 0x7F
        if n == 126:
            n = struct.unpack('>H', self._read(2))[0]
        elif n == 127:
            n = struct.unpack('>Q', self._read(8))[0]
        mask = self._read(4) if b1 & 0x80 else None
        data = self._read(n)
        if mask:
            data = bytes(c ^ mask[i % 4] for i, c in enumerate(data))
        return b0 & 0x80, b0 & 0x0F, data

    def _message(self):
        parts = []
        while True:
            fin, op, data = self._frame()
            if op == 9:   # ping: answer, and go on
                self._send(data, 0xA)
                continue
            if op == 8:
                raise RuntimeError('the browser closed the page')
            parts.append(data)
            if fin:
                return json.loads(b''.join(parts))

    def _send(self, data, op=1):
        head = bytearray([0x80 | op])
        n = len(data)
        head += bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack('>H', n) if n < 65536 else \
            bytes([0x80 | 127]) + struct.pack('>Q', n)
        mask = os.urandom(4)
        self.s.sendall(bytes(head) + mask + bytes(c ^ mask[i % 4] for i, c in enumerate(data)))

    def call(self, method, **params):
        self.n += 1
        self._send(json.dumps({'id': self.n, 'method': method, 'params': params}).encode())
        while True:
            m = self._message()
            if m.get('id') == self.n:
                if 'error' in m:
                    raise RuntimeError(f'{method}: {m["error"]}')
                return m.get('result', {})

    def js(self, expr, wait=True):
        """Evaluates expr in the page (awaiting a promise); returns its value."""
        r = self.call('Runtime.evaluate', expression=expr, awaitPromise=wait, returnByValue=True)
        if r.get('exceptionDetails'):
            raise RuntimeError('in the page: ' + json.dumps(r['exceptionDetails'])[:600])
        return r.get('result', {}).get('value')

    def until(self, expr, secs=30, what='the page'):
        t = time.monotonic()
        while time.monotonic() - t < secs:
            if self.js(expr):
                return
            time.sleep(0.25)
        raise RuntimeError(f'{what}: not ready after {secs} s ({expr})')

    def shot(self, path, fmt):
        """The viewport, in device pixels."""
        r = self.call('Page.captureScreenshot', format=fmt, **({'quality': 90} if fmt == 'jpeg' else {}))
        with open(path, 'wb') as f:
            f.write(base64.b64decode(r['data']))
        return os.path.getsize(path)


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def stop(proc):
    """The browser gone, and waited for, so the next one can start and its profile can go."""
    proc.kill()
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        pass


def open_page(browser, url, w, h, prof, dsf=1.0):
    """The browser at w x h CSS pixels, dsf device pixels to one, on a debugging port of its own."""
    port = free_port()
    proc = subprocess.Popen([browser, '--headless=new', f'--remote-debugging-port={port}', f'--user-data-dir={prof}',
                             f'--window-size={w},{h}', '--hide-scrollbars', '--no-first-run',
                             '--no-default-browser-check', '--enable-unsafe-swiftshader', '--use-angle=swiftshader',
                             f'--force-device-scale-factor={dsf}', 'about:blank'],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        t = time.monotonic()
        while True:
            try:
                tabs = json.load(urllib.request.urlopen(f'http://127.0.0.1:{port}/json', timeout=2))
                ws = next(x['webSocketDebuggerUrl'] for x in tabs if x.get('type') == 'page')
                break
            except Exception:
                if time.monotonic() - t > 20:
                    raise RuntimeError("the browser didn't open its debugging port")
                time.sleep(0.3)
        p = Page(ws)
        origin = url.split('#')[0].rstrip('/')
        origin = '/'.join(origin.split('/')[:3])
        p.call('Browser.grantPermissions', origin=origin, permissions=['midi', 'midiSysex'])
        p.call('Emulation.setDeviceMetricsOverride', width=w, height=h, deviceScaleFactor=dsf, mobile=False)
        p.call('Page.enable')
        p.call('Runtime.enable')
        # the Black theme, set before the app reads it
        p.call('Page.addScriptToEvaluateOnNewDocument',
               source="try { localStorage.setItem('s4tools.theme', JSON.stringify('black')); } catch (e) {}")
    except BaseException:
        stop(proc)
        raise
    return proc, p


def view(browser, url, out, prof):
    # 1280 x 720 at 1.25: three cards across, as a laptop shows it, in a 1600 x 900 picture
    proc, p = open_page(browser, url, 1280, 720, prof, 1.25)
    try:
        p.call('Page.navigate', url=url.split('#')[0] + '#plugins')
        p.until("document.readyState === 'complete' && !!document.querySelector('.pg-card')", 30, 'the Plugins view')
        p.js("document.activeElement && document.activeElement.blur(); scrollTo(0, 0); true")
        time.sleep(3)  # the pictures' first frames, and fonts
        p.until("document.fonts.status === 'loaded'", 10, 'fonts')
        n = p.shot(os.path.join(out, 'plugins-view.jpg'), 'jpeg')
        print(f'plugins-view.jpg: {n} bytes')
    finally:
        stop(proc)


CARD = r"""(async (ids, line) => {
  // In the Plugins view itself, so the cards keep drawing (their pictures run while they are in its scroll area):
  // everything hidden but the six cards, gathered in one grid of three columns, and above them the mark, the name
  // and the line (deploy/README.md, "The link picture").
  const $ = (s, e = document) => e.querySelector(s), $$ = (s, e = document) => [...e.querySelectorAll(s)];
  const hide = e => { if (e) e.style.setProperty('display', 'none', 'important'); };
  const cards = ids.map(id => $(`.pg-card[data-id="${id}"]`));
  if (cards.some(c => !c)) throw new Error('missing cards: ' + ids.filter((id, i) => !cards[i]));
  const pg = $('.pg'), inner = $('.pg-in'), groups = $('.pg-groups'), grid = $('.pg-grid', groups);
  for (const c of cards) {
    for (const ch of [...c.children]) if (!ch.matches('.pg-screen, .pg-chead')) hide(ch);
    $$('.pg-chead > :not(.pg-name), .pg-tick', c).forEach(hide);
    $('.pg-name', c).style.fontSize = '17px';
    grid.append(c);
  }
  $$('.pg-card', groups).forEach(c => { if (!cards.includes(c)) hide(c); });
  [...groups.children].forEach(g => { if (!g.contains(grid)) hide(g); });   // the other groups, and anything else there
  $$('.pg-ghead', groups).forEach(hide);
  [...inner.children].forEach(ch => { if (ch !== groups) hide(ch); });
  // the rest of the page: only the Plugins view's scroll area, filling the window
  for (const e of document.body.querySelectorAll('body > *')) if (!e.contains(pg)) hide(e);
  let e = pg.parentElement;
  while (e && e !== document.body) { [...e.parentElement.children].forEach(s => { if (s !== e) hide(s); }); e = e.parentElement; }
  pg.style.cssText += ';position:fixed;inset:0;margin:0;padding:0;overflow:hidden;display:flex;flex-direction:column;justify-content:center;';
  inner.style.cssText += ';margin:0;padding:0 52px;gap:0;max-width:none;width:100%;box-sizing:border-box;';
  groups.style.cssText += ';margin:0;padding:0;';
  $('.pg-group', groups).style.cssText += ';margin:0;padding:0;';
  grid.style.cssText += ';display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin:0;';
  // the mark (the header's, 62 px), the name and the line
  const head = document.createElement('div');
  head.style.cssText = 'display:flex;align-items:center;gap:20px;';
  const mark = document.createElement('span');
  mark.style.cssText = 'width:62px;height:62px;flex:none;display:flex;align-items:center;justify-content:center;border-radius:6px;background:var(--ink);';
  const svg = $('header .brand .ico svg').cloneNode(true);
  svg.setAttribute('width', '39'); svg.setAttribute('height', '39');
  svg.style.cssText = 'width:39px;height:39px;fill:none;stroke:var(--bg);stroke-width:1.79;';
  svg.querySelectorAll('*').forEach(x => x.style.cssText = 'fill:none;stroke:var(--bg);stroke-width:1.79;');
  mark.append(svg);
  const name = document.createElement('span');
  name.textContent = 's4tools';
  name.style.cssText = "font:300 50px/1 'IBM Plex Mono', monospace;color:var(--ink);letter-spacing:0;";
  head.append(mark, name);
  const sub = document.createElement('div');
  sub.textContent = line;
  sub.style.cssText = "margin:22px 0 40px;font:400 30px/1.2 'IBM Plex Sans', sans-serif;color:var(--ink2);";
  const top = document.createElement('div');
  top.append(head, sub);
  inner.insertBefore(top, groups);
  pg.scrollTop = 0;
  return { sizes: cards.map(c => Math.round(c.getBoundingClientRect().height)), top: Math.round(top.getBoundingClientRect().top),
           bottom: Math.round(grid.getBoundingClientRect().bottom) };
})"""


def card(browser, url, out, prof, ids, line):
    proc, p = open_page(browser, url, 1200, 630, prof)
    try:
        p.call('Page.navigate', url=url.split('#')[0] + '#plugins')
        p.until("document.readyState === 'complete' && !!document.querySelector('.pg-card')", 30, 'the Plugins view')
        r = p.js(f'{CARD}({json.dumps(ids)}, {json.dumps(line)})')
        print('card layout:', r)
        time.sleep(3)
        p.until("document.fonts.status === 'loaded'", 10, 'fonts')
        n = p.shot(os.path.join(out, 'card.png'), 'png')
        print(f'card.png: {n} bytes')
    finally:
        stop(proc)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--url', default='http://localhost:8765/')
    ap.add_argument('--out', default=os.path.join('docs', 'img'))
    ap.add_argument('--browser', default=next((b for b in BROWSERS if os.path.exists(b)), None))
    ap.add_argument('--only', choices=['view', 'card'])
    ap.add_argument('--line', default='Free browser tools and 21 plugins for the Torso S-4')
    o = ap.parse_args()
    if not o.browser:
        sys.exit('no Chrome or Edge found: give --browser')
    os.makedirs(o.out, exist_ok=True)
    prof = tempfile.mkdtemp(prefix='s4shots-')
    try:
        if o.only in (None, 'view'):
            view(o.browser, o.url, o.out, prof)
        if o.only in (None, 'card'):
            card(o.browser, o.url, o.out, prof,
                 ['S4T_SYNTH', 'S4T_FM', 'S4T_DRUM', 'S4T_TAPE', 'S4T_RING', 'S4T_VERB'], o.line)
    finally:
        for _ in range(40):   # the browser's helpers can hold files in the profile a little after it is gone
            shutil.rmtree(prof, ignore_errors=True)
            if not os.path.exists(prof):
                break
            time.sleep(0.5)
        else:
            print(f'could not delete the browser profile {prof}: delete it by hand')


if __name__ == '__main__':
    main()
