import { lazy, Suspense } from "react";

import App from "@/App";
import { ASK_PATH, usePath } from "@/lib/router";

// The landing page carries its own motion code; the app does not need it.
const Landing = lazy(() => import("@/landing/Landing"));

export default function Root() {
  const path = usePath();
  if (path.startsWith(ASK_PATH)) return <App />;
  return (
    <Suspense fallback={<div className="min-h-dvh bg-bg" />}>
      <Landing />
    </Suspense>
  );
}
