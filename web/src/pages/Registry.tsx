/** 数据登记簿：批次、日期、样本数、校验和、存放位置、来源与许可；一键登记、公开数据集导入、老师项目站点导出。 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { s5api } from "../api/s5";
import { Badge, Empty, ErrorBox, Loading, Section, Tile } from "../components/Bits";
import { DatePicker, FileDrop } from "../components/Controls";

async function fileToBase64(file: File): Promise<string> {
  const buf = new Uint8Array(await file.arrayBuffer());
  let binary = "";
  for (let i = 0; i < buf.length; i += 1) binary += String.fromCharCode(buf[i]);
  return btoa(binary);
}

const STORAGE_KIND: Record<string, string> = { local: "本机", external: "外置卷", cloud: "云盘" };

export default function RegistryPage() {
  const qc = useQueryClient();
  const registry = useQuery({ queryKey: ["s5-registry"], queryFn: s5api.registry });
  const [name, setName] = useState("");
  const [batch, setBatch] = useState("");
  const [date, setDate] = useState("");
  const [location, setLocation] = useState("");
  const [storageKind, setStorageKind] = useState("local");
  const [offline, setOffline] = useState(false);
  const [source, setSource] = useState("");
  const [license, setLicense] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [accession, setAccession] = useState("");
  const [localDir, setLocalDir] = useState("");
  const [pubName, setPubName] = useState("");
  const [pubLicense, setPubLicense] = useState("");
  const [site, setSite] = useState<{ site_url: string; zip_url: string; figure_count: number; dataset_count: number; run_count: number } | null>(null);

  const refresh = () => qc.invalidateQueries({ queryKey: ["s5-registry"] });
  const regBatch = useMutation({
    mutationFn: async () => {
      if (!file || !name.trim()) throw new Error("请选择文件并填写名称");
      const content_base64 = await fileToBase64(file);
      return s5api.registerBatch({
        filename: file.name,
        content_base64,
        name: name.trim(),
        batch,
        collected_at: date,
        storage_location: location,
        storage_kind: storageKind,
        is_offline: offline,
        source,
        license,
      });
    },
    onSuccess: (res) => {
      setMessage(`已登记 ${res.dataset.name}（#${res.dataset.id}）并生成来源卡`);
      setError("");
      refresh();
    },
    onError: (e: Error) => setError(e.message),
  });
  const importPub = useMutation({
    mutationFn: () =>
      s5api.importPublic({
        accession: accession.trim(),
        local_dir: localDir.trim(),
        name: pubName.trim(),
        license: pubLicense.trim(),
      }),
    onSuccess: (res) => {
      setMessage(res.message || `已登记 ${res.datasets?.length ?? 0} 个公开数据集文件`);
      setError("");
      refresh();
    },
    onError: (e: Error) => setError(e.message),
  });
  const exportSite = useMutation({
    mutationFn: () => s5api.exportTeacherSite(),
    onSuccess: (res) => {
      setSite(res);
      setError("");
    },
    onError: (e: Error) => setError(e.message),
  });

  if (registry.isLoading) return <Loading rows={5} />;
  if (registry.error) return <ErrorBox error={registry.error} />;
  const data = registry.data!;

  return (
    <>
      <Section title="数据登记簿" hint="每个批次有日期、样本数、校验和与存放位置">
        <div className="tiles">
          <Tile label="数据批次" value={String(data.count)} delta="按当前版本统计" />
          <Tile label="重复文件" value={String(data.duplicate_count)} delta="sha256 相同" />
          <Tile label="孤儿文件" value={String(data.orphan_count)} delta="存放目录里未登记的表格" />
          <Tile label="来源卡" value={String(data.source_cards.length)} delta="自动生成" />
        </div>
        {message ? <div className="note" data-testid="registry-message">{message}</div> : null}
        {error ? <ErrorBox error={new Error(error)} /> : null}
        <div className="seal-custody" style={{ marginTop: 12 }}>
        <div className="card">
          <div className="table-scroll" tabIndex={0}>
            <table className="table">
              <thead>
                <tr>
                  <th>名称</th><th>批次</th><th>日期</th><th className="num">样本数</th><th>校验和</th><th>存放位置</th><th>类型</th><th>来源 / 许可</th><th className="num">版本</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((d) => (
                  <tr key={d.id}>
                    <td>{d.name}</td>
                    <td>{d.batch || "—"}</td>
                    <td>{d.collected_at || "—"}</td>
                    <td className="num">{d.samples}</td>
                    <td style={{ fontFamily: "var(--font-mono)", fontSize: 11 }}>{d.checksum ? d.checksum.slice(0, 10) : "—"}</td>
                    <td>{d.storage_location || "—"}</td>
                    <td>{STORAGE_KIND[d.storage_kind] ?? d.storage_kind} {d.is_offline ? <Badge tone="warn">离线</Badge> : null}</td>
                    <td>{d.source || "—"}{d.license ? ` / ${d.license}` : ""}</td>
                    <td className="num">{d.version_count}</td>
                  </tr>
                ))}
                {data.items.length === 0 ? <tr><td colSpan={9}><Empty>还没有登记数据批次。</Empty></td></tr> : null}
              </tbody>
            </table>
          </div>
        </div>
        <aside className="card card--pad" data-testid="registry-custody">
          <div className="insp-label">监管链 · CHAIN OF CUSTODY</div>
          <ol className="seal-custody__rail">
            {(data.items.length > 0 ? data.items.slice(0, 4) : []).map((d) => (
              <li key={`chain-${d.id}`}>
                <strong className="mono">{d.batch || `#${d.id}`}</strong> {d.name}
                <div className="note">
                  登记 {d.collected_at || "—"} · 校验 {(d.checksum || "").slice(0, 8) || "—"} ·{" "}
                  {STORAGE_KIND[d.storage_kind] ?? d.storage_kind} {d.storage_location || ""}
                  {d.is_offline ? " · 离线" : ""}
                </div>
              </li>
            ))}
            {data.items.length === 0 ? (
              <li className="note">登记第一个批次后，这里显示登记 → 校验和 → 存放位置 → 被引用。</li>
            ) : null}
            <li>
              <strong>下游引用</strong>
              <div className="note">
                {data.items.reduce((sum, d) => sum + (d.version_count ?? 0), 0)} 个版本 ·{" "}
                {data.duplicate_count} 组重复 · {data.source_cards.length} 张来源卡
              </div>
            </li>
          </ol>
        </aside>
        </div>
      </Section>

      <Section title="一键登记新批次" hint="选文件、填批次/日期/存放位置/来源，自动算校验和并生成来源卡">
        <div className="panel" style={{ padding: 12, display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(180px,1fr))", gap: 10 }}>
          <div className="field" style={{ gridColumn: "span 2" }}>
            <span className="field__label">数据文件（csv/tsv/xlsx）</span>
            <FileDrop
              accept=".csv,.tsv,.txt,.xlsx"
              testId="registry-file"
              file={file}
              onFile={setFile}
              title="拖进一张表，或点击选择文件"
              hint="支持 csv / tsv / xlsx，显示文件名与大小"
              compact
            />
          </div>
          <label className="field"><span className="field__label">名称</span><input type="text" value={name} data-testid="registry-name" onChange={(e) => setName(e.target.value)} placeholder="如：PRJ 行为学批次 3" /></label>
          <label className="field"><span className="field__label">批次</span><input type="text" value={batch} onChange={(e) => setBatch(e.target.value)} placeholder="B-20261217" /></label>
          <div className="field">
            <span className="field__label">日期</span>
            <DatePicker value={date} onChange={setDate} testId="registry-date" />
          </div>
          <label className="field"><span className="field__label">存放位置</span><input type="text" value={location} onChange={(e) => setLocation(e.target.value)} placeholder="外置卷 / 云盘目录" /></label>
          <label className="field"><span className="field__label">存放类型</span><select value={storageKind} onChange={(e) => setStorageKind(e.target.value)}><option value="local">本机</option><option value="external">外置卷</option><option value="cloud">云盘</option></select></label>
          <label className="field"><span className="field__label">来源</span><input type="text" value={source} onChange={(e) => setSource(e.target.value)} placeholder="自采 / GEO 编号" /></label>
          <label className="field"><span className="field__label">许可证</span><input type="text" value={license} onChange={(e) => setLicense(e.target.value)} placeholder="CC-BY-4.0" /></label>
          <label className="field" style={{ flexDirection: "row", alignItems: "center", gap: 6 }}><input type="checkbox" checked={offline} onChange={(e) => setOffline(e.target.checked)} /><span>离线卷标「离线」</span></label>
        </div>
        <div style={{ marginTop: 10 }}>
          <button className="btn btn--primary" type="button" data-testid="registry-submit" disabled={regBatch.isPending} onClick={() => regBatch.mutate()}>登记批次</button>
        </div>
      </Section>

      <Section title="导入公开数据集" hint="GEO 编号 & 本地文件夹 → 登记 → 生成来源卡；仅登记本地已有文件，不下载大文件">
        <div className="panel" style={{ padding: 12, display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(180px,1fr))", gap: 10 }}>
          <label className="field"><span className="field__label">GEO 编号</span><input type="text" value={accession} data-testid="public-accession" onChange={(e) => setAccession(e.target.value)} placeholder="GSE123456" /></label>
          <label className="field"><span className="field__label">本地文件夹（已下载数据）</span><input type="text" value={localDir} onChange={(e) => setLocalDir(e.target.value)} placeholder="留空则只生成待下载来源卡" /></label>
          <label className="field"><span className="field__label">名称</span><input type="text" value={pubName} onChange={(e) => setPubName(e.target.value)} /></label>
          <label className="field"><span className="field__label">许可证</span><input type="text" value={pubLicense} onChange={(e) => setPubLicense(e.target.value)} placeholder="CC0 / GEO 条款" /></label>
        </div>
        <div style={{ marginTop: 10 }}>
          <button className="btn" type="button" data-testid="public-import-submit" disabled={importPub.isPending} onClick={() => importPub.mutate()}>导入并生成来源卡</button>
        </div>
      </Section>

      <Section title="重复、孤儿与来源卡" hint="重复按 sha256 判断；孤儿仅只读列出存放目录中的表格">
        <div className="card card--pad">
          <b>重复文件（{data.duplicate_count}）</b>
          {data.duplicates.length === 0 ? <div className="note">没有重复文件。</div> : data.duplicates.map((d) => <div key={d.sha256} className="note">{d.sha256.slice(0, 10)}：{(d.files ?? []).map((f) => `${f.dataset_name} v${f.version_no} ${f.filename}`).join("、")}</div>)}
        </div>
        <div className="card card--pad" style={{ marginTop: 10 }}>
          <b>孤儿文件（{data.orphan_count}）</b>
          {data.orphans.length === 0 ? <div className="note">存放目录里没有未登记表格。</div> : data.orphans.slice(0, 10).map((o) => <div key={o.path} className="note">{o.path}</div>)}
        </div>
        <div className="card card--pad" style={{ marginTop: 10 }}>
          <b>来源卡（{data.source_cards.length}）</b>
          {data.source_cards.length === 0 ? <div className="note">导入或登记批次后自动生成。</div> : data.source_cards.map((c) => <div key={c.id} className="note">#{c.id} {c.title} — {String(c.summary ?? c.body ?? "").slice(0, 180)}</div>)}
        </div>
      </Section>

      <Section title="老师项目站点" hint="只读静态 HTML 包：数据、分析、图件与数字绑定状态，不含原始数据">
        <button className="btn btn--primary" type="button" data-testid="teacher-site-export" disabled={exportSite.isPending} onClick={() => exportSite.mutate()}>导出老师站点</button>
        {site ? (
          <div className="card card--pad" style={{ marginTop: 10 }} data-testid="teacher-site-result">
            <div>已生成：{site.dataset_count} 个数据集 · {site.run_count} 次分析 · {site.figure_count} 张图</div>
            <div style={{ display: "flex", gap: 10, marginTop: 8 }}>
              <a className="btn btn--sm" href={site.site_url} target="_blank" rel="noreferrer">打开只读站点</a>
              <a className="btn btn--sm" href={site.zip_url}>下载静态 HTML 包（zip）</a>
            </div>
          </div>
        ) : null}
      </Section>
    </>
  );
}
