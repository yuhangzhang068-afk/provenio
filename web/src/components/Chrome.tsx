/** 应用外壳（S4 仪器面板）：顶栏 + 左树（数据/分析/图件）+ 画布 + 右检查器 + ⌘K 命令面板。 */

import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  Activity,
  BookOpen,
  Database,
  FileText,
  FlaskConical,
  FolderTree,
  LayoutDashboard,
  ListChecks,
  Moon,
  Search,
  Settings,
  ShieldCheck,
  Sun,
  Terminal,
} from "lucide-react";
import { useQuery } from "@tanstack/react-query";

import { api } from "../api/client";
import { navigate, useRoute } from "../router";
import { SealEvidencePanel, TraceBand, useSealFocusListener } from "./SealDS";

const NAV = [
  { path: "/", label: "首页" },
  { path: "/researchhub", label: "台账" },
  { path: "/data", label: "数据" },
  { path: "/analysis", label: "分析" },
  { path: "/figures/library", label: "图件" },
  { path: "/results", label: "结果与报告" },
  { path: "/check", label: "核对" },
  { path: "/library", label: "文献" },
  { path: "/knowledge", label: "知识库" },
  { path: "/qa", label: "问答" },
  { path: "/settings", label: "设置" },
];

const CHECK_ALIASES = ["/numbers", "/todo", "/confirm", "/orphans", "/check/versions"];

const CHECK_TABS = [
  { path: "/check/numbers", label: "数字溯源", job: "provenance", metric: "manuscript_numbers_total", unit: "个稿件数字" },
  { path: "/check/todo", label: "待处理", job: "pending", metric: "total", unit: "项待处理" },
  { path: "/check/families", label: "版本裁决", job: "adjudicate", metric: "proposals_pending", unit: "个待确认" },
  { path: "/check/versions", label: "版本族终稿", job: "version_families", metric: "proposed_count", unit: "个待确认" },
  { path: "/check/orphans", label: "孤儿与过期", job: "orphans", metric: "orphan_by_source_path", unit: "个未认领" },
];

const TREE_GROUPS: {
  label: string;
  items: { path: string; label: string; icon: ReactNode }[];
}[] = [
  {
    label: "总览",
    items: [
      { path: "/", label: "项目仪表", icon: <LayoutDashboard size={13} /> },
      { path: "/researchhub", label: "研究数据台账", icon: <Activity size={13} /> },
      { path: "/ledger", label: "账本", icon: <Activity size={13} /> },
    ],
  },
  {
    label: "知识",
    items: [
      { path: "/knowledge", label: "知识库", icon: <BookOpen size={13} /> },
      { path: "/qa", label: "本地问答", icon: <Terminal size={13} /> },
    ],
  },
  {
    label: "数据",
    items: [
      { path: "/data", label: "数据工作台", icon: <Database size={13} /> },
      { path: "/registry", label: "数据登记簿", icon: <Database size={13} /> },
      { path: "/lineage", label: "血缘图", icon: <Activity size={13} /> },
    ],
  },
  {
    label: "分析",
    items: [
      { path: "/modalities", label: "组学分析", icon: <FlaskConical size={13} /> },
      { path: "/executions", label: "执行记录", icon: <Activity size={13} /> },
      { path: "/files", label: "文件区", icon: <FolderTree size={13} /> },
    ],
  },
  {
    label: "图件",
    items: [
      { path: "/figures/library", label: "图件库", icon: <ListChecks size={13} /> },
    ],
  },
  {
    label: "报告",
    items: [{ path: "/results", label: "结果与报告", icon: <FileText size={13} /> }],
  },
  {
    label: "核对",
    items: [{ path: "/check", label: "核对总览", icon: <ShieldCheck size={13} /> }],
  },
  {
    label: "文献与系统",
    items: [
      { path: "/library", label: "文献", icon: <BookOpen size={13} /> },
      { path: "/library/citations", label: "引用核验", icon: <BookOpen size={13} /> },
      { path: "/settings", label: "设置", icon: <Settings size={13} /> },
    ],
  },
];

const COMMANDS = [
  { label: "首页 · 项目仪表", path: "/", hint: "/" },
  { label: "账本 · 时间线", path: "/ledger", hint: "/ledger" },
  { label: "数据工作台", path: "/data", hint: "/data" },
  { label: "数据登记簿", path: "/registry", hint: "/registry" },
  { label: "血缘图", path: "/lineage", hint: "/lineage" },
  { label: "组学分析（OmicsFlow）", path: "/modalities", hint: "/modalities" },
  { label: "执行记录", path: "/executions", hint: "/executions" },
  { label: "文件区", path: "/files", hint: "/files" },
  { label: "图件库", path: "/figures/library", hint: "/figures/library" },
  { label: "结果与报告", path: "/results", hint: "/results" },
  { label: "核对 · 数字溯源", path: "/check/numbers", hint: "/check/numbers" },
  { label: "核对 · 待处理", path: "/check/todo", hint: "/check/todo" },
  { label: "核对 · 版本裁决", path: "/check/families", hint: "/check/families" },
  { label: "核对 · 版本族终稿", path: "/check/versions", hint: "/check/versions" },
  { label: "核对 · 孤儿与过期", path: "/check/orphans", hint: "/check/orphans" },
  { label: "文献", path: "/library", hint: "/library" },
  { label: "文献 · 引用核验", path: "/library/citations", hint: "/library/citations" },
  { label: "设置", path: "/settings", hint: "/settings" },
];

const PAGE_TITLES: [string, string, string][] = [
  ["/figures/library", "图件库", "按期刊版心尺寸管理图件、返修与体检"],
  ["/check/numbers", "核对 · 数字溯源", "稿件数字与真实结果表的绑定与过期检查"],
  ["/check/todo", "核对 · 待处理", "未绑定、过期与不一致事项"],
  ["/check/families", "核对 · 版本裁决", "同一指标多个版本的确认与驳回"],
  ["/check/versions", "核对 · 版本族终稿", "同一稿件/数据的多个版本：终稿、被取代与依据"],
  ["/registry", "数据登记簿", "批次、校验和、存放位置、来源许可与公开数据集导入"],
  ["/modalities", "组学分析", "数据门禁 → OmicsFlow → 结果入库 → crosscheck → 决策账本"],
  ["/library/citations", "文献 · 引用核验", "稿件引用逐条核验请求包与结果存储"],
  ["/check/orphans", "核对 · 孤儿与过期", "未认领文件与过期来源路径"],
  ["/data", "数据工作台", "登记、画像与编辑新版本"],
  ["/analysis", "组学分析", "选数据 → 门禁 → OmicsFlow 分析 → 交付包"],
  ["/results", "结果与报告", "整理结果、生成中文报告与交付包"],
  ["/executions", "执行记录", "任务参数、输入哈希、退出码与产物清单"],
  ["/files", "文件区", "按脚本/数据/图表/报告/临时分类浏览"],
  ["/library", "文献", "本地文献卡、段落与阅读列表"],
  ["/settings", "设置", "本机档案库、运行位置、外观与快捷键"],
  ["/check", "核对", "数字溯源、待处理、版本裁决与孤儿过期"],
  ["/ledger", "账本", "审计时间线：谁在何时改了什么，附差异详情"],
  ["/lineage", "血缘图", "数据 → 分析 → 图件 → 数字 → 稿件的 DAG"],
  ["/design", "Seal DS 控件库", "封印、印戳、控件与四态样例"],
  ["/", "项目仪表", "数据集、分析、图件与待处理的实时读数"],
];

function isCheckRoute(route: string): boolean {
  return route.startsWith("/check") || CHECK_ALIASES.includes(route);
}

function isActive(route: string, path: string): boolean {
  if (path === "/") return route === "/";
  if (path === "/check") return isCheckRoute(route);
  return route === path || route.startsWith(`${path}/`);
}

function pageInfo(route: string): { title: string; note: string } {
  for (const [prefix, title, note] of PAGE_TITLES) {
    if (prefix === "/" ? route === "/" : route === prefix || route.startsWith(`${prefix}/`)) {
      return { title, note };
    }
  }
  return { title: "工作区", note: "本地优先的科研数据工作台" };
}

function BrandMark() {
  return (
    <span className="brand__mark" aria-hidden="true">
      <svg width="12" height="12" viewBox="0 0 12 12" fill="none">
        <path d="M2 10V2h5.2a2.4 2.4 0 0 1 0 4.8H4.4" stroke="currentColor" strokeWidth="1.4" />
        <path d="M8.8 7v3" stroke="currentColor" strokeWidth="1.4" />
      </svg>
    </span>
  );
}

function QuickSearch({ onClose }: { onClose: () => void }) {
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    inputRef.current?.focus();
  }, []);
  const trimmed = query.trim();
  const commandMode = trimmed === "" || trimmed.startsWith(">");
  const commandFilter = trimmed.startsWith(">") ? trimmed.slice(1).trim().toLowerCase() : "";
  const filteredCommands = useMemo(
    () =>
      COMMANDS.filter(
        (cmd) =>
          !commandFilter ||
          cmd.label.toLowerCase().includes(commandFilter) ||
          cmd.path.toLowerCase().includes(commandFilter),
      ),
    [commandFilter],
  );
  const searchTerm = commandMode ? "" : trimmed;
  const results = useQuery({
    queryKey: ["quick-search", searchTerm],
    queryFn: () => api.search(searchTerm, 8),
    enabled: searchTerm.length > 0,
  });
  const searchHits = results.data?.results ?? [];
  const itemCount = commandMode ? filteredCommands.length : searchHits.length;

  const chooseCommand = (path: string) => {
    onClose();
    navigate(path);
  };
  const chooseHit = (hit: NonNullable<typeof results.data>["results"][number]) => {
    onClose();
    if (hit.card_id) navigate(`/card/${hit.card_id}`);
    else navigate("/data");
  };

  const onKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActive((idx) => (itemCount === 0 ? 0 : (idx + 1) % itemCount));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((idx) => (itemCount === 0 ? 0 : (idx - 1 + itemCount) % itemCount));
    } else if (event.key === "Enter") {
      event.preventDefault();
      if (commandMode && filteredCommands[active]) chooseCommand(filteredCommands[active].path);
      else if (!commandMode && searchHits[active]) chooseHit(searchHits[active]);
    }
  };

  return (
    <div className="palette" role="dialog" aria-label="命令面板" onClick={onClose}>
      <div className="palette__box" onClick={(event) => event.stopPropagation()}>
        <div className="palette__input">
          <Search size={15} />
          <input
            ref={inputRef}
            type="text"
            value={query}
            placeholder="输入关键词检索卡片与文件，或 > 过滤命令（↑↓ 选择，Enter 执行，Esc 关闭）"
            aria-label="命令面板输入"
            onChange={(event) => {
              setQuery(event.target.value);
              setActive(0);
            }}
            onKeyDown={onKeyDown}
          />
          <span className="kbd">Esc</span>
        </div>
        {commandMode ? (
          <>
            <div className="palette__section">
              命令 {commandFilter ? `· ${commandFilter}` : "· 直接跳转或执行"}
            </div>
            {filteredCommands.length === 0 ? (
              <div className="palette__empty">没有匹配的命令。试试输入「数据」「分析」「核对」。</div>
            ) : (
              <div className="palette__list">
                {filteredCommands.map((cmd, index) => (
                  <button
                    key={cmd.path}
                    className="palette__item"
                    type="button"
                    data-active={index === active}
                    onMouseEnter={() => setActive(index)}
                    onClick={() => chooseCommand(cmd.path)}
                  >
                    <span className="palette__left">
                      <span className="result__title">{cmd.label}</span>
                    </span>
                    <span className="palette__hint">{cmd.hint}</span>
                  </button>
                ))}
              </div>
            )}
          </>
        ) : results.isLoading ? (
          <div className="palette__empty">检索中…</div>
        ) : results.error ? (
          <div className="palette__empty">检索失败：{String(results.error)}</div>
        ) : searchHits.length === 0 ? (
          <div className="palette__empty">没有找到匹配「{trimmed}」的卡片或文件；检索只在本地档案库内进行。</div>
        ) : (
          <>
            <div className="palette__section">本地档案库检索 · {searchHits.length} 条</div>
            <div className="palette__list">
              {searchHits.map((hit, index) => (
                <button
                  key={`${hit.result_type}-${hit.card_id ?? hit.asset_id ?? index}`}
                  className="palette__item"
                  type="button"
                  data-active={index === active}
                  onMouseEnter={() => setActive(index)}
                  onClick={() => chooseHit(hit)}
                >
                  <span className="palette__left">
                    <span className="result__title">{hit.title}</span>
                    <span className="result__snippet">{hit.snippet || hit.summary}</span>
                  </span>
                  {hit.rel_path ? <span className="palette__hint">{hit.rel_path}</span> : null}
                </button>
              ))}
            </div>
          </>
        )}
      </div>
    </div>
  );
}

function TreeLink({
  path,
  label,
  icon,
  route,
  sub,
}: {
  path: string;
  label: string;
  icon: ReactNode;
  route: string;
  sub?: boolean;
}) {
  return (
    <a
      className={`tree-item${sub ? " tree-sub" : ""}`}
      href={`#${path}`}
      aria-current={isActive(route, path) ? "page" : undefined}
      onClick={(event) => {
        event.preventDefault();
        navigate(path);
      }}
    >
      {icon}
      <span>{label}</span>
    </a>
  );
}

function SealToast() {
  const [message, setMessage] = useState<string | null>(null);
  useEffect(() => {
    const onToast = (event: Event) => {
      setMessage((event as CustomEvent<string>).detail);
      window.setTimeout(() => setMessage(null), 2600);
    };
    window.addEventListener("seal:toast", onToast);
    return () => window.removeEventListener("seal:toast", onToast);
  }, []);
  if (!message) return null;
  return (
    <div role="status" className="seal-diff" style={{ position: "fixed", right: 18, bottom: 18, width: 300, zIndex: 90 }}>
      {message}
    </div>
  );
}

export function Chrome({
  children,
  sideExtra,
}: {
  children: ReactNode;
  sideExtra?: ReactNode;
}) {
  const route = useRoute();
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const gPrefix = useRef<number>(0);
  const [isDark, setIsDark] = useState(
    () => document.documentElement.getAttribute("data-theme") === "dark",
  );
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.jobs });
  const [sealFocus, setSealFocus] = useSealFocusListener();
  const info = pageInfo(route);
  useEffect(() => {
    setSealFocus(null);
  }, [route, setSealFocus]);

  useEffect(() => {
    const routes: Record<string, string> = {
      h: "/",
      d: "/data",
      l: "/ledger",
      r: "/registry",
      n: "/check/numbers",
      f: "/figures/library",
      a: "/analysis",
      m: "/modalities",
      c: "/check",
      g: "/lineage",
    };
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const typing =
        target &&
        (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.tagName === "SELECT");
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPaletteOpen((open) => !open);
        return;
      }
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "z" && !typing) {
        event.preventDefault();
        const action = event.shiftKey ? api.historyRedo() : api.historyUndo();
        action
          .then((res) => {
            window.dispatchEvent(new CustomEvent("seal:toast", { detail: `已${event.shiftKey ? "重做" : "撤销"}：${res.label}` }));
            window.setTimeout(() => window.location.reload(), 450);
          })
          .catch(() => {
            window.dispatchEvent(new CustomEvent("seal:toast", { detail: "没有可撤销/重做的动作" }));
          });
        return;
      }
      if (event.key === "Escape") {
        setPaletteOpen(false);
        setHelpOpen(false);
        return;
      }
      if (typing || event.metaKey || event.ctrlKey || event.altKey) return;
      if (event.key === "?") {
        event.preventDefault();
        setHelpOpen((open) => !open);
        return;
      }
      const now = Date.now();
      if (event.key === "g") {
        if (gPrefix.current && now - gPrefix.current < 1200) {
          event.preventDefault();
          navigate(routes.g);
          gPrefix.current = 0;
          return;
        }
        gPrefix.current = now;
        return;
      }
      if (gPrefix.current && now - gPrefix.current < 1200) {
        const dest = routes[event.key.toLowerCase()];
        if (dest) {
          event.preventDefault();
          navigate(dest);
        }
        gPrefix.current = 0;
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const metricOf = (job: string, metric: string) => {
    const found = jobs.data?.jobs.find((item) => item.id === job);
    const value = found?.metrics.find((item) => item.key === metric)?.value;
    return typeof value === "number" ? value.toLocaleString() : "—";
  };

  const toggleTheme = () => {
    const root = document.documentElement;
    const next = isDark ? "light" : "dark";
    root.setAttribute("data-theme", next);
    localStorage.setItem("provenio-theme", next);
    setIsDark(next === "dark");
  };

  const showCheckSide = isCheckRoute(route);

  return (
    <div className={`app${sealFocus ? " seal-focus" : ""}`}>
      <header className="topbar">
        <div className="brand">
          <BrandMark />
          <span>Provenio</span>
          <span className="brand__sub">科研数据工作台 · IDE</span>
        </div>
        <nav className="nav" aria-label="主导航">
          {NAV.map((item) => (
            <a
              key={item.path}
              className="nav__item"
              href={`#${item.path}`}
              aria-current={isActive(route, item.path) ? "page" : undefined}
              onClick={(event) => {
                event.preventDefault();
                navigate(item.path);
              }}
            >
              {item.label}
            </a>
          ))}
        </nav>
        <div className="topbar__spacer" />
        <button
          className="btn btn--ghost btn--sm"
          type="button"
          onClick={() => setPaletteOpen(true)}
          title="命令面板（⌘K）"
        >
          <Search size={13} /> 命令 <span className="kbd">⌘K</span>
        </button>
        <button
          className="icon-btn"
          type="button"
          onClick={toggleTheme}
          aria-label={isDark ? "切换到浅色" : "切换到深色"}
          title={isDark ? "切换到浅色" : "切换到深色"}
        >
          {isDark ? <Sun size={15} /> : <Moon size={15} />}
        </button>
      </header>

      <TraceBand route={route} />

      <div className="ide-shell">
        <aside className="ide-tree" aria-label="工作区树">
          <div className="ide-pane-head">
            <span>工作区</span>
            <span className="mono">WORKSPACE</span>
          </div>
          {TREE_GROUPS.map((group) => (
            <div key={group.label}>
              <div className="tree-group">{group.label}</div>
              {group.items.map((item) => (
                <TreeLink
                  key={item.path}
                  path={item.path}
                  label={item.label}
                  icon={item.icon}
                  route={route}
                />
              ))}
              {group.label === "核对" && showCheckSide ? (
                <div className="tree-check-tabs">
                  {CHECK_TABS.map((item) => (
                    <a
                      key={item.path}
                      className="tree-item tree-sub"
                      href={`#${item.path}`}
                      aria-current={route === item.path ? "page" : undefined}
                      onClick={(event) => {
                        event.preventDefault();
                        navigate(item.path);
                      }}
                    >
                      <span>{item.label}</span>
                      <span className="tree-item__meta">
                        {metricOf(item.job, item.metric)}
                      </span>
                    </a>
                  ))}
                </div>
              ) : null}
            </div>
          ))}
          {sideExtra ? <div className="tree-foot">{sideExtra}</div> : null}
          <div className="tree-foot">
            LOCAL · 数据不离开本机
            <br />
            <span className="mono">@provenio/studio</span>
          </div>
        </aside>

        <main className="content">{children}</main>

        <aside className="ide-inspector" aria-label="检查器">
          <div className="ide-pane-head">
            <span>检查器</span>
            <span className="mono">INSPECTOR</span>
          </div>
          {sealFocus ? (
            <SealEvidencePanel focus={sealFocus} onClose={() => setSealFocus(null)} />
          ) : null}
          <div className="insp-section">
            <div className="insp-label">当前视图</div>
            <div className="insp-value">{info.title}</div>
            <div className="insp-note">{info.note}</div>
            <div className="insp-code">#{route}</div>
          </div>
          <div className="insp-section">
            <div className="insp-label">项目读数</div>
            <div className="insp-row">
              <span>待处理</span>
              <b>{metricOf("pending", "total")}</b>
            </div>
            <div className="insp-row">
              <span>数字溯源 · 稿件数字</span>
              <b>{metricOf("provenance", "manuscript_numbers_total")}</b>
            </div>
            <div className="insp-row">
              <span>版本裁决待确认</span>
              <b>{metricOf("adjudicate", "proposals_pending")}</b>
            </div>
            <div className="insp-row">
              <span>孤儿未认领</span>
              <b>{metricOf("orphans", "orphan_by_source_path")}</b>
            </div>
            <div className="insp-row">
              <span>待绑定</span>
              <b>{metricOf("pending", "unbound")}</b>
            </div>
          </div>
          <div className="insp-section">
            <div className="insp-label">键盘</div>
            <div className="insp-row">
              <span>命令面板 / 检索</span>
              <b>⌘K</b>
            </div>
            <div className="insp-row">
              <span>关闭弹层</span>
              <b>Esc</b>
            </div>
            <div className="insp-row">
              <span>面板内选项</span>
              <b>↑ ↓ Enter</b>
            </div>
          </div>
          <div className="insp-section">
            <div className="insp-label">快捷操作</div>
            <div className="insp-actions">
              <button className="btn btn--sm" type="button" onClick={() => setPaletteOpen(true)}>
                打开命令面板 <span className="kbd">⌘K</span>
              </button>
              <button className="btn btn--sm btn--ghost" type="button" onClick={() => navigate("/")}>
                回到项目仪表 <span className="mono">/</span>
              </button>
            </div>
          </div>
        </aside>
      </div>

      {paletteOpen ? <QuickSearch onClose={() => setPaletteOpen(false)} /> : null}
      {helpOpen ? (
        <div className="palette" role="dialog" aria-label="快捷键帮助" onClick={() => setHelpOpen(false)}>
          <div className="palette__box" style={{ maxWidth: 560, padding: 18 }} onClick={(event) => event.stopPropagation()}>
            <div className="insp-label">键盘快捷键 · KEYBOARD</div>
            <div className="seal-kbd-help" style={{ marginTop: 10 }}>
              <span>命令面板 / 检索</span><span><kbd>⌘K</kbd></span>
              <span>快捷键帮助</span><span><kbd>?</kbd></span>
              <span>撤销最近绑定 / 裁决</span><span><kbd>⌘Z</kbd></span>
              <span>重做</span><span><kbd>⇧⌘Z</kbd></span>
              <span>退出聚焦 / 关闭弹层</span><span><kbd>Esc</kbd></span>
              <span>跳首页 → 数据 → 账本</span><span><kbd>g</kbd> 然后 <kbd>h</kbd>/<kbd>d</kbd>/<kbd>l</kbd></span>
              <span>跳登记簿 → 数字 → 图件库</span><span><kbd>g</kbd> 然后 <kbd>r</kbd>/<kbd>n</kbd>/<kbd>f</kbd></span>
              <span>跳分析 → 组学模态 → 核对</span><span><kbd>g</kbd> 然后 <kbd>a</kbd>/<kbd>m</kbd>/<kbd>c</kbd></span>
              <span>跳血缘图</span><span><kbd>g</kbd> 然后 <kbd>g</kbd></span>
              <span>面板内选择 / 执行</span><span><kbd>↑</kbd> <kbd>↓</kbd> <kbd>Enter</kbd></span>
            </div>
            <div style={{ marginTop: 12, textAlign: "right" }}>
              <button type="button" className="btn btn--sm" onClick={() => setHelpOpen(false)}>关闭</button>
            </div>
          </div>
        </div>
      ) : null}
      <SealToast />
    </div>
  );
}
