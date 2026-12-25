/** 运行分析极薄页：选数据 → 数据轮廓 → 调 OmicsFlow → 打开交付包。 */

import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { s5api } from "../api/s5";
import { Badge, ErrorBox, Loading, Section } from "../components/Bits";

const GATE_LABEL: Record<string, string> = { passed: "通过", warnings: "有提示", failed: "未通过" };

function formatSize(size: number): string {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

function packageFileUrl(runId: number, relPath: string): string {
  const encoded = relPath.split("/").map(encodeURIComponent).join("/");
  return `/api/omicsflow/runs/${runId}/package/${encoded}`;
}

export default function ModalitiesPage() {
  const [modality, setModality] = useState("microbiome_16s");
  const [inputPath, setInputPath] = useState("");
  const [groupColumn, setGroupColumn] = useState("");
  const [error, setError] = useState("");

  const modalities = useQuery({ queryKey: ["s5-modalities"], queryFn: s5api.modalities });
  const publicSample = useQuery({ queryKey: ["d2-public-sample"], queryFn: s5api.publicSample });

  const profile = useMutation({
    mutationFn: () => {
      if (!inputPath.trim()) throw new Error("请先填写或选择本地数据目录");
      return s5api.profileInput({
        input_path: inputPath.trim(),
        group_column: groupColumn.trim(),
      });
    },
    onSuccess: (res) => {
      setError("");
      if (res.group_column && !groupColumn.trim()) setGroupColumn(res.group_column);
    },
    onError: (e: Error) => setError(e.message),
  });

  const run = useMutation({
    mutationFn: () => {
      if (!inputPath.trim()) throw new Error("请先填写或选择本地数据目录");
      return s5api.modalityRun({
        modality,
        input_path: inputPath.trim(),
        group_column: groupColumn.trim() || profile.data?.group_column || "",
        gate: null,
      });
    },
    onSuccess: () => setError(""),
    onError: (e: Error) => setError(e.message),
  });

  const result = run.data;
  const packageInfo = useQuery({
    queryKey: ["d2-package", result?.run_id],
    queryFn: () => s5api.packageInfo(result!.run_id),
    enabled: Boolean(result?.run_id),
  });
  const profileData = profile.data;

  function usePublicSample() {
    const sample = publicSample.data;
    if (!sample?.available) return;
    setModality("microbiome_16s");
    setInputPath(sample.path);
    setGroupColumn("");
    setError("");
    profile.reset();
    run.reset();
  }

  return (
    <>
      <Section title="运行分析" hint="不自写算法：选数据 → 数据轮廓 → OmicsFlow CLI → 交付包">
        <div className="seal-pipeline" aria-label="运行分析步骤">
          <div className="seal-pipeline__stage" data-state={inputPath.trim() ? "done" : "idle"}>
            <div className="seal-pipeline__no">01</div>
            <div className="seal-pipeline__label">选数据</div>
            <div className="note">{inputPath.trim() ? "本地目录已选" : "等待输入目录"}</div>
          </div>
          <div
            className="seal-pipeline__stage"
            data-state={profile.isPending ? "active" : profileData?.ready ? "done" : profileData ? "warn" : "idle"}
          >
            <div className="seal-pipeline__no">02</div>
            <div className="seal-pipeline__label">数据轮廓</div>
            <div className="note">
              {profile.isPending ? "检查中…" : profileData ? (profileData.ready ? "可运行" : "需修正") : "表/样本/分组"}
            </div>
          </div>
          <div
            className="seal-pipeline__stage"
            data-state={run.isPending ? "active" : result ? "done" : "idle"}
          >
            <div className="seal-pipeline__no">03</div>
            <div className="seal-pipeline__label">OmicsFlow</div>
            <div className="note">
              {run.isPending ? `${modality} 运行中…` : result ? `完成 run #${result.run_id}` : "调用真实 CLI"}
            </div>
          </div>
          <div className="seal-pipeline__stage" data-state={result ? "done" : "idle"}>
            <div className="seal-pipeline__no">04</div>
            <div className="seal-pipeline__label">交付包</div>
            <div className="note">{result ? `${result.package.figure_count} 张图` : "报告与文件"}</div>
          </div>
        </div>

        {modalities.data ? (
          <div className="card card--pad" data-testid="modality-status">
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              {modalities.data.items.map((m) => (
                <Badge key={m.id} tone={m.available ? "ok" : "warn"}>
                  {m.name}：{m.available ? "已就绪" : "未找到命令"}
                </Badge>
              ))}
            </div>
          </div>
        ) : null}
        {modalities.error ? <ErrorBox error={modalities.error} /> : null}

        <div
          className="panel"
          style={{
            padding: 12,
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit,minmax(220px,1fr))",
            gap: 10,
            marginTop: 10,
          }}
        >
          <label className="field">
            <span className="field__label">模态</span>
            <select
              value={modality}
              data-testid="modality-select"
              onChange={(e) => setModality(e.target.value)}
            >
              {(modalities.data?.items ?? [
                { id: "microbiome_16s", name: "16S 微生物组" },
                { id: "bulk_rnaseq", name: "bulk RNA-seq" },
                { id: "metabolomics", name: "代谢组" },
                { id: "scrna", name: "单细胞 scRNA" },
                { id: "spatial", name: "空间转录组" },
              ]).map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span className="field__label">本地数据目录</span>
            <input
              type="text"
              value={inputPath}
              data-testid="modality-input"
              onChange={(e) => {
                setInputPath(e.target.value);
                profile.reset();
                run.reset();
              }}
              placeholder="输入目录路径，或点下方公开 16S 示例"
            />
          </label>
          <label className="field">
            <span className="field__label">分组列（留空自动识别）</span>
            <input
              type="text"
              value={groupColumn}
              data-testid="modality-group"
              onChange={(e) => setGroupColumn(e.target.value)}
              placeholder="如 group"
            />
          </label>
        </div>

        {publicSample.data?.available ? (
          <div className="card card--pad" style={{ marginTop: 8 }}>
            <div className="note">{publicSample.data.note}</div>
            <button
              className="btn btn--sm"
              style={{ marginTop: 6 }}
              type="button"
              data-testid="use-public-16s"
              onClick={usePublicSample}
            >
              使用{publicSample.data.label}
            </button>
          </div>
        ) : null}

        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 10 }}>
          <button
            className="btn"
            type="button"
            data-testid="profile-button"
            disabled={profile.isPending || !inputPath.trim()}
            onClick={() => profile.mutate()}
          >
            {profile.isPending ? "检查中…" : "分析数据"}
          </button>
          <button
            className="btn btn--primary"
            type="button"
            data-testid="modality-run"
            disabled={run.isPending || !profileData?.ready}
            onClick={() => run.mutate()}
          >
            {run.isPending ? "运行中…" : "运行分析"}
          </button>
        </div>
        {!profileData?.ready && inputPath.trim() ? (
          <div className="note" style={{ marginTop: 6 }}>
            先点「分析数据」确认特征表、样本表和分组列，再运行分析。
          </div>
        ) : null}
        {error ? <ErrorBox error={new Error(error)} /> : null}

        {profile.isPending ? <Loading rows={2} /> : null}
        {profileData ? (
          <div className="card card--pad" style={{ marginTop: 10 }} data-testid="profile-result">
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <Badge tone={profileData.ready ? "ok" : "warn"}>
                {profileData.ready ? "数据就绪" : "需要修正"}
              </Badge>
              <Badge tone="info">目录文件 {profileData.file_count} 个</Badge>
              <Badge tone="info">对齐样本 {profileData.matched_samples}</Badge>
            </div>
            <div className="note" style={{ marginTop: 8 }}>
              目录：{profileData.input_path}
            </div>
            {profileData.table ? (
              <div className="note">
                特征表：{profileData.table.file} · {profileData.table.features} 个特征 ×{" "}
                {profileData.table.samples} 个样本
              </div>
            ) : null}
            {profileData.observations ? (
              <div className="note">
                样本表：{profileData.observations.file} · {profileData.observations.rows} 行 ·
                分组列 {profileData.observations.group_column || "未找到"} ·{" "}
                {profileData.observations.groups
                  .map((g) => `${g.name} ${g.count}`)
                  .join(" / ")}
              </div>
            ) : null}
            {profileData.issues.map((issue) => (
              <div key={issue} className="note" style={{ color: "var(--warn, #d95b43)" }}>
                问题：{issue}
              </div>
            ))}
            {profileData.warnings.map((warning) => (
              <div key={warning} className="note">
                提示：{warning}
              </div>
            ))}
            <div className="note" style={{ marginTop: 6 }}>
              文件：{profileData.files.map((f) => `${f.name}（${formatSize(f.size)}）`).join("、")}
            </div>
          </div>
        ) : null}
      </Section>

      {result ? (
        <Section title={`运行 #${result.run_id} 交付包`} hint="报告、图件与文件均来自 OmicsFlow 实际输出">
          <div className="card card--pad" data-testid="modality-result">
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <Badge tone={result.check.status === "verified" ? "ok" : "warn"}>
                crosscheck：{result.check.status}（{result.check.verified}/{result.check.total}）
              </Badge>
              {result.gate ? (
                <Badge tone={result.gate.status === "failed" ? "warn" : "ok"}>
                  门禁：{result.gate.engine} · {GATE_LABEL[result.gate.status] ?? result.gate.status}
                </Badge>
              ) : null}
              <Badge tone={result.package.delivery_present ? "ok" : "info"}>
                {result.package.delivery_present
                  ? result.package.delivery_version || "编号交付包"
                  : "独立输出（非编号交付包）"}
              </Badge>
              {packageInfo.data?.report_url ? (
                <a
                  className="btn btn--sm"
                  data-testid="open-report"
                  href={packageInfo.data.report_url}
                  target="_blank"
                  rel="noreferrer"
                >
                  打开报告
                </a>
              ) : null}
            </div>

            {result.package.command ? (
              <pre
                className="note"
                style={{
                  whiteSpace: "pre-wrap",
                  wordBreak: "break-all",
                  marginTop: 8,
                  fontSize: 12,
                }}
              >
                {result.package.command}
              </pre>
            ) : null}

            {result.package.figures.length ? (
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit,minmax(240px,1fr))",
                  gap: 12,
                  marginTop: 10,
                }}
              >
                {result.package.figures.map((fig, idx) => (
                  <figure key={idx} className="card card--pad" style={{ margin: 0 }}>
                    <img
                      src={fig.url}
                      alt={fig.title || `图件 ${idx + 1}`}
                      style={{ width: "100%", height: "auto" }}
                    />
                    <figcaption>
                      <b>{fig.title || `图件 ${idx + 1}`}</b>
                      {fig.caption_zh ? <div className="note">{fig.caption_zh}</div> : null}
                      {fig.how_to_read_zh ? (
                        <div className="note">如何阅读：{fig.how_to_read_zh}</div>
                      ) : null}
                    </figcaption>
                  </figure>
                ))}
              </div>
            ) : null}

            <div style={{ marginTop: 10 }}>
              <div className="note">
                交付包目录：<code data-testid="package-dir">{packageInfo.data?.package_dir || result.package.package_dir || "读取中…"}</code>
              </div>
              {packageInfo.isLoading ? <Loading rows={1} /> : null}
              {packageInfo.error ? <ErrorBox error={packageInfo.error} /> : null}
              {packageInfo.data ? (
                <div className="table-scroll" style={{ marginTop: 8 }}>
                  <table className="table">
                    <thead>
                      <tr>
                        <th>交付包文件</th>
                        <th>大小</th>
                      </tr>
                    </thead>
                    <tbody>
                      {packageInfo.data.files.map((file) => (
                        <tr key={file.path}>
                          <td>
                            <a
                              href={packageFileUrl(result.run_id, file.path)}
                              target="_blank"
                              rel="noreferrer"
                            >
                              {file.path}
                            </a>
                          </td>
                          <td>{formatSize(file.size)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : null}
            </div>
          </div>
        </Section>
      ) : null}
    </>
  );
}
