import { KrakenAPI } from "./kraken";
import { storage } from "./storage";
import { telegram } from "./telegram";
import {
  calculateIndicators,
  calculatePrebreakoutScore,
  calculateGoldcoinScore,
  calculateSurgeScore,
  calculateBearishScore,
  calculateLadderTargets,
  calculateStopLoss,
  detectSignalType,
  calculateMultiTimeframeScore,
  type SignalResult,
} from "./indicators";
import type { CoinCandidate, BotConfig, Candle } from "@shared/schema";

interface CachedOHLC {
  data: Candle[];
  timestamp: number;
}

export class MarketScanner {
  private kraken: KrakenAPI;
  private scanInterval: NodeJS.Timeout | null = null;
  private isScanning = false;
  private ohlcCache: Map<string, CachedOHLC> = new Map();
  private cacheMaxAge = 60000;

  constructor(kraken: KrakenAPI) {
    this.kraken = kraken;
  }

  private async getCachedOHLC(pair: string, interval: number): Promise<Candle[]> {
    const cacheKey = `${pair}_${interval}`;
    const cached = this.ohlcCache.get(cacheKey);
    const now = Date.now();

    if (cached && (now - cached.timestamp) < this.cacheMaxAge) {
      return cached.data;
    }

    const candles = await this.kraken.getOHLC(pair, interval);
    this.ohlcCache.set(cacheKey, { data: candles, timestamp: now });
    return candles;
  }

  async start(): Promise<void> {
    const state = await storage.getBotState();
    if (this.scanInterval) {
      clearInterval(this.scanInterval);
    }

    this.runScan();
    this.scanInterval = setInterval(() => {
      this.runScan();
    }, state.config.scanIntervalSec * 1000);
  }

  stop(): void {
    if (this.scanInterval) {
      clearInterval(this.scanInterval);
      this.scanInterval = null;
    }
    this.isScanning = false;
  }

  async runScan(): Promise<CoinCandidate[]> {
    if (this.isScanning) return [];
    this.isScanning = true;

    try {
      const state = await storage.getBotState();
      const config = state.config;

      const pairs = await this.kraken.getAssetPairs();
      if (pairs.size === 0) {
        console.log("No pairs found");
        this.isScanning = false;
        return [];
      }

      const pairKeys = Array.from(pairs.keys());
      const batchSize = 20;
      const candidates: CoinCandidate[] = [];

      for (let i = 0; i < pairKeys.length; i += batchSize) {
        const batch = pairKeys.slice(i, i + batchSize);
        const tickers = await this.kraken.getTicker(batch);

        for (const pairKey of batch) {
          const ticker = tickers.get(pairKey);
          const pairInfo = pairs.get(pairKey);
          if (!ticker || !pairInfo || ticker.price <= 0) continue;

          const volumeUsd = ticker.price * ticker.volume;
          if (volumeUsd < config.minVolume24hUsd) continue;

          const spread = ticker.ask > 0 ? ((ticker.ask - ticker.bid) / ticker.ask) * 100 : 0;
          if (spread > config.maxSpreadPercent) continue;

          const candles = await this.getCachedOHLC(pairKey, 15);
          if (candles.length < 50) continue;

          await this.delay(100);

          const indicators = calculateIndicators(candles);
          const { score: goldcoinScore } = calculateGoldcoinScore(candles);
          const { score: bullishSurge } = calculateSurgeScore(candles, "bullish");
          const { score: bearishScore } = calculateBearishScore(candles);
          const prebreakoutScore = calculatePrebreakoutScore(candles, "bullish");
          const signal = detectSignalType(candles, indicators);

          if (signal.confidence < config.minConfidence && signal.type === null) continue;

          const side = signal.side;
          const stopLoss = calculateStopLoss(ticker.price, indicators.atr, config.atrStopMultiplier, side);
          const ladderTargets = calculateLadderTargets(ticker.price, indicators.atr, side);

          const confidence = Math.max(signal.confidence, prebreakoutScore, goldcoinScore, bullishSurge, bearishScore);

          if (confidence < config.minConfidence) continue;

          if (!this.matchesEnabledSignals(signal.type, config)) continue;

          candidates.push({
            pair: pairKey,
            base: pairInfo.base,
            quote: "USD",
            price: ticker.price,
            change24h: ticker.change,
            volume24h: ticker.volume,
            volumeUsd,
            bid: ticker.bid,
            ask: ticker.ask,
            spread,
            indicators,
            goldcoinScore,
            surgeScore: bullishSurge,
            prebreakoutScore,
            signalType: signal.type,
            signalSide: side,
            signalReason: signal.reason,
            scenarios: this.detectScenarios(indicators, goldcoinScore, bullishSurge, bearishScore),
            ladderTargets,
            stopLoss,
            confidence,
            lastUpdate: Date.now(),
          });

          await this.delay(50);
        }

        await this.delay(100);
      }

      candidates.sort((a, b) => b.confidence - a.confidence);
      const topCandidates = candidates.slice(0, 20);

      const enhancedCandidates: CoinCandidate[] = [];
      for (const candidate of topCandidates.slice(0, 10)) {
        try {
          const [m5, m15, h1, h4, d1] = await Promise.all([
            this.getCachedOHLC(candidate.pair, 5),
            this.getCachedOHLC(candidate.pair, 15),
            this.getCachedOHLC(candidate.pair, 60),
            this.getCachedOHLC(candidate.pair, 240),
            this.getCachedOHLC(candidate.pair, 1440),
          ]);

          const mtfData = { m1: [], m5, m15, h1, h4, d1 };
          const mtfScore = calculateMultiTimeframeScore(mtfData);
          const enhancedConfidence = (candidate.confidence * 0.7) + (mtfScore * 0.3);

          enhancedCandidates.push({
            ...candidate,
            confidence: enhancedConfidence,
          });

          await this.delay(200);
        } catch (error) {
          enhancedCandidates.push(candidate);
        }
      }

      for (const candidate of topCandidates.slice(10)) {
        enhancedCandidates.push(candidate);
      }

      enhancedCandidates.sort((a, b) => b.confidence - a.confidence);

      await storage.setCandidates(enhancedCandidates);
      await storage.setLastScanTime(Date.now());

      console.log(`Scan complete: ${enhancedCandidates.length} candidates found`);
      this.isScanning = false;
      return topCandidates;
    } catch (error) {
      console.error("Scan error:", error);
      this.isScanning = false;
      return [];
    }
  }

  private matchesEnabledSignals(signalType: string | null, config: BotConfig): boolean {
    if (!signalType) return true;
    switch (signalType) {
      case "PREBREAKOUT":
        return config.enablePrebreakout;
      case "BREAKOUT":
        return config.enablePrebreakout;
      case "SCALP":
        return config.enableScalping;
      case "DAYTRADE":
        return config.enableDayTrade;
      case "SWING":
        return config.enableSwing;
      default:
        return true;
    }
  }

  private detectScenarios(indicators: any, gcScore: number, surgeScore: number, bearishScore: number = 0): string[] {
    const scenarios: string[] = [];

    if (gcScore >= 0.7) scenarios.push("COIL_LOAD");
    if (surgeScore >= 0.7) scenarios.push("SQUEEZE_POP");
    if (bearishScore >= 0.7) scenarios.push("BEARISH_BREAKDOWN");
    if (indicators.rsi !== null && indicators.rsi < 30) scenarios.push("OVERSOLD_BOUNCE");
    if (indicators.rsi !== null && indicators.rsi > 70) scenarios.push("OVERBOUGHT_REVERSAL");
    if (indicators.macdHist !== null && indicators.macdHist > 0 && indicators.macdLine !== null && indicators.macdLine > 0) {
      scenarios.push("MACD_BULLISH");
    }
    if (indicators.macdHist !== null && indicators.macdHist < 0 && indicators.macdLine !== null && indicators.macdLine < 0) {
      scenarios.push("MACD_BEARISH");
    }
    if (indicators.bbWidth !== null && indicators.bbWidth < 0.04) scenarios.push("BB_SQUEEZE");
    if (indicators.ema9 !== null && indicators.ema20 !== null && indicators.ema50 !== null) {
      if (indicators.ema9 > indicators.ema20 && indicators.ema20 > indicators.ema50) {
        scenarios.push("EMA_BULLISH_STACK");
      }
      if (indicators.ema9 < indicators.ema20 && indicators.ema20 < indicators.ema50) {
        scenarios.push("EMA_BEARISH_STACK");
      }
    }

    return scenarios;
  }

  private delay(ms: number): Promise<void> {
    return new Promise(resolve => setTimeout(resolve, ms));
  }
}
