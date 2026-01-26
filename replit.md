# Zeus Trading Bot

An autonomous cryptocurrency trading bot with pre-breakout detection, day trading, and scalping capabilities. Connects to Kraken exchange for live trading.

## Overview

Zeus is a full-stack trading bot application with:
- **Real-time market scanning** across all Kraken USD pairs
- **Pre-breakout detection** using EMA compression, RSI coiling, volume analysis
- **Multiple trading modes**: Pre-breakout, Breakout, Scalping, Day Trading, Swing
- **Autonomous trading** with configurable risk management
- **Live dashboard** showing candidates, active trades, P&L metrics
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
- `server/kraken.ts` - Kraken API client
- `server/scanner.ts` - Market scanning logic
- `server/indicators.ts` - Technical indicator calculations
- `server/trader.ts` - Trading engine with position management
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

## Running the Application

The application runs on port 5000 with both frontend and backend served together.

```bash
npm run dev
```

## Recent Changes

- Jan 26, 2026: Initial implementation with full trading functionality
  - Complete Kraken API integration
  - Market scanner with 20+ USD pairs
  - Dashboard with real-time WebSocket updates
  - Paper and Live trading modes
