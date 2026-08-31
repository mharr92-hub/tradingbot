# OI Divergence Deep Dive

Scope: research only. No strategy changes, trade signals, risk changes, trading enablement, or orders were created.

## Inputs

- Observation CSV: `data/research/oi_divergence_observations.csv`
- Prior report: `docs/OI_DIVERGENCE_RESEARCH.md`
- Window start: `2026-05-27T15:55:00+00:00`
- Window end: `2026-05-31T23:45:00+00:00`
- Total observations: `1247`
- Classified divergence observations: `366`
- Flat/zero-delta observations: `881`
- Class counts: `{'price_down_oi_up': 75, 'flat_or_zero_delta': 881, 'price_up_oi_up': 110, 'price_down_oi_down': 96, 'price_up_oi_down': 85}`
- BTC regime counts: `{'BEAR': 769, 'MIXED': 430, 'BULL': 48}`
- ETH regime counts: `{'BEAR': 695, 'MIXED': 456, 'BULL': 96}`

## Method Notes

- Returns are close-to-close forward returns converted to basis points.
- Win rate is the share of forward returns greater than zero.
- Standard deviation is sample standard deviation in basis points.
- T-stat is mean divided by standard error when at least two non-constant observations are available.
- Funding positive/negative uses the observed funding sign.
- Funding rising/falling uses `funding_acceleration` sign.
- Funding percentile high is `>= 75`; low is `<= 25`.
- BTC/ETH bullish is `BULL`, bearish is `BEAR`, and chop/risk-off is `MIXED` or `UNKNOWN`.
- Outlier checks remove the five highest forward returns, the five lowest forward returns, and both tails within each class/horizon.
- No separate random timestamp baseline file was found; unconditional all observation timestamps are used as the random-timestamp-equivalent baseline, with flat/zero-delta rows shown as an additional passive timestamp proxy.
- The sample is short and forward labels overlap, so t-stats are nominal rather than independent-sample proof.

## Executive Result

- Best OI class: **price down / OI down**
- Best horizon: **1h**
- Sample count: **96**
- Mean return: **37.57 bps**
- Median return: **37.15 bps**
- Win rate: **61.46%**
- T-stat: **3.00**
- Lift vs unconditional baseline: **19.02 bps**
- Lift vs flat/zero-delta proxy: **20.55 bps**
- Survives outlier removal: **YES**
- Best funding interaction: **funding percentile high (1h: n=68, mean=48.87 bps, win=66.18%, t=3.18)**
- Best BTC regime interaction: **bearish (1h: n=80, mean=35.28 bps, win=62.50%, t=2.56)**
- Best ETH regime interaction: **chop/risk-off (1h: n=35, mean=46.63 bps, win=65.71%, t=2.26)**
- Recommendation: **PAPER-SIGNAL-CANDIDATE**

## Forward Returns By Class

| Class | Horizon | N | Mean bps | Median bps | Win rate | Worst bps | Best bps | Std bps | T-stat |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| price up / OI up | 5m | 110 | 5.78 | -0.39 | 48.18% | -68.48 | 161.85 | 40.29 | 1.50 |
| price up / OI up | 15m | 110 | 7.49 | 4.53 | 53.64% | -193.15 | 206.35 | 63.56 | 1.24 |
| price up / OI up | 1h | 110 | 30.75 | 43.75 | 62.73% | -289.17 | 296.56 | 122.20 | 2.64 |
| price up / OI up | 4h | 110 | 84.15 | 58.75 | 59.09% | -414.91 | 625.62 | 258.08 | 3.42 |
| price up / OI down | 5m | 85 | -9.51 | -3.84 | 47.06% | -174.27 | 83.33 | 37.09 | -2.36 |
| price up / OI down | 15m | 85 | -15.04 | -9.69 | 42.35% | -189.01 | 117.02 | 58.33 | -2.38 |
| price up / OI down | 1h | 85 | -7.99 | -4.20 | 48.24% | -341.67 | 284.60 | 112.76 | -0.65 |
| price up / OI down | 4h | 85 | 7.04 | 17.58 | 51.76% | -410.74 | 473.60 | 237.46 | 0.27 |
| price down / OI up | 5m | 75 | 4.48 | 9.15 | 61.33% | -88.81 | 110.14 | 33.86 | 1.15 |
| price down / OI up | 15m | 75 | 4.03 | 5.14 | 56.00% | -168.17 | 185.86 | 63.79 | 0.55 |
| price down / OI up | 1h | 75 | 24.33 | 29.27 | 61.33% | -263.41 | 297.07 | 122.61 | 1.72 |
| price down / OI up | 4h | 75 | 54.76 | 48.67 | 60.00% | -362.57 | 675.42 | 226.72 | 2.09 |
| price down / OI down | 5m | 96 | 1.96 | 6.04 | 54.17% | -110.33 | 82.89 | 40.42 | 0.47 |
| price down / OI down | 15m | 96 | 14.48 | 10.78 | 56.25% | -152.92 | 250.12 | 67.43 | 2.10 |
| price down / OI down | 1h | 96 | 37.57 | 37.15 | 61.46% | -247.73 | 320.57 | 122.58 | 3.00 |
| price down / OI down | 4h | 96 | 46.16 | 37.30 | 58.33% | -402.63 | 542.10 | 240.11 | 1.88 |

## Drift Baselines

| Baseline | Horizon | N | Mean bps | Median bps | Win rate | Worst bps | Best bps | Std bps | T-stat |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| unconditional all timestamps | 5m | 1247 | 1.45 | 2.26 | 52.13% | -174.27 | 166.03 | 34.79 | 1.47 |
| unconditional all timestamps | 15m | 1247 | 4.38 | 3.20 | 52.69% | -303.06 | 296.43 | 59.54 | 2.60 |
| unconditional all timestamps | 1h | 1247 | 18.54 | 11.77 | 55.57% | -341.67 | 607.51 | 111.41 | 5.88 |
| unconditional all timestamps | 4h | 1247 | 77.99 | 65.57 | 61.91% | -414.91 | 888.60 | 222.50 | 12.38 |
| flat/zero-delta timestamp proxy | 5m | 881 | 1.65 | 2.33 | 52.10% | -173.17 | 166.03 | 33.07 | 1.48 |
| flat/zero-delta timestamp proxy | 15m | 881 | 4.79 | 3.62 | 52.89% | -303.06 | 296.43 | 57.56 | 2.47 |
| flat/zero-delta timestamp proxy | 1h | 881 | 17.01 | 8.14 | 54.26% | -267.04 | 607.51 | 107.20 | 4.71 |
| flat/zero-delta timestamp proxy | 4h | 881 | 89.51 | 73.68 | 63.79% | -374.10 | 888.60 | 212.45 | 12.51 |

## Class Means Vs Unconditional Baseline

| Class | Horizon | Class mean bps | Unconditional mean bps | Lift bps |
| --- | ---: | ---: | ---: | ---: |
| price up / OI up | 5m | 5.78 | 1.45 | 4.33 |
| price up / OI up | 15m | 7.49 | 4.38 | 3.11 |
| price up / OI up | 1h | 30.75 | 18.54 | 12.21 |
| price up / OI up | 4h | 84.15 | 77.99 | 6.16 |
| price up / OI down | 5m | -9.51 | 1.45 | -10.96 |
| price up / OI down | 15m | -15.04 | 4.38 | -19.41 |
| price up / OI down | 1h | -7.99 | 18.54 | -26.53 |
| price up / OI down | 4h | 7.04 | 77.99 | -70.95 |
| price down / OI up | 5m | 4.48 | 1.45 | 3.04 |
| price down / OI up | 15m | 4.03 | 4.38 | -0.35 |
| price down / OI up | 1h | 24.33 | 18.54 | 5.79 |
| price down / OI up | 4h | 54.76 | 77.99 | -23.23 |
| price down / OI down | 5m | 1.96 | 1.45 | 0.51 |
| price down / OI down | 15m | 14.48 | 4.38 | 10.10 |
| price down / OI down | 1h | 37.57 | 18.54 | 19.02 |
| price down / OI down | 4h | 46.16 | 77.99 | -31.83 |

## Class Means Vs Flat/Zero-Delta Timestamp Proxy

| Class | Horizon | Class mean bps | Flat proxy mean bps | Lift bps |
| --- | ---: | ---: | ---: | ---: |
| price up / OI up | 5m | 5.78 | 1.65 | 4.13 |
| price up / OI up | 15m | 7.49 | 4.79 | 2.70 |
| price up / OI up | 1h | 30.75 | 17.01 | 13.74 |
| price up / OI up | 4h | 84.15 | 89.51 | -5.36 |
| price up / OI down | 5m | -9.51 | 1.65 | -11.16 |
| price up / OI down | 15m | -15.04 | 4.79 | -19.83 |
| price up / OI down | 1h | -7.99 | 17.01 | -25.00 |
| price up / OI down | 4h | 7.04 | 89.51 | -82.47 |
| price down / OI up | 5m | 4.48 | 1.65 | 2.83 |
| price down / OI up | 15m | 4.03 | 4.79 | -0.76 |
| price down / OI up | 1h | 24.33 | 17.01 | 7.32 |
| price down / OI up | 4h | 54.76 | 89.51 | -34.75 |
| price down / OI down | 5m | 1.96 | 1.65 | 0.31 |
| price down / OI down | 15m | 14.48 | 4.79 | 9.69 |
| price down / OI down | 1h | 37.57 | 17.01 | 20.55 |
| price down / OI down | 4h | 46.16 | 89.51 | -43.35 |

## Funding Interaction

Sparse warning: funding rising/falling has 0-2 observations per class, so those rows are diagnostic only.

| Class | Funding split | Horizon | N | Mean bps | Median bps | Win rate | Worst bps | Best bps | Std bps | T-stat |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| price up / OI up | funding positive | 5m | 92 | 5.83 | -0.52 | 48.91% | -68.48 | 161.85 | 41.88 | 1.33 |
| price up / OI up | funding positive | 15m | 92 | 11.11 | 10.83 | 56.52% | -193.15 | 206.35 | 62.92 | 1.69 |
| price up / OI up | funding positive | 1h | 92 | 35.13 | 47.66 | 66.30% | -289.17 | 296.56 | 124.73 | 2.70 |
| price up / OI up | funding positive | 4h | 92 | 116.64 | 131.35 | 65.22% | -414.91 | 625.62 | 264.11 | 4.24 |
| price up / OI up | funding negative | 5m | 18 | 5.54 | -0.30 | 44.44% | -40.45 | 57.88 | 31.91 | 0.74 |
| price up / OI up | funding negative | 15m | 18 | -11.03 | -7.66 | 38.89% | -110.18 | 133.20 | 65.39 | -0.72 |
| price up / OI up | funding negative | 1h | 18 | 8.34 | -3.93 | 44.44% | -173.67 | 211.74 | 108.77 | 0.33 |
| price up / OI up | funding negative | 4h | 18 | -81.91 | -84.64 | 27.78% | -392.09 | 215.66 | 136.95 | -2.54 |
| price up / OI up | funding rising | 5m | 2 | -18.33 | -18.33 | 50.00% | -40.45 | 3.78 | 31.28 | -0.83 |
| price up / OI up | funding rising | 15m | 2 | -55.27 | -55.27 | 0.00% | -104.90 | -5.65 | 70.18 | -1.11 |
| price up / OI up | funding rising | 1h | 2 | 1.90 | 1.90 | 50.00% | -169.67 | 173.47 | 242.64 | 0.01 |
| price up / OI up | funding rising | 4h | 2 | -138.03 | -138.03 | 0.00% | -255.47 | -20.59 | 166.09 | -1.18 |
| price up / OI up | funding falling | 5m | 1 | -0.61 | -0.61 | 0.00% | -0.61 | -0.61 | 0.00 | n/a |
| price up / OI up | funding falling | 15m | 1 | 109.53 | 109.53 | 100.00% | 109.53 | 109.53 | 0.00 | n/a |
| price up / OI up | funding falling | 1h | 1 | 211.74 | 211.74 | 100.00% | 211.74 | 211.74 | 0.00 | n/a |
| price up / OI up | funding falling | 4h | 1 | 52.40 | 52.40 | 100.00% | 52.40 | 52.40 | 0.00 | n/a |
| price up / OI up | funding percentile high | 5m | 90 | 6.49 | 0.54 | 51.11% | -68.48 | 161.85 | 39.11 | 1.57 |
| price up / OI up | funding percentile high | 15m | 90 | 9.95 | 9.55 | 56.67% | -193.15 | 206.35 | 64.40 | 1.47 |
| price up / OI up | funding percentile high | 1h | 90 | 35.05 | 47.66 | 66.67% | -289.17 | 296.56 | 118.72 | 2.80 |
| price up / OI up | funding percentile high | 4h | 90 | 107.38 | 93.33 | 63.33% | -414.91 | 625.62 | 258.10 | 3.95 |
| price up / OI up | funding percentile low | 5m | 13 | -1.98 | -14.29 | 30.77% | -53.82 | 62.05 | 40.18 | -0.18 |
| price up / OI up | funding percentile low | 15m | 13 | 8.41 | -5.65 | 46.15% | -86.86 | 109.53 | 53.93 | 0.56 |
| price up / OI up | funding percentile low | 1h | 13 | -1.89 | -11.23 | 38.46% | -226.12 | 237.85 | 145.44 | -0.05 |
| price up / OI up | funding percentile low | 4h | 13 | -4.89 | -56.73 | 38.46% | -278.74 | 427.38 | 245.42 | -0.07 |
| price up / OI down | funding positive | 5m | 63 | -11.12 | -5.81 | 42.86% | -174.27 | 83.33 | 40.16 | -2.20 |
| price up / OI down | funding positive | 15m | 63 | -15.88 | -12.51 | 44.44% | -189.01 | 117.02 | 63.60 | -1.98 |
| price up / OI down | funding positive | 1h | 63 | -2.28 | 1.67 | 50.79% | -341.67 | 284.60 | 123.77 | -0.15 |
| price up / OI down | funding positive | 4h | 63 | 58.31 | 62.34 | 65.08% | -410.74 | 473.60 | 245.97 | 1.88 |
| price up / OI down | funding negative | 5m | 22 | -4.90 | 4.42 | 59.09% | -69.28 | 46.22 | 26.69 | -0.86 |
| price up / OI down | funding negative | 15m | 22 | -12.62 | -5.90 | 36.36% | -99.22 | 62.34 | 40.73 | -1.45 |
| price up / OI down | funding negative | 1h | 22 | -24.32 | -16.57 | 40.91% | -196.46 | 87.40 | 72.53 | -1.57 |
| price up / OI down | funding negative | 4h | 22 | -139.79 | -176.88 | 13.64% | -261.31 | 259.02 | 128.30 | -5.11 |
| price up / OI down | funding rising | 5m | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price up / OI down | funding rising | 15m | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price up / OI down | funding rising | 1h | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price up / OI down | funding rising | 4h | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price up / OI down | funding falling | 5m | 1 | -37.60 | -37.60 | 0.00% | -37.60 | -37.60 | 0.00 | n/a |
| price up / OI down | funding falling | 15m | 1 | 1.29 | 1.29 | 100.00% | 1.29 | 1.29 | 0.00 | n/a |
| price up / OI down | funding falling | 1h | 1 | 205.61 | 205.61 | 100.00% | 205.61 | 205.61 | 0.00 | n/a |
| price up / OI down | funding falling | 4h | 1 | 431.52 | 431.52 | 100.00% | 431.52 | 431.52 | 0.00 | n/a |
| price up / OI down | funding percentile high | 5m | 61 | -11.34 | -3.84 | 45.90% | -174.27 | 49.94 | 37.70 | -2.35 |
| price up / OI down | funding percentile high | 15m | 61 | -14.48 | -12.51 | 42.62% | -189.01 | 117.02 | 58.32 | -1.94 |
| price up / OI down | funding percentile high | 1h | 61 | -16.61 | -15.45 | 44.26% | -341.67 | 252.94 | 117.05 | -1.11 |
| price up / OI down | funding percentile high | 4h | 61 | 8.77 | 34.50 | 54.10% | -410.74 | 473.60 | 239.70 | 0.29 |
| price up / OI down | funding percentile low | 5m | 13 | -5.73 | -8.78 | 46.15% | -69.28 | 83.33 | 42.65 | -0.48 |
| price up / OI down | funding percentile low | 15m | 13 | -3.70 | -3.46 | 46.15% | -119.50 | 92.67 | 68.42 | -0.20 |
| price up / OI down | funding percentile low | 1h | 13 | 23.78 | 18.49 | 61.54% | -133.30 | 284.60 | 100.04 | 0.86 |
| price up / OI down | funding percentile low | 4h | 13 | 48.92 | 11.42 | 53.85% | -261.31 | 466.98 | 248.06 | 0.71 |
| price down / OI up | funding positive | 5m | 55 | 5.90 | 13.02 | 65.45% | -88.81 | 53.59 | 30.92 | 1.42 |
| price down / OI up | funding positive | 15m | 55 | 11.63 | 10.25 | 58.18% | -168.17 | 156.74 | 58.90 | 1.46 |
| price down / OI up | funding positive | 1h | 55 | 39.67 | 66.30 | 67.27% | -263.41 | 297.07 | 127.06 | 2.32 |
| price down / OI up | funding positive | 4h | 55 | 103.49 | 111.44 | 70.91% | -362.57 | 675.42 | 226.09 | 3.39 |
| price down / OI up | funding negative | 5m | 20 | 0.58 | 1.10 | 50.00% | -58.90 | 110.14 | 41.54 | 0.06 |
| price down / OI up | funding negative | 15m | 20 | -16.87 | -1.87 | 50.00% | -131.52 | 185.86 | 73.23 | -1.03 |
| price down / OI up | funding negative | 1h | 20 | -17.85 | -5.00 | 45.00% | -165.88 | 245.88 | 100.56 | -0.79 |
| price down / OI up | funding negative | 4h | 20 | -79.25 | -73.34 | 30.00% | -361.11 | 267.43 | 170.70 | -2.08 |
| price down / OI up | funding rising | 5m | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price down / OI up | funding rising | 15m | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price down / OI up | funding rising | 1h | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price down / OI up | funding rising | 4h | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price down / OI up | funding falling | 5m | 1 | 19.56 | 19.56 | 100.00% | 19.56 | 19.56 | 0.00 | n/a |
| price down / OI up | funding falling | 15m | 1 | -4.61 | -4.61 | 0.00% | -4.61 | -4.61 | 0.00 | n/a |
| price down / OI up | funding falling | 1h | 1 | 80.64 | 80.64 | 100.00% | 80.64 | 80.64 | 0.00 | n/a |
| price down / OI up | funding falling | 4h | 1 | -154.76 | -154.76 | 0.00% | -154.76 | -154.76 | 0.00 | n/a |
| price down / OI up | funding percentile high | 5m | 53 | 7.14 | 10.83 | 64.15% | -88.81 | 110.14 | 35.66 | 1.46 |
| price down / OI up | funding percentile high | 15m | 53 | 9.79 | 10.25 | 58.49% | -168.17 | 185.86 | 63.01 | 1.13 |
| price down / OI up | funding percentile high | 1h | 53 | 31.43 | 39.25 | 62.26% | -263.41 | 297.07 | 123.13 | 1.86 |
| price down / OI up | funding percentile high | 4h | 53 | 76.24 | 82.11 | 67.92% | -362.57 | 675.42 | 217.80 | 2.55 |
| price down / OI up | funding percentile low | 5m | 11 | -6.65 | 7.56 | 54.55% | -54.02 | 32.82 | 33.36 | -0.66 |
| price down / OI up | funding percentile low | 15m | 11 | -36.05 | -29.09 | 27.27% | -102.57 | 31.21 | 49.57 | -2.41 |
| price down / OI up | funding percentile low | 1h | 11 | -31.98 | -52.88 | 45.45% | -196.55 | 137.42 | 122.46 | -0.87 |
| price down / OI up | funding percentile low | 4h | 11 | -52.98 | -118.57 | 27.27% | -308.20 | 409.31 | 237.56 | -0.74 |
| price down / OI down | funding positive | 5m | 68 | 7.05 | 7.59 | 55.88% | -88.04 | 82.89 | 38.44 | 1.51 |
| price down / OI down | funding positive | 15m | 68 | 19.61 | 12.10 | 55.88% | -110.86 | 250.12 | 70.60 | 2.29 |
| price down / OI down | funding positive | 1h | 68 | 49.13 | 52.55 | 64.71% | -247.73 | 320.57 | 131.66 | 3.08 |
| price down / OI down | funding positive | 4h | 68 | 89.16 | 105.65 | 67.65% | -402.63 | 542.10 | 254.40 | 2.89 |
| price down / OI down | funding negative | 5m | 28 | -10.41 | -6.82 | 50.00% | -110.33 | 63.79 | 43.08 | -1.28 |
| price down / OI down | funding negative | 15m | 28 | 2.00 | 7.09 | 57.14% | -152.92 | 151.90 | 58.31 | 0.18 |
| price down / OI down | funding negative | 1h | 28 | 9.47 | 4.54 | 53.57% | -120.01 | 262.65 | 93.28 | 0.54 |
| price down / OI down | funding negative | 4h | 28 | -58.26 | -96.93 | 35.71% | -306.85 | 279.82 | 162.11 | -1.90 |
| price down / OI down | funding rising | 5m | 1 | -98.00 | -98.00 | 0.00% | -98.00 | -98.00 | 0.00 | n/a |
| price down / OI down | funding rising | 15m | 1 | -57.11 | -57.11 | 0.00% | -57.11 | -57.11 | 0.00 | n/a |
| price down / OI down | funding rising | 1h | 1 | 148.44 | 148.44 | 100.00% | 148.44 | 148.44 | 0.00 | n/a |
| price down / OI down | funding rising | 4h | 1 | -59.98 | -59.98 | 0.00% | -59.98 | -59.98 | 0.00 | n/a |
| price down / OI down | funding falling | 5m | 1 | 41.91 | 41.91 | 100.00% | 41.91 | 41.91 | 0.00 | n/a |
| price down / OI down | funding falling | 15m | 1 | 151.90 | 151.90 | 100.00% | 151.90 | 151.90 | 0.00 | n/a |
| price down / OI down | funding falling | 1h | 1 | 262.65 | 262.65 | 100.00% | 262.65 | 262.65 | 0.00 | n/a |
| price down / OI down | funding falling | 4h | 1 | 79.09 | 79.09 | 100.00% | 79.09 | 79.09 | 0.00 | n/a |
| price down / OI down | funding percentile high | 5m | 68 | 5.25 | 6.93 | 54.41% | -98.00 | 82.89 | 40.15 | 1.08 |
| price down / OI down | funding percentile high | 15m | 68 | 21.13 | 20.20 | 54.41% | -103.69 | 250.12 | 68.29 | 2.55 |
| price down / OI down | funding percentile high | 1h | 68 | 48.87 | 52.55 | 66.18% | -247.73 | 320.57 | 126.75 | 3.18 |
| price down / OI down | funding percentile high | 4h | 68 | 75.89 | 74.54 | 63.24% | -402.63 | 542.10 | 257.95 | 2.43 |
| price down / OI down | funding percentile low | 5m | 22 | -2.53 | 7.88 | 59.09% | -110.33 | 51.60 | 44.06 | -0.27 |
| price down / OI down | funding percentile low | 15m | 22 | 0.91 | 8.52 | 63.64% | -152.92 | 151.90 | 67.66 | 0.06 |
| price down / OI down | funding percentile low | 1h | 22 | 25.32 | 5.91 | 54.55% | -125.60 | 280.15 | 113.67 | 1.04 |
| price down / OI down | funding percentile low | 4h | 22 | -32.18 | -49.79 | 45.45% | -306.85 | 390.25 | 162.70 | -0.93 |

## BTC Regime Interaction

Sparse warning: no classified divergence observations occurred during BTC bullish regimes in this sample.

| Class | BTC split | Horizon | N | Mean bps | Median bps | Win rate | Worst bps | Best bps | Std bps | T-stat |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| price up / OI up | bullish | 5m | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price up / OI up | bullish | 15m | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price up / OI up | bullish | 1h | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price up / OI up | bullish | 4h | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price up / OI up | bearish | 5m | 85 | 7.11 | -0.16 | 49.41% | -68.48 | 161.85 | 42.70 | 1.54 |
| price up / OI up | bearish | 15m | 85 | 8.07 | 4.49 | 54.12% | -193.15 | 206.35 | 65.77 | 1.13 |
| price up / OI up | bearish | 1h | 85 | 27.51 | 35.10 | 61.18% | -289.17 | 296.56 | 120.10 | 2.11 |
| price up / OI up | bearish | 4h | 85 | 118.94 | 149.33 | 63.53% | -414.91 | 625.62 | 272.11 | 4.03 |
| price up / OI up | chop/risk-off | 5m | 25 | 1.24 | -0.61 | 44.00% | -40.51 | 76.26 | 31.05 | 0.20 |
| price up / OI up | chop/risk-off | 15m | 25 | 5.53 | 8.23 | 52.00% | -110.18 | 133.20 | 56.60 | 0.49 |
| price up / OI up | chop/risk-off | 1h | 25 | 41.75 | 92.18 | 68.00% | -226.12 | 211.74 | 131.05 | 1.59 |
| price up / OI up | chop/risk-off | 4h | 25 | -34.11 | -20.59 | 44.00% | -392.09 | 190.06 | 156.51 | -1.09 |
| price up / OI down | bullish | 5m | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price up / OI down | bullish | 15m | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price up / OI down | bullish | 1h | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price up / OI down | bullish | 4h | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price up / OI down | bearish | 5m | 73 | -6.17 | 1.31 | 52.05% | -174.27 | 83.33 | 37.69 | -1.40 |
| price up / OI down | bearish | 15m | 73 | -9.14 | -3.46 | 47.95% | -189.01 | 117.02 | 57.04 | -1.37 |
| price up / OI down | bearish | 1h | 73 | 1.21 | 4.38 | 52.05% | -341.67 | 284.60 | 115.03 | 0.09 |
| price up / OI down | bearish | 4h | 73 | 26.92 | 37.77 | 54.79% | -410.74 | 473.60 | 242.16 | 0.95 |
| price up / OI down | chop/risk-off | 5m | 12 | -29.86 | -26.96 | 16.67% | -68.72 | 6.08 | 26.18 | -3.95 |
| price up / OI down | chop/risk-off | 15m | 12 | -50.90 | -33.49 | 8.33% | -148.64 | 36.80 | 55.26 | -3.19 |
| price up / OI down | chop/risk-off | 1h | 12 | -63.92 | -45.71 | 25.00% | -196.46 | 61.13 | 80.78 | -2.74 |
| price up / OI down | chop/risk-off | 4h | 12 | -113.88 | -165.14 | 33.33% | -295.92 | 260.21 | 167.94 | -2.35 |
| price down / OI up | bullish | 5m | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price down / OI up | bullish | 15m | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price down / OI up | bullish | 1h | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price down / OI up | bullish | 4h | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price down / OI up | bearish | 5m | 57 | 1.05 | 5.52 | 57.89% | -88.81 | 53.59 | 31.94 | 0.25 |
| price down / OI up | bearish | 15m | 57 | 2.36 | 3.17 | 54.39% | -168.17 | 156.74 | 58.61 | 0.30 |
| price down / OI up | bearish | 1h | 57 | 23.92 | 21.75 | 61.40% | -263.41 | 297.07 | 118.80 | 1.52 |
| price down / OI up | bearish | 4h | 57 | 86.18 | 71.26 | 63.16% | -362.57 | 675.42 | 226.93 | 2.87 |
| price down / OI up | chop/risk-off | 5m | 18 | 15.35 | 15.59 | 72.22% | -48.77 | 110.14 | 38.28 | 1.70 |
| price down / OI up | chop/risk-off | 15m | 18 | 9.32 | 26.23 | 61.11% | -131.52 | 185.86 | 79.72 | 0.50 |
| price down / OI up | chop/risk-off | 1h | 18 | 25.64 | 81.07 | 61.11% | -177.77 | 245.88 | 137.63 | 0.79 |
| price down / OI up | chop/risk-off | 4h | 18 | -44.74 | 2.53 | 50.00% | -361.11 | 274.69 | 200.80 | -0.95 |
| price down / OI down | bullish | 5m | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price down / OI down | bullish | 15m | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price down / OI down | bullish | 1h | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price down / OI down | bullish | 4h | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price down / OI down | bearish | 5m | 80 | 2.30 | 5.09 | 53.75% | -110.33 | 75.20 | 37.62 | 0.55 |
| price down / OI down | bearish | 15m | 80 | 13.11 | 3.50 | 52.50% | -110.86 | 250.12 | 66.83 | 1.75 |
| price down / OI down | bearish | 1h | 80 | 35.28 | 37.15 | 62.50% | -247.73 | 320.57 | 123.04 | 2.56 |
| price down / OI down | bearish | 4h | 80 | 69.64 | 66.85 | 63.75% | -402.63 | 542.10 | 248.29 | 2.51 |
| price down / OI down | chop/risk-off | 5m | 16 | 0.27 | 10.91 | 56.25% | -98.00 | 82.89 | 53.76 | 0.02 |
| price down / OI down | chop/risk-off | 15m | 16 | 21.32 | 33.71 | 75.00% | -152.92 | 151.90 | 72.22 | 1.18 |
| price down / OI down | chop/risk-off | 1h | 16 | 48.99 | 27.81 | 56.25% | -109.29 | 280.15 | 123.56 | 1.59 |
| price down / OI down | chop/risk-off | 4h | 16 | -71.23 | -63.87 | 31.25% | -306.85 | 212.58 | 150.99 | -1.89 |

## ETH Regime Interaction

Sparse warning: no classified divergence observations occurred during ETH bullish regimes in this sample.

| Class | ETH split | Horizon | N | Mean bps | Median bps | Win rate | Worst bps | Best bps | Std bps | T-stat |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| price up / OI up | bullish | 5m | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price up / OI up | bullish | 15m | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price up / OI up | bullish | 1h | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price up / OI up | bullish | 4h | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price up / OI up | bearish | 5m | 65 | 5.39 | -0.16 | 49.23% | -68.48 | 161.85 | 42.94 | 1.01 |
| price up / OI up | bearish | 15m | 65 | 9.23 | 1.29 | 52.31% | -193.15 | 206.35 | 65.58 | 1.14 |
| price up / OI up | bearish | 1h | 65 | 20.34 | 18.31 | 55.38% | -289.17 | 296.56 | 126.16 | 1.30 |
| price up / OI up | bearish | 4h | 65 | 93.86 | 49.13 | 55.38% | -414.91 | 625.62 | 293.81 | 2.58 |
| price up / OI up | chop/risk-off | 5m | 45 | 6.33 | -0.61 | 46.67% | -44.67 | 81.73 | 36.59 | 1.16 |
| price up / OI up | chop/risk-off | 15m | 45 | 4.98 | 8.83 | 55.56% | -134.51 | 137.55 | 61.17 | 0.55 |
| price up / OI up | chop/risk-off | 1h | 45 | 45.78 | 74.47 | 73.33% | -226.12 | 237.85 | 115.99 | 2.65 |
| price up / OI up | chop/risk-off | 4h | 45 | 70.14 | 96.55 | 64.44% | -392.09 | 427.38 | 197.74 | 2.38 |
| price up / OI down | bullish | 5m | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price up / OI down | bullish | 15m | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price up / OI down | bullish | 1h | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price up / OI down | bullish | 4h | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price up / OI down | bearish | 5m | 59 | -8.86 | 0.97 | 50.85% | -174.27 | 83.33 | 40.89 | -1.66 |
| price up / OI down | bearish | 15m | 59 | -13.24 | -3.46 | 47.46% | -189.01 | 117.02 | 60.71 | -1.68 |
| price up / OI down | bearish | 1h | 59 | -1.87 | -4.20 | 49.15% | -341.67 | 284.60 | 117.65 | -0.12 |
| price up / OI down | bearish | 4h | 59 | -6.07 | -3.32 | 49.15% | -410.74 | 473.60 | 242.16 | -0.19 |
| price up / OI down | chop/risk-off | 5m | 26 | -10.99 | -8.56 | 38.46% | -58.01 | 36.71 | 27.24 | -2.06 |
| price up / OI down | chop/risk-off | 15m | 26 | -19.11 | -14.67 | 30.77% | -148.64 | 92.67 | 53.45 | -1.82 |
| price up / OI down | chop/risk-off | 1h | 26 | -21.87 | -5.88 | 46.15% | -196.47 | 200.00 | 101.60 | -1.10 |
| price up / OI down | chop/risk-off | 4h | 26 | 36.79 | 118.56 | 57.69% | -295.92 | 379.68 | 228.24 | 0.82 |
| price down / OI up | bullish | 5m | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price down / OI up | bullish | 15m | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price down / OI up | bullish | 1h | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price down / OI up | bullish | 4h | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price down / OI up | bearish | 5m | 47 | -0.34 | 5.52 | 57.45% | -88.81 | 53.59 | 31.56 | -0.07 |
| price down / OI up | bearish | 15m | 47 | -7.95 | -2.16 | 48.94% | -168.17 | 94.91 | 55.18 | -0.99 |
| price down / OI up | bearish | 1h | 47 | 19.35 | 14.44 | 57.45% | -263.41 | 297.07 | 122.44 | 1.08 |
| price down / OI up | bearish | 4h | 47 | 58.99 | 22.87 | 57.45% | -362.57 | 675.42 | 229.04 | 1.77 |
| price down / OI up | chop/risk-off | 5m | 28 | 12.58 | 14.22 | 67.86% | -54.02 | 110.14 | 36.56 | 1.82 |
| price down / OI up | chop/risk-off | 15m | 28 | 24.13 | 20.64 | 67.86% | -131.52 | 185.86 | 72.77 | 1.75 |
| price down / OI up | chop/risk-off | 1h | 28 | 32.70 | 72.21 | 67.86% | -196.55 | 245.88 | 124.67 | 1.39 |
| price down / OI up | chop/risk-off | 4h | 28 | 47.64 | 127.03 | 64.29% | -361.11 | 411.64 | 226.77 | 1.11 |
| price down / OI down | bullish | 5m | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price down / OI down | bullish | 15m | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price down / OI down | bullish | 1h | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price down / OI down | bullish | 4h | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| price down / OI down | bearish | 5m | 61 | 5.50 | 5.17 | 55.74% | -110.33 | 75.20 | 36.94 | 1.16 |
| price down / OI down | bearish | 15m | 61 | 14.81 | 11.89 | 52.46% | -103.69 | 250.12 | 65.38 | 1.77 |
| price down / OI down | bearish | 1h | 61 | 32.37 | 19.32 | 59.02% | -247.73 | 299.57 | 123.70 | 2.04 |
| price down / OI down | bearish | 4h | 61 | 43.20 | 32.55 | 60.66% | -402.63 | 542.10 | 252.33 | 1.34 |
| price down / OI down | chop/risk-off | 5m | 35 | -4.22 | 7.73 | 51.43% | -98.00 | 82.89 | 45.76 | -0.55 |
| price down / OI down | chop/risk-off | 15m | 35 | 13.90 | 9.67 | 62.86% | -152.92 | 175.52 | 71.83 | 1.14 |
| price down / OI down | chop/risk-off | 1h | 35 | 46.63 | 47.58 | 65.71% | -166.93 | 320.57 | 121.85 | 2.26 |
| price down / OI down | chop/risk-off | 4h | 35 | 51.33 | 79.09 | 54.29% | -306.85 | 445.18 | 220.63 | 1.38 |

## Robustness

| Class | Horizon | N | Base mean | Base win | Base t | No top 5 mean | No top 5 win | No bottom 5 mean | No bottom 5 win | Trim both mean | Trim both win |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| price up / OI up | 5m | 110 | 5.78 | 48.18% | 1.50 | 0.78 | 45.71% | 8.86 | 50.48% | 3.76 | 48.00% |
| price up / OI up | 15m | 110 | 7.49 | 53.64% | 1.24 | 0.91 | 51.43% | 13.90 | 56.19% | 7.31 | 54.00% |
| price up / OI up | 1h | 110 | 30.75 | 62.73% | 2.64 | 19.98 | 60.95% | 43.06 | 65.71% | 32.36 | 64.00% |
| price up / OI up | 4h | 110 | 84.15 | 59.09% | 3.42 | 59.52 | 57.14% | 107.20 | 61.90% | 82.49 | 60.00% |
| price up / OI down | 5m | 85 | -9.51 | 47.06% | -2.36 | -13.47 | 43.75% | -4.18 | 50.00% | -8.04 | 46.67% |
| price up / OI down | 15m | 85 | -15.04 | 42.35% | -2.38 | -21.48 | 38.75% | -6.98 | 45.00% | -13.31 | 41.33% |
| price up / OI down | 1h | 85 | -7.99 | 48.24% | -0.65 | -22.64 | 45.00% | 7.25 | 51.25% | -7.36 | 48.00% |
| price up / OI down | 4h | 85 | 7.04 | 51.76% | 0.27 | -20.30 | 48.75% | 29.88 | 55.00% | 2.24 | 52.00% |
| price down / OI up | 5m | 75 | 4.48 | 61.33% | 1.15 | 0.28 | 58.57% | 9.27 | 65.71% | 5.12 | 63.08% |
| price down / OI up | 15m | 75 | 4.03 | 56.00% | 0.55 | -4.87 | 52.86% | 13.23 | 60.00% | 4.36 | 56.92% |
| price down / OI up | 1h | 75 | 24.33 | 61.33% | 1.72 | 8.41 | 58.57% | 41.15 | 65.71% | 25.29 | 63.08% |
| price down / OI up | 4h | 75 | 54.76 | 60.00% | 2.09 | 23.93 | 57.14% | 83.33 | 64.29% | 52.32 | 61.54% |
| price down / OI down | 5m | 96 | 1.96 | 54.17% | 0.47 | -1.81 | 51.65% | 7.00 | 57.14% | 3.31 | 54.65% |
| price down / OI down | 15m | 96 | 14.48 | 56.25% | 2.10 | 5.26 | 53.85% | 21.36 | 59.34% | 12.01 | 56.98% |
| price down / OI down | 1h | 96 | 37.57 | 61.46% | 3.00 | 23.78 | 59.34% | 49.10 | 64.84% | 35.18 | 62.79% |
| price down / OI down | 4h | 96 | 46.16 | 58.33% | 1.88 | 20.12 | 56.04% | 69.17 | 61.54% | 42.96 | 59.30% |

## Best Candidate Setup

The best drift-controlled setup is **price down / OI down at 1h**. It is not the largest raw return in the table; raw 4h returns are heavily contaminated by the positive unconditional 4h drift. The selected setup has positive mean, positive median, win rate above 60%, nominal t-stat near 3, positive lift versus both available baselines, and remains positive after removing the five best and five worst observations.

| Interaction type | Best split | N | Mean bps | Win rate | T-stat |
| --- | ---: | ---: | ---: | ---: | ---: |
| funding | funding percentile high | 68 | 48.87 | 66.18% | 3.18 |
| BTC regime | bearish | 80 | 35.28 | 62.50% | 2.56 |
| ETH regime | chop/risk-off | 35 | 46.63 | 65.71% | 2.26 |

## Reject Criteria

- Reject if the candidate fails to beat the unconditional timestamp baseline out-of-sample.
- Reject if the candidate mean turns negative after removing the top five positive observations.
- Reject if the median return turns negative while the mean remains positive, because that would imply outlier dependence.
- Reject if the effect only appears in tiny funding/rising/falling buckets or unavailable bullish regime buckets.
- Keep paper-only status unless a longer, non-overlapping out-of-sample run confirms the same direction.

## Verdict

Recommendation: **PAPER-SIGNAL-CANDIDATE**.

Next exact step: Run the same research-only shadow validation on the next out-of-sample data batch before any strategy, risk, or trading-path change.
