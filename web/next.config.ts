import type { NextConfig } from "next";

const config: NextConfig = {
  output: process.env.STANDALONE ? "standalone" : undefined, // set in web/Dockerfile for a small image
  turbopack: { root: __dirname },
};

export default config;
