/** Seal DS 控件库与样例屏（设计系统自证页，路由 /design）。 */

import { useState } from "react";

import { Badge, Empty, Loading, Section } from "../components/Bits";
import { FileDrop } from "../components/Controls";
import { SealChip, Stamp, dispatchSealFocus } from "../components/SealDS";
import { SealIcon } from "../components/SealIcon";
import { SEAL_ICONS } from "../components/sealIcons";

export default function DesignKitPage() {
  const [checked, setChecked] = useState(true);
  const [selectValue, setSelectValue] = useState("verified");
  const [drawer, setDrawer] = useState(false);
  const [toast, setToast] = useState(false);
  const [dialog, setDialog] = useState(false);
  const [tab, setTab] = useState("seal");
  const [offline, setOffline] = useState(false);
  const [demoFile, setDemoFile] = useState<File | null>(null);
  return (
    <>
      <Section title="Seal DS 控件库" hint="封印、印戳、控件、状态与交互样例；所有图标为自绘 1.5px 方头线性图标">
        <div className="toolbar" style={{ gap: 10, flexWrap: "wrap" }}>
          <SealChip code="a3f2c1" status="verified" onClick={() => setToast(true)} />
          <SealChip code="9c1d02" status="stale" onClick={() => setToast(true)} />
          <SealChip code="5e77aa" status="conflict" onClick={() => setToast(true)} />
          <SealChip code="1f2e30" status="unbound" onClick={() => setToast(true)} />
          <Stamp verdict="VERIFIED" />
          <Stamp verdict="PARTIAL" />
          <Stamp verdict="REFUTED" />
          <Stamp verdict="UNVERIFIABLE" />
        </div>
        <div className="toolbar" style={{ gap: 10, flexWrap: "wrap", marginTop: 12 }}>
          <label className="note">
            <input type="checkbox" checked={checked} onChange={(e) => setChecked(e.target.checked)} /> 复选框（已勾选）
          </label>
          <label className="note">
            下拉{" "}
            <select aria-label="状态示例" value={selectValue} onChange={(e) => setSelectValue(e.target.value)}>
              <option value="verified">已核实</option>
              <option value="stale">可能过期</option>
              <option value="conflict">冲突</option>
            </select>
          </label>
          <button type="button" className="btn btn--sm" onClick={() => setDrawer((v) => !v)}>
            <SealIcon name="drawer" size={13} /> 抽屉
          </button>
          <button type="button" className="btn btn--sm" onClick={() => setToast(true)}>
            <SealIcon name="toast" size={13} /> toast
          </button>
          <button type="button" className="btn btn--sm" onClick={() => setDialog(true)}>
            <SealIcon name="dialog" size={13} /> 对话框
          </button>
          <button type="button" className="btn btn--sm" onClick={() => setOffline((v) => !v)}>
            <SealIcon name={offline ? "offline" : "check-square"} size={13} /> 外置卷离线
          </button>
          <button
            type="button"
            className="btn btn--sm btn--primary"
            onClick={() =>
              dispatchSealFocus({
                title: "18.5%",
                value: "18.5%",
                status: "verified",
                code: "a3f2c1",
                steps: [
                  { label: "数字", detail: "稿件 V2 第 14 行", active: true },
                  { label: "表单元格", detail: "tables/T3.tsv · B4 = 18.5" },
                  { label: "图件", detail: "Fig2 · 火山图" },
                  { label: "运行", detail: "run #12 · OmicsFlow scrna", href: "/modalities" },
                  { label: "数据批次", detail: "B-01 · 24 样本", href: "/registry" },
                ],
              })
            }
          >
            演示：点击数字点亮整条溯源链
          </button>
        </div>
      </Section>

      <Section title="拖放区" hint="自绘虚线封条式拖放区（点击、键盘 Enter/空格、拖放；显示文件名与大小）">
        <FileDrop
          accept=".csv,.tsv,.txt,.xlsx"
          testId="designkit-file"
          file={demoFile}
          onFile={setDemoFile}
          title={offline ? "外置卷离线：接入后自动恢复扫描" : "把 csv / tsv / xlsx 拖到这里，或点击选择"}
          hint="自绘拖放区 · 不露出浏览器原生文件控件"
        />
      </Section>

      <Section title="标签页" hint="键盘可达">
        <div role="tablist" aria-label="控件标签页" className="toolbar" style={{ gap: 0 }}>
          {[
            ["seal", "封印"],
            ["ledger", "账本"],
            ["reader", "阅读器"],
          ].map(([key, label]) => (
            <button
              key={key}
              type="button"
              role="tab"
              aria-selected={tab === key}
              className={`btn btn--sm${tab === key ? " btn--primary" : ""}`}
              onClick={() => setTab(key)}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="card card--pad" style={{ marginTop: 8 }}>
          {tab === "seal" ? "封印：四态芯片 + 证据抽屉" : null}
          {tab === "ledger" ? "账本：时间线 + diff" : null}
          {tab === "reader" ? "阅读器：段落流 + 引用卡" : null}
        </div>
      </Section>

      <Section title="空 / 载 / 错 / 离线四态">
        <div className="seal-dossier">
          <div className="seal-dossier__col">
            <h3>EMPTY</h3>
            <Empty>还没有数据。拖进一张表开始。</Empty>
          </div>
          <div className="seal-dossier__col">
            <h3>LOADING</h3>
            <Loading rows={2} />
          </div>
          <div className="seal-dossier__col">
            <h3>ERROR</h3>
            <div className="confirm">
              <div className="confirm__body">
                <div className="confirm__title">接口调用失败</div>
                <p className="confirm__text">请确认本机 Studio 后端正在运行。</p>
              </div>
            </div>
          </div>
          <div className="seal-dossier__col">
            <h3>OFFLINE</h3>
            <p className="note">
              <SealIcon name="offline" size={14} /> 外置卷 A 离线：只读数据保留，扫描暂停。
            </p>
            <Badge tone="unclaimed">离线</Badge>
          </div>
        </div>
      </Section>

      <Section title="28 枚原创图标">
        <div className="seal-gallery" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(96px, 1fr))" }}>
          {(Object.keys(SEAL_ICONS) as Array<keyof typeof SEAL_ICONS>).map((name) => (
            <div key={name} className="seal-plate" style={{ textAlign: "center", padding: 12 }}>
              <SealIcon name={name} size={24} />
              <div className="seal-plate__meta">{name}</div>
            </div>
          ))}
        </div>
      </Section>

      {drawer ? (
        <div className="seal-diff" data-testid="kit-drawer" style={{ position: "fixed", right: 0, top: 0, bottom: 0, width: 320, zIndex: 70 }}>
          <div className="insp-label">证据抽屉 · DRAWER</div>
          <p>数字 18.5% → 表 T3!B4 → 图 Fig2 → 运行 #12 → 批次 B-01</p>
          <button type="button" className="btn btn--sm" onClick={() => setDrawer(false)}>关闭</button>
        </div>
      ) : null}
      {toast ? (
        <div role="status" className="seal-diff" style={{ position: "fixed", right: 18, bottom: 18, width: 280, zIndex: 80 }}>
          已盖印：裁决与绑定会写入账本。
          <button type="button" className="btn btn--ghost btn--sm" onClick={() => setToast(false)}>知道了</button>
        </div>
      ) : null}
      {dialog ? (
        <div className="palette" role="dialog" aria-label="示例对话框" onClick={() => setDialog(false)}>
          <div className="palette__box" style={{ maxWidth: 420, padding: 20 }} onClick={(e) => e.stopPropagation()}>
            <div className="confirm__title">确认设为终稿？</div>
            <p className="confirm__text">同族其余版本将标为已取代，依赖旧稿的数字将标为可能过期。</p>
            <div className="confirm__actions">
              <button type="button" className="btn btn--primary btn--sm" onClick={() => setDialog(false)}>确认</button>
              <button type="button" className="btn btn--sm" onClick={() => setDialog(false)}>取消</button>
            </div>
          </div>
        </div>
      ) : null}
    </>
  );
}
