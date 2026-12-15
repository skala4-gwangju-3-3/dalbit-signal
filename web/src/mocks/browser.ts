import { setupWorker } from "msw/browser";
import { handlers } from "./handlers";
export const start = () =>
  setupWorker(...handlers).start({ quiet: true, onUnhandledFrame: "bypass" });
