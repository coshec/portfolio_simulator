# Hypothetical Portfolio Tracker

Static site (single `index.html` + `data.json`, Chart.js via CDN) tracking hypothetical
portfolios: QLD buy & hold, QLD 6Sig, TQQQ 9Sig, QLD/TQQQ monthly SIP, QQQ,
Dalio All Weather and variants (QLD-sleeve All Weather, Golden Butterfly,
Permanent Portfolio, 60/40).

## Run locally
    python3 generate_data.py      # regenerates data.json from Yahoo adjusted prices
    python3 -m http.server        # then open http://localhost:8000

## Host free on GitHub Pages
1. Create a GitHub repo, push these files.
2. Settings -> Pages -> Deploy from branch (main, root).
3. The included GitHub Actions workflow regenerates `data.json` every weekday
   after the US close and commits it; Pages redeploys automatically.

## Add a portfolio
Add one `add(...)` line in `generate_data.py` using `buy_hold`, `sig`, `sip`
or `allocation` helpers, rerun, commit.

Hypothetical only: adjusted prices, no taxes/costs/spreads. SIP CAGR is XIRR.

## Simulator
Below live tracking: pick a start month (Jan 2021 onward), toggle US/India.
Runs in the browser from `sim-data.json` (daily adjusted prices, ~290 KB,
regenerated weekly with the live data). Same amounts/rules as live.
