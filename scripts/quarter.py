#!/usr/bin/env python3
"""Live calculator for Ch 3 (terminal, on camera): the 99.999% quarterly
example from the book.

A target of 99.999% of queries per quarter means the quarterly error
budget is a failure rate of 0.001%. A problem that fails 0.0002% of the
quarter's queries spends 0.0002 / 0.001 = 20% of that budget.
Computed from the numbers, not hard-coded.
"""
BUDGET_PCT_PER_QUARTER = round(100.0 - 99.999, 4)  # 0.001%
PROBLEM_FAILURE_PCT = 0.0002


def main():
    print("Quarterly error budget, 99.999% target")
    print("-" * 55)
    print(f"  target: 99.999% of queries succeed per quarter")
    print(f"  budget: 100% - 99.999% = {BUDGET_PCT_PER_QUARTER:g}% "
          f"may fail")
    print(f"  this problem failed {PROBLEM_FAILURE_PCT}% of the "
          f"quarter's queries")
    share = PROBLEM_FAILURE_PCT / BUDGET_PCT_PER_QUARTER * 100
    print(f"  {PROBLEM_FAILURE_PCT:g} / {BUDGET_PCT_PER_QUARTER:g} = "
          f"{share:.0f}% of the quarterly error budget spent")
    print("  Twenty percent, from one problem.")


if __name__ == "__main__":
    main()
