import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import { HashRouter } from "react-router";
import { ConfigProvider } from "antd";
import zhCN from "antd/locale/zh_CN";
import "./style.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <ConfigProvider
      locale={zhCN}
      theme={{
        token: {
          colorPrimary: "#3576d8",
          borderRadius: 8,
          fontFamily: "var(--app-font-family)",
          fontSize: 14,
          fontSizeSM: 14,
        },
      }}
    >
      <HashRouter><App /></HashRouter>
    </ConfigProvider>
  </React.StrictMode>,
);
