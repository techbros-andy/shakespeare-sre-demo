#!/usr/bin/env python3
"""Live nines-table calculation for Ch 3 (terminal, on camera).

Prints the availability table from the formula — no hard-coded answers.
99.9% -> 8.76 h/year, 99.99% -> 52.6 min/year, 99.999% -> 5.26 min/year.
Also the food-delivery example: 99.9% of a 30-day month = 43.2 min.
Stdlib only.
"""
import sys


def allowed_downtime(availability_pct, period_hours=24 * 365):
    frac = 1 - availability_pct / 100.0
    hours = frac * period_hours
    if hours >= 1:
        return f"{hours:.2f} hours"
    minutes = hours * 60
    if minutes >= 1:
        return f"{minutes:.2f} minutes"
    return f"{minutes * 60:.1f} seconds"


def main():
    print("Availability -> allowed downtime per year (365 days)")
    print("-" * 55)
    for nines in (99.0, 99.9, 99.99, 99.999):
        print(f"  {nines:>7}%  ->  {allowed_downtime(nines)}")
    print()
    print("Food-delivery example: 99.9% of a 30-day month")
    print(f"  0.1% of 30 days = {0.001 * 30 * 24 * 60:.1f} minutes")
    print()
    print("Request example: 2.5M requests/day at 99.99%")
    print(f"  allowed errors/day = {2_500_000 * 0.0001:.0f}")


if __name__ == "__main__":
    main()
