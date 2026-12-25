/** 增量扫描的流式过程反馈：超过 2 秒的步骤显示文字进度。 */

import { useEffect, useRef, useState } from "react";

import { api } from "../api/client";

interface ScanEvent {
  step: string;
  title: string;
  detail?: string;
  elapsed_s?: number | null;
  done?: boolean;
  error?: string;
}

export function ScanProgress() {
  const [events, setEvents] = useState<ScanEvent[]>([]);
  const [running, setRunning] = useState(false);
  const sourceRef = useRef<EventSource | null>(null);

  useEffect(() => {
    return () => {
      sourceRef.current?.close();
    };
  }, []);

  const start = async () => {
    setEvents([]);
    setRunning(true);
    try {
      await api.startScan();
    } catch (error) {
      setEvents([{ step: "error", title: "启动失败", detail: String(error), done: true }]);
      setRunning(false);
      return;
    }
    const source = new EventSource("/api/scan/events");
    sourceRef.current = source;
    source.onmessage = (message) => {
      const event = JSON.parse(message.data) as ScanEvent;
      setEvents((prev) => [...prev, event]);
      if (event.done) {
        setRunning(false);
        source.close();
      }
    };
    source.onerror = () => {
      setRunning(false);
      source.close();
    };
  };

  return (
    <div className="card card--pad">
      <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
        <button className="btn btn--primary btn--sm" type="button" onClick={start} disabled={running}>
          {running ? "扫描进行中…" : "跑一次增量扫描"}
        </button>
        <span className="section__hint">只读扫描，不写入任何原始目录</span>
      </div>
      {events.length > 0 ? (
        <div className="steps" style={{ marginTop: 16 }}>
          {events.map((event, index) => (
            <div key={index} className={`step ${event.done ? "step--done" : "step--active"}`}>
              <span className="step__mark">{event.done ? "✓" : "◐"}</span>
              <div>
                <div className="step__title">{event.title}</div>
                {event.detail ? <div className="step__meta">{event.detail}</div> : null}
                {event.elapsed_s != null ? (
                  <div className="step__meta">耗时 {event.elapsed_s} 秒</div>
                ) : null}
              </div>
            </div>
          ))}
        </div>
      ) : null}
    </div>
  );
}
