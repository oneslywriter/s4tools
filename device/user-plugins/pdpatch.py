"""A small builder for Pure Data patches, so plugins can be written as Python instead of by hand.

    p = Patch()
    adc = p.obj('adc~ 1 2')
    dac = p.obj('dac~ 1 2')
    p.connect(adc, 0, dac, 0)
    p.save('X.torsoplugin/X.pd')

obj() / msg() / text() return the object's number; connect(a, outlet, b, inlet) wires them. chain(a, b, c) wires
outlet 0 to inlet 0 down a line. Objects are laid out on a grid: Pd doesn't care where they sit. sub(name) adds a
subpatch [pd name] and returns it as a Patch to fill: its objects are numbered on their own, and its $0 is the
parent's, so the two talk through s/r, s~/r~ and throw~/catch~ (no inlets, whose order would follow x position).
"""


def esc(text):
    """Pd's escaping inside a message or comment: commas, semicolons and dollar signs."""
    return text.replace('$', '\\$').replace(',', ' \\,').replace(';', ' \\;')


class Patch:
    COLS, DX, DY = 5, 170, 36

    def __init__(self, width=1000, height=700, name=None):
        self.name = name
        self.head = f'#N canvas 0 50 {width} {height} ' + ('12;' if name is None else f'{name} 0;')
        self.items = []
        self.wires = []
        self.controls = []   # (kind, label, fields) of each control() made, for the pack's manifest

    def _xy(self):
        n = len(self.items)
        return 20 + (n % self.COLS) * self.DX, 20 + (n // self.COLS) * self.DY

    def _add(self, kind, text):
        x, y = self._xy()
        self.items.append(f'#X {kind} {x} {y} {text};')
        return len(self.items) - 1

    def sub(self, name):
        """A subpatch [pd name] here: one object of this patch (its number is .index), returned to be filled."""
        sp = Patch(600, 400, name)
        sp.where = self._xy()
        self.items.append(sp)
        sp.index = len(self.items) - 1
        return sp

    def obj(self, text):
        return self._add('obj', text.replace('$', '\\$'))

    def msg(self, text):
        return self._add('msg', esc(text))

    def text(self, text):
        return self._add('text', esc(text))

    def connect(self, a, outlet, b, inlet):
        self.wires.append(f'#X connect {a} {outlet} {b} {inlet};')

    def chain(self, *objs):
        for a, b in zip(objs, objs[1:]):
            self.connect(a, 0, b, 0)

    def control(self, kind, label, **fields):
        """The messages that declare one control to the S-4: kind 'param' or 'action'. Lists of label, field,
        value(s), sent to _torso_param or _torso_action (device/user-plugins/README.md)."""
        self.controls.append((kind, label, dict(fields)))
        out = []
        for field, value in fields.items():
            vals = ' '.join(str(v) for v in value) if isinstance(value, (list, tuple)) else str(value)
            out.append(f'list {label} {field} {vals}')
        return out

    def declare(self, receiver, lines, bang):
        """A message box with the declarations, fired by `bang` (usually a loadbang), sent to `receiver`."""
        m = self.msg(', '.join(lines))
        s = self.obj(f's {receiver}')
        self.connect(bang, 0, m, 0)
        self.connect(m, 0, s, 0)
        return m

    def lines(self):
        out = [self.head]
        for it in self.items:
            if isinstance(it, Patch):
                out += it.lines()
                out.append(f'#X restore {it.where[0]} {it.where[1]} pd {it.name};')
            else:
                out.append(it)
        return out + self.wires

    def save(self, path):
        with open(path, 'w', encoding='utf-8', newline='\n') as f:
            f.write('\n'.join(self.lines()) + '\n')
