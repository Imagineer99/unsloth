#!/usr/bin/env bash
set -eu
src=$(cd "$1/studio/frontend" && pwd)
out=$(mkdir -p "$2" && cd "$2" && pwd)
cd "$src"
mkdir -p .review-card
cat > .review-card/index.html <<'HTML'
<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><div id="root" style="width:min(680px,95vw);margin:28px auto"></div><script type="module" src="./entry.tsx"></script></html>
HTML
cat > .review-card/entry.tsx <<'TS'
import React from "react";
import {createRoot} from "react-dom/client";
import "./card.css";
import {RemoteAccessSection} from "../src/features/settings/components/remote-access-section";
createRoot(document.getElementById("root")!).render(<RemoteAccessSection/>);
TS
cat > .review-card/card.css <<'CSS'
@import "../src/index.css";
@source "../src";
CSS
cat > .review-card/fixture.ts <<'TS'
export const authFetch = (path: string, init?: RequestInit) => fetch(path, init);
export const useLoginMode = () => "single";
// The isolated access card is a browser session; desktop password editing is outside the scene.
function unusedPasswordAction(): never { throw new Error("Unexpected password action in Remote access scene"); }
export const fetchAuthStatus=unusedPasswordAction, getAuthToken=unusedPasswordAction,
 refreshSession=unusedPasswordAction, setMustChangePassword=unusedPasswordAction,
 storeAuthTokens=unusedPasswordAction, useIsAccountOwner=()=>true;
TS
cat > .review-card/config.mjs <<'JS'
import {defineConfig} from "vite";
import react from "@vitejs/plugin-react";
import tailwind from "@tailwindcss/vite";
import path from "node:path";
export default defineConfig({
 root:path.resolve(".review-card"),
 plugins:[react(),tailwind()],
 resolve:{alias:[
   {find:/^@\/features\/auth$/,replacement:path.resolve(".review-card/fixture.ts")},
   {find:/^@\/features\/auth\/account-session$/,replacement:path.resolve(".review-card/fixture.ts")},
   {find:"@",replacement:path.resolve("src")}
 ]},build:{chunkSizeWarningLimit:5000}
});
JS
./node_modules/.bin/vite build --config .review-card/config.mjs --outDir "$out"
git rev-parse HEAD > "$out/revision.txt"
cp -R public/fonts "$out/fonts"
