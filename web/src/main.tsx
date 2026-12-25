import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import App from "./App";
import "./styles/tokens.css";
import "./styles/components.css";
import "./styles/blocks.css";
import "./styles/workbench.css";
import "./styles/s3-workspace.css";
import "./styles/ide-tokens.css";
import "./styles/ide-layout.css";
import "./styles/ide-pages.css";
import "./styles/seal-tokens.css";
import "./styles/seal.css";
import "./styles/hub.css";
import "./styles/obsidian-ledger.css";
import "./styles/obsidian-ledger-pages.css";
import "./styles/home.css";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { refetchOnWindowFocus: false, staleTime: 15_000, retry: 1 },
  },
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <App />
    </QueryClientProvider>
  </StrictMode>,
);
