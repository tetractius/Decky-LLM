/** The game in the foreground, as Steam reports it. */

import { Router } from "@decky/ui";

import { gameFromOverview } from "./lib/game";
import type { GameInfo } from "./types";

export function runningGame(): GameInfo | null {
  try {
    return gameFromOverview(Router.MainRunningApp);
  } catch {
    // Steam's stores are internal API; never let a change there break asking.
    return null;
  }
}
