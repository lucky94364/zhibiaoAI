import { Link, Navigate, Route, Routes } from "react-router-dom";
import { ConfigProvider } from "antd";
import zhCN from "antd/locale/zh_CN";
import Projects from "../features/workbench/Projects";
import Workspace from "../features/workbench/Workspace";
import "../features/workbench/workbench.css";

export default function App() {
  return (
    <ConfigProvider
      locale={zhCN}
      theme={{
        token: {
          colorPrimary: "#245ee8",
          colorText: "#17233d",
          colorTextSecondary: "#64728a",
          colorBorder: "#e4eaf3",
          colorBgLayout: "#f4f7fb",
          borderRadius: 10,
          controlHeight: 38,
          fontFamily:
            '-apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", "Segoe UI", sans-serif',
        },
        components: {
          Table: { headerBg: "#f7f9fd", headerColor: "#5c6a80" },
          Button: { primaryShadow: "none", fontWeight: 500 },
          Card: { boxShadowTertiary: "0 8px 28px rgba(28, 55, 105, 0.06)" },
          Modal: { titleFontSize: 18 },
          Tabs: { itemSelectedColor: "#245ee8", inkBarColor: "#245ee8" },
        },
      }}
    >
      <header className="topbar">
        <Link to="/projects" className="brand" aria-label="回到项目首页">
          <span className="brand-mark">智</span>
          <span className="brand-name">智标 AI</span>
          <span className="brand-sub">投标材料核验助手</span>
        </Link>
        <div className="header-right">
          <span className="header-scope">供应商资格 · 商务要求</span>
        </div>
      </header>
      <main className="workbench">
        <Routes>
          <Route path="/projects" element={<Projects />} />
          <Route path="/projects/:id/*" element={<Workspace />} />
          <Route path="*" element={<Navigate to="/projects" replace />} />
        </Routes>
      </main>
      <footer className="app-footer">
        智标 AI · 逐条对照，保留依据与待确认
      </footer>
    </ConfigProvider>
  );
}
