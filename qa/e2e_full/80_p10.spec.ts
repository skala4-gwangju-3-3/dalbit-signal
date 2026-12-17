// Run the same browser contracts on the deployed UI. All /api/ calls are
// intercepted; no real staff session, notification delivery or roster writes.
import { p10Tests } from "../../web/e2e/p10";

p10Tests();
