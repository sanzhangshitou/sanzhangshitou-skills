"""Minimal but complete HPROF (JAVA PROFILE 1.0.2) binary heap-dump parser.

Only depends on the Python standard library.
"""
import struct
import collections

# ---- primitive type sizes (hprof basic type ids) ----
TYPE_SIZE = {2: 8, 4: 1, 5: 2, 6: 4, 7: 8, 8: 1, 9: 2, 10: 4, 11: 8}
TYPE_NAME = {2: 'object', 4: 'boolean', 5: 'char', 6: 'float', 7: 'double',
             8: 'byte', 9: 'short', 10: 'int', 11: 'long'}

# ---- top level record tags ----
R_UTF8 = 0x01
R_LOAD_CLASS = 0x02
R_UNLOAD_CLASS = 0x03
R_FRAME = 0x04
R_TRACE = 0x05
R_ALLOC_SITES = 0x06
R_HEAP_SUMMARY = 0x07
R_START_THREAD = 0x0A
R_END_THREAD = 0x0B
R_HEAP_DUMP = 0x0C
R_CPU_SAMPLES = 0x0D
R_CONTROL_SETTINGS = 0x0E
R_HEAP_DUMP_SEGMENT = 0x1C
R_HEAP_DUMP_END = 0x2C

# ---- heap dump sub tags ----
S_ROOT_UNKNOWN = 0xFF
S_ROOT_JNI_GLOBAL = 0x01
S_ROOT_JNI_LOCAL = 0x02
S_ROOT_JAVA_FRAME = 0x03
S_ROOT_NATIVE_STACK = 0x04
S_ROOT_STICKY_CLASS = 0x05
S_ROOT_THREAD_BLOCK = 0x06
S_ROOT_MONITOR_USED = 0x07
S_ROOT_THREAD_OBJECT = 0x08
S_CLASS_DUMP = 0x20
S_INSTANCE_DUMP = 0x21
S_OBJECT_ARRAY_DUMP = 0x22
S_PRIMITIVE_ARRAY_DUMP = 0x23
S_ROOT_INTERNED_STRING = 0x89
S_ROOT_FINALIZING = 0x8A
S_ROOT_DEBUGGER = 0x8B
S_ROOT_REFERENCE_CLEANUP = 0x8C
S_ROOT_VM_INTERNAL = 0x8D
S_ROOT_JNI_MONITOR = 0x8E
S_ROOT_UNREACHABLE = 0xC3

ROOT_TAG_NAMES = {
    S_ROOT_UNKNOWN: 'ROOT_UNKNOWN',
    S_ROOT_JNI_GLOBAL: 'ROOT_JNI_GLOBAL',
    S_ROOT_JNI_LOCAL: 'ROOT_JNI_LOCAL',
    S_ROOT_JAVA_FRAME: 'ROOT_JAVA_FRAME',
    S_ROOT_NATIVE_STACK: 'ROOT_NATIVE_STACK',
    S_ROOT_STICKY_CLASS: 'ROOT_STICKY_CLASS',
    S_ROOT_THREAD_BLOCK: 'ROOT_THREAD_BLOCK',
    S_ROOT_MONITOR_USED: 'ROOT_MONITOR_USED',
    S_ROOT_THREAD_OBJECT: 'ROOT_THREAD_OBJECT',
    S_ROOT_INTERNED_STRING: 'ROOT_INTERNED_STRING',
    S_ROOT_FINALIZING: 'ROOT_FINALIZING',
    S_ROOT_DEBUGGER: 'ROOT_DEBUGGER',
    S_ROOT_REFERENCE_CLEANUP: 'ROOT_REFERENCE_CLEANUP',
    S_ROOT_VM_INTERNAL: 'ROOT_VM_INTERNAL',
    S_ROOT_JNI_MONITOR: 'ROOT_JNI_MONITOR',
    S_ROOT_UNREACHABLE: 'ROOT_UNREACHABLE',
}


class ClassInfo(object):
    __slots__ = ('obj_id', 'name', 'super_id', 'loader_id', 'instance_size',
                 'inst_fields', 'stat_fields')

    def __init__(self, obj_id):
        self.obj_id = obj_id
        self.name = None
        self.super_id = 0
        self.loader_id = 0
        self.instance_size = 0
        self.inst_fields = []   # list of (name_string_id, type_id)
        self.stat_fields = []   # list of (name_string_id, type_id, value)


class Hprof(object):
    """Two-phase-capable parser.

    stage 1 (build_index): reads class metadata, utf8 strings, roots and the
    object table (id -> (class_id, shallow_size)).
    stage 2 (heap_* iterator helpers) can then be used to walk values.
    """

    def __init__(self, path):
        self.path = path
        self.data = None
        self.id_size = 8
        self.version = None
        self.timestamp = None
        self.strings = {}          # string id -> str
        self.class_by_id = {}      # class obj id -> ClassInfo
        self.load_class = {}       # class obj id -> name string id
        self.roots = collections.Counter()
        self.root_ids = collections.defaultdict(set)   # tag -> {obj ids}
        self.obj_class = {}        # obj id -> class obj id
        self.obj_size = {}         # obj id -> shallow size (bytes)
        self.obj_kind = {}         # obj id -> kind char: 'i','o','p'
        self.record_counts = collections.Counter()
        self.heap_summary = None
        self.parse_errors = 0
        self.record_objs = True

    # ------------------------------------------------------------------
    def load_header_from_df(self):
        d = self.data
        if bytes(d[:12]) != b'JAVA PROFILE':
            raise ValueError('not a hprof file')
        z = d.find(b'\x00', 0, 64)
        self.version = d[:z].decode('ascii', 'replace')
        p = z + 1
        self.id_size = struct.unpack_from('>I', d, p)[0]
        p += 4
        self.timestamp = struct.unpack_from('>Q', d, p)[0]
        p += 8
        self.body_start = p
        return self

    # ------------------------------------------------------------------
    def load(self):
        with open(self.path, 'rb') as f:
            self.data = f.read()
        return self.load_header_from_df()

    # ------------------------------------------------------------------
    def parse(self, want_objects=True):
        d = self.data
        id_size = self.id_size
        n = len(d)
        p = self.body_start
        up = struct.unpack_from
        # local bindings
        strings = self.strings
        load_class = self.load_class
        class_by_id = self.class_by_id
        obj_class = self.obj_class
        obj_size = self.obj_size
        obj_kind = self.obj_kind
        roots = self.roots
        root_ids = self.root_ids
        rc = self.record_counts

        while p < n:
            tag = d[p]
            rc[tag] += 1
            # time(u4) + length(u4)
            length = up('>I', d, p + 5)[0]
            b = p + 9          # body start
            e = b + length     # body end
            p = e

            if tag == R_UTF8:
                sid = int.from_bytes(d[b:b + id_size], 'big', signed=False)
                strings[sid] = d[b + id_size:e].decode('utf-8', 'replace')

            elif tag == R_LOAD_CLASS:
                cid = int.from_bytes(d[b + 4:b + 4 + id_size], 'big', signed=False)
                nid = int.from_bytes(d[b + 8 + id_size:b + 8 + 2 * id_size], 'big', signed=False)
                load_class[cid] = nid

            elif tag == R_HEAP_SUMMARY:
                self.heap_summary = up('>II', d, b)

            elif tag in (R_HEAP_DUMP, R_HEAP_DUMP_SEGMENT):
                p_sub = b
                while p_sub < e:
                    p_sub = self._sub_record(d, p_sub, e, want_objects)

            elif tag == R_HEAP_DUMP_END:
                pass

        # resolve class names
        for cid, nid in load_class.items():
            ci = class_by_id.get(cid)
            if ci is not None:
                ci.name = strings.get(nid)
        self.roots = collections.Counter({k: len(v) for k, v in self.root_ids.items()})
        return self

    # ------------------------------------------------------------------
    def resolve_names(self):
        """(Re)attach class names and normalise GC-root counts.

        Class dumps are re-parsed on every traversal (field layouts must be
        identical each time), so call this after the last traversal.
        """
        strings = self.strings
        for cid, nid in self.load_class.items():
            ci = self.class_by_id.get(cid)
            if ci is not None and not ci.name:
                ci.name = strings.get(nid)
        self.roots = collections.Counter({k: len(v) for k, v in self.root_ids.items()})
        return self

    # ------------------------------------------------------------------
    def _sub_record(self, d, p, end, want_objects):
        id_size = self.id_size
        tag = d[p]
        p += 1

        if tag in (S_ROOT_UNKNOWN, S_ROOT_STICKY_CLASS, S_ROOT_MONITOR_USED,
                   S_ROOT_INTERNED_STRING, S_ROOT_FINALIZING, S_ROOT_DEBUGGER,
                   S_ROOT_REFERENCE_CLEANUP, S_ROOT_VM_INTERNAL,
                   S_ROOT_UNREACHABLE):
            oid = int.from_bytes(d[p:p + id_size], 'big', signed=False)
            name = ROOT_TAG_NAMES.get(tag, 'ROOT_%02x' % tag)
            self.roots[name] += 1
            self.root_ids[name].add(oid)
            return p + id_size

        if tag == S_ROOT_JNI_GLOBAL:
            oid = int.from_bytes(d[p:p + id_size], 'big', signed=False)
            self.roots['ROOT_JNI_GLOBAL'] += 1
            self.root_ids['ROOT_JNI_GLOBAL'].add(oid)
            return p + 2 * id_size

        if tag in (S_ROOT_JNI_LOCAL, S_ROOT_JAVA_FRAME):
            oid = int.from_bytes(d[p:p + id_size], 'big', signed=False)
            name = ROOT_TAG_NAMES[tag]
            self.roots[name] += 1
            self.root_ids[name].add(oid)
            return p + id_size + 8

        if tag in (S_ROOT_NATIVE_STACK, S_ROOT_THREAD_BLOCK):
            oid = int.from_bytes(d[p:p + id_size], 'big', signed=False)
            name = ROOT_TAG_NAMES[tag]
            self.roots[name] += 1
            self.root_ids[name].add(oid)
            return p + id_size + 4

        if tag == S_ROOT_THREAD_OBJECT:
            oid = int.from_bytes(d[p:p + id_size], 'big', signed=False)
            self.roots['ROOT_THREAD_OBJECT'] += 1
            self.root_ids['ROOT_THREAD_OBJECT'].add(oid)
            return p + id_size + 8

        if tag == S_ROOT_JNI_MONITOR:
            return p + id_size + 8

        if tag == S_CLASS_DUMP:
            return self._class_dump(d, p, id_size)

        if tag == S_INSTANCE_DUMP:
            oid = int.from_bytes(d[p:p + id_size], 'big', signed=False)
            q = p + id_size + 4
            cid = int.from_bytes(d[q:q + id_size], 'big', signed=False)
            q += id_size
            nbytes = struct.unpack_from('>I', d, q)[0]
            q += 4
            if want_objects:
                self.obj_class[oid] = cid
                self.obj_size[oid] = nbytes
                self.obj_kind[oid] = 'i'
            return q + nbytes

        if tag == S_OBJECT_ARRAY_DUMP:
            oid = int.from_bytes(d[p:p + id_size], 'big', signed=False)
            q = p + id_size + 4                     # skip stack trace serial
            num = struct.unpack_from('>I', d, q)[0]
            q += 4
            cid = int.from_bytes(d[q:q + id_size], 'big', signed=False)
            q += id_size
            if want_objects:
                self.obj_class[oid] = cid
                self.obj_size[oid] = 4 + 4 + id_size + num * id_size  # header incl len
                self.obj_kind[oid] = 'o'
            return q + num * id_size

        if tag == S_PRIMITIVE_ARRAY_DUMP:
            oid = int.from_bytes(d[p:p + id_size], 'big', signed=False)
            q = p + id_size + 4                     # skip stack trace serial
            num = struct.unpack_from('>I', d, q)[0]
            q += 4
            etype = d[q]
            q += 1
            esize = TYPE_SIZE.get(etype, 1)
            if want_objects:
                self.obj_class[oid] = -etype           # negative marks primitive array type
                self.obj_size[oid] = 4 + 4 + 1 + num * esize
                self.obj_kind[oid] = 'p'
            return q + num * esize

        raise ValueError('unknown heap sub tag 0x%02x at %d' % (tag, p - 1))

    # ------------------------------------------------------------------
    def _class_dump(self, d, p, id_size):
        # layout:
        #   id class obj id | u4 stack trace serial
        #   id super | id classloader | id signers | id protection domain
        #   id reserved1 | id reserved2 | u4 instance size | u2 cp count ...
        cid = int.from_bytes(d[p:p + id_size], 'big', signed=False)
        q = p + id_size + 4
        super_id = int.from_bytes(d[q:q + id_size], 'big', signed=False)
        q += id_size
        loader_id = int.from_bytes(d[q:q + id_size], 'big', signed=False)
        q += id_size
        q += 4 * id_size                  # signers, protection domain, reserved1, reserved2
        return self._class_dump_tail(d, q, cid, super_id, loader_id, id_size)

    def _class_dump_tail(self, d, q, cid, super_id, loader_id, id_size):
        instance_size = struct.unpack_from('>I', d, q)[0]
        q += 4
        cp_count = struct.unpack_from('>H', d, q)[0]
        q += 2
        for _ in range(cp_count):
            q += 2                       # index
            t = d[q]
            q += 1
            q += TYPE_SIZE.get(t, id_size if t == 2 else 4)
        sf_count = struct.unpack_from('>H', d, q)[0]
        q += 2
        ci = self.class_by_id.get(cid)
        if ci is None:
            ci = ClassInfo(cid)
            self.class_by_id[cid] = ci
        ci.super_id = super_id
        ci.loader_id = loader_id
        ci.instance_size = instance_size
        ci.inst_fields = []
        ci.stat_fields = []
        for _ in range(sf_count):
            nid = int.from_bytes(d[q:q + id_size], 'big', signed=False)
            q += id_size
            t = d[q]
            q += 1
            sz = TYPE_SIZE.get(t, id_size)
            if t == 2:
                val = int.from_bytes(d[q:q + id_size], 'big', signed=False)
            else:
                val = int.from_bytes(d[q:q + sz], 'big', signed=False)
            q += sz
            ci.stat_fields.append((nid, t, val))
        if_count = struct.unpack_from('>H', d, q)[0]
        q += 2
        for _ in range(if_count):
            nid = int.from_bytes(d[q:q + id_size], 'big', signed=False)
            q += id_size
            t = d[q]
            q += 1
            ci.inst_fields.append((nid, t))
        self.class_by_id[cid] = ci
        if self.record_objs and cid not in self.obj_class:
            self.obj_class[cid] = cid
            self.obj_size[cid] = instance_size
            self.obj_kind[cid] = 'c'
        return q

    # ------------------------------------------------------------------
    # compact indexing for the graph phase (arrays instead of dicts)
    # ------------------------------------------------------------------
    def parse_objs_compact(self, g):
        from array import array
        d = self.data
        id_size = self.id_size
        n = len(d)
        p = self.body_start
        up = struct.unpack_from
        strings = self.strings
        load_class = self.load_class
        class_by_id = self.class_by_id
        roots = self.roots
        root_ids = self.root_ids
        rc = self.record_counts
        self.record_objs = False

        idx = g.idx
        cls = array('q', bytes(8))
        size = array('i', bytes(4))
        kind = array('b', bytes(1))
        nid = array('q', bytes(8))
        voff = array('q', bytes(8))
        aux = array('i', bytes(4))
        ap = cls.append

        def add(oid, c, sz, k, vo=0, ax=0):
            v = len(cls)
            idx[oid] = v
            ap(c); size.append(sz); kind.append(k)
            nid.append(oid); voff.append(vo); aux.append(ax)

        while p < n:
            tag = d[p]
            rc[tag] += 1
            length = up('>I', d, p + 5)[0]
            b = p + 9
            e = b + length
            p = e

            if tag == R_UTF8:
                sid = int.from_bytes(d[b:b + id_size], 'big')
                strings[sid] = d[b + id_size:e].decode('utf-8', 'replace')
            elif tag == R_LOAD_CLASS:
                cid = int.from_bytes(d[b + 4:b + 4 + id_size], 'big')
                nid2 = int.from_bytes(d[b + 8 + id_size:b + 8 + 2 * id_size], 'big')
                load_class[cid] = nid2
            elif tag == R_HEAP_SUMMARY:
                self.heap_summary = up('>II', d, b)
            elif tag in (R_HEAP_DUMP, R_HEAP_DUMP_SEGMENT):
                q = b
                while q < e:
                    st = d[q]
                    q += 1
                    if st == S_INSTANCE_DUMP:
                        oid = int.from_bytes(d[q:q + id_size], 'big')
                        q += id_size + 4
                        cid = int.from_bytes(d[q:q + id_size], 'big')
                        q += id_size
                        nb = up('>I', d, q)[0]
                        q += 4
                        add(oid, cid, nb, 1, q, nb)
                        q += nb
                    elif st == S_OBJECT_ARRAY_DUMP:
                        oid = int.from_bytes(d[q:q + id_size], 'big')
                        q += id_size + 4
                        num = up('>I', d, q)[0]
                        q += 4
                        cid = int.from_bytes(d[q:q + id_size], 'big')
                        q += id_size
                        add(oid, cid, 4 + 4 + id_size + num * id_size, 2, q, num)
                        q += num * id_size
                    elif st == S_PRIMITIVE_ARRAY_DUMP:
                        oid = int.from_bytes(d[q:q + id_size], 'big')
                        q += id_size + 4
                        num = up('>I', d, q)[0]
                        q += 4
                        et = d[q]
                        q += 1
                        es = TYPE_SIZE.get(et, 1)
                        add(oid, -et, 4 + 4 + 1 + num * es, 3, q, num)
                        q += num * es
                    elif st == S_CLASS_DUMP:
                        cid = int.from_bytes(d[q:q + id_size], 'big')
                        q = self._sub_record(d, q - 1, e, False)
                        add(cid, cid, 0, 4)
                    else:
                        q = self._sub_record(d, q - 1, e, False)
            elif tag == R_HEAP_DUMP_END:
                pass

        for cid, nid2 in load_class.items():
            ci = class_by_id.get(cid)
            if ci is not None:
                ci.name = strings.get(nid2)

        g.cls = cls
        g.size = size
        g.kind = kind
        g.node_id = nid
        g.voff = voff
        g.aux = aux
        g.n = len(cls) - 1
        g.root = g.n + 1
        return self


    # ------------------------------------------------------------------
    def class_name(self, cid):
        if cid is None:
            return '<null>'
        if cid < 0:
            return '[' + TYPE_NAME.get(-cid, '?') + '[]'
        ci = self.class_by_id.get(cid)
        if ci is not None and ci.name:
            return ci.name
        nid = self.load_class.get(cid)
        if nid is not None:
            return self.strings.get(nid, '<unknown>')
        return '<unknown 0x%x>' % cid
