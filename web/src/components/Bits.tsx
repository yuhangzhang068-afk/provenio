/** 通用小部件：徽标、统计块、区块标题、空态、错误提示。 */

import { useState, type ReactNode } from "react";

import { SealIcon } from "./SealIcon";

export function Badge({ tone, children }: { tone: string; children: ReactNode }) {
  return <span className={`badge badge--${tone}`}>{children}</span>;
}

const STATUS_TONE: Record<string, string> = {
  final: "final",
  draft: "draft",
  unclaimed: "unclaimed",
  exploratory: "exploratory",
  preset: "unclaimed",
  superseded: "unclaimed",
};

const STATUS_LABEL: Record<string, string> = {
  final: "终稿",
  draft: "草稿",
  unclaimed: "未认领",
  exploratory: "探索",
  preset: "预设",
  superseded: "被取代",
};

export function StatusBadge({ status }: { status?: string | null }) {
  if (!status) return <span className="result__kind">未标状态</span>;
  return <Badge tone={STATUS_TONE[status] ?? "unclaimed"}>{STATUS_LABEL[status] ?? status}</Badge>;
}

export function VerifiedBadge({ verified }: { verified: number }) {
  return verified ? (
    <Badge tone="verified">已核验</Badge>
  ) : (
    <Badge tone="unverified">未核验</Badge>
  );
}

export function Tile({
  label,
  value,
  delta,
}: {
  label: string;
  value: ReactNode;
  delta?: ReactNode;
}) {
  return (
    <div className="tile">
      <span className="tile__label">{label}</span>
      <span className="tile__value">{value}</span>
      {delta ? <span className="tile__delta">{delta}</span> : null}
    </div>
  );
}

export function Section({
  title,
  hint,
  children,
  collapsible = false,
  defaultOpen = false,
  summary,
}: {
  title: string;
  hint?: ReactNode;
  children: ReactNode;
  collapsible?: boolean;
  defaultOpen?: boolean;
  summary?: ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);
  if (!collapsible) {
    return (
      <section>
        <div className="section__head">
          <h2 className="section__title">{title}</h2>
          {hint ? <span className="section__hint">{hint}</span> : null}
        </div>
        {children}
      </section>
    );
  }
  return (
    <section className={open ? "seal-fold is-open" : "seal-fold"}>
      <div className="section__head seal-fold__head">
        <h2 className="section__title">
          <button
            type="button"
            className="seal-fold__toggle"
            aria-expanded={open}
            onClick={() => setOpen((value) => !value)}
          >
            <span className="seal-fold__chevron">
              <SealIcon name="chevron-down" size={12} />
            </span>
            <span>{title}</span>
          </button>
        </h2>
        {!open && summary ? <span className="seal-fold__summary">{summary}</span> : null}
        {hint ? <span className="section__hint">{hint}</span> : null}
      </div>
      {open ? <div className="seal-fold__body">{children}</div> : null}
    </section>
  );
}

type EmptyVariant = "ledger" | "lineage" | "desk" | "search";

function EmptyArt({ variant }: { variant: EmptyVariant }) {
  if (variant === "lineage") {
    return (
      <svg width="78" height="56" viewBox="0 0 78 56" fill="none" aria-hidden="true">
        <path d="M18 28H35M45 28L58 16M45 28L58 40" stroke="currentColor" strokeOpacity="0.45" strokeWidth="1.4" strokeDasharray="3 3" />
        <rect x="6" y="20" width="14" height="16" rx="4" stroke="currentColor" strokeWidth="1.5" fill="currentColor" fillOpacity="0.08" />
        <circle cx="40" cy="28" r="6" stroke="currentColor" strokeWidth="1.5" fill="currentColor" fillOpacity="0.12" />
        <rect x="58" y="9" width="14" height="14" rx="4" stroke="currentColor" strokeOpacity="0.7" strokeWidth="1.3" />
        <rect x="58" y="33" width="14" height="14" rx="4" stroke="currentColor" strokeOpacity="0.7" strokeWidth="1.3" />
      </svg>
    );
  }
  if (variant === "desk") {
    return (
      <svg width="78" height="56" viewBox="0 0 78 56" fill="none" aria-hidden="true">
        <path d="M14 46H64" stroke="currentColor" strokeOpacity="0.45" strokeWidth="1.5" strokeLinecap="round" />
        <path d="M26 46V26L38 14H50" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
        <path d="M46 14L56 22H42L46 14Z" stroke="currentColor" strokeWidth="1.5" fill="currentColor" fillOpacity="0.14" />
        <path d="M49 26V30M43 27L41 31M55 27L57 31" stroke="currentColor" strokeOpacity="0.55" strokeWidth="1.3" strokeLinecap="round" />
        <rect x="20" y="39" width="18" height="7" rx="2" stroke="currentColor" strokeOpacity="0.7" strokeWidth="1.3" />
      </svg>
    );
  }
  if (variant === "search") {
    return (
      <svg width="78" height="56" viewBox="0 0 78 56" fill="none" aria-hidden="true">
        <circle cx="35" cy="26" r="13" stroke="currentColor" strokeWidth="1.5" fill="currentColor" fillOpacity="0.08" />
        <path d="M45 36L56 47" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
        <path d="M29 26H41M35 20V32" stroke="currentColor" strokeOpacity="0.5" strokeWidth="1.3" strokeLinecap="round" />
      </svg>
    );
  }
  return (
    <svg width="78" height="56" viewBox="0 0 78 56" fill="none" aria-hidden="true">
      <rect x="16" y="10" width="46" height="36" rx="6" stroke="currentColor" strokeWidth="1.5" fill="currentColor" fillOpacity="0.07" />
      <path d="M28 10V46" stroke="currentColor" strokeOpacity="0.4" strokeWidth="1.3" />
      <path d="M35 20H54M35 28H50M35 36H46" stroke="currentColor" strokeOpacity="0.65" strokeWidth="1.4" strokeLinecap="round" />
      <circle cx="22" cy="20" r="2" fill="currentColor" />
      <circle cx="22" cy="28" r="2" fill="currentColor" fillOpacity="0.55" />
    </svg>
  );
}

export function Empty({
  children,
  title,
  variant = "ledger",
}: {
  children: ReactNode;
  title?: string;
  variant?: EmptyVariant;
}) {
  return (
    <div className="empty">
      <div className="empty__art">
        <EmptyArt variant={variant} />
      </div>
      {title ? <div className="empty__title">{title}</div> : null}
      <div className="empty__body">{children}</div>
    </div>
  );
}

export function ErrorBox({ error }: { error: unknown }) {
  const message = error instanceof Error ? error.message : String(error);
  return (
    <div className="confirm" role="alert">
      <div className="confirm__body">
        <div className="confirm__title">接口调用失败</div>
        <p className="confirm__text">{message}</p>
        <div className="confirm__actions">
          <span className="note">请确认已运行 studio web 且档案库路径正确。</span>
        </div>
      </div>
    </div>
  );
}

export function Loading({ rows = 3 }: { rows?: number }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      {Array.from({ length: rows }).map((_, index) => (
        <div key={index} className="skeleton" style={{ width: `${90 - index * 12}%` }} />
      ))}
    </div>
  );
}
