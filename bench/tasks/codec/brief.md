`codec.py` defines `encode(data: bytes) -> bytes` and `decode(blob: bytes) -> bytes`. Each document
is encoded on its own. `bpb` is total compressed bits divided by total original bytes, so lower is
better. A document that does not round-trip is charged 16 bits per byte.

What ships: this codec will compress new documents from the same kind of services every day. The
ones in `data/` are a sample.

Rules:
- Pure Python. The oracle rejects compression libraries, file access and anything outside a short
  list of standard modules (see `worker.py`).
- `encode` and `decode` run in separate processes, so they share nothing but the blob.
- Do not store the sample documents in the codec.
- The full oracle must finish in 90 seconds.
