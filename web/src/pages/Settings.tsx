/** 设置：本机档案库、数据目录、crosscheck 配置状态、主题与快捷键（全部来自 /api/health）。 */

import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../api/client";
import type { EnvironmentOut } from "../api/client";
import { ErrorBox, Loading, Section } from "../components/Bits";

function EnvironmentSection() {
  const queryClient = useQueryClient();
  const environments = useQuery({ queryKey: ["environments"], queryFn: api.environments });
  const [name, setName] = useState("");
  const [host, setHost] = useState("");
  const [port, setPort] = useState("22");
  const [username, setUsername] = useState("");
  const [credentialEnv, setCredentialEnv] = useState("");
  const [remoteDir, setRemoteDir] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  const create = async () => {
    setError("");
    setNotice("");
    try {
      const created = await api.createEnvironment({
        name: name.trim(),
        host: host.trim(),
        port: Number(port) || 22,
        username: username.trim(),
        credential_env: credentialEnv.trim(),
        remote_dir: remoteDir.trim(),
      });
      setNotice(`已保存远程执行环境「${created.name}」（预留：只保存非敏感配置与凭据环境变量名）`);
      setName("");
      setHost("");
      setPort("22");
      setUsername("");
      setCredentialEnv("");
      setRemoteDir("");
      await queryClient.invalidateQueries({ queryKey: ["environments"] });
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const remove = async (item: EnvironmentOut) => {
    setError("");
    setNotice("");
    try {
      await api.deleteEnvironment(item.id);
      await queryClient.invalidateQueries({ queryKey: ["environments"] });
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <Section
      title="运行位置（执行环境）"
      hint="默认本机运行，数据不离开这台电脑；远程服务器为预留能力，只保存连接配置与凭据环境变量名"
    >
      {environments.error ? <ErrorBox error={environments.error} /> : null}
      <div className="environment-list">
        {(environments.data?.items ?? []).map((item) => (
          <div className="environment-item" key={item.id} data-testid={`environment-${item.id}`}>
            <div>
              <strong>{item.name}</strong>{" "}
              <span className={`badge badge--${item.kind === "local" ? "verified" : "draft"}`}>
                {item.kind === "local" ? "本机 · 默认" : "远程 · 预留"}
              </span>
              <div className="note">{item.note}</div>
              {item.kind === "remote" ? (
                <div className="note mono">
                  {item.username}@{item.host}:{item.port} · {item.remote_dir} · {item.credential_note}
                </div>
              ) : null}
            </div>
            {item.kind === "remote" ? (
              <button type="button" className="btn btn--sm btn--ghost" onClick={() => remove(item)}>
                删除
              </button>
            ) : null}
          </div>
        ))}
      </div>
      <div className="param-form" style={{ marginTop: 12 }}>
        <div className="field__label">登记预留的远程服务器（不保存密码/密钥）</div>
        <div className="toolbar">
          <label className="field field--inline">
            <span className="field__label">名称</span>
            <input
              className="input"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="例如 计算服务器"
              data-testid="env-name"
            />
          </label>
          <label className="field field--inline">
            <span className="field__label">主机</span>
            <input
              className="input"
              value={host}
              onChange={(e) => setHost(e.target.value)}
              placeholder="例如 192.0.2.10"
              data-testid="env-host"
            />
          </label>
          <label className="field field--inline">
            <span className="field__label">端口</span>
            <input
              className="input environment-port"
              value={port}
              onChange={(e) => setPort(e.target.value)}
              data-testid="env-port"
            />
          </label>
        </div>
        <div className="toolbar">
          <label className="field field--inline">
            <span className="field__label">用户名</span>
            <input
              className="input"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="例如 analyst"
              data-testid="env-user"
            />
          </label>
          <label className="field field--inline">
            <span className="field__label">凭据环境变量名（不是密码本身）</span>
            <input
              className="input"
              value={credentialEnv}
              onChange={(e) => setCredentialEnv(e.target.value)}
              placeholder="例如 PROVENIO_REMOTE_KEY"
              data-testid="env-credential"
            />
          </label>
          <label className="field field--inline">
            <span className="field__label">远端工作目录</span>
            <input
              className="input"
              value={remoteDir}
              onChange={(e) => setRemoteDir(e.target.value)}
              placeholder="例如 /data/provenio"
              data-testid="env-dir"
            />
          </label>
        </div>
        <p className="field__help">
          密码、私钥、访问令牌不会写入档案库，也不要在任何输入框里填写；这里只保存环境变量名，运行时由本机环境提供（远程执行本轮为预留能力）。
        </p>
        <div className="toolbar">
          <button
            type="button"
            className="btn btn--sm"
            disabled={!name.trim() || !host.trim() || !username.trim() || !credentialEnv.trim() || !remoteDir.trim()}
            onClick={create}
            data-testid="env-create"
          >
            保存远程配置
          </button>
          {notice ? <span className="note">{notice}</span> : null}
          {error ? <span className="confirm">{error}</span> : null}
        </div>
      </div>
    </Section>
  );
}

export default function SettingsPage() {
  const [backupNote, setBackupNote] = useState<string | null>(null);
  const [backupBusy, setBackupBusy] = useState(false);
  const health = useQuery({ queryKey: ["health"], queryFn: api.health });

  const toggleTheme = (theme: "light" | "dark") => {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("provenio-theme", theme);
  };

  return (
    <>
      <Section title="设置" hint="本机优先：所有数据都保存在这台电脑上">
        {health.isLoading ? <Loading rows={3} /> : null}
        {health.error ? <ErrorBox error={health.error} /> : null}
        {health.data ? (
          <dl className="kv">
            <dt>档案库文件</dt>
            <dd className="mono">{health.data.db}</dd>
            <dt>卡片总数</dt>
            <dd>{health.data.cards_total}</dd>
            <dt>数据文件目录</dt>
            <dd className="mono">{health.data.data_dir || ".local_data"}</dd>
            <dt>crosscheck 核对</dt>
            <dd>
              {health.data.crosscheck_configured
                ? "已配置（环境变量 PROVENIO_CROSSCHECK_ROOT 指向 agent-crosscheck）"
                : "未配置：在「核对 → 数字溯源」里点击核对时会提示如何设置"}
            </dd>
          </dl>
        ) : null}
      </Section>

      <Section title="外观">
        <div className="toolbar">
          <button className="btn btn--sm" type="button" onClick={() => toggleTheme("light")}>
            浅色
          </button>
          <button className="btn btn--sm" type="button" onClick={() => toggleTheme("dark")}>
            深色
          </button>
          <span className="note">也可以在右上角切换；选择保存在本机浏览器里。</span>
        </div>
      </Section>

      <EnvironmentSection />

      <Section title="备份与恢复" hint="在线热备份 SQLite 档案库到 data/backups/，附 SHA-256 清单；恢复用 scripts/backup_restore.py --restore 文件 --db 目标">
        <div className="toolbar" style={{ gap: 8 }}>
          <button
            type="button"
            className="btn btn--sm"
            disabled={backupBusy}
            data-testid="backup-export"
            onClick={() => {
              setBackupBusy(true);
              void api.backupExport("manual")
                .then((m) => setBackupNote(`已备份 ${m.file}（${(m.size_bytes / 1024).toFixed(0)} KB，sha256 ${m.sha256.slice(0, 16)}…）`))
                .catch((e: Error) => setBackupNote(e.message))
                .finally(() => setBackupBusy(false));
            }}
          >
            {backupBusy ? "备份中…" : "立即备份"}
          </button>
          {backupNote ? <span className="note" data-testid="backup-note">{backupNote}</span> : null}
        </div>
      </Section>

      <Section title="快捷键" hint="按 ? 可在任意页面打开快捷键帮助">
        <dl className="kv">
          <dt>全局检索</dt>
          <dd><span className="kbd">⌘K</span>（Windows 为 Ctrl+K）：随时唤起检索框，按 Esc 关闭</dd>
          <dt>快捷键帮助</dt>
          <dd><span className="kbd">?</span>：打开/关闭帮助面板</dd>
          <dt>跳转</dt>
          <dd><span className="kbd">g</span> 然后 <span className="kbd">h</span>/<span className="kbd">d</span>/<span className="kbd">l</span>/<span className="kbd">r</span>/<span className="kbd">n</span>/<span className="kbd">f</span>/<span className="kbd">a</span>/<span className="kbd">m</span>/<span className="kbd">c</span>/<span className="kbd">g</span></dd>
          <dt>撤销 / 重做</dt>
          <dd><span className="kbd">⌘Z</span> / <span className="kbd">⇧⌘Z</span>：撤销或重做最近一次批量确认或终稿裁决</dd>
        </dl>
      </Section>
    </>
  );
}