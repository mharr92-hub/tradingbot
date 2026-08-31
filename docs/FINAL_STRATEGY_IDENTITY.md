# Final Strategy Identity

This document is the official trading philosophy and behavioral specification for the HYPE bot.

It is behavioral specification only. It does not implement code, change architecture, or authorize live trading by itself.

## Bot Profile

- Asset: HYPE only
- Strategy type: aggressive selective volatility bot
- Style: scalp + intraday hybrid
- Execution timeframe: 5m
- Confirmation timeframe: 15m
- Trend filter: 1h
- Regime filter: 4h
- Bias: long-biased
- Shorts: active only in bearish/risk-off conditions
- Entry execution: market orders
- Exit behavior: faster take profits
- Stop behavior: tighter ATR-based stop losses
- Leverage: dynamic, derived from risk, stop distance, capital stage, and regime
- Objective style: profit-factor-first
- Trade frequency: higher frequency accepted
- Volatility tolerance: accepts larger swings and volatility

## Objectives

Priority order:

1. Profit Factor
2. Survival
3. Drawdown control
4. Growth
5. CAGR

Target metrics:

- Profit factor target: 1.5-1.8 live
- Trades per day: 3-12
- Average hold: 15 minutes-6 hours
- Win rate target: 52-58%
- Max drawdown tolerance: 30%

## Risk Model

Long risk:

- STRONG_BULL: 1.5%
- BULL: 1.0%
- CHOP: 0.3%

Short risk:

- Normal: 0.5%
- Risk-off crash mode only: 0.75%

## Leverage Model

Regime leverage:

- CHOP: 1-2x
- BULL: 3-5x
- STRONG_BULL: 5x
- PARABOLIC: up to 10x
- RISK_OFF: reduced aggressively

Capital ladder:

- $100 stage: max 2-3x
- $1000 stage: max 3-5x
- $10000 stage: 5x normal / 10x parabolic only

Leverage is not a target. It is a ceiling after position size is derived from account risk, ATR stop distance, capital stage, and regime.

## Core Edge

The edge is:

- Volatility expansion
- Momentum continuation
- Liquidity gaps
- Panic selling
- Squeeze behavior

The edge is not:

- Ultra HFT
- Arbitrage
- Market making

## Parabolic Mode

Parabolic mode does not mean blindly increasing leverage.

Rules:

- ATR controls remain active.
- Pyramiding only after unrealized profit is greater than 1R.
- Add size equals 25% of original size.
- Max exposure equals 150% of original exposure.
- Dynamic trailing stops tighten aggressively.

## Short Philosophy

Shorts are not inverse longs.

Shorts use:

- Smaller size
- Faster exits
- Tighter stops
- Stronger confirmation
- No hero holding
- Crash-capture optimization

## Stop Loss Model

Stops are ATR-based only.

Longs:

- 1.0-1.2 ATR

Shorts:

- 0.8-1.0 ATR

## Take Profit Model

Longs:

- TP1: 0.8R
- TP2: 1.5R
- Partial scaling
- Small runner

Shorts:

- TP1: 0.6R
- TP2: 1.2R
- No runner except crash mode

## Volatility Budget

The daily ATR-normalized risk budget remains enabled.

## Macro Risk

During macro or venue risk events, position size is reduced by 50%.

Events include:

- CPI
- FOMC
- Major market incidents
- Hyperliquid instability

## Locked Behavioral Rule

This bot is an aggressive, HYPE-only, profit-factor-first volatility breakout system. It seeks frequent, selective opportunities on 5m execution structure while respecting 15m confirmation, 1h trend, 4h regime, ATR stops, dynamic leverage ceilings, and macro-risk size reductions.
