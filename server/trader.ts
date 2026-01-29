import { KrakenAPI } from "./kraken";
import { storage } from "./storage";
import { telegram } from "./telegram";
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

  async openTrade(candidate: CoinCandidate): Promise<{ trade: Trade | null; error?: string }> {
    const state = await storage.getBotState();
    const config = state.config;

    if (state.activeTrades.length >= config.maxOpenTrades) {
      console.log("Max open trades reached");
      return { trade: null, error: `Max open trades reached (${config.maxOpenTrades})` };
    }

    if (state.activeTrades.some(t => t.pair === candidate.pair)) {
      console.log(`Already have an active trade for ${candidate.pair}`);
      return { trade: null, error: `Already have an active trade for ${candidate.pair}` };
    }

    const side = candidate.signalSide || "BUY";
    const quantity = config.usdPerTrade / candidate.price;
    
    let targets: number[];
    let stopLoss: number;
    
    if (side === "BUY") {
      targets = candidate.ladderTargets.length > 0 
        ? candidate.ladderTargets 
        : [candidate.price * 1.02, candidate.price * 1.04, candidate.price * 1.06, candidate.price * 1.08, candidate.price * 1.10];
      stopLoss = candidate.stopLoss || candidate.price * 0.95;
    } else {
      targets = candidate.ladderTargets.length > 0 
        ? candidate.ladderTargets 
        : [candidate.price * 0.98, candidate.price * 0.96, candidate.price * 0.94, candidate.price * 0.92, candidate.price * 0.90];
      stopLoss = candidate.stopLoss || candidate.price * 1.05;
    }
    
    const trade: Trade = {
      id: randomUUID(),
      pair: candidate.pair,
      base: candidate.base,
      side,
      signalType: candidate.signalType || "PREBREAKOUT",
      entryPrice: candidate.price,
      currentPrice: candidate.price,
      quantity,
      notional: config.usdPerTrade,
      stopLoss,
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
        type: side.toLowerCase() as "buy" | "sell",
        ordertype: "market",
        volume: quantity.toFixed(8),
      });

      if (!orderResult || !orderResult.txid || orderResult.txid.length === 0) {
        console.error(`Failed to place ${side} order for ${candidate.pair}`);
        return { trade: null, error: `Failed to place ${side} order on Kraken` };
      }

      console.log(`${side} order placed: ${orderResult.txid.join(", ")}`);
    }

    trade.status = "OPEN";
    await storage.addTrade(trade);
    console.log(`${side} trade opened: ${candidate.base}/USD @ ${candidate.price}${candidate.signalReason ? ` (${candidate.signalReason})` : ""}`);

    telegram.notifyTradeOpened(trade);

    return { trade };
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
      const closeOrderType = trade.side === "BUY" ? "sell" : "buy";
      const orderResult = await this.kraken.placeOrder({
        pair: trade.pair,
        type: closeOrderType,
        ordertype: "market",
        volume: trade.quantity.toFixed(8),
      });

      if (!orderResult || !orderResult.txid || orderResult.txid.length === 0) {
        console.error(`Failed to close ${trade.side} trade ${tradeId}`);
        return false;
      }
    }

    await storage.closeTrade(tradeId, closePrice, reason, trade.side);
    console.log(`${trade.side} trade closed: ${trade.base}/USD @ ${closePrice} (${reason})`);

    const updatedState = await storage.getBotState();
    const closedTrade = updatedState.closedTrades.find(t => t.id === tradeId);
    if (closedTrade) {
      telegram.notifyTradeClosed(closedTrade);
    }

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
      
      let pnl: number;
      let pnlPercent: number;
      
      if (trade.side === "BUY") {
        pnl = (currentPrice - trade.entryPrice) * trade.quantity;
        pnlPercent = ((currentPrice - trade.entryPrice) / trade.entryPrice) * 100;
      } else {
        pnl = (trade.entryPrice - currentPrice) * trade.quantity;
        pnlPercent = ((trade.entryPrice - currentPrice) / trade.entryPrice) * 100;
      }

      const newTargetsHit = trade.targets.map((target, i) => {
        if (trade.targetsHit[i]) return true;
        if (trade.side === "BUY") {
          return currentPrice >= target;
        } else {
          return currentPrice <= target;
        }
      });

      await storage.updateTrade(trade.id, {
        currentPrice,
        pnl,
        pnlPercent,
        targetsHit: newTargetsHit,
      });

      let stopHit = false;
      if (trade.side === "BUY") {
        stopHit = currentPrice <= trade.stopLoss;
      } else {
        stopHit = currentPrice >= trade.stopLoss;
      }

      if (stopHit) {
        console.log(`Stop loss hit for ${trade.side} ${trade.base}/USD @ ${currentPrice}`);
        await this.closeTrade(trade.id, "stop_loss");
        continue;
      }

      const allTargetsHit = newTargetsHit.every(Boolean);
      if (allTargetsHit) {
        console.log(`All targets hit for ${trade.side} ${trade.base}/USD`);
        await this.closeTrade(trade.id, "take_profit");
        continue;
      }

      const targetsHitCount = newTargetsHit.filter(Boolean).length;
      if (targetsHitCount > 0 && trade.targets.length > 0) {
        const firstTargetDist = Math.abs(trade.targets[0] - trade.entryPrice);
        if (firstTargetDist > 0) {
          const trailingStopDistance = firstTargetDist * 0.5;
          let newStopLoss: number;
          
          if (trade.side === "BUY") {
            newStopLoss = Math.max(trade.stopLoss, trade.entryPrice + trailingStopDistance * (targetsHitCount - 1));
            if (newStopLoss > trade.stopLoss) {
              await storage.updateTrade(trade.id, { stopLoss: newStopLoss });
              console.log(`Trailing stop updated for BUY ${trade.base}/USD: ${newStopLoss}`);
            }
          } else {
            newStopLoss = Math.min(trade.stopLoss, trade.entryPrice - trailingStopDistance * (targetsHitCount - 1));
            if (newStopLoss < trade.stopLoss) {
              await storage.updateTrade(trade.id, { stopLoss: newStopLoss });
              console.log(`Trailing stop updated for SELL ${trade.base}/USD: ${newStopLoss}`);
            }
          }
        }
      }
    }
  }

  async autoTrade(): Promise<void> {
    const state = await storage.getBotState();
    
    if (!state.isRunning || !state.config.enabled) return;
    if (state.activeTrades.length >= state.config.maxOpenTrades) return;

    const matchesEnabledSignals = (signalType: string | null): boolean => {
      if (!signalType) return false;
      switch (signalType) {
        case "PREBREAKOUT":
        case "BREAKOUT":
          return state.config.enablePrebreakout;
        case "BREAKDOWN":
          return state.config.enableBreakdown;
        case "SCALP":
          return state.config.enableScalping;
        case "DAYTRADE":
          return state.config.enableDayTrade;
        case "SWING":
          return state.config.enableSwing;
        default:
          return false;
      }
    };

    const eligibleCandidates = state.candidates.filter(c => 
      c.confidence >= state.config.minConfidence &&
      c.signalType !== null &&
      matchesEnabledSignals(c.signalType) &&
      !state.activeTrades.some(t => t.pair === c.pair)
    );

    if (eligibleCandidates.length === 0) return;

    const bestCandidate = eligibleCandidates[0];
    await this.openTrade(bestCandidate);
  }
}
