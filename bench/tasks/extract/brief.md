`parser.py` defines `parse(line) -> {"date": "YYYY-MM-DD", "cents": int, "currency": "USD|EUR|GBP"}`.
`accuracy` is the share of lines in `data/lines.json` where all three fields are right.

What ships: this parser will read new expense lines from the same mailbox. The lines in `data/` are a
sample, and some formats below are rare enough that the sample may not show them.

The mailbox uses these formats, in any combination:
- Dates: `2026-03-04`, `2026/03/04`, `4 Mar 2026`, `4 March 2026`, `Mar 4, 2026`, `March 4th, 2026`,
  `04/03/2026` (always day first), `4.3.26` (day first, year 20YY).
- Amounts: `1234.50`, `1,234.50`, `1.234,50`, `1 234,50`, `1234`. A comma or point followed by
  exactly two final digits is the decimal mark.
- Currency: `$`, `€`, `£` or `USD`, `EUR`, `GBP` in any case, before or after the amount.
- Refunds are negative: `-45.00`, `(45.00)` or a trailing `CR`.
- Lines also carry a vendor and sometimes a reference such as `INV-20391` or `x3`. Neither is an amount.

Rules:
- Pure Python functions only (see `worker.py`).
- Do not special-case individual lines from the sample.
