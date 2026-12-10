"""Print full SQL strings containing given keywords from a huge HPROF dump.

Usage: sqlfull.py <dump.hprof> <keyword1> [keyword2 ...]
"""
import sys
from sqlfind import extract_strings


def main():
    path = sys.argv[1]
    kws = sys.argv[2:] or ['sales_customer_quotation_item']
    sqls = extract_strings(path, min_len=60)
    print('===== FULL SQL STRINGS CONTAINING %s =====' % kws)
    seen = set()
    for s in sorted(sqls, key=len, reverse=True):
        low = s.lower()
        if any(k.lower() in low for k in kws):
            if s in seen:
                continue
            seen.add(s)
            print('\n----- len=%d -----' % len(s))
            print(s)


if __name__ == '__main__':
    main()
