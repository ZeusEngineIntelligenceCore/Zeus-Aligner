import { KrakenAPI } from "./kraken";
import { storage } from "./storage";
import {
  calculateIndicators,
  calculatePrebreakoutScore,
  calculateGoldcoinScore,
  calculateSurgeScore,
  calculateLadderTargets,
  calculateStopLoss,
  detectSignalType,
} from "./indicators";
import type { CoinCandidate, BotConfig } from "@shared/schema";

export class MarketScanner {
  private kraken: KrakenAPI;
  private scanInterval: NodeJS.Timeout | null = null;
  private isScanning = false;

  constructor(kraken: KrakenAPI) {
    this.kraken = kraken;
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

          const candles = await this.kraken.getOHLC(pairKey, 15);
          if (candles.length < 50) continue;

          const indicators = calculateIndicators(candles);
          const { score: goldcoinScore } = calculateGoldcoinScore(candles);
          const { score: surgeScore } = calculateSurgeScore(candles);
          const prebreakoutScore = calculatePrebreakoutScore(candles);
          const signalType = detectSignalType(candles, indicators);

          if (prebreakoutScore < config.minConfidence && signalType === null) continue;

          const stopLoss = calculateStopLoss(ticker.price, indicators.atr, config.atrStopMultiplier);
          const ladderTargets = calculateLadderTargets(ticker.price, indicators.atr);

          const confidence = Math.max(prebreakoutScore, goldcoinScore, surgeScore);

          if (confidence < config.minConfidence) continue;

          if (!this.matchesEnabledSignals(signalType, config)) continue;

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
            surgeScore,
            prebreakoutScore,
            signalType,
            scenarios: this.detectScenarios(indicators, goldcoinScore, surgeScore),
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

      await storage.setCandidates(topCandidates);
      await storage.setLastScanTime(Date.now());

      console.log(`Scan complete: ${topCandidates.length} candidates found`);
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

  private detectScenarios(indicators: any, gcScore: number, surgeScore: number): string[] {
    const scenarios: string[] = [];

    if (gcScore >= 0.7) scenarios.push("COIL_LOAD");
    if (surgeScore >= 0.7) scenarios.push("SQUEEZE_POP");
    if (indicators.rsi !== null && indicators.rsi < 35) scenarios.push("OVERSOLD_BOUNCE");
    if (indicators.macdHist !== null && indicators.macdHist > 0 && indicators.macdLine !== null && indicators.macdLine > 0) {
      scenarios.push("MACD_BULLISH");
    }
    if (indicators.bbWidth !== null && indicators.bbWidth < 0.05) scenarios.push("BB_SQUEEZE");

    return scenarios;
  }

  private delay(ms: number): Promise<void> {
    return new Promise(resolve => setTimeout(resolve, ms));
  }
}
