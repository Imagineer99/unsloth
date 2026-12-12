import {mergeConfig} from "vite";
import config from "./vite.config";
export default mergeConfig(config,{build:{rollupOptions:{input:"probe.html"},outDir:"probe-dist",minify:false,reportCompressedSize:false}})
