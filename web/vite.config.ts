import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// 5187 is this portal's own local port (ALPAXPRIME/PORTS.md). strictPort: fail rather than drift to another port,
// because the Cognito app client only allows http://localhost:5187/ as a local callback.
export default defineConfig({
  plugins: [react()],
  server: { port: 5187, strictPort: true, host: "localhost" },
  preview: { port: 5187, strictPort: true, host: "localhost" },
  build: { sourcemap: false },
});
