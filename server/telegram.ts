import type { Trade, CoinCandidate, BotState } from "@shared/schema";

const TELEGRAM_BOT_TOKEN = process.env.TELEGRAM_BOT_TOKEN || "";
const TELEGRAM_CHAT_ID = process.env.TELEGRAM_CHAT_ID || "";

export class TelegramNotifier {
  private enabled: boolean;

  constructor() {
    this.enabled = !!(TELEGRAM_BOT_TOKEN && TELEGRAM_CHAT_ID);
    if (this.enabled) {
      console.log("Telegram notifications enabled");
    } else {
      console.log("Telegram notifications disabled (missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID)");
    }
  }

  isEnabled(): boolean {
    return this.enabled;
  }

  async sendMessage(text: string): Promise<boolean> {
    if (!this.enabled) return false;

    try {
      const response = await fetch(`https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendMessage`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          chat_id: TELEGRAM_CHAT_ID,
          text,
          parse_mode: "HTML",
        }),
      });

      if (!response.ok) {
        console.error("Telegram API error:", await response.text());
        return false;
      }

      return true;
    } catch (error) {
      console.error("Telegram send failed:", error);
      return false;
    }
  }

  async notifyTradeOpened(trade: Trade): Promise<void> {
    const sideLabel = trade.side === "BUY" ? "[LONG]" : "[SHORT]";
    const message = `
${sideLabel} <b>TRADE OPENED</b>

<b>Pair:</b> ${trade.base}/USD
<b>Side:</b> ${trade.side}
<b>Signal:</b> ${trade.signalType}
<b>Entry:</b> $${trade.entryPrice.toFixed(8)}
<b>Size:</b> $${trade.notional.toFixed(2)}
<b>Quantity:</b> ${trade.quantity.toFixed(8)}
<b>Stop Loss:</b> $${trade.stopLoss.toFixed(8)}
<b>Targets:</b> ${trade.targets.map(t => `$${t.toFixed(8)}`).join(", ")}
    `.trim();

    await this.sendMessage(message);
  }

  async notifyTradeClosed(trade: Trade): Promise<void> {
    const resultLabel = trade.pnl >= 0 ? "[WIN]" : "[LOSS]";
    const pnlLabel = trade.pnl >= 0 ? "[PROFIT]" : "[LOSS]";
    const message = `
${resultLabel} <b>TRADE CLOSED</b>

<b>Pair:</b> ${trade.base}/USD
<b>Side:</b> ${trade.side}
<b>Entry:</b> $${trade.entryPrice.toFixed(8)}
<b>Exit:</b> $${trade.currentPrice.toFixed(8)}
${pnlLabel} <b>P&L:</b> ${trade.pnl >= 0 ? '+' : ''}$${trade.pnl.toFixed(2)} (${trade.pnlPercent >= 0 ? '+' : ''}${trade.pnlPercent.toFixed(2)}%)
<b>Reason:</b> ${trade.closeReason || "manual"}
    `.trim();

    await this.sendMessage(message);
  }

  async notifySignalDetected(candidate: CoinCandidate): Promise<void> {
    const sideLabel = candidate.signalSide === "BUY" ? "[BULLISH]" : "[BEARISH]";
    const message = `
${sideLabel} <b>SIGNAL DETECTED</b>

<b>Pair:</b> ${candidate.base}/USD
<b>Signal:</b> ${candidate.signalType}
<b>Side:</b> ${candidate.signalSide}
<b>Confidence:</b> ${(candidate.confidence * 100).toFixed(1)}%
<b>Price:</b> $${candidate.price.toFixed(8)}
<b>24h Change:</b> ${candidate.change24h >= 0 ? '+' : ''}${candidate.change24h.toFixed(2)}%
<b>Volume:</b> $${(candidate.volumeUsd / 1000).toFixed(0)}K
<b>Reason:</b> ${candidate.signalReason || "N/A"}
${candidate.scenarios.length > 0 ? `<b>Scenarios:</b> ${candidate.scenarios.join(", ")}` : ""}
    `.trim();

    await this.sendMessage(message);
  }

  async notifyDailySummary(state: BotState): Promise<void> {
    const portfolio = state.portfolio;
    const winRate = portfolio.tradesCount > 0 ? (portfolio.winRate * 100).toFixed(1) : "0";
    const pnlLabel = portfolio.totalPnlToday >= 0 ? "[PROFIT]" : "[LOSS]";
    
    const message = `
[DAILY SUMMARY]

<b>Balance:</b> $${portfolio.totalBalanceUsd.toFixed(2)}
${pnlLabel} <b>Today's P&L:</b> ${portfolio.totalPnlToday >= 0 ? '+' : ''}$${portfolio.totalPnlToday.toFixed(2)}
<b>Win Rate:</b> ${winRate}%
<b>Total Trades:</b> ${portfolio.tradesCount}
<b>Wins/Losses:</b> ${portfolio.winsCount}/${portfolio.lossesCount}
<b>Avg Win:</b> $${portfolio.avgWin.toFixed(2)}
<b>Avg Loss:</b> $${portfolio.avgLoss.toFixed(2)}
<b>Profit Factor:</b> ${portfolio.profitFactor.toFixed(2)}
<b>Active Trades:</b> ${state.activeTrades.length}
<b>Candidates:</b> ${state.candidates.length}
    `.trim();

    await this.sendMessage(message);
  }

  async notifyBotStarted(): Promise<void> {
    await this.sendMessage("[STARTED] <b>Zeus Trading Bot</b> started successfully!");
  }

  async notifyBotStopped(): Promise<void> {
    await this.sendMessage("[STOPPED] <b>Zeus Trading Bot</b> stopped.");
  }

  async notifyError(error: string): Promise<void> {
    await this.sendMessage(`[ERROR] ${error}`);
  }
}

export const telegram = new TelegramNotifier();
