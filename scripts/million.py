#!/usr/bin/env python3
"""Live calculator for Ch 3 (terminal, on camera): the book's
cost/benefit example.

A service earning $1,000,000, improved from 99.9% to 99.99%
availability, is worth $1,000,000 x 0.0009 = $900. If making it more
reliable costs less than $900 it is worth doing; if it costs more, the
money is better spent elsewhere. Computed, not hard-coded.
"""
EARNINGS = 1_000_000
GAIN = round(99.99 - 99.9, 2)      # 0.09 percentage points
GAIN_FRAC = round(GAIN / 100.0, 4)  # 0.0009


def main():
    print("Cost of reliability: 99.9% -> 99.99%")
    print("-" * 55)
    print(f"  service earns ${EARNINGS:,}")
    print(f"  availability gain: {GAIN:g}% = {GAIN_FRAC:g} of revenue")
    worth = EARNINGS * GAIN_FRAC
    print(f"  ${EARNINGS:,} x {GAIN_FRAC} = ${worth:,.0f}")
    print(f"  Improving reliability is worth ${worth:,.0f}.")
    print(f"  If it costs less than ${worth:,.0f}, do it.")
    print(f"  If it costs more, spend the money elsewhere.")


if __name__ == "__main__":
    main()
