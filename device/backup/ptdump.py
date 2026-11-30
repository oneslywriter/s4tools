# prints the MBR and every EBR of /dev/mmcblk0 as "LBA hex" lines (the whole partition table, restorable with dd)
import struct, binascii
f = open('/dev/mmcblk0', 'rb')
def sec(n):
    f.seek(n * 512); return f.read(512)
def entries(s):
    return [struct.unpack('<B3sB3sII', s[446 + 16 * i:462 + 16 * i]) for i in range(4)]
m = sec(0); print(0, binascii.hexlify(m).decode())
ext = [e for e in entries(m) if e[2] in (5, 0xf, 0x85)]
if ext:
    base = ext[0][4]; cur = base
    while True:
        s = sec(cur); print(cur, binascii.hexlify(s).decode())
        nxt = [e for e in entries(s)[1:2] if e[2] in (5, 0xf, 0x85) and e[4]]
        if not nxt: break
        cur = base + nxt[0][4]
