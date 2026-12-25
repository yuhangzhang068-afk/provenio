/** 分析 / 文献等后续波次页面：只写事实，不放占位指标。 */

import { Empty, Section } from "../components/Bits";

export function LibraryPage() {
  return (
    <Section title="文献" hint="文献库在后续波次接入">
      <Empty>文献库还没接入；当前没有文献数据。</Empty>
    </Section>
  );
}