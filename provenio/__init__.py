"""Provenio：本地优先的科研工作台。

分层（自下而上）：trustchain（L1 引擎）→ provenio.registry（L3 档案层）
与 provenio.adapters（L2 适配器）→ provenio.api（接口层）。
依赖方向由 .importlinter 强制：registry 与 adapters 互不引用。
"""

__all__ = ["adapters", "api", "registry"]
