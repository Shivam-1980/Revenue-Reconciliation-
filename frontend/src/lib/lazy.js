import React from "react";

// A page's code is downloaded the first time the page is opened, not with the first screen. `name` is the page's
// exported component. Until it arrives the caller's <Suspense> shows a short "Loading…".
export const lazyView = (loader, name) => React.lazy(() => loader().then((m) => ({ default: m[name] })));
