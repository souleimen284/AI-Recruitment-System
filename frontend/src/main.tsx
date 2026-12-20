import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { HashRouter } from "react-router-dom";
import App from "./App";
import { ActiveJobProvider } from "./lib/activeJob";
import "./styles.css";

const queryClient = new QueryClient({ defaultOptions: { queries: { refetchOnWindowFocus: true, retry: 1 } } });

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <ActiveJobProvider>
        <HashRouter>
          <App />
        </HashRouter>
      </ActiveJobProvider>
    </QueryClientProvider>
  </StrictMode>,
);
