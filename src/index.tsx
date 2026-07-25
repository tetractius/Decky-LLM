import { useState } from "react";
import { definePlugin, routerHook } from "@decky/api";
import { ButtonItem, PanelSection, PanelSectionRow, staticClasses } from "@decky/ui";
import { FaRobot } from "react-icons/fa";

import { ChatPage } from "./components/ChatPage";
import { ChatPanel } from "./components/ChatPanel";
import { SettingsPanel } from "./components/SettingsPanel";
import { CHAT_ROUTE } from "./routes";

type Tab = "chat" | "settings";

function Content() {
  const [tab, setTab] = useState<Tab>("chat");

  return (
    <>
      <PanelSection>
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            onClick={() => setTab(tab === "chat" ? "settings" : "chat")}
          >
            {tab === "chat" ? "Settings" : "Back to chat"}
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>

      {tab === "chat" ? <ChatPanel /> : <SettingsPanel />}
    </>
  );
}

export default definePlugin(() => {
  routerHook.addRoute(CHAT_ROUTE, ChatPage, { exact: true });

  return {
    name: "Decky LLM",
    titleView: <div className={staticClasses.Title}>Decky LLM</div>,
    content: <Content />,
    icon: <FaRobot />,
    onDismount() {
      routerHook.removeRoute(CHAT_ROUTE);
    },
  };
});
