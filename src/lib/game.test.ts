import { describe, expect, it } from "vitest";

import { APP_TYPE_SHORTCUT, gameFromOverview } from "./game";

describe("gameFromOverview", () => {
  it("reads a Steam game", () => {
    expect(
      gameFromOverview({
        appid: 1085660,
        display_name: "Destiny 2",
        app_type: 1,
        minutes_playtime_forever: 4830,
      }),
    ).toEqual({ name: "Destiny 2", appid: 1085660, playtimeMinutes: 4830, steam: true });
  });

  it("marks non-Steam shortcuts", () => {
    expect(
      gameFromOverview({ appid: 3141592653, display_name: "Celeste", app_type: APP_TYPE_SHORTCUT }),
    ).toMatchObject({ name: "Celeste", steam: false });
  });

  it("returns null when nothing is running", () => {
    expect(gameFromOverview(undefined)).toBeNull();
    expect(gameFromOverview({ appid: 1, display_name: "  " })).toBeNull();
  });

  it("drops a missing or zero playtime", () => {
    expect(gameFromOverview({ display_name: "Hades", minutes_playtime_forever: 0 })).toMatchObject({
      appid: null,
      playtimeMinutes: null,
    });
  });
});
