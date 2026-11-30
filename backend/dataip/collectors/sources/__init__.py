"""Source adapters for the weekly data-IP collectors."""
from __future__ import annotations

from .shanghai import ShanghaiAdapter
from .anhui import AnhuiAdapter
from .hunan import HunanAdapter
from .shaanxi import ShaanxiAdapter
from .beijing import BeijingAdapter
from .zhejiang import ZhejiangAdapter
from .hubei import HubeiAdapter
from .fujian import FujianAdapter
from .jiangsu import JiangsuAdapter
from .hebei import HebeiAdapter
from .shanxi import ShanxiAdapter
from .tianjin import TianjinAdapter
from .shenzhen import ShenzhenAdapter
from .shandong import ShandongAdapter
from .guangdong import GuangdongAdapter

ADAPTERS = {
    adapter.code: adapter
    for adapter in (
        ShanghaiAdapter(), AnhuiAdapter(), HunanAdapter(), ShaanxiAdapter(),
        BeijingAdapter(), ZhejiangAdapter(), HubeiAdapter(), FujianAdapter(),
        JiangsuAdapter(), HebeiAdapter(), ShanxiAdapter(), TianjinAdapter(),
        ShenzhenAdapter(), ShandongAdapter(), GuangdongAdapter(),
    )
}
