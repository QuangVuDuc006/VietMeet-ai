import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { App } from "./App";
import "./styles/global.css";
import "./styles/record-detail.css";
import { applyTheme, getInitialTheme } from "./theme";

applyTheme(getInitialTheme());

const rootElement = document.getElementById("root");

if (!rootElement) {
  throw new Error("Không tìm thấy phần tử gốc của ứng dụng.");
}

createRoot(rootElement).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
