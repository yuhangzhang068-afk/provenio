"""实验设计声明：推断单位、批次、比较。声明一旦写入账本，就不能事后改成更好看的口径。"""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator


class Comparison(BaseModel):
    treat_column: str
    treat_level: str  # 处理组取值（编码为 1）
    reference_level: str  # 对照组取值（编码为 0）


class Design(BaseModel):
    """一次比较所需的设计信息。cluster_column 是推断单位（笼、孔板、中心……）。"""

    outcome_column: str
    comparison: Comparison
    cluster_column: str
    batch_column: str | None = None
    id_column: str | None = None
    # 预先声明的主口径：看到结果之前写入账本，其余口径只是敏感性
    primary_model: str = Field(default="CR1_within_batch_z")

    @model_validator(mode="after")
    def _differs(self):
        if self.comparison.treat_level == self.comparison.reference_level:
            raise ValueError("处理组与对照组不能相同")
        return self
