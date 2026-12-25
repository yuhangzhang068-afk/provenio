"""生成一个合成的示例课题文件夹，并登记进演示档案库（不读取任何真实数据）。"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from openpyxl import Workbook  # noqa: E402

from provenio.api import home_ops  # noqa: E402
from provenio.registry.migrations import init_db  # noqa: E402

NOTE = "生长实验记录：高脂饲料喂养八周，每周称一次体重。图 1 的旧版没有误差线。\n"


def figure(path: Path, errors: bool) -> None:
    fig, ax = plt.subplots(figsize=(4, 3), dpi=150)
    ax.bar(["control", "treated"], [21.4, 26.1], yerr=[1.1, 1.4] if errors else None,
           color=["#8fa3b8", "#d99a4e"])
    ax.set_ylabel("body weight (g)")
    ax.set_title("growth (synthetic)")
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def main(root: Path) -> None:
    project = root / "示例课题"
    project.mkdir(parents=True, exist_ok=True)
    figure(project / "growth_figure_v1.png", errors=False)
    figure(project / "growth_figure_v2.png", errors=True)
    book = Workbook()
    book.active.append(["sample_id", "body_weight_g", "group"])
    for i in range(1, 9):
        book.active.append([f"S{i}", 20 + i * 0.7, "control" if i <= 4 else "treated"])
    book.save(project / "growth_record.xlsx")
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    with zipfile.ZipFile(project / "notebook.docx", "w") as doc:
        doc.writestr(
            "word/document.xml",
            f'<w:document xmlns:w="{w}"><w:body><w:p><w:r><w:t>{NOTE}</w:t></w:r></w:p>'
            "</w:body></w:document>",
        )

    data = root / "library"
    data.mkdir(exist_ok=True)
    db = data / "home.db"
    init_db(db).close()
    conn = home_ops.connect(str(db))
    try:
        home_ops.add_paths(conn, [str(project)])
    finally:
        conn.close()
    home_ops.index_pending(str(db))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
