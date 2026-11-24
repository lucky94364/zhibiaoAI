import { Link, Navigate, Route, Routes } from "react-router-dom";
import { ConfigProvider } from "antd";
import zhCN from "antd/locale/zh_CN";
import Projects from "../features/workbench/Projects";
import Workspace from "../features/workbench/Workspace";
import LegacyOverview from "./LegacyOverview";
import "../features/workbench/workbench.css";
export default function App() {
  return (
    <ConfigProvider
      locale={zhCN}
      theme={{
        token: {
          colorPrimary: "#245ee8",
          colorText: "#182745",
          borderRadius: 8,
          fontFamily:
            'Inter, -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif',
        },
        components: {
          Table: { headerBg: "#f5f7fb" },
          Button: { primaryShadow: "none" },
        },
      }}
    >
      <header className="topbar">
        <Link to="/projects" className="brand">
          <span className="brand-mark">智</span>智标 AI{" "}
          <span className="brand-note">材料核验工作台</span>
        </Link>
        <span className="header-caption">原文可追溯 · 判断有依据</span>
      </header>
      <main className="workbench">
        <Routes>
          <Route path="/projects" element={<Projects />} />
          <Route path="/projects/:id/*" element={<Workspace />} />
          <Route path="/legacy/*" element={<LegacyOverview />} />
          <Route path="*" element={<Navigate to="/projects" replace />} />
        </Routes>
      </main>
    </ConfigProvider>
  );
}
