import path from "node:path";
import { fileURLToPath } from "node:url";

/** @type {import('next').NextConfig} */
export default {
  output: "standalone",
  compress: false, // gzip would buffer the live event stream
  turbopack: { root: path.dirname(fileURLToPath(import.meta.url)) },
};
