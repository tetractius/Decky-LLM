/** The one-press flow when the menu gets out of the way.
 *
 * Closing the quick-access menu unmounts the panel, so this cannot live in a
 * component: it runs detached, and reports back with a toast. Tapping the
 * toast opens the full chat, where the whole answer is waiting.
 */

import { toaster } from "@decky/api";
import { Navigation } from "@decky/ui";

import { ApiError, api } from "./api";
import { describeError, shortModelName, toastPreview, truncate } from "./lib/format";
import { CHAT_ROUTE } from "./routes";
import { runningGame } from "./runningGame";
import type { Tier } from "./types";

/** How long to let the menu slide away before grabbing the frame, so the
 *  screenshot shows the game and not the closing menu. */
const MENU_CLOSE_DELAY_MS = 450;

const TOAST_MS = 9000;

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export async function askInBackground(
  question: string,
  tier: Tier,
  lookup = true,
): Promise<void> {
  const game = runningGame();
  Navigation.CloseSideMenus();
  await sleep(MENU_CLOSE_DELAY_MS);

  try {
    const result = await api.captureAndAsk(question, tier, game, lookup);
    toaster.toast({
      title: truncate(question, 60),
      body: toastPreview(result.reply),
      subtext: shortModelName(result.model),
      duration: TOAST_MS,
      onClick: () => Navigation.Navigate(CHAT_ROUTE),
    });
  } catch (err) {
    toaster.toast({
      title: "Decky LLM couldn't answer",
      body: truncate(
        err instanceof ApiError ? describeError(err) : String(err),
        160,
      ),
      duration: TOAST_MS,
    });
  }
}
