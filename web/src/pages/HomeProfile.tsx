/** 偏好档案：表单改常用项，原始文件改全部；每次保存留一版，可看差异、回滚。 */

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { home, type Profile } from "../api/home";

type Field = {
  section: keyof Profile & string;
  key: string;
  label: string;
  kind: "number" | "choice" | "list" | "flag" | "text";
  choices?: string[];
};

const FIELDS: Field[] = [
  { section: "analysis", key: "alpha", label: "显著性阈值 α", kind: "number" },
  { section: "analysis", key: "alpha_da", label: "16S 差异丰度 q", kind: "number" },
  { section: "analysis", key: "permutations", label: "置换次数", kind: "number" },
  { section: "analysis", key: "seed", label: "随机种子", kind: "number" },
  { section: "analysis", key: "impute", label: "代谢组缺失填补", kind: "choice", choices: ["knn", "median"] },
  { section: "analysis", key: "normalize", label: "代谢组归一化", kind: "choice", choices: ["pqn", "none"] },
  { section: "answering", key: "min_relevance", label: "查找的最低相关度", kind: "number" },
  { section: "answering", key: "max_results", label: "最多列几条", kind: "number" },
  { section: "wording", key: "forbidden_phrases", label: "段落禁用措辞（逗号分隔）", kind: "list" },
  { section: "wording", key: "note_unverified", label: "段落注明未核实", kind: "flag" },
  { section: "wording", key: "closing_sentence", label: "段落固定结尾句", kind: "text" },
  { section: "boundary", key: "protected_paths", label: "永不导出的目录（逗号分隔）", kind: "list" },
  { section: "scanning", key: "skip_dirs", label: "放入时跳过的文件夹名", kind: "list" },
];

export default function HomeProfile() {
  const client = useQueryClient();
  const data = useQuery({ queryKey: ["home", "profile"], queryFn: home.profile_read });
  const [draft, setDraft] = useState("");
  const [message, setMessage] = useState("");
  const [diff, setDiff] = useState("");
  if (data.error) return <p className="hs-message">{(data.error as Error).message}</p>;
  if (!data.data) return null;
  const current = data.data.profile;
  const text = draft || JSON.stringify(current, null, 2);
  const parsed = (): Profile | null => {
    try {
      return JSON.parse(text) as Profile;
    } catch {
      return null;
    }
  };
  const values = parsed() ?? current;

  const change = (field: Field, value: unknown) => {
    const next = structuredClone(values) as unknown as Record<string, Record<string, unknown>>;
    next[field.section][field.key] = value;
    setDraft(JSON.stringify(next, null, 2));
  };
  const act = async (work: () => Promise<unknown>, done: string) => {
    try {
      await work();
      setDraft("");
      setDiff("");
      setMessage(done);
      await client.invalidateQueries({ queryKey: ["home"] });
    } catch (error) {
      setMessage((error as Error).message);
    }
  };
  const save = () => {
    const next = parsed();
    if (!next) {
      setMessage("原始内容不是合法 JSON");
      return;
    }
    void act(() => home.profile_save(next), "已保存，下一次操作起生效");
  };
  const latest = data.data.versions[0]?.version ?? 0;

  return (
    <section className="hs-prefs">
      {FIELDS.map((field) => {
        const value = (values as unknown as Record<string, Record<string, unknown>>)[field.section][
          field.key
        ];
        return (
          <label key={field.key}>
            {field.label}
            {field.kind === "flag" ? (
              <input type="checkbox" checked={Boolean(value)} onChange={(e) => change(field, e.target.checked)} />
            ) : field.kind === "choice" ? (
              <select value={String(value ?? "")} onChange={(e) => change(field, e.target.value || null)}>
                <option value="">分析默认</option>
                {field.choices?.map((c) => (
                  <option key={c}>{c}</option>
                ))}
              </select>
            ) : field.kind === "list" ? (
              <input
                key={`${latest}-${field.key}`}
                defaultValue={(value as string[]).join("，")}
                onBlur={(e) => change(field, e.target.value.split(/[,，]/).map((s) => s.trim()).filter(Boolean))}
              />
            ) : (
              <input
                type={field.kind === "number" ? "number" : "text"}
                step="any"
                value={String(value ?? "")}
                placeholder="默认"
                onChange={(e) =>
                  change(
                    field,
                    field.kind === "number" ? (e.target.value === "" ? null : Number(e.target.value)) : e.target.value,
                  )
                }
              />
            )}
          </label>
        );
      })}
      <details>
        <summary>原始内容（含课题覆盖 projects）</summary>
        <textarea rows={16} value={text} onChange={(e) => setDraft(e.target.value)} spellCheck={false} />
      </details>
      <button className="hs-primary" onClick={save} disabled={!draft}>
        保存
      </button>
      {message && <p className="hs-message">{message}</p>}
      {data.data.versions.length > 0 && (
        <ul className="hs-list">
          {data.data.versions.slice(0, 50).map((v) => (
            <li key={v.version}>
              <span className="hs-name">
                第 {v.version} 版 · {v.saved_at.slice(0, 16).replace("T", " ")}
              </span>
              {v.version !== latest && (
                <>
                  <button
                    className="hs-link"
                    onClick={() => void home.profile_diff(v.version, latest).then((r) => setDiff(r.diff || "没有差别"))}
                  >
                    与现在比
                  </button>
                  <button
                    className="hs-link"
                    onClick={() => void act(() => home.profile_rollback(v.version), `已回到第 ${v.version} 版`)}
                  >
                    回到这版
                  </button>
                </>
              )}
            </li>
          ))}
        </ul>
      )}
      {diff && <pre className="hs-diff">{diff}</pre>}
    </section>
  );
}
