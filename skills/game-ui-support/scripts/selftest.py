#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ui_asset_tools.py 回归测试

用临时目录构造真实图片，逐条断言退出码与关键输出，覆盖正常路径与异常输入矩阵。
运行：python selftest.py
退出码：0 全部通过 / 1 有失败用例
"""

import io
import os
import shutil
import subprocess
import sys
import tempfile

try:
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

try:
    from PIL import Image, ImageDraw
except ImportError:
    sys.stderr.write('缺少依赖 Pillow（>=9）：pip install Pillow\n')
    sys.exit(2)

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, 'ui_asset_tools.py')


# --------------------------------------------------------------------------- helpers

def make_disc(path, size, pad, color=(230, 80, 60, 255)):
    """画一个居中圆盘，pad 控制透明边宽度。"""
    im = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse([pad, pad, size - pad - 1, size - pad - 1], fill=color)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im.save(path)


def make_disc_with_dark_edge(path, size, pad, color=(230, 80, 60, 255)):
    """画一个外圈带半透明黑边的圆盘，用于触发黑边判定。"""
    im = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse([pad - 3, pad - 3, size - pad + 2, size - pad + 2], fill=(5, 5, 5, 120))
    d.ellipse([pad, pad, size - pad - 1, size - pad - 1], fill=color)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im.save(path)


def make_opaque(path, size):
    im = Image.new('RGB', (size, size), (200, 60, 40))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im.save(path)


def make_transparent(path, size):
    im = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im.save(path)


def run(*args):
    proc = subprocess.run(
        [sys.executable, TOOL] + [str(a) for a in args],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        encoding='utf-8', errors='replace')
    return proc.returncode, proc.stdout or ''


RESULTS = []


def expect(name, code, want_code, text='', want_text=None):
    ok = (code == want_code)
    detail = '期望退出码 %d，实际 %d' % (want_code, code)
    if ok and want_text is not None:
        if want_text in text:
            detail = '退出码与输出断言均通过'
        else:
            ok = False
            detail = '退出码正确但输出未包含 %r' % want_text
    elif ok:
        detail = '退出码 %d 符合预期' % code
    RESULTS.append((ok, name, detail))


# --------------------------------------------------------------------------- cases

def main():
    root = tempfile.mkdtemp(prefix='ui_tools_selftest_')
    try:
        # ---------- check ----------
        good = os.path.join(root, 'good')
        make_disc(os.path.join(good, 'ui_shop_btn_confirm@v1.png'), 128, 4)
        make_disc(os.path.join(good, 'icon_item_potion_64@v1.png'), 64, 2)
        code, text = run('check', good)
        expect('check/全部合规', code, 0, text, '全部合规')

        named = os.path.join(root, 'named')
        make_disc(os.path.join(named, 'Shop-Button.png'), 128, 4)
        code, text = run('check', named)
        expect('check/命名不合规', code, 3, text, '命名不合规')

        opaque = os.path.join(root, 'opaque')
        make_opaque(os.path.join(opaque, 'ui_shop_bg_main@v1.png'), 128)
        code, text = run('check', opaque)
        expect('check/无透明通道', code, 3, text, '应带透明通道')

        empty_alpha = os.path.join(root, 'empty_alpha')
        make_transparent(os.path.join(empty_alpha, 'ui_shop_bg_main@v1.png'), 128)
        code, text = run('check', empty_alpha)
        expect('check/整图全透明', code, 3, text, '整图全透明')

        loose = os.path.join(root, 'loose')
        make_disc(os.path.join(loose, 'ui_shop_bg_main@v1.png'), 256, 40)
        code, text = run('check', loose)
        expect('check/透明边未裁齐', code, 3, text, '透明边未裁齐')

        darkedge = os.path.join(root, 'darkedge')
        make_disc_with_dark_edge(os.path.join(darkedge, 'icon_item_gem_128@v1.png'), 128, 20)
        code, text = run('check', darkedge)
        expect('check/黑边', code, 3, text, '疑似黑边')

        odd = os.path.join(root, 'odd')
        make_disc(os.path.join(odd, 'ui_shop_bg_main@v1.png'), 127, 4)
        code, text = run('check', odd)
        expect('check/尺寸未对齐', code, 3, text, '未对齐到 2 的倍数')

        code, text = run('check', os.path.join(root, 'no_such_dir'))
        expect('check/目录不存在', code, 2, text, '目录不存在')

        blank = os.path.join(root, 'blank')
        os.makedirs(blank, exist_ok=True)
        code, text = run('check', blank)
        expect('check/空目录', code, 2, text, '没有图片文件')

        # ---------- slice ----------
        nine = os.path.join(root, 'nine')
        make_disc(os.path.join(nine, 'ui_shop_panel_main@v1.png'), 256, 4)
        target = os.path.join(nine, 'ui_shop_panel_main@v1.png')
        outdir = os.path.join(root, 'nine_out')
        code, text = run('slice', target, '--border', '48,48,48,48', '--out', outdir)
        expect('slice/正常切图', code, 0, text, '九宫格参数')
        pieces = sorted(os.listdir(outdir)) if os.path.isdir(outdir) else []
        expect('slice/输出 9 片', len(pieces), 9,
               text, '切片（9 片）')

        code, text = run('slice', target, '--border=-4,4,4,4')
        expect('slice/负数边界', code, 1, text, '不允许负数')

        code, text = run('slice', target, '--border', '4,4,4')
        expect('slice/边界数量不足', code, 1, text, '需要 4 个整数')

        code, text = run('slice', target, '--border', 'a,b,c,d')
        expect('slice/边界非整数', code, 1, text, '只能包含整数')

        code, text = run('slice', target, '--border', '200,48,200,48')
        expect('slice/边界之和越界', code, 3, text, '必须 >= 1')

        code, text = run('slice', os.path.join(root, 'ghost.png'), '--border', '8,8,8,8')
        expect('slice/源图不存在', code, 2, text, '文件不存在')

        # --out 指向已存在的文件（修复前会抛 FileExistsError 裸奔）
        code, text = run('slice', target, '--border', '48,48,48,48', '--out', target)
        expect('slice/输出路径是文件', code, 2, text, '已存在且不是目录')

        # --out 指向不可创建的路径（修复前会抛 NotADirectoryError 裸奔）
        code, text = run('slice', target, '--border', '48,48,48,48',
                         '--out', os.path.join(target, 'sub'))
        expect('slice/输出路径不可创建', code, 2, text, '无法创建输出目录')

        # ---------- atlas ----------
        atlas_dir = os.path.join(root, 'atlas')
        make_disc(os.path.join(atlas_dir, 'ui_shop_btn_confirm@v1.png'), 128, 4)
        make_disc(os.path.join(atlas_dir, 'ui_shop_btn_cancel@v1.png'), 128, 4)
        make_disc(os.path.join(atlas_dir, 'ui_shop_btn_confirm@v1_key.png'), 128, 4)
        make_disc(os.path.join(atlas_dir, 'icon_skill_fire_128@v1.png'), 128, 16)
        make_disc(os.path.join(atlas_dir, 'fx_hit_impact_256@v1.png'), 256, 20)
        code, text = run('atlas', atlas_dir)
        expect('atlas/正常分组', code, 0, text, 'atlas_ui_shop')
        expect('atlas/fx 独立成包', 1 if 'atlas_fx' in text else 0, 1)
        expect('atlas/跳过 key 版本', 1 if '_key 后缀不进图集' in text else 0, 1)

        code, text = run('atlas', os.path.join(root, 'no_such_dir'))
        expect('atlas/目录不存在', code, 2, text, '目录不存在')

        big = os.path.join(root, 'big')
        os.makedirs(big, exist_ok=True)
        Image.new('RGBA', (2048, 2048), (10, 20, 30, 255)).save(
            os.path.join(big, 'ui_big_bg_main@v1.png'))
        code, text = run('atlas', big)
        expect('atlas/超 2048 需拆包', code, 3, text, '建议按模块')

        code, text = run('atlas', atlas_dir, '--max-atlas', '256')
        expect('atlas/自定义上限触发拆包', code, 3, text, '超过 256x256')

        code, text = run('atlas', atlas_dir, '--max-atlas', '32')
        expect('atlas/上限过小', code, 1, text, '至少为 64')

        # 畸形命名应归入 common，不产生带扩展名的组名（修复前会生成 atlas_ui_v1.png）
        odd2 = os.path.join(root, 'atlas_odd')
        make_disc(os.path.join(odd2, 'ui@v1.png'), 64, 4)
        code, text = run('atlas', odd2)
        expect('atlas/畸形命名归入 common',
               1 if 'atlas_common' in text else 0, 1)
        expect('atlas/组名不含扩展名',
               1 if 'atlas_ui_v1.png' in text else 0, 0, text)

        # 坏图与超限并存：两类结论都要给出（修复前超限结论被吞）
        ab = os.path.join(root, 'atlas_broken')
        os.makedirs(ab, exist_ok=True)
        with io.open(os.path.join(ab, 'icon_bad_gem_128@v1.png'), 'wb') as fh:
            fh.write(b'\x89PNG\r\n\x1a\n' + b'\x00' * 40)
        make_disc(os.path.join(ab, 'icon_bad_sword_128@v1.png'), 128, 16)
        code, text = run('atlas', ab, '--max-atlas', '64')
        expect('atlas/坏图与超限结论并存', code, 2, text, '建议按模块')

        # ---------- fit ----------
        code, text = run('fit', '--design', '720x1280', '--strategy', 'fitWidth')
        expect('fit/竖屏 fitWidth 无裁切', code, 0, text, '三档比例均无裁切')

        code, text = run('fit', '--design', '720x1280', '--strategy', 'fitHeight')
        expect('fit/竖屏 fitHeight 有裁切', code, 3, text, '会被裁切')

        code, text = run('fit', '--design', '720*1280')
        expect('fit/星号分隔可接受', code, 0, text, '设计分辨率 720x1280')

        code, text = run('fit', '--design', '720by1280')
        expect('fit/设计分辨率格式错', code, 1, text, '格式应为 WxH')

        code, text = run('fit', '--design', '720x1280', '--strategy', 'stretch')
        expect('fit/策略非法', code, 1, text, '只能是 fitWidth 或 fitHeight')

        code, text = run('fit', '--design', '0x1280')
        expect('fit/尺寸非正数', code, 1, text, '必须为正整数')

        code, text = run('fit', '--design', '720x1280', '--strategy', 'fitWidth', '--engine', 'unity')
        expect('fit/输出目标引擎配置', code, 0, text, 'Canvas Scaler')

        code, text = run('fit', '--design', '720x1280', '--engine', 'unknown_engine')
        expect('fit/引擎名非法', code, 1, text, 'invalid choice')

        # ---------- icons ----------
        icons_ok = os.path.join(root, 'icons_ok')
        make_disc(os.path.join(icons_ok, 'icon_skill_fire_64@v1.png'), 64, 8)
        make_disc(os.path.join(icons_ok, 'icon_skill_fire_128@v1.png'), 128, 16)
        make_disc(os.path.join(icons_ok, 'icon_skill_fire_128_hl@v1.png'), 128, 16)
        code, text = run('icons', icons_ok)
        expect('icons/一致性通过', code, 0, text, '家族一致性通过')

        icons_skew = os.path.join(root, 'icons_skew')
        make_disc(os.path.join(icons_skew, 'icon_item_gem_128@v1.png'), 128, 16)
        make_disc(os.path.join(icons_skew, 'icon_item_gem_64@v1.png'), 64, 4)
        code, text = run('icons', icons_skew)
        expect('icons/占比离散', code, 3, text, '离散度')

        icons_off = os.path.join(root, 'icons_off')
        off_dir = icons_off
        os.makedirs(off_dir, exist_ok=True)
        im = Image.new('RGBA', (128, 128), (0, 0, 0, 0))
        ImageDraw.Draw(im).ellipse([4, 4, 59, 59], fill=(230, 80, 60, 255))
        im.save(os.path.join(off_dir, 'icon_item_key_128@v1.png'))
        im2 = Image.new('RGBA', (128, 128), (0, 0, 0, 0))
        ImageDraw.Draw(im2).ellipse([64, 64, 119, 119], fill=(230, 80, 60, 255))
        im2.save(os.path.join(off_dir, 'icon_item_key_64@v1.png'))
        code, text = run('icons', off_dir)
        expect('icons/主体偏心', code, 3, text, '主体偏心')

        icons_one = os.path.join(root, 'icons_one')
        make_disc(os.path.join(icons_one, 'icon_item_coin_128@v1.png'), 128, 16)
        code, text = run('icons', icons_one)
        expect('icons/单一尺寸档', code, 3, text, '至少出 2 档')

        icons_none = os.path.join(root, 'icons_none')
        make_disc(os.path.join(icons_none, 'something_128.png'), 128, 16)
        code, text = run('icons', icons_none)
        expect('icons/无可解析图标', code, 2, text, '未识别出任何')

        # 坏图与家族结论并存：家族结论必须照常给出（修复前被吞）
        ib = os.path.join(root, 'icons_broken')
        os.makedirs(ib, exist_ok=True)
        with io.open(os.path.join(ib, 'icon_bad_gem_128@v1.png'), 'wb') as fh:
            fh.write(b'\x89PNG\r\n\x1a\n' + b'\x00' * 40)
        make_disc(os.path.join(ib, 'icon_bad_sword_128@v1.png'), 128, 16)
        code, text = run('icons', ib)
        expect('icons/坏图与家族结论并存', code, 2, text, '只有 1 个尺寸档')

        # ---------- main ----------
        code, text = run()
        expect('main/无子命令', code, 1)

        code, text = run('check', good, '--dark-ratio', '1.5')
        expect('main/暗边阈值越界', code, 1, text, '取值范围为 0-1')

        # 负边距阈值（修复前会静默把每张图都判成「未裁齐」）
        code, text = run('check', good, '--max-margin=-1')
        expect('main/负边距阈值', code, 1, text, '不能为负数')

        code, text = run('check', os.path.join(good, 'ui_shop_btn_confirm@v1.png'))
        expect('check/路径是文件而非目录', code, 2, text, '目录不存在')

    finally:
        shutil.rmtree(root, ignore_errors=True)

    passed = sum(1 for ok, _, _ in RESULTS if ok)
    total = len(RESULTS)
    print('===== ui_asset_tools 回归测试 =====')
    for ok, name, detail in RESULTS:
        print('  %s %-34s %s' % ('PASS' if ok else 'FAIL', name, detail))
    print()
    print('通过 %d / %d' % (passed, total))
    if passed != total:
        print('存在失败用例，退出码 1')
        return 1
    print('全部通过')
    return 0


if __name__ == '__main__':
    sys.exit(main())
