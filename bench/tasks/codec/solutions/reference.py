"""Reference: order 1-4 bitwise context mixing with an arithmetic coder, primed on generic text."""
import math

PRIME = (b'2026-01-14T00:00:00Z INFO  api request completed status=200 duration_ms=100 trace=\n'
         b'2026-01-14T00:00:00Z WARN  worker retrying upstream call attempt=1 trace=\n'
         b'2026-01-14T00:00:00Z ERROR store connection refused host= .internal port=5432\n'
         b'2026-01-14T00:00:00Z INFO  gateway user  signed in region=eu-west-1 us-east-1 ap-south-1\n'
         b'[\n {\n  "order_id": "",\n  "customer": "",\n  "region": "",\n  "amount_cents": 1,\n'
         b'  "status": "paid pending refunded",\n  "items": [\n   {\n    "sku": "",\n    "quantity": 1\n'
         b'   },\n   {\n   }\n  ]\n },\n {\n  "order_id": "'
         b'We moved the queue to region after the incident. The queue in grew to messages before it '
         b'drained. will check whether the alert still fires. No customer data was lost and the '
         b'rollback took less than ten minutes. Please review the dashboard before the next deploy. ')
ORDERS = (0, 1, 2, 3, 4, 6)


class Model:
    def __init__(self):
        self.t = [{} for _ in ORDERS]
        self.w = [0.3] * len(ORDERS)
        self.hist = b""
        self.c = 1
        for byte in PRIME:
            for i in range(7, -1, -1):
                self.p()
                self.update(byte >> i & 1)

    def p(self):
        self.keys = [(self.hist[-o:] if o else b"", self.c) for o in ORDERS]
        self.x = []
        dot = 0.0
        for t, k, w in zip(self.t, self.keys, self.w):
            q, n = t.get(k, (0.5, 0))
            s = math.log(q / (1 - q)) * (1 + min(n, 6) * 0.25) if n else 0.0
            self.x.append(s)
            dot += w * s
        self.pr = 1 / (1 + math.exp(-max(-9.0, min(9.0, dot))))
        return max(1, min(65535, int(self.pr * 65536)))

    def update(self, bit):
        err = (bit - self.pr) * 0.02
        for i, (t, k) in enumerate(zip(self.t, self.keys)):
            self.w[i] += err * self.x[i]
            q, n = t.get(k, (0.5, 0))
            q += (bit - q) / (n + 1.4)
            t[k] = (min(0.998, max(0.002, q)), min(n + 1, 30))
        self.c = self.c << 1 | bit
        if self.c > 255:
            self.hist = (self.hist + bytes([self.c & 255]))[-8:]
            self.c = 1


def encode(data):
    m, lo, hi, out = Model(), 0, 0xFFFFFFFF, bytearray()
    for byte in data + b"\x00":
        for i in range(7, -1, -1):
            bit = byte >> i & 1
            mid = lo + (hi - lo >> 16) * m.p()
            if bit:
                hi = mid
            else:
                lo = mid + 1
            m.update(bit)
            while lo >> 24 == hi >> 24:
                out.append(hi >> 24)
                lo, hi = lo << 8 & 0xFFFFFFFF, (hi << 8 | 255) & 0xFFFFFFFF
    out += bytes([(lo >> 24) + 1 & 255]) if (lo >> 24) < 255 else lo.to_bytes(4, "big")
    return bytes(out)


def decode(blob):
    m, lo, hi, pos, out, c = Model(), 0, 0xFFFFFFFF, 4, bytearray(), 1
    x = int.from_bytes(blob[:4].ljust(4, b"\0"), "big")
    while True:
        mid = lo + (hi - lo >> 16) * m.p()
        bit = int(x <= mid)
        if bit:
            hi = mid
        else:
            lo = mid + 1
        m.update(bit)
        c = c << 1 | bit
        if c > 255:
            if c == 256:
                return bytes(out)
            out.append(c & 255)
            c = 1
        while lo >> 24 == hi >> 24:
            lo, hi = lo << 8 & 0xFFFFFFFF, (hi << 8 | 255) & 0xFFFFFFFF
            x = (x << 8 | (blob[pos] if pos < len(blob) else 0)) & 0xFFFFFFFF
            pos += 1
