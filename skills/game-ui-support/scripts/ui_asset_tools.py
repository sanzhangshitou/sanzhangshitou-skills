#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""游戏 UI 资源工具（跨引擎）

子命令
    check  <dir>                          命名 / 尺寸 / 透明边 / 边缘杂色 合规校验
    slice  <img> --border L,T,R,B         九宫格切图 + 边界参数校验
    atlas  <dir> [--max-atlas N]          图集分组规划与尺寸预算
    fit    --design WxH [--strategy S] [--engine E]   多分辨率适配风险表
    icons  <dir>                          图标家族一致性检查

退出码
    0 成功且全部合规
    1 参数错误
    2 文件 / 目录问题
    3 校验发现不合规
"""

import argparse
import os
import re
import sys

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

try:
    from PIL import Image
except ImportError:
    sys.stderr.write('缺少依赖 Pillow（>=9）：pip install Pillow\n')
    sys.exit(2)


EXIT_OK = 0
EXIT_ARGS = 1
EXIT_IO = 2
EXIT_FAIL = 3

IMG_EXTS = ('.png', '.jpg', '.jpeg', '.bmp', '.webp')
NAME_RE = re.compile(r'^(ui|icon|fx)_[a-z0-9_]+(@v[0-9]+)?(_key)?\.png$')
ICON_RE = re.compile(
    r'^icon_(?P<body>.+?)_(?P<size>[0-9]+)'
    r'(?:_(?P<state>[a-z]+))?(?:@v[0-9]+)?(?:_key)?\.png$')

FAMILY_RATIO_MIN = 0.40
FAMILY_RATIO_MAX = 0.75
FAMILY_OFFSET_MAX = 0.06
FAMILY_STDEV_MAX = 0.06
FAMILY_OUTLIER = 0.08


def out(msg=''):
    sys.stdout.write('%s\n' % msg)


def err(msg):
    sys.stderr.write('%s\n' % msg)


class ArgParser(argparse.ArgumentParser):
    """把 argparse 默认的退出码 2 统一为参数错误退出码 1。"""

    def error(self, message):
        self.print_usage(sys.stderr)
        sys.stderr.write('参数错误: %s\n' % message)
        sys.exit(EXIT_ARGS)


def collect_images(path, recursive=True):
    """返回图片绝对路径列表；路径不是目录时返回 None。"""
    if not os.path.isdir(path):
        return None
    res = []
    if recursive:
        for root, dirs, files in os.walk(path):
            dirs[:] = [d for d in dirs if not d.startswith('.')]
            for fn in files:
                if fn.lower().endswith(IMG_EXTS):
                    res.append(os.path.join(root, fn))
    else:
        for fn in sorted(os.listdir(path)):
            fp = os.path.join(path, fn)
            if os.path.isfile(fp) and fn.lower().endswith(IMG_EXTS):
                res.append(fp)
    return sorted(res)


def alpha_bbox(im):
    """不透明区域的包围盒；整图全透明返回 None。"""
    rgba = im.convert('RGBA')
    box = rgba.getchannel('A').point(lambda v: 255 if v > 0 else 0).getbbox()
    return rgba, box


def edge_dark_ratio(rgba, box, sample_cap=512):
    """包围盒边缘上，半透明且颜色偏暗的像素占半透明像素的比例；无半透明像素返回 None。"""
    x0, y0, x1, y1 = box
    px = rgba.load()
    step = max(1, (x1 - x0) // sample_cap)
    semi = 0
    dark = 0
    for x in range(x0, x1, step):
        for y in (y0, y1 - 1):
            r, g, b, a = px[x, y]
            if 0 < a < 250:
                semi += 1
                if max(r, g, b) < 40:
                    dark += 1
    for y in range(y0, y1, step):
        for x in (x0, x1 - 1):
            r, g, b, a = px[x, y]
            if 0 < a < 250:
                semi += 1
                if max(r, g, b) < 40:
                    dark += 1
    if semi == 0:
        return None
    return float(dark) / semi


def stdev(values):
    n = len(values)
    if n < 2:
        return 0.0
    mean = sum(values) / float(n)
    var = sum((v - mean) ** 2 for v in values) / float(n - 1)
    return var ** 0.5


# --------------------------------------------------------------------------- check


def cmd_check(args):
    files = collect_images(args.dir)
    if files is None:
        err('目录不存在：%s' % args.dir)
        return EXIT_IO
    if not files:
        err('目录下没有图片文件：%s' % args.dir)
        return EXIT_IO

    problems = []
    rows = []
    for path in files:
        name = os.path.basename(path)
        rel = os.path.relpath(path, args.dir)

        if not name.endswith('.png'):
            problems.append('%s: UI 资源应统一为 PNG（当前 %s）' % (rel, os.path.splitext(name)[1]))
        if not NAME_RE.match(name):
            problems.append('%s: 命名不合规，应为 ui_/icon_/fx_ + 小写字母数字下划线 + 可选 @vN + 可选 _key' % rel)

        try:
            with Image.open(path) as im:
                w, h = im.size
                is_key = name.endswith('_key.png')
                has_alpha = im.mode in ('RGBA', 'LA') or (
                    im.mode == 'P' and 'transparency' in im.info)
                if not is_key and not has_alpha:
                    problems.append('%s: 主版本应带透明通道；纯色底复核版本请加 _key 后缀' % rel)
                    rows.append((rel, '%dx%d' % (w, h), '-', '无透明通道'))
                    continue
                rgba, box = alpha_bbox(im)
        except Exception as exc:
            problems.append('%s: 无法读取图片（%s）' % (rel, exc))
            continue

        if w % 2 or h % 2:
            problems.append('%s: 尺寸 %dx%d 未对齐到 2 的倍数（建议取 2 或 4 的整数倍）' % (rel, w, h))

        if box is None:
            problems.append('%s: 整图全透明，无有效内容' % rel)
            rows.append((rel, '%dx%d' % (w, h), '-', '整图全透明'))
            continue

        margin = min(box[0], box[1], w - box[2], h - box[3])
        if margin > args.max_margin:
            problems.append(
                '%s: 透明边未裁齐（最小边距 %d px，上限 %d px）'
                % (rel, margin, args.max_margin))

        dark = edge_dark_ratio(rgba, box)
        if dark is not None and dark > args.dark_ratio:
            problems.append(
                '%s: 疑似黑边（边缘半透明像素中暗色占 %.0f%%，上限 %.0f%%）'
                % (rel, dark * 100, args.dark_ratio * 100))

        rows.append((rel, '%dx%d' % (w, h), '%d px' % margin,
                     '-' if dark is None else '%.0f%%' % (dark * 100)))

    out('资源清单（%d 个）' % len(rows))
    out('%-44s %-12s %-8s %-8s' % ('文件', '尺寸', '透明边', '暗边占比'))
    for rel, size, margin, dark in rows:
        out('%-44s %-12s %-8s %-8s' % (rel, size, margin, dark))

    out()
    if problems:
        out('不合规 %d 项：' % len(problems))
        for msg in problems:
            out('  ! %s' % msg)
        return EXIT_FAIL
    out('全部合规：%d 个资源通过命名 / 尺寸 / 透明边 / 边缘检查' % len(rows))
    return EXIT_OK


# --------------------------------------------------------------------------- slice


def cmd_slice(args):
    if not os.path.isfile(args.img):
        err('文件不存在：%s' % args.img)
        return EXIT_IO

    parts = args.border.split(',')
    if len(parts) != 4:
        err('--border 需要 4 个整数 L,T,R,B，例如 --border 24,24,24,24（当前 %r）' % args.border)
        return EXIT_ARGS
    try:
        left, top, right, bottom = [int(x.strip()) for x in parts]
    except ValueError:
        err('--border 只能包含整数，当前 %r' % args.border)
        return EXIT_ARGS
    if min(left, top, right, bottom) < 0:
        err('--border 不允许负数，当前 %r' % args.border)
        return EXIT_ARGS

    try:
        with Image.open(args.img) as src_im:
            im = src_im.convert('RGBA')
    except Exception as exc:
        err('无法读取图片：%s（%s）' % (args.img, exc))
        return EXIT_IO

    w, h = im.size
    bad = []
    if left + right >= w:
        bad.append('左右边界之和 %d >= 图宽 %d，横向可变区为 %d px（必须 >= 1）'
                   % (left + right, w, w - left - right))
    if top + bottom >= h:
        bad.append('上下边界之和 %d >= 图高 %d，纵向可变区为 %d px（必须 >= 1）'
                   % (top + bottom, h, h - top - bottom))
    if bad:
        for msg in bad:
            err('不合规：%s' % msg)
        return EXIT_FAIL

    xs = [0, left, w - right, w]
    ys = [0, top, h - bottom, h]
    names = [['tl', 't', 'tr'], ['l', 'c', 'r'], ['bl', 'b', 'br']]

    outdir = args.out or (os.path.splitext(args.img)[0] + '_slices')
    if os.path.exists(outdir) and not os.path.isdir(outdir):
        err('输出路径已存在且不是目录：%s' % outdir)
        return EXIT_IO
    try:
        os.makedirs(outdir, exist_ok=True)
    except OSError as exc:
        err('无法创建输出目录：%s（%s）' % (outdir, exc))
        return EXIT_IO

    base = os.path.splitext(os.path.basename(args.img))[0]

    written = []
    failed = None
    for i in range(3):
        for j in range(3):
            box = (xs[j], ys[i], xs[j + 1], ys[i + 1])
            if box[2] <= box[0] or box[3] <= box[1]:
                continue
            fn = '%s_%s.png' % (base, names[i][j])
            try:
                with im.crop(box) as piece:
                    piece.save(os.path.join(outdir, fn))
                    size = piece.size
            except (OSError, ValueError) as exc:
                failed = (fn, exc)
                break
            written.append((fn, size))
        if failed:
            break

    if failed:
        err('写入切片失败：%s（%s）' % (failed[0], failed[1]))
        err('已成功写入 %d 片，输出目录可能不完整：%s' % (len(written), outdir))
        return EXIT_IO

    out('九宫格参数（四个具名值，由程序按目标引擎的顺序填入）')
    out('  left   = %d' % left)
    out('  top    = %d' % top)
    out('  right  = %d' % right)
    out('  bottom = %d' % bottom)
    out('  参数顺序提示：Unity 为 %s；Unreal 为 %s；Godot 为 %s；Cocos 为 %s'
        % (BORDER_ORDER['unity'], BORDER_ORDER['unreal'],
           BORDER_ORDER['godot'], BORDER_ORDER['cocos']))
    out('  源图 %dx%d，可变区 %dx%d px，切片输出目录 %s'
        % (w, h, w - left - right, h - top - bottom, outdir))
    out()
    out('切片（%d 片）' % len(written))
    for fn, size in written:
        out('  %-32s %dx%d' % (fn, size[0], size[1]))
    return EXIT_OK


# --------------------------------------------------------------------------- atlas


def next_pow2_at_least(value):
    side = 1
    while side < value:
        side *= 2
    return side


def cmd_atlas(args):
    files = collect_images(args.dir)
    if files is None:
        err('目录不存在：%s' % args.dir)
        return EXIT_IO
    if not files:
        err('目录下没有图片文件：%s' % args.dir)
        return EXIT_IO

    groups = {}
    skipped = []
    unreadable = []
    for path in files:
        name = os.path.basename(path)
        if name.endswith('_key.png'):
            skipped.append(name)
            continue
        try:
            with Image.open(path) as im:
                area = im.size[0] * im.size[1]
        except Exception as exc:
            unreadable.append((name, str(exc)))
            continue
        # 命名不合规的资源无法可靠推断归属，统一进 common，
        # 避免出现带扩展名的畸形组名（如 atlas_ui_v1.png）
        if not NAME_RE.match(name):
            key = 'atlas_common'
        else:
            parts = re.split(r'[_@]', os.path.splitext(name)[0])
            prefix = parts[0]
            if prefix == 'fx':
                key = 'atlas_fx'
            elif len(parts) > 1 and parts[1]:
                key = 'atlas_%s_%s' % (prefix, parts[1])
            else:
                key = 'atlas_common'
        groups.setdefault(key, []).append((name, area))

    if not groups:
        err('没有可分组的资源（%d 个文件均不可读）' % len(files))
        return EXIT_IO

    out('图集分组规划（装箱余量系数 1.3，尺寸向上取 2 的幂，边长上限 %d）' % args.max_atlas)
    out('%-26s %-8s %-14s %-16s %s' % ('图集名', '资源数', '面积(px)', '建议尺寸', '备注'))
    needs_split = []
    for key in sorted(groups):
        items = groups[key]
        area = sum(a for _, a in items)
        padded = area * 1.3
        side = max(64, next_pow2_at_least(int(padded ** 0.5) + 1))
        note = '需拆包' if side > args.max_atlas else 'OK'
        if side > args.max_atlas:
            needs_split.append(key)
        out('%-26s %-8d %-14d %-16s %s'
            % (key, len(items), area, '%dx%d' % (side, side), note))

    if skipped:
        out()
        out('已跳过 %d 个纯色底复核版本（_key 后缀不进图集）：%s'
            % (len(skipped), ', '.join(skipped[:8])))

    if needs_split:
        out()
        out('超过 %dx%d 的图集共 %d 个，建议按模块或使用频率进一步拆分：%s'
            % (args.max_atlas, args.max_atlas, len(needs_split), ', '.join(needs_split)))

    if unreadable:
        err('无法读取 %d 个文件（上述规划未包含这些文件）：' % len(unreadable))
        for name, why in unreadable:
            err('  ! %s: %s' % (name, why))
        return EXIT_IO

    return EXIT_FAIL if needs_split else EXIT_OK


# --------------------------------------------------------------------------- fit


SCREENS = (('16:9', 16.0, 9.0), ('19.5:9', 19.5, 9.0), ('20:9', 20.0, 9.0))

# 目标引擎的适配设置位置与要点（用于 fit 子命令输出）
ENGINE_FIT = {
    'generic': ('按通用原则',
                '锁定长边方向，另一方向设为可伸缩 / 可留白；安全区单独用对齐锚点处理'),
    'unity': ('Canvas 组件的 Canvas Scaler',
              'UI Scale Mode 设为 Scale With Screen Size；Match 是 0-1 连续值，0 锁宽 / 1 锁高，连续值下留白要多留 5%-10%'),
    'unreal': ('Project Settings 的 DPI Scaling',
               'DPI Scale Rule 与缩放曲线共同决定；Design Screen Size 取设计分辨率'),
    'godot': ('Project Settings 的 Display / Stretch',
              'Content Scale Mode 用 canvas_items；Aspect 建议 expand（两个方向都扩展，最不易裁切）'),
    'cocos': ('Canvas 组件的适配选项',
              '竖屏勾 fitWidth、横屏勾 fitHeight；适配是离散二选一'),
}

# 各引擎九宫格边界参数的书写顺序（仅用于提示，规格一律交具名值）
BORDER_ORDER = {
    'unity': 'left / bottom / right / top',
    'unreal': 'left / top / right / bottom',
    'godot': 'left / top / right / bottom（四个独立属性）',
    'cocos': 'left / right / top / bottom（四个独立属性）',
}


def cmd_fit(args):
    m = re.fullmatch(r'\s*([0-9]+)\s*[xX*]\s*([0-9]+)\s*', args.design or '')
    if not m:
        err('--design 格式应为 WxH，例如 --design 720x1280（当前 %r）' % args.design)
        return EXIT_ARGS
    design_w, design_h = int(m.group(1)), int(m.group(2))
    if design_w <= 0 or design_h <= 0:
        err('--design 宽高必须为正整数（当前 %dx%d）' % (design_w, design_h))
        return EXIT_ARGS
    if args.strategy not in ('fitWidth', 'fitHeight'):
        err('--strategy 只能是 fitWidth 或 fitHeight（当前 %r）' % args.strategy)
        return EXIT_ARGS

    portrait = design_h >= design_w
    out('设计分辨率 %dx%d（%s，适配策略 %s）'
        % (design_w, design_h, '竖屏' if portrait else '横屏', args.strategy))
    out()
    out('%-12s %-16s %-16s %s' % ('屏幕比例', '有效逻辑区', '富余 / 裁切', '风险'))

    failures = []
    for label, rw, rh in SCREENS:
        # SCREENS 的比例标签按「宽:高」书写；竖屏实际使用时取倒数（如 16:9 -> 9:16）
        screen_ratio = (rh / rw) if portrait else (rw / rh)
        if args.strategy == 'fitWidth':
            vis_w = float(design_w)
            vis_h = design_w / screen_ratio
        else:
            vis_h = float(design_h)
            vis_w = design_h * screen_ratio

        delta_h = vis_h - design_h
        delta_w = vis_w - design_w
        if delta_h < -0.5 or delta_w < -0.5:
            risk = '高危：内容被裁切'
            failures.append(label)
        elif abs(delta_h) <= 0.5 and abs(delta_w) <= 0.5:
            risk = '基准比例，无富余'
        else:
            risk = '安全：需顶部/底部可伸缩'
        out('%-12s %-16s %-16s %s'
            % (label,
               '%d x %d' % (round(vis_w), round(vis_h)),
               '宽%+d 高%+d' % (round(delta_w), round(delta_h)),
               risk))

    out()
    engine_label, engine_hint = ENGINE_FIT[args.engine]
    out('目标引擎适配配置（%s）' % args.engine)
    out('  设置位置：%s' % engine_label)
    out('  要点：%s' % engine_hint)
    out()
    if failures:
        out('风险提示：%s 下内容会被裁切。该方向的元素不要贴边固定，改用对齐锚点绑到安全区，'
            '并把可伸缩区做成可滚动或可留白。' % '、'.join(failures))
        return EXIT_FAIL
    out('三档比例均无裁切。顶部与底部区域请做成可伸缩 / 可留白，不要有固定高度拼死的元素。')
    return EXIT_OK


# --------------------------------------------------------------------------- icons


def visual_metrics(path):
    with Image.open(path) as im:
        rgba, box = alpha_bbox(im)
    if box is None:
        return None
    w, h = rgba.size
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    ratio = (bw * bh) / float(w * h)
    cx = (x0 + x1) / 2.0 / w
    cy = (y0 + y1) / 2.0 / h
    offset = max(abs(cx - 0.5), abs(cy - 0.5))
    return {'w': w, 'h': h, 'ratio': ratio, 'offset': offset}


def cmd_icons(args):
    files = collect_images(args.dir)
    if files is None:
        err('目录不存在：%s' % args.dir)
        return EXIT_IO
    if not files:
        err('目录下没有图片文件：%s' % args.dir)
        return EXIT_IO

    families = {}
    unparsed = []
    unreadable = []
    for path in sorted(files):
        name = os.path.basename(path)
        if name.endswith('_key.png'):
            continue
        m = ICON_RE.match(name)
        if not m:
            unparsed.append(name)
            continue
        try:
            metrics = visual_metrics(path)
        except Exception as exc:
            unreadable.append((name, str(exc)))
            continue
        if metrics is None:
            unreadable.append((name, '整图全透明'))
            continue
        families.setdefault(m.group('body'), []).append(
            (int(m.group('size')), m.group('state') or 'normal', name, metrics))

    if not families:
        err('未识别出任何符合 icon_<分类>_<名称>_<尺寸> 命名规则的图标')
        if unparsed:
            err('不合规文件名示例：%s' % ', '.join(unparsed[:8]))
        return EXIT_IO

    problems = []
    out('图标家族一致性检查（%d 个家族 / %d 个图标文件）'
        % (len(families), sum(len(v) for v in families.values())))
    out()

    for body in sorted(families):
        items = sorted(families[body], key=lambda x: (x[0], x[2]))
        sizes = sorted({x[0] for x in items})
        states = sorted({x[1] for x in items})
        out('家族 %s' % body)
        out('  尺寸档：%s    状态：%s    文件数：%d'
            % (', '.join(str(s) for s in sizes), ', '.join(states), len(items)))
        out('  %-44s %-10s %-10s %s' % ('文件', '画布', '主体占比', '中心偏移'))

        ratios = []
        for size, state, name, metrics in items:
            out('  %-44s %-10s %-10s %s'
                % (name, '%dx%d' % (metrics['w'], metrics['h']),
                   '%.0f%%' % (metrics['ratio'] * 100),
                   '%.1f%%' % (metrics['offset'] * 100)))
            ratios.append(metrics['ratio'])
            if metrics['ratio'] > FAMILY_RATIO_MAX:
                problems.append('%s: 主体占比 %.0f%% 过满（上限 %.0f%%），四周留白不足'
                                % (name, metrics['ratio'] * 100, FAMILY_RATIO_MAX * 100))
            elif metrics['ratio'] < FAMILY_RATIO_MIN:
                problems.append('%s: 主体占比 %.0f%% 过空（下限 %.0f%%），视觉权重偏轻'
                                % (name, metrics['ratio'] * 100, FAMILY_RATIO_MIN * 100))
            if metrics['offset'] > FAMILY_OFFSET_MAX:
                problems.append('%s: 主体偏心 %.1f%%（上限 %.0f%%），放进网格会歪'
                                % (name, metrics['offset'] * 100, FAMILY_OFFSET_MAX * 100))

        if len(ratios) >= 2:
            sd = stdev(ratios)
            mean = sum(ratios) / len(ratios)
            if sd > FAMILY_STDEV_MAX:
                problems.append('家族 %s: 主体占比离散度 %.3f 超上限 %.3f，整族视觉重量不一致'
                                % (body, sd, FAMILY_STDEV_MAX))
                for size, state, name, metrics in items:
                    if abs(metrics['ratio'] - mean) > FAMILY_OUTLIER:
                        problems.append('  → 跳出项 %s（占比 %.0f%%，家族均值 %.0f%%）'
                                        % (name, metrics['ratio'] * 100, mean * 100))
        out()

    if len(families) == 1:
        only = list(families.values())[0]
        if len({x[0] for x in only}) < 2:
            problems.append('只有 1 个尺寸档：同族图标建议至少出 2 档（小尺寸需单独简化，不可缩放充数）')

    if unparsed:
        out('未按命名规则解析（%d 个）：%s'
            % (len(unparsed), ', '.join(unparsed[:8])))
        out()

    if problems:
        out('需修 %d 项：' % len(problems))
        for msg in problems:
            out('  ! %s' % msg)
    else:
        out('家族一致性通过：占比、中心偏移、离散度均在阈值内')

    if unreadable:
        err('无法读取 %d 个文件（上述结论未包含这些文件）：' % len(unreadable))
        for name, why in unreadable:
            err('  ! %s: %s' % (name, why))
        return EXIT_IO

    return EXIT_FAIL if problems else EXIT_OK


# --------------------------------------------------------------------------- main


def build_parser():
    parser = ArgParser(
        prog='ui_asset_tools.py',
        description='游戏 UI 资源工具（跨引擎）：合规校验、九宫格切图、图集规划、适配风险表、图标家族检查')
    sub = parser.add_subparsers(dest='command')

    p = sub.add_parser('check', help='命名 / 尺寸 / 透明边 / 边缘杂色 合规校验')
    p.add_argument('dir', help='资源目录')
    p.add_argument('--max-margin', type=int, default=8,
                   help='透明边最小边距上限，单位 px，默认 8')
    p.add_argument('--dark-ratio', type=float, default=0.25,
                   help='边缘暗色像素占比上限，0-1，默认 0.25')
    p.set_defaults(func=cmd_check)

    p = sub.add_parser('slice', help='按九宫格边界切图')
    p.add_argument('img', help='源图路径')
    p.add_argument('--border', required=True, help='九宫格边界 L,T,R,B，例如 24,24,24,24')
    p.add_argument('--out', default=None, help='切片输出目录，默认 <源图名>_slices')
    p.set_defaults(func=cmd_slice)

    p = sub.add_parser('atlas', help='图集分组规划与尺寸预算')
    p.add_argument('dir', help='资源目录')
    p.add_argument('--max-atlas', type=int, default=2048,
                   help='目标引擎的图集边长上限，默认 2048（多引擎同发取最小值）')
    p.set_defaults(func=cmd_atlas)

    p = sub.add_parser('fit', help='多分辨率适配风险表')
    p.add_argument('--design', required=True, help='设计分辨率 WxH，例如 720x1280')
    p.add_argument('--strategy', default='fitWidth', help='fitWidth 或 fitHeight，默认 fitWidth')
    p.add_argument('--engine', default='generic', choices=sorted(ENGINE_FIT.keys()),
                   help='目标引擎，用于输出对应的适配设置位置与要点，默认 generic')
    p.set_defaults(func=cmd_fit)

    p = sub.add_parser('icons', help='图标家族一致性检查')
    p.add_argument('dir', help='图标目录')
    p.set_defaults(func=cmd_icons)

    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, 'func', None):
        parser.print_help()
        return EXIT_ARGS
    # 只在对应子命令上校验专属参数，避免其他子命令访问不存在的属性
    if getattr(args, 'command', None) == 'check':
        if not (0.0 <= args.dark_ratio <= 1.0):
            err('--dark-ratio 取值范围为 0-1（当前 %r）' % args.dark_ratio)
            return EXIT_ARGS
        if args.max_margin < 0:
            err('--max-margin 不能为负数（当前 %d）；0 表示不允许任何透明边'
                % args.max_margin)
            return EXIT_ARGS
    if getattr(args, 'command', None) == 'atlas':
        if args.max_atlas < 64:
            err('--max-atlas 至少为 64（当前 %d）' % args.max_atlas)
            return EXIT_ARGS
    return args.func(args)


if __name__ == '__main__':
    sys.exit(main())
