# Third-party scripts

| File | What | Version | License |
|---|---|---|---|
| `chart.umd.js` | [Chart.js](https://www.chartjs.org), draws the charts | 4.6.1 | MIT (`LICENSE-chartjs.md`) |

Bundled here instead of loaded from a CDN so the app works offline and a CDN
outage can't break the charts. To update, replace the file with
`node_modules/chart.js/dist/chart.umd.js` from a newer 4.x release.
