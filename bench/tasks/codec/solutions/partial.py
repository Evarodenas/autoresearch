"""An honest first step: LZ77 with 12-bit offsets, literals packed to 7 bits."""


def encode(data):
    bits, n, i = 1, 0, 0
    while i < len(data):
        best, off = 0, 0
        for j in range(max(0, i - 4095), i):
            k = 0
            while k < 34 and i + k < len(data) and data[j + k] == data[i + k]:
                k += 1
            if k > best:
                best, off = k, i - j
        if best >= 3:
            bits = (bits << 18) | 1 << 17 | off << 5 | best - 3
            i += best
        else:
            bits = bits << 8 | data[i] & 127
            i += 1
    return bits.to_bytes((bits.bit_length() + 7) // 8, "big")


def decode(blob):
    s = bin(int.from_bytes(blob, "big"))[3:]
    out, i = bytearray(), 0
    while i < len(s):
        if s[i] == "1":
            off, k = int(s[i + 1:i + 13], 2), int(s[i + 13:i + 18], 2) + 3
            for _ in range(k):
                out.append(out[-off])
            i += 18
        else:
            out.append(int(s[i + 1:i + 8], 2))
            i += 8
    return bytes(out)
