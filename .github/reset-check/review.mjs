import {build} from "vite"
await build({build:{minify:false,reportCompressedSize:false,rollupOptions:{input:"review.html"}}})
