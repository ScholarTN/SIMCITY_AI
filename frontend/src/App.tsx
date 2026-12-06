import { lazy, Suspense } from "react";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { Layout } from "@/components/Layout";
import { Loading } from "@/components/common";
import { AppProvider } from "@/lib/store";
import Overview from "@/pages/Overview";
import Simulation from "@/pages/Simulation";
import Analytics from "@/pages/Analytics";
import Scenarios from "@/pages/Scenarios";
import DataSources from "@/pages/DataSources";
import Reports from "@/pages/Reports";

// the map bundle (mapbox-gl + draw) is large: load it on demand
const CityMap = lazy(() => import("@/pages/CityMap"));

export function AppRoutes() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Overview />} />
        <Route
          path="map"
          element={
            <Suspense fallback={<Loading label="Loading map…" />}>
              <CityMap />
            </Suspense>
          }
        />
        <Route path="simulation" element={<Simulation />} />
        <Route path="analytics" element={<Analytics />} />
        <Route path="scenarios" element={<Scenarios />} />
        <Route path="data" element={<DataSources />} />
        <Route path="reports" element={<Reports />} />
        <Route path="*" element={<div className="text-sm text-muted">Page not found.</div>} />
      </Route>
    </Routes>
  );
}

export default function App() {
  return (
    <AppProvider>
      <BrowserRouter>
        <AppRoutes />
      </BrowserRouter>
    </AppProvider>
  );
}
