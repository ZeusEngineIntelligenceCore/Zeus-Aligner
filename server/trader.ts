import { KrakenAPI } from "./kraken";
import { storage } from "./storage";
import type { CoinCandidate, Trade, BotConfig } from "@shared/schema";
import { randomUUID } from "crypto";

export class TradingEngine {
  private kraken: KrakenAPI;
  private monitorInterval: NodeJS.Timeout | null = null;

  constructor(kraken: KrakenAPI) {
    this.kraken = kraken;
  }

  async start(): Promise<void> {
    if (this.monitorInterval) {
      clearInterval(this.monitorInterval);
    }

    this.monitorInterval = setInterval(() => {
      this.monitorTrades();
    }, 5000);
  }

  stop(): void {
    if (this.monitorInterval) {
      clearInterval(this.monitorInterval);
      this.monitorInterval = null;
    }
  }

  async openTrade(candidate: CoinCandidate): Promise<Trade | null> {
    const state = await storage.getBotState();
    const config = state.config;

    if (state.activeTrades.length >= config.maxOpenTrades) {
      console.log("Max open trades reached");
      return null;
    }

    if (state.activeTrades.some(t => t.pair === candidate.pair)) {
      console.log(`Already have an active trade for ${candidate.pair}`);
      return null;
    }

    const quantity = config.usdPerTrade / candidate.price;
    const targets = candidate.ladderTargets.length > 0 
      ? candidate.ladderTargets 
      : [candidate.price * 1.05, candidate.price * 1.10, candidate.price * 1.15];
    
    const trade: Trade = {
      id: randomUUID(),
      pair: candidate.pair,
      base: candidate.base,
      side: "BUY",
      signalType: candidate.signalType || "PREBREAKOUT",
      entryPrice: candidate.price,
      currentPrice: candidate.price,
      quantity,
      notional: config.usdPerTrade,
      stopLoss: candidate.stopLoss || candidate.price * 0.95,
      targets,
      targetsHit: targets.map(() => false),
      status: "PENDING",
      pnl: 0,
      pnlPercent: 0,
      openTime: Date.now(),
      closeTime: null,
      closeReason: null,
    };

    if (config.mode === "LIVE") {
      const orderResult = await this.kraken.placeOrder({
        pair: candidate.pair,
        type: "buy",
        ordertype: "market",
        volume: quantity.toFixed(8),
      });

      if (!orderResult || !orderResult.txid || orderResult.txid.length === 0) {
        console.error(`Failed to place order for ${candidate.pair}`);
        return null;
      }

      console.log(`Order placed: ${orderResult.txid.join(", ")}`);
    }

    trade.status = "OPEN";
    await storage.addTrade(trade);
    console.log(`Trade opened: ${candidate.base}/USD @ ${candidate.price}`);

    return trade;
  }

  async closeTrade(tradeId: string, reason: string = "manual"): Promise<boolean> {
    const state = await storage.getBotState();
    const trade = state.activeTrades.find(t => t.id === tradeId);

    if (!trade) {
      console.log(`Trade ${tradeId} not found`);
      return false;
    }

    const ticker = await this.kraken.getTicker([trade.pair]);
    const currentTicker = ticker.get(trade.pair);
    const closePrice = currentTicker?.price || trade.currentPrice;

    if (state.config.mode === "LIVE") {
      const orderResult = await this.kraken.placeOrder({
        pair: trade.pair,
        type: "sell",
        ordertype: "market",
        volume: trade.quantity.toFixed(8),
      });

      if (!orderResult || !orderResult.txid || orderResult.txid.length === 0) {
        console.error(`Failed to close trade ${tradeId}`);
        return false;
      }
    }

    await storage.closeTrade(tradeId, closePrice, reason);
    console.log(`Trade closed: ${trade.base}/USD @ ${closePrice} (${reason})`);

    return true;
  }

  private async monitorTrades(): Promise<void> {
    const state = await storage.getBotState();

    if (state.activeTrades.length === 0) return;

    const pairs = state.activeTrades.map(t => t.pair);
    const tickers = await this.kraken.getTicker(pairs);

    for (const trade of state.activeTrades) {
      const ticker = tickers.get(trade.pair);
      if (!ticker) continue;

      const currentPrice = ticker.price;
      const pnl = (currentPrice - trade.entryPrice) * trade.quantity;
      const pnlPercent = ((currentPrice - trade.entryPrice) / trade.entryPrice) * 100;

      const newTargetsHit = trade.targets.map((target, i) => {
        if (trade.targetsHit[i]) return true;
        return currentPrice >= target;
      });

      await storage.updateTrade(trade.id, {
        currentPrice,
        pnl,
        pnlPercent,
        targetsHit: newTargetsHit,
      });

      if (currentPrice <= trade.stopLoss) {
        console.log(`Stop loss hit for ${trade.base}/USD`);
        await this.closeTrade(trade.id, "stop_loss");
        continue;
      }

      const allTargetsHit = newTargetsHit.every(Boolean);
      if (allTargetsHit) {
        console.log(`All targets hit for ${trade.base}/USD`);
        await this.closeTrade(trade.id, "take_profit");
        continue;
      }

      const targetsHitCount = newTargetsHit.filter(Boolean).length;
      if (targetsHitCount > 0 && trade.targets.length > 0) {
        const firstTargetDist = trade.targets[0] - trade.entryPrice;
        if (firstTargetDist > 0) {
          const trailingStopDistance = firstTargetDist * 0.5;
          const newStopLoss = Math.max(trade.stopLoss, trade.entryPrice + trailingStopDistance * (targetsHitCount - 1));
          
          if (newStopLoss > trade.stopLoss) {
            await storage.updateTrade(trade.id, { stopLoss: newStopLoss });
            console.log(`Trailing stop updated for ${trade.base}/USD: ${newStopLoss}`);
          }
        }
      }
    }
  }

  async autoTrade(): Promise<void> {
    const state = await storage.getBotState();
    
    if (!state.isRunning || !state.config.enabled) return;
    if (state.activeTrades.length >= state.config.maxOpenTrades) return;

    const eligibleCandidates = state.candidates.filter(c => 
      c.confidence >= state.config.minConfidence &&
      c.signalType !== null &&
      !state.activeTrades.some(t => t.pair === c.pair)
    );

    if (eligibleCandidates.length === 0) return;

    const bestCandidate = eligibleCandidates[0];
    await this.openTrade(bestCandidate);
  }
}
