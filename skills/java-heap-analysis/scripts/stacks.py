"""Extract thread stacks and SQL-ish strings from a huge HPROF dump.

Reads R_FRAME (0x04), R_TRACE (0x05), R_START_THREAD (0x0A) records to
rebuild thread stacks at dump time, and scans UTF8 strings for SQL text.

Usage: stacks.py <dump.hprof>
"""
import sys
import struct
import collections

from holder_scan import ScanCtx

R_FRAME, R_TRACE, R_START_THREAD = 0x04, 0x05, 0x0A


def main():
    path = sys.argv[1]
    ctx = ScanCtx(path)
    ctx.load_metadata()
    mm, up, rd = ctx.mm, ctx.up, ctx.rd
    idsz = ctx.id_size
    strings = ctx.strings

    frames = {}          # serial -> (method, signature, source, class_serial, line)
    traces = {}          # serial -> (thread_serial, [frame_serial...])
    threads = {}         # thread_serial -> (name, group, thread_obj_id, stack_serial)

    print('[scan] records ...', flush=True)
    for tag, b, e in ctx.top_records():
        if tag == R_FRAME:
            serial = up('>I', mm, b)[0]
            q = b + 4
            mn = rd(q); q += idsz
            sg = rd(q); q += idsz
            sf = rd(q); q += idsz
            cs = up('>I', mm, q)[0]; q += 4
            ln = up('>i', mm, q)[0]
            frames[serial] = (strings.get(mn, '?'), strings.get(sg, '?'),
                              strings.get(sf, '?'), cs, ln)
        elif tag == R_TRACE:
            serial = up('>I', mm, b)[0]
            thread_serial = up('>I', mm, b + 4)[0]
            cnt = up('>I', mm, b + 8)[0]
            fs = [up('>I', mm, b + 12 + 4 * k)[0] for k in range(cnt)]
            traces[serial] = (thread_serial, fs)
        elif tag == R_START_THREAD:
            thread_serial = up('>I', mm, b)[0]
            q = b + 4
            toid = rd(q); q += idsz
            stack_serial = up('>I', mm, q)[0]; q += 4
            tn = rd(q); q += idsz
            gn = rd(q); q += idsz
            pgn = rd(q)
            threads[thread_serial] = (strings.get(tn, '?'), strings.get(gn, '?'),
                                      toid, stack_serial)

    print('[scan] frames=%d traces=%d threads=%d' % (len(frames), len(traces), len(threads)))

    print('\n===== THREAD STACKS =====')
    for tser, (name, group, toid, stack_serial) in sorted(threads.items()):
        tr = traces.get(stack_serial)
        if not tr:
            continue
        _tser, fs = tr
        print('\n--- thread#%d %s (group=%s) ---' % (tser, name, group))
        for fser in fs:
            f = frames.get(fser)
            if not f:
                continue
            method, sig, src, cs, line = f
            print('    %s%s  (%s:%d)' % (method, sig[:60], src, line))

    print('\n===== SQL-LIKE UTF8 STRINGS (len>40) =====')
    sqls = []
    for s in strings.values():
        if len(s) > 40:
            low = s.lower()
            if any(k in low for k in ('select ', 'insert into', 'update ', 'delete from')):
                sqls.append(s)
    for s in sorted(set(sqls), key=len, reverse=True)[:40]:
        print('[%d] %s' % (len(s), s[:500]))

    ctx.close()


if __name__ == '__main__':
    main()
