/** Seal DS 标志组件：封印芯片、印戳、五站溯源带、证据抽屉面板。 */

import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { api } from "../api/client";
import { navigate } from "../router";
import { SealIcon } from "./SealIcon";

export type SealStatus = "verified" | "stale" | "conflict" | "unbound";

export interface SealStep {
  label: string;
  detail?: string;
  href?: string;
  active?: boolean;
}

export interface SealFocus {
  title: string;
  value?: string;
  status?: string;
  code?: string;
  steps: SealStep[];
}

export function dispatchSealFocus(focus: SealFocus) {
  window.dispatchEvent(new CustomEvent<SealFocus>("seal:focus", { detail: focus }));
}

export function useSealFocusListener(): [SealFocus | null, (next: SealFocus | null) => void] {
  const [focus, setFocus] = useState<SealFocus | null>(null);
  useEffect(() => {
    const onFocus = (event: Event) => setFocus((event as CustomEvent<SealFocus>).detail);
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setFocus(null);
    };
    window.addEventListener("seal:focus", onFocus);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("seal:focus", onFocus);
      window.removeEventListener("keydown", onKey);
    };
  }, []);
  return [focus, setFocus];
}

export function SealChip({
  code,
  status = "unbound",
  title,
  active,
  onClick,
}: {
  code?: string | null;
  status?: SealStatus;
  title?: string;
  active?: boolean;
  onClick?: () => void;
}) {
  const hash = (code || "------").replace(/[^a-zA-Z0-9]/g, "").slice(0, 4).toUpperCase() || "----";
  return (
    <button
      type="button"
      className="seal-chip"
      data-status={status}
      data-active={active ? "true" : undefined}
      title={title || `封印 ${hash}`}
      aria-label={title || `封印 ${hash}`}
      onClick={(event) => {
        event.stopPropagation();
        onClick?.();
      }}
    >
      <span className="seal-chip__hex">
        <svg viewBox="0 0 39 26" aria-hidden="true">
          <polygon className="ring" points="7,4 32,4 37,13 32,22 7,22 2,13" />
          <polygon className="core" points="9,6 30,6 34,13 30,20 9,20 5,13" />
        </svg>
        <span className="seal-chip__hash">{hash}</span>
      </span>
    </button>
  );
}

export function Stamp({ verdict }: { verdict: string }) {
  return (
    <span className="seal-stamp" data-verdict={verdict}>
      {verdict}
    </span>
  );
}

export function TraceBand({ route }: { route: string }) {
  const band = useQuery({ queryKey: ["seal-trace-band"], queryFn: api.traceBand, staleTime: 10_000 });
  const stations = band.data?.stations ?? [];
  return (
    <nav className="seal-trace" aria-label="五站溯源带">
      {(stations.length > 0
        ? stations
        : [
            { id: "data", label: "数据", path: "/registry", total: 0, ok: 0, warn: 0, bad: 0 },
            { id: "analysis", label: "分析", path: "/modalities", total: 0, ok: 0, warn: 0, bad: 0 },
            { id: "figures", label: "图件", path: "/figures/library", total: 0, ok: 0, warn: 0, bad: 0 },
            { id: "numbers", label: "数字", path: "/check/numbers", total: 0, ok: 0, warn: 0, bad: 0 },
            { id: "manuscripts", label: "稿件", path: "/check/versions", total: 0, ok: 0, warn: 0, bad: 0 },
          ]
      ).map((station, index) => {
        const pct = station.total > 0 ? Math.round((station.ok / station.total) * 100) : 0;
        const current =
          route === station.path ||
          (station.id === "data" && (route === "/data" || route.startsWith("/data?"))) ||
          (station.id === "analysis" && (route === "/analysis" || route.startsWith("/analysis?"))) ||
          (station.id === "figures" && route.startsWith("/figures"));
        return (
          <button
            key={station.id}
            type="button"
            className="seal-trace__station"
            aria-current={current ? "true" : undefined}
            onClick={() => navigate(station.path)}
          >
            <span className="seal-trace__idx">{String(index + 1).padStart(2, "0")}</span>
            <span className="seal-trace__label">{station.label}</span>
            <span className="seal-trace__num">{station.total}</span>
            <span className="seal-trace__ring" style={{ ["--pct" as string]: pct }} />
            <span className="seal-trace__sub">
              {station.ok} 已核实 · {station.warn} 待处理 · {station.bad} 冲突
            </span>
          </button>
        );
      })}
    </nav>
  );
}

export function SealEvidencePanel({
  focus,
  onClose,
}: {
  focus: SealFocus;
  onClose: () => void;
}) {
  return (
    <div data-testid="seal-evidence-panel" className="seal-chain-active">
      <div className="insp-section">
        <div className="insp-label" style={{ display: "flex", justifyContent: "space-between" }}>
          <span>证据梯 · EVIDENCE</span>
          <button type="button" className="btn btn--ghost btn--sm" onClick={onClose} title="Esc 还原">
            还原
          </button>
        </div>
        <div className="insp-value mono" style={{ fontSize: 22 }}>
          {focus.value || focus.title}
        </div>
        <div className="insp-note">
          {focus.title} {focus.code ? <SealChip code={focus.code} status={(focus.status as SealStatus) || "unbound"} /> : null}
        </div>
        <ol className="seal-evidence-ladder">
          {focus.steps.map((step, index) => (
            <li key={`${step.label}-${index}`} className={step.active ? "is-active" : undefined}>
              <div style={{ fontWeight: 600 }}>{step.label}</div>
              {step.detail ? <div className="mono" style={{ color: "var(--text-secondary)", fontSize: 11 }}>{step.detail}</div> : null}
              {step.href ? (
                <button type="button" className="btn btn--ghost btn--sm" onClick={() => navigate(step.href!)}>
                  查看 <SealIcon name="chevron-down" size={11} />
                </button>
              ) : null}
            </li>
          ))}
        </ol>
        <div className="insp-note" style={{ marginTop: 8 }}>
          按 Esc 退出聚焦，整页恢复。
        </div>
      </div>
    </div>
  );
}
