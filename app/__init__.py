"""SeqFree —— 面向个人电脑的零代码植物常规重测序桌面工作台（基因克隆、转基因与 T-DNA 检测、材料差异对比、双基因组直比与引物设计）。"""

__version__ = "3.1.1"

import os
import sys

_engine = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vendor", "MutMap-master")
if os.path.isdir(os.path.join(_engine, "mutmap")) and sys.path[0:1] != [_engine]:
    sys.path.insert(0, _engine)
