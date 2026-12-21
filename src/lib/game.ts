/** Turning Steam's record of the running app into what the backend wants.
 *
 * Pure, so it is unit-tested without the Steam client. The actual lookup of
 * the running app lives in src/runningGame.ts.
 */

import type { GameInfo } from "../types";

/** EAppType.Shortcut: a non-Steam game added to the library. */
export const APP_TYPE_SHORTCUT = 1073741824;

/** The fields of Steam's SteamAppOverview this plugin reads. */
export interface AppOverviewLike {
  appid?: number;
  display_name?: string;
  app_type?: number;
  minutes_playtime_forever?: number;
}

export function gameFromOverview(app: AppOverviewLike | null | undefined): GameInfo | null {
  const name = app?.display_name?.trim();
  if (!app || !name) return null;
  const minutes = app.minutes_playtime_forever;
  return {
    name,
    appid: typeof app.appid === "number" && app.appid > 0 ? app.appid : null,
    playtimeMinutes: typeof minutes === "number" && minutes > 0 ? Math.round(minutes) : null,
    steam: app.app_type !== APP_TYPE_SHORTCUT,
  };
}
