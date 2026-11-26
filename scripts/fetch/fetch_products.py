#!/usr/bin/env python3
"""
Products: HRC, rebar, billets, slabs and pig iron spot prices.

No free source is configured. The usual sources (Platts, Argus, Fastmarkets,
Mysteel) are paid, and their terms usually forbid scraping or redistribution.
Until a licensed feed or a free source is chosen, this script leaves
data/raw/products/products_daily.csv unchanged.

To add a source: write a fetch function that returns (date, series, value)
dicts, then call append_rows(PRODUCT_FILE, SERIES_COLUMNS, SERIES_KEY, rows,
now_utc()) from common.py, and add the source to SOURCE_NOTES there.
"""
import sys

from common import write_manifest


def main():
    print("No free product source configured; products_daily.csv left unchanged.")
    write_manifest()
    return 0


if __name__ == "__main__":
    sys.exit(main())
