import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import MockLogin from "./MockLogin";
import { MOCK } from "./config";
import "./styles.css";

// In mock mode, /mock-login/oauth2/authorize stands in for Cognito's managed login page.
const page = MOCK && location.pathname.startsWith("/mock-login") ? <MockLogin /> : <App />;
createRoot(document.getElementById("root")!).render(<StrictMode>{page}</StrictMode>);
