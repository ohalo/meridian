# -*- coding: utf-8 -*-
"""统一报告（计划 C：持仓落盘 + 归因）——三源 payload 解析层。

resolve_report_payload(source, obj_id, db_config_dict=None)：batch 批跑 /
workbench job / paper 模拟账户三种产物归一为单一 dict，供归因计算与前端
报告 tab 消费。契约与降级语义见 sources 模块 docstring。
"""
from app.report.sources import resolve_report_payload

__all__ = ["resolve_report_payload"]
