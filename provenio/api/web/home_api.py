"""科研之家接口。"""

from __future__ import annotations

import mimetypes
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from provenio.api import home_ops, profile_ops


class AddRequest(BaseModel):
    paths: list[str]


class UndoRequest(BaseModel):
    batch: int


class ProfileRequest(BaseModel):
    profile: dict


class RollbackRequest(BaseModel):
    version: int


class UpdateRequest(BaseModel):
    project: str | None = None
    ftype: str | None = None


def register_home_routes(app: FastAPI, *, db, db_path: str, data_dir: str) -> None:
    def values_for(project: str = "") -> dict:
        return profile_ops.resolve(data_dir, project)["values"]

    def guard(func, *args) -> Any:
        try:
            return func(*args)
        except profile_ops.ProfileError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    def call(func, *args, **kwargs) -> Any:
        conn = db()
        try:
            return func(conn, *args, **kwargs)
        except (home_ops.HomeError, profile_ops.ProfileError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            conn.close()

    def index_later() -> None:
        threading.Thread(target=home_ops.index_pending, args=(db_path,), daemon=True).start()

    def item_path(item_id: int) -> Path:
        conn = db()
        try:
            row = conn.execute("SELECT path FROM home_items WHERE id=?", (item_id,)).fetchone()
        finally:
            conn.close()
        if row is None or not Path(row["path"]).is_file():
            raise HTTPException(status_code=404, detail="文件不在了")
        return Path(row["path"])

    @app.get("/api/home/items", tags=["科研之家"])
    def items() -> dict[str, Any]:
        return call(home_ops.list_items)

    @app.post("/api/home/add", tags=["科研之家"])
    def add(payload: AddRequest) -> dict[str, Any]:
        out = call(home_ops.add_paths, payload.paths, guard(values_for))
        index_later()
        return out

    @app.post("/api/home/undo", tags=["科研之家"])
    def undo(payload: UndoRequest) -> dict[str, Any]:
        return {"removed": call(home_ops.undo_batch, payload.batch)}

    @app.patch("/api/home/items/{item_id}", tags=["科研之家"])
    def update(item_id: int, payload: UpdateRequest) -> dict[str, bool]:
        call(home_ops.update_item, item_id, project=payload.project, ftype=payload.ftype)
        return {"ok": True}

    @app.delete("/api/home/items/{item_id}", tags=["科研之家"])
    def remove(item_id: int) -> dict[str, bool]:
        return {"ok": call(home_ops.remove_item, item_id)}

    @app.post("/api/home/items/{item_id}/reindex", tags=["科研之家"])
    def reindex(item_id: int) -> dict[str, bool]:
        call(home_ops.requeue, item_id)
        index_later()
        return {"ok": True}

    @app.get("/api/home/items/{item_id}/file", tags=["科研之家"])
    def raw_file(item_id: int) -> FileResponse:
        path = item_path(item_id)
        media = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        return FileResponse(path, media_type=media)

    @app.post("/api/home/items/{item_id}/reveal", tags=["科研之家"])
    def reveal(item_id: int) -> dict[str, bool]:
        path = item_path(item_id)
        if sys.platform != "darwin":
            raise HTTPException(status_code=501, detail="“在访达中显示”只支持 macOS")
        subprocess.run(["open", "-R", str(path)], check=False)
        return {"ok": True}

    @app.get("/api/home/search", tags=["科研之家"])
    def search(q: str) -> dict[str, Any]:
        return call(home_ops.search, q, guard(values_for))

    @app.get("/api/home/results", tags=["科研之家"])
    def results() -> dict[str, Any]:
        return call(home_ops.results, values_for)

    def zipped(data: bytes, filename: str) -> Response:
        return Response(
            data,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/api/home/export/results", tags=["科研之家"])
    def export_results(ids: str) -> Response:
        try:
            run_ids = [int(x) for x in ids.split(",") if x]
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="结果编号不对") from exc
        return zipped(call(home_ops.export_results, run_ids, values_for), "results.zip")

    @app.get("/api/home/export/project", tags=["科研之家"])
    def export_project(name: str) -> Response:
        values = guard(values_for, name)
        return zipped(call(home_ops.export_project, name, values), "handover.zip")

    @app.get("/api/home/health", tags=["科研之家"])
    def health() -> dict[str, Any]:
        return call(home_ops.health)

    @app.get("/api/home/profile", tags=["科研之家"])
    def profile() -> dict[str, Any]:
        current = guard(profile_ops.load, data_dir)
        return {
            "profile": current.model_dump(),
            "schema": profile_ops.Profile.model_json_schema(),
            "versions": profile_ops.versions(data_dir),
        }

    @app.put("/api/home/profile", tags=["科研之家"])
    def save_profile(payload: ProfileRequest) -> dict[str, Any]:
        return guard(profile_ops.save, data_dir, payload.profile)

    @app.get("/api/home/profile/diff", tags=["科研之家"])
    def profile_diff(old: int, new: int) -> dict[str, str]:
        return {"diff": guard(profile_ops.diff, data_dir, old, new)}

    @app.post("/api/home/profile/rollback", tags=["科研之家"])
    def profile_rollback(payload: RollbackRequest) -> dict[str, Any]:
        return guard(profile_ops.rollback, data_dir, payload.version)
