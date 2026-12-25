"""在 build/ 下生成可双击的“科研之家.app”（启动本仓库 .venv 里的桌面外壳）。

应用只是启动器：仓库挪位置后需重新生成。
"""

from __future__ import annotations

import plistlib
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / "docs" / "design" / "fonts" / "home" / "study.jpg"


def make_icon(target: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        square = Path(tmp) / "square.png"
        subprocess.run(
            ["sips", "-s", "format", "png", "-c", "1024", "1024", str(ART), "--out", str(square)],
            check=True,
            capture_output=True,
        )
        iconset = Path(tmp) / "icon.iconset"
        iconset.mkdir()
        for size in (16, 32, 128, 256, 512):
            for scale in (1, 2):
                px = str(size * scale)
                name = f"icon_{size}x{size}{'@2x' if scale == 2 else ''}.png"
                subprocess.run(
                    ["sips", "-z", px, px, str(square), "--out", str(iconset / name)],
                    check=True,
                    capture_output=True,
                )
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(target)], check=True)


def main() -> None:
    app = ROOT / "build" / "科研之家.app"
    shutil.rmtree(app, ignore_errors=True)
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "Resources").mkdir()
    launcher = app / "Contents" / "MacOS" / "home"
    launcher.write_text(
        f"#!/bin/sh\ncd {shlex.quote(str(ROOT))} && "
        f"exec .venv/bin/python -m provenio.desktop\n",
        encoding="utf-8",
    )
    launcher.chmod(0o755)
    info = {
        "CFBundleName": "科研之家",
        "CFBundleDisplayName": "科研之家",
        "CFBundleIdentifier": "local.provenio.home",
        "CFBundleExecutable": "home",
        "CFBundlePackageType": "APPL",
        "CFBundleIconFile": "icon",
        "NSHighResolutionCapable": True,
    }
    if ART.is_file():
        make_icon(app / "Contents" / "Resources" / "icon.icns")
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(info))
    print(app)


if __name__ == "__main__":
    main()
