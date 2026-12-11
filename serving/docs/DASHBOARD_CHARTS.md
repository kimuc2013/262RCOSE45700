# Next.js operations dashboard and charts

The dashboard is now `serving/dashboard-next`, a Next.js App Router application
with `output: "export"` and `/ops` as its base path. It replaces the handwritten
HTML shell, esbuild bundle and `window.KU*` DOM bridges. The Python service
serves the packaged index and `_next` assets; an omitted build returns 503.

ARC's actual free Button, Badge, Input, Select, Tabs, Dialog, CopyButton and
JsonViewer components, plus foundation tokens, are checked into `src/components/arc`.
The former Webhooks Pro block is not included. Source URLs/hashes and the MIT
license are in `ARC_SOURCES.json` and `LICENSE-ARC.txt`.

The charts retain the official shadcn `ChartContainer` and `ChartTooltipContent`
with Recharts v3, in `dashboard-next/src/components/ui/chart.tsx`.
Source: https://ui.shadcn.com/r/styles/new-york-v4/chart.json
Docs: https://ui.shadcn.com/docs/components/chart
The upstream MIT license is in `dashboard-next/SHADCN_LICENSE.md`.

## Build

From `serving/dashboard-next`, run `npm ci`, `npm run build`, then `npm test`.
Commit source, lockfile, and packaged `src/academic_mcp/dashboard_assets/next`.
CI builds the export, checks its source hash and referenced assets, then tests
Python and builds the serving container. Runtime needs no Node server, CDN or
external fonts. See `dashboard-next/README.md` for preview and hosting paths.

## Data and permissions

The page fetches existing same-origin `/ops/api/metrics` and `/ops/api/requests`.
It does not fetch telemetry at build time. Owner keys are never compiled into
assets. The loopback bridge keeps its key server-side and still validates Host,
Origin and filter names; direct public access needs the existing owner Bearer key,
held in tab memory only. Team keys remain unauthorized for monitoring APIs.

Requests and API attempts use stacked bars. Cache ratios and latency percentiles
use unconnected dots. Null percentages, latency and usage remain null, and sample
counts accompany each chart and tooltip. The existing raw 1/5/15-minute server
reaggregation and definitions are unchanged. Counts are not stacked with their
error subset. Legends retain their selection during polling, show at least one
series, and tooltips show source intervals in KST. No synthetic traffic or trends
are displayed as live data.
