/** @type {import('next').NextConfig} */
const config = {
  output: "export",
  basePath: "/ops",
  trailingSlash: true,
  images: { unoptimized: true },
  poweredByHeader: false,
  generateBuildId: async () => "ku-ops-static-v1",
};
export default config;
