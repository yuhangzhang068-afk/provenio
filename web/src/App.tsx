/** 应用入口与路由表（哈希路由，无额外依赖）。
 *
 * 主导航：首页 · 数据 · 分析 · 图件 · 结果与报告 · 核对 · 文献 · 设置。
 * PF1 的数字溯源、待处理、版本裁决、孤儿与过期迁入「核对」栏（/check/*），旧路径保留兼容。
 */

import { Suspense, lazy } from "react";

import { useRoute } from "./router";
import { Chrome } from "./components/Chrome";
import { Loading } from "./components/Bits";
import Home from "./pages/Home";
import HomeSpace from "./pages/HomeSpace";
import DataPage from "./pages/Data";
import FigureLibraryPage from "./pages/FigureLibrary";
import NumbersPage from "./pages/Numbers";
import TodoPage from "./pages/Todo";
import ConfirmPage from "./pages/Confirm";
import OrphansPage from "./pages/Orphans";
import ResultsPage from "./pages/Results";
import SettingsPage from "./pages/Settings";
import LibraryPage from "./pages/Library";
import SearchPage from "./pages/Search";
import CardDetailPage from "./pages/CardDetail";
import ExecutionsPage from "./pages/Executions";
import FilesPage from "./pages/Files";
import RegistryPage from "./pages/Registry";
import VersionsPage from "./pages/Versions";
import ModalitiesPage from "./pages/Modalities";
import CitationsPage from "./pages/Citations";
import LedgerPage from "./pages/Ledger";
import DesignKitPage from "./pages/DesignKit";
import LineagePage from "./pages/Lineage";
import ResearchHubPage from "./pages/ResearchHub";
import KnowledgePage from "./pages/Knowledge";
import QAPage from "./pages/QA";

const OverviewPage = lazy(() => import("./pages/Overview"));
const ProvenancePage = lazy(() => import("./pages/Provenance"));

export default function App() {
  const route = useRoute();
  const parts = route.split("/").filter(Boolean);

  let page: React.ReactNode;
  if (parts[0] === "ledger") {
    page = <LedgerPage />;
  } else if (parts[0] === "researchhub") {
    page = <ResearchHubPage />;
  } else if (parts[0] === "knowledge") {
    page = <KnowledgePage />;
  } else if (parts[0] === "qa") {
    page = <QAPage />;
  } else if (parts[0] === "design") {
    page = <DesignKitPage />;
  } else if (parts[0] === "lineage") {
    page = <LineagePage />;
  } else if (parts[0] === "search") {
    page = <SearchPage />;
  } else if (parts[0] === "card" && parts[1]) {
    page = <CardDetailPage cardId={Number(parts[1])} />;
  } else if (parts[0] === "data") {
    page = <DataPage />;
  } else if (parts[0] === "registry") {
    page = <RegistryPage />;
  } else if (parts[0] === "modalities") {
    page = <ModalitiesPage />;
  } else if (parts[0] === "analysis") {
    page = <ModalitiesPage />;
  } else if (parts[0] === "executions") {
    page = <ExecutionsPage />;
  } else if (parts[0] === "files") {
    page = <FilesPage />;
  } else if (parts[0] === "figures" && parts[1] === "library") {
    page = <FigureLibraryPage />;
  } else if (parts[0] === "figures") {
    page = <FigureLibraryPage />;
  } else if (parts[0] === "results" || parts[0] === "delivery") {
    page = <ResultsPage />;
  } else if (parts[0] === "library" && parts[1] === "citations") {
    page = <CitationsPage />;
  } else if (parts[0] === "library") {
    page = <LibraryPage />;
  } else if (parts[0] === "settings") {
    page = <SettingsPage />;
  } else if (parts[0] === "numbers" || (parts[0] === "check" && parts[1] === "numbers")) {
    page = <NumbersPage />;
  } else if (parts[0] === "todo" || (parts[0] === "check" && parts[1] === "todo")) {
    page = <TodoPage />;
  } else if (parts[0] === "check" && parts[1] === "versions") {
    page = <VersionsPage />;
  } else if (parts[0] === "confirm" || (parts[0] === "check" && parts[1] === "families")) {
    page = <ConfirmPage />;
  } else if (parts[0] === "orphans" || (parts[0] === "check" && parts[1] === "orphans")) {
    page = <OrphansPage />;
  } else if (parts[0] === "check") {
    page = <NumbersPage />;
  } else if (parts[0] === "overview") {
    page = <OverviewPage />;
  } else if (parts[0] === "provenance") {
    page = <ProvenancePage />;
  } else {
    page = <Home />;
  }

  // 科研之家是独立的应用界面，不套后台的侧栏
  if (parts[0] === "home") {
    return <HomeSpace />;
  }

  return (
    <Chrome>
      <Suspense fallback={<Loading rows={4} />}>{page}</Suspense>
    </Chrome>
  );
}