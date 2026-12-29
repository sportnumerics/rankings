/** @type {import('next').NextConfig} */
const nextConfig = {
    output: "standalone",
    serverExternalPackages: ['duckdb'],
}

module.exports = nextConfig
