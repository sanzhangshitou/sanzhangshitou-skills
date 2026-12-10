"""Extract SQL statements and Mapper method ids from java.lang.String objects.

Decodes String.value (JDK9+ compact strings: coder 0=LATIN1, 1=UTF16BE)
and filters for SQL text / MyBatis mapper ids.

Usage: sqlfind.py <dump.hprof> [min_len]
"""
import sys
import collections
import time

from holder_scan import ScanCtx, R_HEAP_DUMP, R_HEAP_DUMP_SEGMENT, S_INSTANCE, S_OBJ_ARRAY, S_PRIM_ARRAY, S_CLASS, TYPE_SIZE


def extract_strings(path, min_len=60):
    """Decode all String.value byte[] into text; return unique strings."""
    t0 = time.time()

    ctx = ScanCtx(path)
    ctx.load_metadata()
    layout = None
    mm, up, rd = ctx.mm, ctx.up, ctx.rd
    idsz = ctx.id_size

    # pass 1: collect String objects with their value byte[] oid and coder
    print('[pass 1] scanning String objects ...', flush=True)
    strings_meta = []                   # (value_oid, coder)
    # first pass builds class field layouts (class dumps live inside heap records)
    for tag, b, e in ctx.top_records():
        if tag not in (R_HEAP_DUMP, R_HEAP_DUMP_SEGMENT):
            continue
        q = b
        while q < e:
            st = mm[q]; q += 1
            if st == S_CLASS:
                q = ctx.class_dump(q, e)
            elif st == S_INSTANCE:
                q += idsz + 4 + idsz
                nb = up('>I', mm, q)[0]; q += 4 + nb
            elif st == S_OBJ_ARRAY:
                q += idsz + 4
                num = up('>I', mm, q)[0]; q += 4 + idsz + num * idsz
            elif st == S_PRIM_ARRAY:
                q += idsz + 4
                num = up('>I', mm, q)[0]; q += 4
                et = mm[q]; q += 1 + num * TYPE_SIZE.get(et, 1)
            else:
                if st in (0xFF,0x05,0x07,0x89,0x8A,0x8B,0x8C,0x8D,0xC3): q += idsz
                elif st == 0x01: q += 2*idsz
                elif st in (0x02,0x03,0x08,0x8E): q += idsz+8
                elif st in (0x04,0x06): q += idsz+4
                else: break
    layout = ctx.build_layout()
    str_cid = None
    for cid, nm in ctx.load_class.items():
        if ctx.strings.get(nm) == 'java/lang/String':
            str_cid = cid
            break
    v_field = None
    coder_field = None
    for (off, nid) in layout.get(str_cid, ()):
        nm = ctx.strings.get(nid)
        if nm == 'value': v_field = off
        if nm == 'coder': coder_field = off
    print('[meta] String cid=%s value@%s coder@%s (%.1fs)'
          % (str_cid, v_field, coder_field, time.time()-t0), flush=True)

    # pass 2: collect byte[] oids we care about + String refs
    print('[pass 2] collecting ...', flush=True)
    byteoffs = {}                       # oid -> (voff, num)
    for tag, b, e in ctx.top_records():
        if tag not in (R_HEAP_DUMP, R_HEAP_DUMP_SEGMENT):
            continue
        q = b
        while q < e:
            st = mm[q]; q += 1
            if st == S_INSTANCE:
                cid = rd(q + idsz + 4)
                q += idsz + 4 + idsz
                nb = up('>I', mm, q)[0]; q += 4
                if cid == str_cid and v_field is not None and v_field + 8 <= nb:
                    v = rd(q + v_field)
                    coder = 0
                    if coder_field is not None and coder_field < nb:
                        coder = mm[q + coder_field]
                    if v:
                        strings_meta.append((v, coder))
                q += nb
            elif st == S_OBJ_ARRAY:
                q += idsz + 4
                num = up('>I', mm, q)[0]; q += 4 + idsz + num * idsz
            elif st == S_PRIM_ARRAY:
                oid = rd(q)
                q += idsz + 4
                num = up('>I', mm, q)[0]; q += 4
                et = mm[q]; q += 1
                es = TYPE_SIZE.get(et, 1)
                if et == 8 and num >= min_len:
                    byteoffs[oid] = (q, num)
                q += num * es
            elif st == S_CLASS:
                q = ctx.class_dump(q, e)
            else:
                if st in (0xFF,0x05,0x07,0x89,0x8A,0x8B,0x8C,0x8D,0xC3): q += idsz
                elif st == 0x01: q += 2*idsz
                elif st in (0x02,0x03,0x08,0x8E): q += idsz+8
                elif st in (0x04,0x06): q += idsz+4
                else: break
    print('[pass 2] strings=%d byte[]>=%d=%d (%.1fs)'
          % (len(strings_meta), min_len, len(byteoffs), time.time()-t0), flush=True)

    # decode
    decoded = []
    seen = set()
    for v, coder in strings_meta:
        info = byteoffs.get(v)
        if not info:
            continue
        vo, num = info
        raw = mm[vo:vo + num]
        try:
            s = raw.decode('latin-1') if coder == 0 else raw.decode('utf-16-be')
        except Exception:
            continue
        if len(s) < min_len or s in seen:
            continue
        seen.add(s)
        decoded.append(s)

    print('[decode] %d unique strings (%.1fs)' % (len(decoded), time.time() - t0), flush=True)
    ctx.close()
    return decoded


def main():
    path = sys.argv[1]
    min_len = int(sys.argv[2]) if len(sys.argv) > 2 else 60
    decoded = extract_strings(path, min_len)

    sqls = []
    mapper_ids = []
    for s in decoded:
        low = s.lower()
        if any(k in low for k in ('select ', 'from ', 'insert into', 'update ', 'delete from')):
            sqls.append(s)
        if 'mapper' in low and ('.select' in low or '.insert' in low or '.update' in low or '.delete' in low or '.find' in low or '.get' in low or '.list' in low or '.query' in low):
            mapper_ids.append(s)

    print('\n===== SQL STATEMENTS IN STRINGS (top 40 by len) =====')
    for s in sorted(set(sqls), key=len, reverse=True)[:40]:
        print('[%d] %s' % (len(s), s[:1400].replace('\n', ' ')))

    print('\n===== MAPPER METHOD IDS IN STRINGS =====')
    for s in sorted(set(mapper_ids))[:200]:
        print('  %s' % s[:200])

    print('\n[done]')


if __name__ == '__main__':
    main()
