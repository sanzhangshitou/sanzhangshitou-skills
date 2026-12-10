# -*- coding: utf-8 -*-
"""版本链唯一真值 —— 发布时只改这一处。

为什么要抽出来：版本号此前写死在 9 个断言里（scripts/__init__、_meta.json、SKILL.md、
README.md 各自还有一到两个 pin 测试），每次升版都得挨个 grep 改，漏一处当天就红。
现在只保留本文件这一个"期望版本"常量，其余测试全部从这里取值，
它们校验的是"各处文档与代码是否对得上"，而不是各自记一遍版本号。
"""

CURRENT_VERSION = "12.2.0"

#: README / SKILL 里带前缀 v 的写法（`# cn-financial-scraper v12.2.0`）
TAG = "v" + CURRENT_VERSION
