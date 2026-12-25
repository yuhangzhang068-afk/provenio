/** 数据工作台（PW-W1）：拖进一张表 → 表格预览、自动画像、样本表编辑、元数据与存放位置、版本与哈希。 */

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../api/client";
import type { DatasetDetail, DatasetVersionDetail, DatasetVersionSummary } from "../api/client";
import { Badge, Empty, ErrorBox, Loading, Section, Tile } from "../components/Bits";
import { ConsistencyBadge } from "../components/Consistency";
import { FileDrop } from "../components/Controls";
import { PublicDatasets } from "../components/PublicDatasets";
import { navigate, useHashQuery } from "../router";

type ProfileColumn = {
  name?: string;
  dtype?: string;
  missing?: number;
  missing_rate?: number;
  unique?: number;
  min?: number | null;
  max?: number | null;
  mean?: number | null;
  median?: number | null;
  std?: number | null;
  top?: { value?: string; count?: number }[];
};

type GroupBalance = {
  column?: string;
  groups?: { value?: string; count?: number }[];
  min?: number;
  max?: number;
  ratio?: number | null;
  balanced?: boolean;
};

type ProfileShape = {
  rows?: number;
  cols?: number;
  missing_cells?: number;
  missing_rate?: number;
  columns?: ProfileColumn[];
  group_balance?: GroupBalance[];
};

const DTYPE_LABEL: Record<string, string> = {
  numeric: "数值",
  categorical: "分组/文本",
  boolean: "布尔",
  datetime: "日期",
};

function numOrNull(raw: string | null): number | null {
  if (!raw) return null;
  const value = Number(raw);
  return Number.isFinite(value) ? value : null;
}

function fmtNum(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  if (Number.isInteger(value)) return String(value);
  return Number(value.toFixed(4)).toString();
}

function columnStat(col: ProfileColumn): string {
  if (col.dtype === "numeric") {
    return `${fmtNum(col.min)} ~ ${fmtNum(col.max)}，均值 ${fmtNum(col.mean)}，标准差 ${fmtNum(col.std)}`;
  }
  const top = (col.top ?? [])
    .map((item) => `${item.value ?? "—"} ×${item.count ?? 0}`)
    .join("，");
  return top || "—";
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export default function DataPage() {
  const query = useHashQuery();
  const qs = query.toString();
  const client = useQueryClient();

  const [selectedId, setSelectedId] = useState<number | null>(() => numOrNull(query.get("id")));
  const [versionId, setVersionId] = useState<number | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);

  useEffect(() => {
    const id = numOrNull(new URLSearchParams(qs).get("id"));
    if (id !== null) {
      setSelectedId(id);
      setVersionId(null);
    }
  }, [qs]);

  const list = useQuery({ queryKey: ["datasets"], queryFn: api.datasets });
  const detail = useQuery({
    queryKey: ["dataset", selectedId, versionId],
    queryFn: () => api.dataset(selectedId as number, versionId),
    enabled: selectedId !== null,
  });

  useEffect(() => {
    if (selectedId === null && list.data && list.data.items.length > 0) {
      setSelectedId(list.data.items[0].id);
    }
  }, [list.data, selectedId]);

  const refresh = () => {
    void client.invalidateQueries({ queryKey: ["datasets"] });
    void client.invalidateQueries({ queryKey: ["dataset"] });
    void client.invalidateQueries({ queryKey: ["jobs"] });
    void client.invalidateQueries({ queryKey: ["consistency-status"] });
  };

  const upload = useMutation({
    mutationFn: api.uploadDataset,
    onSuccess: (data) => {
      setSelectedId(data.id);
      setVersionId(null);
      setEditing(false);
      const current = data.current;
      setNotice(
        `已登记「${data.name}」：${current?.rows ?? 0} 行 × ${current?.cols ?? 0} 列，` +
          `sha256 ${String(current?.sha256 ?? "").slice(0, 12)}…`,
      );
      refresh();
    },
  });

  const handleFile = (file: File | null | undefined) => {
    if (!file) return;
    setNotice(null);
    upload.reset();
    const reader = new FileReader();
    reader.onload = () => {
      const raw = String(reader.result ?? "");
      const base64 = raw.includes(",") ? raw.split(",", 2)[1] : raw;
      upload.mutate({ filename: file.name, content_base64: base64 });
    };
    reader.onerror = () => upload.reset();
    reader.readAsDataURL(file);
  };

  const items = list.data?.items ?? [];
  const meta = detail.data;
  const current = meta?.current ?? null;
  const profile = (current?.profile ?? {}) as ProfileShape;
  const versions = meta?.versions ?? [];
  const latestNo = versions.reduce((max, item) => Math.max(max, item.version_no), 0);
  const isLatest = current ? current.version_no === latestNo : false;
  const grid = (meta?.grid ?? null) as {
    columns?: string[];
    rows?: (string | number | null)[][];
    total_rows?: number;
    truncated?: boolean;
  } | null;
  const gridColumns = grid?.columns ?? [];
  const gridRows = grid?.rows ?? [];

  return (
    <>
      <Section
        title="数据工作台"
        hint="把表格拖进来即可查看画像；版本、哈希与存放位置自动记账"
      >
        <div className="toolbar" style={{ marginBottom: 10 }}>
          <button className="btn btn--sm" type="button" onClick={() => navigate("/files")}>
            文件区（脚本 / 数据 / 图表 / 报告 / 临时）→
          </button>
        </div>
        <PublicDatasets />
        <div className="data-layout">
          <div className="data-side">
            <FileDrop
              className="dropzone"
              accept=".csv,.tsv,.txt,.xlsx"
              testId="data-file"
              disabled={upload.isPending}
              onFile={handleFile}
              title={upload.isPending ? "正在读取并画像…" : "拖进一张表，或点这里选择文件"}
              hint="支持 csv / tsv / xlsx，单文件不超过 20 MB"
            />
            {upload.error ? <ErrorBox error={upload.error} /> : null}

            <div className="side__title" style={{ marginTop: 4 }}>
              数据集（{items.length}）
            </div>
            {list.isLoading ? <Loading rows={3} /> : null}
            {items.length === 0 ? (
              <div className="note">还没有数据集。上传第一张表后会出现在这里。</div>
            ) : (
              <div className="dataset-list">
                {items.map((item) => (
                  <button
                    key={item.id}
                    className="dataset-item"
                    type="button"
                    aria-current={item.id === selectedId ? "true" : undefined}
                    onClick={() => {
                      setSelectedId(item.id);
                      setVersionId(null);
                      setEditing(false);
                      setNotice(null);
                    }}
                  >
                    <span className="dataset-item__name">{item.name}</span>
                    <span className="dataset-item__meta">
                      {item.current
                        ? `${item.current.rows}×${item.current.cols} · v${item.version_count} · ${item.current.format}`
                        : "无版本"}
                      {item.is_offline ? " · 离线" : ""}
                    </span>
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="data-main">
            {notice ? (
              <div className="note" style={{ marginBottom: 12 }}>
                {notice}
              </div>
            ) : null}
            {selectedId === null ? (
              <Empty>
                把一张表拖进左侧虚线框：系统会读出它的行列数、每一列的类型、缺失与分组均衡，并保存版本与哈希。
              </Empty>
            ) : detail.isLoading ? (
              <Loading rows={4} />
            ) : detail.error ? (
              <ErrorBox error={detail.error} />
            ) : meta ? (
              <>
                <div className="dataset-head">
                  <div>
                    <h2 className="section__title">{meta.name}</h2>
                    <div className="dataset-head__meta">
                      {current ? (
                        <>
                          <Badge tone="verified">v{current.version_no}</Badge>
                          <ConsistencyBadge kind="datasets" id={meta.id} />
                          <span className="mono">{current.filename}</span>
                          <span>
                            {current.rows} 行 × {current.cols} 列
                          </span>
                          <span className="mono" title={current.sha256}>
                            sha256 {current.sha256.slice(0, 12)}…
                          </span>
                          <span>{formatSize(current.size_bytes)}</span>
                        </>
                      ) : null}
                      {meta.is_offline ? <Badge tone="unverified">离线存放</Badge> : null}
                      {meta.storage_location ? <span>位置：{meta.storage_location}</span> : null}
                    </div>
                  </div>
                  <div className="toolbar">
                    {versions.length > 1 ? (
                      <select
                        aria-label="切换版本"
                        value={current?.id ?? ""}
                        onChange={(event) => {
                          const id = Number(event.target.value);
                          setVersionId(id === versions[0]?.id ? null : id);
                          setEditing(false);
                        }}
                      >
                        {versions.map((item) => (
                          <option key={item.id} value={item.id}>
                            v{item.version_no}（{item.source === "edit" ? "编辑" : "上传"} ·{" "}
                            {item.created_at.slice(0, 16).replace("T", " ")}）
                          </option>
                        ))}
                      </select>
                    ) : null}
                    <button
                      className="btn btn--primary btn--sm"
                      type="button"
                      onClick={() => navigate(`/figures?dataset=${meta.id}`)}
                    >
                      用这张表出图
                    </button>
                  </div>
                </div>

                {current ? (
                  <>
                    <div className="tiles">
                      <Tile
                        label="行 × 列"
                        value={`${current.rows} × ${current.cols}`}
                        delta={`格式 ${current.format.toUpperCase()}`}
                      />
                      <Tile
                        label="缺失单元格"
                        value={profile.missing_cells ?? 0}
                        delta={`${(((profile.missing_rate ?? 0) as number) * 100).toFixed(1)}%`}
                      />
                      <Tile
                        label="分组均衡"
                        value={`${(profile.group_balance ?? []).filter((b) => b.balanced).length} / ${(profile.group_balance ?? []).length}`}
                        delta={
                          (profile.group_balance ?? []).length > 0
                            ? (profile.group_balance ?? [])
                                .slice(0, 2)
                                .map(
                                  (b) =>
                                    `${b.column ?? ""} 最大/最小 ${b.ratio ?? "—"}`,
                                )
                                .join(" · ")
                            : "没有 2–12 类的分组列"
                        }
                      />
                      <Tile
                        label="数值列"
                        value={(profile.columns ?? []).filter((c) => c.dtype === "numeric").length}
                        delta={`共 ${profile.columns?.length ?? 0} 列`}
                      />
                    </div>

                    <Section title="列画像" hint="类型、缺失、唯一值与统计">
                      <div className="table-scroll" tabIndex={0}><table className="table">
                        <thead>
                          <tr>
                            <th>列</th>
                            <th>类型</th>
                            <th>缺失</th>
                            <th>唯一值</th>
                            <th>统计</th>
                          </tr>
                        </thead>
                        <tbody>
                          {(profile.columns ?? []).map((col) => (
                            <tr key={col.name}>
                              <td>
                                <strong>{col.name}</strong>
                              </td>
                              <td>
                                <span className="result__kind">
                                  {DTYPE_LABEL[col.dtype ?? ""] ?? col.dtype ?? "—"}
                                </span>
                              </td>
                              <td className="num">{col.missing ?? 0}</td>
                              <td className="num">{col.unique ?? 0}</td>
                              <td className="result__snippet">{columnStat(col)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table></div>
                      {(profile.group_balance ?? []).length > 0 ? (
                        <div className="balance-list">
                          {(profile.group_balance ?? []).map((item) => (
                            <div key={item.column} className="balance-item">
                              <span>
                                <strong>{item.column}</strong>：
                                {(item.groups ?? [])
                                  .map((g) => `${g.value ?? "—"} ${g.count ?? 0}`)
                                  .join(" · ")}
                              </span>
                              <Badge tone={item.balanced ? "verified" : "draft"}>
                                {item.balanced
                                  ? `均衡（最大/最小 ${item.ratio ?? "—"}）`
                                  : `不均衡（最大/最小 ${item.ratio ?? "—"}）`}
                              </Badge>
                            </div>
                          ))}
                        </div>
                      ) : null}
                    </Section>

                    <Section
                      title="表格预览"
                      hint={
                        grid
                          ? grid.truncated
                            ? `显示前 ${gridRows.length} 行，共 ${grid.total_rows} 行`
                            : `共 ${grid.total_rows} 行`
                          : undefined
                      }
                    >
                      {grid ? (
                        editing && current ? (
                          <TableEditor
                            key={current.id}
                            datasetId={meta.id}
                            columns={gridColumns}
                            rows={gridRows}
                            onCancel={() => setEditing(false)}
                            onSaved={(updated) => {
                              setEditing(false);
                              setVersionId(null);
                              const saved = updated.current;
                              setNotice(
                                `已保存为新版本 v${saved?.version_no ?? "?"}：${saved?.rows ?? 0} 行 × ${saved?.cols ?? 0} 列，sha256 ${String(saved?.sha256 ?? "").slice(0, 12)}…`,
                              );
                              refresh();
                            }}
                          />
                        ) : (
                          <>
                            <div className="toolbar" style={{ marginBottom: 8 }}>
                              <button
                                className="btn btn--sm"
                                type="button"
                                disabled={!isLatest || current.rows > 500}
                                title={
                                  !isLatest
                                    ? "请切到最新版本后再编辑"
                                    : current.rows > 500
                                      ? "超过 500 行，请直接上传新文件"
                                      : undefined
                                }
                                onClick={() => setEditing(true)}
                              >
                                编辑样本表 / 表格
                              </button>
                              <span className="note">
                                编辑会生成新版本并保留旧版本与哈希；在线编辑最多 500 行
                              </span>
                            </div>
                            <div className="table-scroll" tabIndex={0}>
                              <div className="table-scroll" tabIndex={0}><table className="table">
                                <thead>
                                  <tr>
                                    {gridColumns.map((col) => (
                                      <th key={col}>{col}</th>
                                    ))}
                                  </tr>
                                </thead>
                                <tbody>
                                  {gridRows.map((row, rowIndex) => (
                                    <tr key={rowIndex}>
                                      {row.map((cell, cellIndex) => (
                                        <td key={cellIndex}>
                                          {cell === null || cell === undefined ? (
                                            <span className="result__kind">缺失</span>
                                          ) : (
                                            String(cell)
                                          )}
                                        </td>
                                      ))}
                                    </tr>
                                  ))}
                                </tbody>
                              </table></div>
                            </div>
                          </>
                        )
                      ) : (
                        <Empty>数据文件已不在本机，无法预览。</Empty>
                      )}
                    </Section>
                  </>
                ) : (
                  <Empty>这个数据集还没有版本。</Empty>
                )}

                <div className="split" style={{ marginTop: 16 }}>
                  <MetadataForm
                    key={`${meta.id}-${meta.updated_at}`}
                    dataset={meta}
                    onSaved={(updated) => {
                      setNotice(`已保存「${updated.name}」的元数据。`);
                      refresh();
                    }}
                  />
                  <Section title="版本与哈希" hint={`共 ${versions.length} 个版本`}>
                    <VersionList
                      versions={versions}
                      current={current}
                      onSelect={(id) => {
                        setVersionId(id === versions[0]?.id ? null : id);
                        setEditing(false);
                      }}
                      latestNo={latestNo}
                    />
                  </Section>
                </div>
              </>
            ) : null}
          </div>
        </div>
      </Section>
    </>
  );
}

function TableEditor({
  datasetId,
  columns,
  rows,
  onCancel,
  onSaved,
}: {
  datasetId: number;
  columns: string[];
  rows: (string | number | null)[][];
  onCancel: () => void;
  onSaved: (detail: DatasetDetail) => void;
}) {
  const [cols, setCols] = useState<string[]>(columns);
  const [data, setData] = useState<(string | number | null)[][]>(
    rows.map((row) => [...row]),
  );
  const save = useMutation({
    mutationFn: () =>
      api.updateDatasetRows(datasetId, {
        columns: cols,
        rows: data.map((row) => row.map((cell) => (cell === "" ? null : cell))),
        note: "在线编辑",
      }),
    onSuccess: onSaved,
  });

  const setCell = (rowIndex: number, colIndex: number, value: string) => {
    setData((prev) =>
      prev.map((row, r) =>
        r === rowIndex ? row.map((cell, c) => (c === colIndex ? value : cell)) : row,
      ),
    );
  };

  return (
    <div>
      <div className="toolbar" style={{ marginBottom: 8 }}>
        <button
          className="btn btn--primary btn--sm"
          type="button"
          disabled={save.isPending}
          onClick={() => save.mutate()}
        >
          {save.isPending ? "保存中…" : "保存为新版本"}
        </button>
        <button className="btn btn--ghost btn--sm" type="button" onClick={onCancel}>
          取消
        </button>
        <button
          className="btn btn--sm"
          type="button"
          onClick={() => setData((prev) => [...prev, cols.map(() => "")])}
        >
          添加一行
        </button>
        <button
          className="btn btn--sm"
          type="button"
          onClick={() => {
            setCols((prev) => [...prev, `新列${prev.length + 1}`]);
            setData((prev) => prev.map((row) => [...row, ""]));
          }}
        >
          添加一列
        </button>
      </div>
      {save.error ? <ErrorBox error={save.error} /> : null}
      <div className="table-scroll" tabIndex={0}>
        <table className="table editgrid">
          <thead>
            <tr>
              {cols.map((col, colIndex) => (
                <th key={colIndex}>
                  <input
                    type="text"
                    value={col}
                    aria-label="列名"
                    onChange={(event) =>
                      setCols((prev) =>
                        prev.map((name, index) =>
                          index === colIndex ? event.target.value : name,
                        ),
                      )
                    }
                  />
                </th>
              ))}
              <th />
            </tr>
          </thead>
          <tbody>
            {data.map((row, rowIndex) => (
              <tr key={rowIndex}>
                {row.map((cell, colIndex) => (
                  <td key={colIndex}>
                    <input
                      type="text"
                      value={cell === null || cell === undefined ? "" : String(cell)}
                      onChange={(event) => setCell(rowIndex, colIndex, event.target.value)}
                    />
                  </td>
                ))}
                <td>
                  <button
                    className="btn btn--ghost btn--sm"
                    type="button"
                    onClick={() => setData((prev) => prev.filter((_, index) => index !== rowIndex))}
                  >
                    删行
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function MetadataForm({
  dataset,
  onSaved,
}: {
  dataset: DatasetDetail;
  onSaved: (detail: DatasetDetail) => void;
}) {
  const [form, setForm] = useState({
    name: dataset.name,
    description: dataset.description,
    batch: dataset.batch,
    collected_at: dataset.collected_at,
    storage_location: dataset.storage_location,
    is_offline: dataset.is_offline,
  });
  const save = useMutation({
    mutationFn: () => api.updateDataset(dataset.id, form),
    onSuccess: onSaved,
  });
  const field = (key: keyof typeof form) => ({
    value: String(form[key] ?? ""),
    onChange: (event: React.ChangeEvent<HTMLInputElement>) =>
      setForm((prev) => ({ ...prev, [key]: event.target.value })),
  });
  return (
    <Section title="元数据与存放位置" hint="批次、采集日期、外置盘位置与离线标记">
      <form
        className="meta-form"
        onSubmit={(event) => {
          event.preventDefault();
          save.mutate();
        }}
      >
        <label>
          名称
          <input type="text" {...field("name")} required />
        </label>
        <label>
          说明
          <input type="text" placeholder="样本来源、处理方式等" {...field("description")} />
        </label>
        <div className="meta-form__row">
          <label>
            批次
            <input type="text" placeholder="如 B2026-01" {...field("batch")} />
          </label>
          <label>
            采集日期
            <input type="text" placeholder="如 2026-12-01" {...field("collected_at")} />
          </label>
        </div>
        <label>
          存放位置
          <input
            type="text"
            placeholder="本地目录或外置盘名称"
            {...field("storage_location")}
          />
        </label>
        <label className="check-row">
          <input
            type="checkbox"
            checked={form.is_offline}
            onChange={(event) =>
              setForm((prev) => ({ ...prev, is_offline: event.target.checked }))
            }
          />
          <span>存放在外置盘 / 离线卷（界面标为「离线存放」）</span>
        </label>
        {save.error ? <ErrorBox error={save.error} /> : null}
        <div className="toolbar">
          <button className="btn btn--primary btn--sm" type="submit" disabled={save.isPending}>
            {save.isPending ? "保存中…" : "保存元数据"}
          </button>
        </div>
      </form>
    </Section>
  );
}

function VersionList({
  versions,
  current,
  latestNo,
  onSelect,
}: {
  versions: DatasetVersionSummary[];
  current: DatasetVersionDetail | null;
  latestNo: number;
  onSelect: (id: number) => void;
}) {
  if (versions.length === 0) return <Empty>暂无版本记录。</Empty>;
  return (
    <div className="table-scroll" tabIndex={0}><table className="table">
      <thead>
        <tr>
          <th>版本</th>
          <th>文件</th>
          <th>来源</th>
          <th>形状</th>
          <th>sha256</th>
          <th>时间</th>
          <th />
        </tr>
      </thead>
      <tbody>
        {versions.map((item) => (
          <tr key={item.id}>
            <td className="num">
              v{item.version_no}
              {item.version_no === latestNo ? (
                <span className="result__kind"> 最新</span>
              ) : null}
            </td>
            <td className="mono">{item.filename}</td>
            <td>{item.source === "edit" ? `编辑：${item.note || "在线编辑"}` : "上传"}</td>
            <td className="num">
              {item.rows}×{item.cols}
            </td>
            <td className="mono" title={item.sha256}>
              {item.sha256.slice(0, 10)}…
            </td>
            <td>{item.created_at.slice(0, 16).replace("T", " ")}</td>
            <td>
              {current?.id === item.id ? (
                <span className="result__kind">查看中</span>
              ) : (
                <button
                  className="btn btn--ghost btn--sm"
                  type="button"
                  onClick={() => onSelect(item.id)}
                >
                  查看
                </button>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table></div>
  );
}