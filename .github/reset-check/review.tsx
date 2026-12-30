import {createRoot} from "react-dom/client";
import {GlobalSystemPromptSection} from "./src/features/settings/components/global-system-prompt-section";
import {GeneralTab} from "./src/features/settings/tabs/general-tab";
import {startClientPreferencesSync} from "./src/features/settings/hooks/use-device-settings-sync";
startClientPreferencesSync();
createRoot(document.getElementById("root")!).render(location.search ? <GeneralTab/> : <GlobalSystemPromptSection/>)
