/** 自绘原生控件：文件拖放区（可点击/键盘/拖放，显示文件名与大小）与日期选择（YYYY-MM-DD + 月历）。 */

import { useEffect, useRef, useState } from "react";

import { SealIcon } from "./SealIcon";

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function FileDrop({
  accept,
  onFile,
  title = "拖进文件，或点击这里选择",
  hint,
  file = null,
  testId,
  compact = false,
  disabled = false,
  className = "",
}: {
  accept?: string;
  onFile: (file: File) => void;
  title?: string;
  hint?: string;
  file?: File | null;
  testId?: string;
  compact?: boolean;
  disabled?: boolean;
  className?: string;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const open = () => {
    if (!disabled) inputRef.current?.click();
  };
  const pick = (picked: File | null | undefined) => {
    if (picked && !disabled) onFile(picked);
  };
  return (
    <div
      className={`seal-filedrop${over ? " is-over" : ""}${compact ? " seal-filedrop--compact" : ""}${
        className ? ` ${className}` : ""
      }`}
      data-over={over}
      role="button"
      tabIndex={disabled ? -1 : 0}
      aria-disabled={disabled || undefined}
      onClick={open}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          open();
        }
      }}
      onDragOver={(event) => {
        event.preventDefault();
        if (!disabled) setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(event) => {
        event.preventDefault();
        setOver(false);
        pick(event.dataTransfer.files?.[0]);
      }}
    >
      <span className="seal-filedrop__icon">
        <SealIcon name="drag-drop" size={compact ? 14 : 20} />
      </span>
      <span className="seal-filedrop__body">
        <span className="seal-filedrop__title">{title}</span>
        {!compact && hint ? <span className="seal-filedrop__hint">{hint}</span> : null}
        {file ? (
          <span className="seal-filedrop__file" data-testid={testId ? `${testId}-picked` : undefined}>
            {file.name} · {formatBytes(file.size)}
          </span>
        ) : (
          <span className="seal-filedrop__file seal-filedrop__file--empty">未选择文件</span>
        )}
      </span>
      <input
        ref={inputRef}
        type="file"
        accept={accept}
        hidden
        tabIndex={-1}
        aria-hidden="true"
        data-testid={testId}
        onChange={(event) => {
          pick(event.target.files?.[0]);
          event.target.value = "";
        }}
      />
    </div>
  );
}

const WEEKDAYS = ["一", "二", "三", "四", "五", "六", "日"];

function pad2(value: number): string {
  return String(value).padStart(2, "0");
}

function toIso(year: number, month: number, day: number): string {
  return `${year}-${pad2(month)}-${pad2(day)}`;
}

function todayIso(): string {
  const now = new Date();
  return toIso(now.getFullYear(), now.getMonth() + 1, now.getDate());
}

type Ymd = { year: number; month: number; day: number };

function parseYmd(raw: string): Ymd | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(raw.trim());
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  if (month < 1 || month > 12 || day < 1) return null;
  const daysInMonth = new Date(year, month, 0).getDate();
  if (day > daysInMonth) return null;
  return { year, month, day };
}

export function DatePicker({
  value,
  onChange,
  placeholder = "YYYY-MM-DD",
  testId,
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  testId?: string;
}) {
  const [text, setText] = useState(value);
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const initial = parseYmd(value) ?? { year: new Date().getFullYear(), month: new Date().getMonth() + 1, day: 0 };
  const [view, setView] = useState({ year: initial.year, month: initial.month });

  useEffect(() => {
    setText(value);
  }, [value]);

  useEffect(() => {
    if (!open) return undefined;
    const onDocClick = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) setOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDocClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const invalid = text.trim() !== "" && parseYmd(text) === null;
  const selected = parseYmd(value) ?? parseYmd(text);

  const updateText = (next: string) => {
    setText(next);
    const parsed = parseYmd(next);
    if (parsed) {
      onChange(toIso(parsed.year, parsed.month, parsed.day));
      setView({ year: parsed.year, month: parsed.month });
    } else if (next.trim() === "") {
      onChange("");
    }
  };

  const openCalendar = () => {
    const base = selected ?? parseYmd(todayIso());
    if (base) setView({ year: base.year, month: base.month });
    setOpen((prev) => !prev);
  };

  const stepMonth = (delta: number) => {
    setView((prev) => {
      const next = new Date(prev.year, prev.month - 1 + delta, 1);
      return { year: next.getFullYear(), month: next.getMonth() + 1 };
    });
  };

  const choose = (year: number, month: number, day: number) => {
    const iso = toIso(year, month, day);
    setText(iso);
    onChange(iso);
    setOpen(false);
  };

  const daysInMonth = new Date(view.year, view.month, 0).getDate();
  const firstWeekday = (new Date(view.year, view.month - 1, 1).getDay() + 6) % 7;
  const today = todayIso();

  return (
    <div className="seal-date" ref={rootRef} data-testid={testId}>
      <div className="seal-date__control">
        <input
          className="seal-date__input"
          type="text"
          inputMode="numeric"
          aria-label="日期 YYYY-MM-DD"
          aria-invalid={invalid || undefined}
          placeholder={placeholder}
          value={text}
          onChange={(event) => updateText(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "ArrowDown") {
              event.preventDefault();
              setOpen(true);
            }
          }}
        />
        <button
          type="button"
          className="seal-date__toggle"
          aria-label="打开月历选择日期"
          aria-expanded={open}
          onClick={openCalendar}
        >
          <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
            <rect x="3" y="5" width="18" height="16" />
            <path d="M3 10h18M8 3v4M16 3v4" />
          </svg>
        </button>
      </div>
      {invalid ? (
        <span className="seal-date__error" role="alert">
          日期格式应为 YYYY-MM-DD
        </span>
      ) : null}
      {open ? (
        <div className="seal-calendar" role="dialog" aria-label="选择日期">
          <div className="seal-calendar__head">
            <button type="button" className="seal-calendar__nav" aria-label="上个月" onClick={() => stepMonth(-1)}>
              ‹
            </button>
            <span className="seal-calendar__label mono">
              {view.year} 年 {view.month} 月
            </span>
            <button type="button" className="seal-calendar__nav" aria-label="下个月" onClick={() => stepMonth(1)}>
              ›
            </button>
          </div>
          <div className="seal-calendar__weekdays" aria-hidden="true">
            {WEEKDAYS.map((day) => (
              <span key={day}>{day}</span>
            ))}
          </div>
          <div className="seal-calendar__grid">
            {Array.from({ length: firstWeekday }, (_, index) => (
              <span key={`blank-${index}`} className="seal-calendar__blank" />
            ))}
            {Array.from({ length: daysInMonth }, (_, index) => {
              const day = index + 1;
              const iso = toIso(view.year, view.month, day);
              const isSelected = selected ? iso === toIso(selected.year, selected.month, selected.day) : false;
              return (
                <button
                  key={iso}
                  type="button"
                  className={`seal-calendar__day${isSelected ? " is-selected" : ""}${
                    iso === today ? " is-today" : ""
                  }`}
                  aria-pressed={isSelected}
                  onClick={() => choose(view.year, view.month, day)}
                >
                  {day}
                </button>
              );
            })}
          </div>
          <div className="seal-calendar__foot">
            <button
              type="button"
              className="btn btn--sm btn--ghost"
              onClick={() => {
                const parsed = parseYmd(today);
                if (parsed) choose(parsed.year, parsed.month, parsed.day);
              }}
            >
              今天
            </button>
            <button
              type="button"
              className="btn btn--sm btn--ghost"
              onClick={() => {
                setText("");
                onChange("");
                setOpen(false);
              }}
            >
              清空
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
