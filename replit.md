# Zeus Trading Bot

An autonomous cryptocurrency trading bot with pre-breakout detection, day trading, and scalping capabilities. Connects to Kraken exchange for live trading.

## Overview

Zeus is a full-stack trading bot application with:
- **Real-time market scanning** across all Kraken USD pairs
- **Pre-breakout detection** using EMA compression, RSI coiling, volume analysis
- **Multi-timeframe analysis** across 1m, 5m, 15m, 1h, 4h, 1d timeframes
- **Multiple trading modes**: Pre-breakout, Breakout, Breakdown/Short, Scalping, Day Trading, Swing
- **Autonomous trading** with configurable risk management (auto-starts on load)
- **Live dashboard** showing candidates, active trades, P&L metrics
- **Telegram notifications** for trade alerts, signals, and daily summaries
- **Paper/Live mode toggle** for safe testing

## Architecture

### Frontend (client/)
- React + TypeScript with Vite
- TanStack Query for data fetching
- WebSocket for real-time updates
- Shadcn UI components with dark mode theme
- Monospace fonts (JetBrains Mono, Fira Code) for trading aesthetic

### Backend (server/)
- Express.js with WebSocket support
- Kraken API integration with authenticated requests
- Market scanner with technical indicator calculations
- Autonomous trading engine with position management

### Shared (shared/)
- TypeScript schemas with Zod validation
- Shared types between frontend and backend

## Key Files

- `shared/schema.ts` - Data models for trades, candidates, bot state
- `client/src/pages/dashboard.tsx` - Main trading dashboard
- `client/src/index.css` - Theme with trading-optimized colors
- `server/kraken.ts` - Kraken API client with rate limiting
- `server/scanner.ts` - Market scanning logic with OHLC caching
- `server/indicators.ts` - Technical indicator calculations and multi-timeframe scoring
- `server/trader.ts` - Trading engine with position management
- `server/telegram.ts` - Telegram notification system
- `server/routes.ts` - API routes and WebSocket handling

## Technical Indicators

- RSI (14-period)
- MACD (12, 26, 9)
- EMA (9, 20, 50)
- Bollinger Bands (20, 2)
- ATR (14-period)
- Volume ratio (20-period)

## Scoring System

- **Goldcoin Score**: Detects coil/consolidation patterns (RSI coil, EMA compression, volume stability)
- **Surge Score**: Detects breakout potential (price breakout, volume spike, MACD momentum)
- **Pre-breakout Score**: Combined score for entry timing (60% Goldcoin + 40% Surge)
- **Multi-Timeframe Score**: Weighted analysis across 5 timeframes (5m, 15m, 1h, 4h, 1d) - contributes 30% to final confidence
- **Bearish Score**: Detects breakdown patterns (overbought reversal, EMA bearish alignment, MACD divergence)

## Risk Management

- ATR-based stop losses and targets
- Trailing stops after hitting profit targets
- Max daily loss limits
- Max open trades limit
- Configurable position sizing (USD per trade)

## Configuration

Bot settings are configurable through the dashboard:
- Trading mode (Paper/Live)
- USD per trade (10-10,000)
- Max open trades (1-20)
- Scan interval (10-300 seconds)
- Min confidence threshold (0-100%)
- Min 24h volume filter
- Max spread filter
- ATR multipliers for stops and targets
- Signal type toggles (Pre-breakout, Scalping, Day Trade, Swing)

## Environment Variables

Required secrets:
- `KRAKEN_API_KEY` - Kraken API key
- `KRAKEN_API_SECRET` - Kraken API secret
- `SESSION_SECRET` - Session encryption key

Optional for Telegram notifications:
- `TELEGRAM_BOT_TOKEN` - Telegram bot token (get from @BotFather)
- `TELEGRAM_CHAT_ID` - Your Telegram chat ID

## Running the Application

The application runs on port 5000 with both frontend and backend served together.

```bash
npm run dev
```

## Recent Changes

- Jan 29, 2026: Major improvements
  - Updated default config: $10/trade, 15 max trades, 80% confidence, $10 max daily loss, $50k min volume
  - Auto-start bot on app load when enabled
  - Added multi-timeframe analysis (1m, 5m, 15m, 1h, 4h, 1d) for better signal detection
  - Implemented OHLC caching (60s TTL) to reduce API calls and avoid rate limits
  - Added Telegram notification system for trade alerts and signals
  - Integrated automatic trading into main loop (every 5 seconds when running)
  - Added breakdown/short signal detection

- Jan 26, 2026: Initial implementation with full trading functionality
  - Complete Kraken API integration
  - Market scanner with 20+ USD pairs
  - Dashboard with real-time WebSocket updates
  - Paper and Live trading modes
