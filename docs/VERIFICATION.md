# Verification

## Automated checks

| Check | Result |
| --- | --- |
| Backend unit and integration suite on SQLite | 15 tests |
| Same suite on PostgreSQL 18.6 | 15 tests |
| Next.js production build and TypeScript | Passed |
| Playwright desktop and mobile workflows on Chrome | 2 passed |
| npm dependency audit during installation | 0 vulnerabilities reported |
| Docker Compose first boot with PostgreSQL | Passed |
| Browser smoke test against the running Docker stack | Passed |

The backend suite covers model comparison, FEFO, protected surplus, route constraints, authentication and facility scope, CSV rollback, the forecast job, concurrent duplicate approval, dispatch and receipt accounting, repeated completion, simulation isolation, copilot provider failure, authorization of follow-up context, browser session and cross-site request controls, and API body limits. Playwright exercises browser sign-in and sign-out, the shortage-to-transfer walkthrough, simulation and CSV export, contextual copilot evidence, mobile navigation, and dark mode.

The Docker browser smoke test signed in to the Compose deployment and verified the 25-facility dashboard, 100 medicine SKUs, and the four-day Aarogyam stockout prediction.

The GitHub Actions browser job uses the Google Chrome bundled with the Ubuntu 24.04 runner. Playwright selects the stable Chrome channel through `PW_BROWSER_CHANNEL`. The backend jobs use the current GitHub Ubuntu image.

GitHub Actions checks both dependency lockfiles for published advisories using pip-audit and npm audit. The Python audit covers packages selected for the CI platform. The npm check fails on high or critical advisories.

## Seeded local HTTP benchmark

The Windows SQLite database used seed 42 and contained 25 facilities, 100 medicine SKUs, 20 suppliers, 2,940 batches, 214,620 consumption records, and 105,840 forecast rows. A loopback HTTP client reused one connection and sampled each endpoint 35 times after a warm-up request. Times below are milliseconds.

| Endpoint | P50 | P95 | P99 |
| --- | ---: | ---: | ---: |
| Dashboard overview, cached | 9.54 | 16.28 | 23.22 |
| Batch inventory, 25 records | 10.88 | 13.96 | 16.09 |
| Stockout prediction for one facility and SKU | 7.81 | 10.70 | 11.40 |
| 30-day forecast for one facility and SKU | 9.54 | 11.30 | 13.37 |

Initial comparison and forecast generation for 588 stocked facility–SKU positions took **192.79 seconds**, including persistence and projection refresh. Network redistribution optimization returned 280 proposals in **793.7 ms**. The revised 30-day demand-surge simulation took **2,755 ms** end to end within the simulation service, including **893.1 ms** of optimization. These timings are single-machine measurements. Run `python -m scripts.benchmark` against an active API to measure another environment.

## Simulated outcome

The seeded comparison applied a 30% demand increase for 30 days to both policies. Donor protection covered the entire simulated horizon.

| Metric | Without interventions | With interventions |
| --- | ---: | ---: |
| Positions with a projected stockout | 398 | 397 |
| Stockout days | 7,088 | 5,982 |
| Demand fulfillment | 59.71% | 65.69% |
| Projected expiry units | 680.17 | 607.12 |
| Emergency procurement units | 23,477 | 19,989 |
| Inventory utilization | 68.85% | 75.53% |
| Procurement expenditure | ₹0 | ₹2,49,922 |
| Transportation expenditure | ₹0 | ₹1,386 |

Projected inventory value lost to expiry fell by **₹10,121**. Against a separately computed purchase-only plan, redistribution reduced planned purchasing by **₹77** before transportation costs. All figures are synthetic estimates.
