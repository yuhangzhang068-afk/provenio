import { api } from "../api/client";
import type { ReviewReport } from "../api/client";
import { Badge } from "./Bits";

export default function ReviewResultCard(props: { report: ReviewReport; manuscriptId: number }) {
  const { report, manuscriptId } = props;
  return (
      <div className="card card--pad" style={{ marginBottom: 12 }} data-testid="review-result">
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
          <Badge tone={report.required_count > 0 ? "warn" : "ok"}>
            必改 {report.required_count} 项
          </Badge>
          <Badge tone={report.warning_count > 0 ? "info" : "ok"}>
            提示 {report.warning_count} 项
          </Badge>
          <Badge tone={report.crosscheck.status === "completed" ? "ok" : "warn"}>
            crosscheck：{report.crosscheck.status}
          </Badge>
          <Badge tone="info">数字主张 {report.counts.total} 个</Badge>
          <a
            className="btn btn--sm btn--primary"
            data-testid="download-audit-package"
            href={api.auditPackageUrl(manuscriptId)}
          >
            下载审计包（zip）
          </a>
        </div>
        <div className="note" style={{ marginTop: 8 }}>
          生成时间：{report.generated_at} · 审计包文件 {report.files.length} 个 ·{" "}
          {report.crosscheck.message || report.crosscheck.status}
        </div>

        <div className="section__title" style={{ fontSize: "var(--fs-md)", marginTop: 10 }}>
          返修所需
        </div>
        {report.findings.length === 0 ? (
          <div className="note">没有必改或提示项。</div>
        ) : (
          <div className="table-scroll">
            <table className="table">
              <thead>
                <tr>
                  <th>行</th>
                  <th>数字</th>
                  <th>级别</th>
                  <th>类别</th>
                  <th>原因</th>
                  <th>建议动作</th>
                </tr>
              </thead>
              <tbody>
                {report.findings.map((finding) => (
                  <tr key={`${finding.claim_id}-${finding.category}`}>
                    <td className="num">L{finding.line}</td>
                    <td className="num">
                      {finding.value_text}
                      {finding.unit ? ` ${finding.unit}` : ""}
                    </td>
                    <td>
                      <Badge tone={finding.severity === "required" ? "warn" : "info"}>
                        {finding.severity === "required" ? "必改" : "提示"}
                      </Badge>
                    </td>
                    <td>{finding.category}</td>
                    <td className="result__snippet">{finding.reason}</td>
                    <td className="result__snippet">{finding.action}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <div className="section__title" style={{ fontSize: "var(--fs-md)", marginTop: 10 }}>
          数据可得性声明（草稿）
        </div>
        <pre
          className="note"
          data-testid="review-statement"
          style={{
            whiteSpace: "pre-wrap",
            wordBreak: "break-word",
            maxHeight: 280,
            overflow: "auto",
            margin: 0,
            fontSize: 12,
          }}
        >
          {report.data_availability}
        </pre>
      </div>
  );
}
