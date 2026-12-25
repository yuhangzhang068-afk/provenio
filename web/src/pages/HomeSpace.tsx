/** 科研之家：丢进来 · 找 · 出结果 · 结果架。每个页签只有一个主任务。 */

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import HomeProfile from "./HomeProfile";
import { useRoute, navigate } from "../router";
import { home, pickPaths, type HomeItem, type ShelfEntry } from "../api/home";

const TABS = [
  { key: "add", label: "丢进来" },
  { key: "find", label: "找" },
  { key: "run", label: "出结果" },
  { key: "shelf", label: "结果架" },
  { key: "prefs", label: "偏好" },
];
const TYPE_LABEL: Record<string, string> = { table: "表格", image: "图片", pdf: "PDF", word: "Word" };
const STATE_LABEL: Record<string, string> = { queued: "整理中", indexed: "可搜索", failed: "读不出" };

export default function HomeSpace() {
  const tab = useRoute().split("/")[2] || "add";
  const client = useQueryClient();
  const health = useQuery({ queryKey: ["home", "health"], queryFn: home.health });
  const [showNotes, setShowNotes] = useState(false);

  useEffect(() => {
    const refresh = () => void client.invalidateQueries({ queryKey: ["home"] });
    window.addEventListener("home:changed", refresh);
    return () => window.removeEventListener("home:changed", refresh);
  }, [client]);

  return (
    <div className="hs">
      <header className="hs-hero">
        <div>
          <h1>科研之家</h1>
          <p>丢进来，找得到，出结果，说得清来历。</p>
          {health.data?.count ? (
            <button className="hs-badge" onClick={() => setShowNotes(!showNotes)}>
              有 {health.data.count} 处值得看
            </button>
          ) : null}
        </div>
      </header>
      {showNotes && (
        <ul className="hs-notes hs-fade">
          {health.data?.notes.map((note, index) => (
            <li key={index}>
              <b>{note.what}</b> {note.why}
            </li>
          ))}
        </ul>
      )}
      <nav className="hs-tabs">
        {TABS.map((t) => (
          <button key={t.key} aria-current={tab === t.key} onClick={() => navigate(`/home/${t.key}`)}>
            {t.label}
          </button>
        ))}
        <a href="#/">后台</a>
      </nav>
      <main className="hs-main hs-fade" key={tab}>
        {tab === "find" ? <Find /> : tab === "run" ? <Run /> : tab === "shelf" ? <Shelf /> : tab === "prefs" ? <HomeProfile /> : <Add />}
      </main>
    </div>
  );
}

function useItems() {
  return useQuery({
    queryKey: ["home", "items"],
    queryFn: home.items,
    refetchInterval: (query) => (query.state.data?.queued ? 1500 : false),
  });
}

function ItemActions({ item }: { item: HomeItem }) {
  return (
    <>
      {item.ftype === "image" || item.ftype === "pdf" ? (
        <a href={`/api/home/items/${item.id}/file`} target="_blank" rel="noreferrer">
          打开
        </a>
      ) : null}
      <button className="hs-link" onClick={() => void home.reveal(item.id)}>
        在访达中显示
      </button>
    </>
  );
}

function Add() {
  const items = useItems();
  const client = useQueryClient();
  const [path, setPath] = useState("");
  const [message, setMessage] = useState("");
  const desktop = Boolean(window.pywebview);

  const act = async (work: () => Promise<unknown>) => {
    try {
      await work();
    } catch (error) {
      setMessage((error as Error).message);
    }
    await client.invalidateQueries({ queryKey: ["home"] });
  };
  const add = (paths: string[]) =>
    act(async () => {
      if (!paths.length) return;
      const out = await home.add(paths);
      setMessage(`放进来 ${out.added} 个，已在家里 ${out.already} 个，不认识的 ${out.unsupported} 个`);
      setPath("");
    });
  const rows = items.data?.items ?? [];

  return (
    <>
      <section className="hs-drop">
        <p>把表格、图片、PDF、Word 或整个文件夹拖到这里</p>
        <small>原文件不移动、不删除，只记下位置</small>
        {desktop ? (
          <div>
            <button className="hs-primary" onClick={() => void pickPaths("folder").then(add)}>
              选文件夹
            </button>
            <button onClick={() => void pickPaths("files").then(add)}>选文件</button>
          </div>
        ) : (
          <form
            onSubmit={(event) => {
              event.preventDefault();
              void add([path.trim()].filter(Boolean));
            }}
          >
            <input value={path} onChange={(e) => setPath(e.target.value)} placeholder="粘贴文件或文件夹路径" />
            <button className="hs-primary">放进来</button>
          </form>
        )}
      </section>
      {message && <p className="hs-message">{message}</p>}
      {rows.length > 0 && (
        <>
          <div className="hs-row-head">
            <span>
              {rows.length} 个文件{items.data?.queued ? `，还在整理 ${items.data.queued} 个` : ""}
            </span>
            <button className="hs-link" onClick={() => void act(() => home.undo(items.data!.last_batch))}>
              撤销最近一次放入
            </button>
          </div>
          <p className="hs-packs">
            打交接包：
            {[...new Set(rows.map((r) => r.project).filter(Boolean))].map((name) => (
              <a key={name} href={`/api/home/export/project?name=${encodeURIComponent(name)}`} download>
                {name}
              </a>
            ))}
          </p>
          <ul className="hs-list">
            {rows.slice(0, 200).map((item) => (
              <li key={item.id}>
                <span className="hs-type">{TYPE_LABEL[item.ftype]}</span>
                <span className="hs-name" title={item.path}>
                  {item.name}
                </span>
                <input
                  aria-label="课题"
                  defaultValue={item.project}
                  placeholder="未归类"
                  onBlur={(e) =>
                    e.target.value !== item.project &&
                    void act(() => home.update(item.id, { project: e.target.value }))
                  }
                />
                <span className="hs-state" title={item.error}>
                  {STATE_LABEL[item.state]}
                </span>
                <ItemActions item={item} />
                <button className="hs-link" onClick={() => void act(() => home.remove(item.id))}>
                  移出
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}

function Find() {
  const [text, setText] = useState("");
  const [query, setQuery] = useState("");
  const found = useQuery({
    queryKey: ["home", "search", query],
    queryFn: () => home.search(query),
    enabled: Boolean(query),
  });
  return (
    <>
      <form
        className="hs-ask"
        onSubmit={(event) => {
          event.preventDefault();
          setQuery(text.trim());
        }}
      >
        <input value={text} onChange={(e) => setText(e.target.value)} placeholder="文件名、列名，或直接问一句" autoFocus />
        <button className="hs-primary">找</button>
      </form>
      {found.isFetching && <p className="hs-message">在找……</p>}
      {found.error && <p className="hs-message">{(found.error as Error).message}</p>}
      {found.data && found.data.results.length === 0 && <p className="hs-message">家里没有找到。</p>}
      {found.data && !found.data.reranked && (
        <p className="hs-message">当前未启用重排模型。</p>
      )}
      <ul className="hs-cards">
        {found.data?.results.map((hit) => (
          <li key={hit.item.id} className="hs-fade">
            <h3>{hit.item.name}</h3>
            <small>
              {hit.item.project || "未归类"} · {hit.location}
              {hit.versions > 1 && (hit.latest ? ` · 最新版（共 ${hit.versions} 版）` : " · 旧版")}
            </small>
            {hit.snippet && <p>{hit.snippet}</p>}
            <ItemActions item={hit.item} />
          </li>
        ))}
      </ul>
    </>
  );
}

function Run() {
  const items = useItems();
  const [folder, setFolder] = useState("");
  const [picked, setModality] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const folders = [
    ...new Set(
      (items.data?.items ?? [])
        .filter((item) => item.ftype === "table")
        .map((item) => item.path.slice(0, item.path.lastIndexOf("/"))),
    ),
  ];
  const chosen = folder || folders[0] || "";
  // 只有 RNA-seq 能从文件认出来；其余由使用者选，避免拿错分析去跑
  const hasContrasts = (items.data?.items ?? []).some(
    (item) => item.path.startsWith(`${chosen}/counts`) && item.ftype === "table",
  );
  const modality = picked || (hasContrasts ? "bulk_rnaseq" : "");
  const profile = useQuery({
    queryKey: ["home", "profile", chosen],
    queryFn: () => home.profile(chosen),
    enabled: Boolean(chosen),
  });
  const run = async () => {
    setBusy(true);
    setMessage("");
    try {
      await home.run(modality, chosen);
      navigate("/home/shelf");
    } catch (error) {
      setMessage((error as Error).message);
    }
    setBusy(false);
  };

  if (!folders.length) {
    return <p className="hs-message">还没有数据表。先到“丢进来”放入一个含数据表和样本表的文件夹。</p>;
  }
  return (
    <section className="hs-run">
      <label>
        数据
        <select
          value={chosen}
          onChange={(e) => {
            setFolder(e.target.value);
            setModality("");
          }}
        >
          {folders.map((f) => (
            <option key={f} value={f}>
              {f.split("/").slice(-2).join("/")}
            </option>
          ))}
        </select>
      </label>
      <label>
        分析
        <select value={modality} onChange={(e) => setModality(e.target.value)}>
          <option value="" disabled>
            请选择
          </option>
          <option value="microbiome_16s">16S 扩增子</option>
          <option value="bulk_rnaseq">bulk RNA-seq</option>
          <option value="metabolomics">靶向代谢组</option>
        </select>
      </label>
      {modality === "bulk_rnaseq" && (
        <p className="hs-profile">
          RNA-seq 需要同一文件夹里有 counts.tsv、observations.tsv 和写明对比方向的 contrasts.yaml。
        </p>
      )}
      {profile.data && (
        <p className="hs-profile">
          {profile.data.ready
            ? `可以运行：${profile.data.table?.features} 个特征、${profile.data.table?.samples} 个样本，` +
              (profile.data.observations?.groups ?? []).map((g) => `${g.name} ${g.count}`).join(" / ")
            : profile.data.issues.join("；")}
        </p>
      )}
      <button className="hs-primary" disabled={busy || !modality || !profile.data?.ready} onClick={() => void run()}>
        {busy ? "分析中……" : "出结果"}
      </button>
      {message && <p className="hs-message">{message}</p>}
    </section>
  );
}

function Lineage({ entry }: { entry: ShelfEntry }) {
  const command = entry.params.command;
  return (
    <details className="hs-lineage">
      <summary>来历：源文件、参数、时间</summary>
      <p>来源目录：{entry.source}</p>
      <ul>
        {entry.inputs.map((f) => (
          <li key={f.name}>
            {f.name} · 改于 {f.modified.slice(0, 16).replace("T", " ")} · {f.size_bytes} 字节
          </li>
        ))}
      </ul>
      <p>运行时间：{entry.created_at.slice(0, 19).replace("T", " ")}</p>
      <p>参数：{entry.params.extra_args?.join(" ") || "分析默认"}</p>
      {command && <code>{Array.isArray(command) ? command.join(" ") : command}</code>}
      <p>
        输入指纹 {entry.input_sha256.slice(0, 16)} · 偏好快照 {entry.params.profile_hash?.slice(0, 16)} ·
        登记结果文件 {entry.outputs_recorded} 个
      </p>
    </details>
  );
}

function Shelf() {
  const results = useQuery({ queryKey: ["home", "results"], queryFn: home.results });
  const [copied, setCopied] = useState(0);
  const [picked, setPicked] = useState<number[]>([]);
  if (results.data && !results.data.items.length) {
    return <p className="hs-message">架子还空着。去“出结果”跑第一个分析。</p>;
  }
  return (
    <>
    {picked.length > 0 && (
      <p className="hs-message hs-fade">
        <a href={`/api/home/export/results?ids=${picked.join(",")}`} download>
          把勾选的 {picked.length} 个结果打成一包
        </a>
      </p>
    )}
    <ul className="hs-cards">
      {results.data?.items.map((r) => (
        <li key={r.id} className="hs-fade">
          <h3>
            {r.status === "ok" && (
              <input
                type="checkbox"
                aria-label={`勾选结果 ${r.id}`}
                checked={picked.includes(r.id)}
                onChange={(e) =>
                  setPicked(e.target.checked ? [...picked, r.id] : picked.filter((x) => x !== r.id))
                }
              />
            )}
            {r.name} #{r.id}
            {r.stale && <em>{r.stale}</em>}
          </h3>
          <small title={r.source}>
            {r.created_at.slice(0, 16).replace("T", " ")} · 来自 {r.source.split("/").slice(-2).join("/")} ·
            指纹 {r.input_sha256.slice(0, 8)}
          </small>
          {r.status !== "ok" && <p>没有成功：{r.error}</p>}
          <Lineage entry={r} />
          <div className="hs-figs">
            {r.figures.map((url) => (
              <a key={url} href={url} target="_blank" rel="noreferrer">
                <img src={url} alt="结果图" loading="lazy" />
              </a>
            ))}
          </div>
          {r.tables.length > 0 && (
            <p className="hs-packs">
              结果表：
              {r.tables.map((t) => (
                <a key={t.url} href={t.url} download={t.name}>
                  {t.name}
                </a>
              ))}
            </p>
          )}
          {r.blocked && <p>{r.blocked}</p>}
          {r.paragraph && (
            <>
              <p className="hs-para">{r.paragraph}</p>
              <button
                className="hs-link"
                onClick={() => void navigator.clipboard.writeText(r.paragraph).then(() => setCopied(r.id))}
              >
                {copied === r.id ? "已复制" : "复制段落"}
              </button>
              <a href={`/api/home/export/results?ids=${r.id}`} download>
                导出结果包
              </a>
            </>
          )}
        </li>
      ))}
    </ul>
    </>
  );
}
