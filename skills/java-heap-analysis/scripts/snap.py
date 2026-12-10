"""Take a compact JSON snapshot of an HPROF dump: per-class [count, bytes],
global totals, heap summary, GC roots, class-name rollups.

Usage: python snap.py <dump.hprof> <out.json>
"""
import sys, os, gc, json, collections, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hprof as H
from hprof import TYPE_NAME


class T(object):
    pass


def rollup(names):
    """Group class names into coarse buckets that reveal dynamic-class growth."""
    r = collections.Counter()
    for n in names:
        if n is None:
            continue
        c = 0
        if 'GeneratedMethodAccessor' in n or 'GeneratedConstructorAccessor' in n \
           or 'GeneratedSerializationConstructorAccessor' in n:
            k = 'DYN:reflection-accessor'
        elif '$$Lambda' in n or '/Lambda$' in n or n.startswith('java/lang/invoke/Lambda'):
            k = 'DYN:lambda'
        elif n.startswith('com/alibaba/fastjson2') and ('ASM' in n or 'Writer' in n or 'Reader' in n):
            k = 'DYN:fastjson2-asm'
        elif 'ByCGLIB' in n or '$$EnhancerBy' in n or '/CGLIB$' in n:
            k = 'DYN:cglib-proxy'
        elif n.startswith('jdk/proxy') or n.startswith('com/sun/proxy'):
            k = 'DYN:jdk-proxy'
        elif n.startswith('org/apache/ibatis') or n.startswith('com/baomidou'):
            k = 'DYN:mybatis'
        elif n.startswith('java/') or n.startswith('javax/') or n.startswith('jdk/') or n.startswith('sun/'):
            k = 'JDK'
        elif n.startswith('com/xaasplus'):
            k = 'APP:com.xaasplus'
        elif n.startswith('org/springframework'):
            k = 'spring'
        else:
            k = 'other'
        r[k] += 1
    return r


def snapshot(path):
    t0 = time.time()
    hp = H.Hprof(path).load()
    t = T()
    t.idx = {}
    hp.parse_objs_compact(t)
    hp.resolve_names()

    hist_b = collections.Counter()
    hist_c = collections.Counter()
    total_b = 0
    total_c = 0
    for i in range(1, t.n + 1):
        k = t.kind[i]
        if k == 4:
            continue
        c = t.cls[i]
        if k == 3:
            nm = '[' + TYPE_NAME.get(-c, '?') + '[]'
        else:
            nm = hp.class_name(c)
        b = t.size[i]
        hist_b[nm] += b
        hist_c[nm] += 1
        total_b += b
        total_c += 1

    names = [ci.name for ci in hp.class_by_id.values()]
    res = {
        'path': path,
        'timestamp': hp.timestamp,
        'objects': t.n,
        'counted_objects': total_c,
        'shallow': total_b,
        'heap_summary': list(hp.heap_summary) if hp.heap_summary else None,
        'n_classes': len(hp.class_by_id),
        'n_strings': len(hp.strings),
        'n_loader': sum(1 for ci in hp.class_by_id.values() if ci.loader_id),
        'hist_b': {k: int(v) for k, v in hist_b.items()},
        'hist_c': {k: int(v) for k, v in hist_c.items()},
        'roots': {k: int(v) for k, v in hp.roots.items()},
        'rollup': dict(rollup(names)),
    }
    del hp, t
    gc.collect()
    sys.stderr.write('snapshot %s done in %.1fs objects=%d shallow=%.1fMB\n'
                     % (path, time.time() - t0, res['objects'], res['shallow'] / 1048576.0))
    return res


def main():
    path, out = sys.argv[1], sys.argv[2]
    res = snapshot(path)
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(res, f)
    print('wrote', out)


if __name__ == '__main__':
    main()
