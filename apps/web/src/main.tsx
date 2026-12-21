import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import { HashRouter } from "react-router";
import { ConfigProvider } from "antd";
import zhCN from "antd/locale/zh_CN";
import "./style.css";
import { installDesktopTransport } from "./desktopTransport";
import DesktopBootstrap from "./components/DesktopBootstrap";

const isDesktop = import.meta.env.MODE === "desktop";
const hasDesktopWindow = isDesktop && (!import.meta.env.DEV || "__TAURI__" in window);

if (isDesktop) {
  void import("./desktop.css");
  // In a browser development server, /api is proxied to the isolated Desktop dev backend.
  // Production builds must always use the private Tauri transport.
  if (hasDesktopWindow) installDesktopTransport();
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <ConfigProvider
      locale={zhCN}
      theme={{
        token: {
          colorPrimary: "#fc4c12",
          borderRadius: 8,
          fontFamily: "var(--app-font-family)",
          fontSize: 14,
          fontSizeSM: 14,
        },
      }}
    >
      {hasDesktopWindow && <div className="desktop-titlebar-space">LiteHarness</div>}
      <HashRouter>{isDesktop ? <DesktopBootstrap /> : <App />}</HashRouter>
    </ConfigProvider>
  </React.StrictMode>,
);
