import { lazy, Suspense } from "react";

import { useAppLocation } from "./app/navigation";
import { WorkspaceRouter } from "./pages/WorkspaceRouter";

const StyleGuidePage = lazy(() =>
  import("./pages/StyleGuidePage").then((module) => ({ default: module.StyleGuidePage })),
);

export function App() {
  const location = useAppLocation();
  if (
    import.meta.env.DEV &&
    location.split("?")[0].replace(/\/$/, "") === "/style-guide"
  ) {
    return (
      <Suspense fallback={<main className="route-loading" aria-label="Đang tải style guide"><span /></main>}>
        <StyleGuidePage />
      </Suspense>
    );
  }
  return <WorkspaceRouter />;
}
