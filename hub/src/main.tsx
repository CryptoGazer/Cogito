import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import "./fonts.css";
import "./tokens.css";
import "./implace/implace.css";
import "./glass.css";
import "./night.css";
import { App } from "./App";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
