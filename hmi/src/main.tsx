import { StrictMode, lazy, Suspense } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./styles.css";

// ?study opens the participant-facing study (src/study/), everything else the HMI.
const StudyApp = lazy(() => import("./study/StudyApp"));
const study = new URLSearchParams(window.location.search).has("study");

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {study ? (
      <Suspense fallback={null}>
        <StudyApp />
      </Suspense>
    ) : (
      <App />
    )}
  </StrictMode>,
);
