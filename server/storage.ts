import { 
  type BotState, 
  type BotConfig, 
  type CoinCandidate, 
  type Trade, 
  type PortfolioStats,
  type AccountBalance,
  defaultBotConfig 
} from "@shared/schema";
import { randomUUID } from "crypto";

export interface IStorage {
  getBotState(): Promise<BotState>;
  updateConfig(config: BotConfig): Promise<void>;
  setRunning(running: boolean): Promise<void>;
  setLastScanTime(time: number): Promise<void>;
  setCandidates(candidates: CoinCandidate[]): Promise<void>;
  addTrade(trade: Trade): Promise<void>;
  updateTrade(tradeId: string, updates: Partial<Trade>): Promise<void>;
  closeTrade(tradeId: string, closePrice: number, reason: string, side?: "BUY" | "SELL"): Promise<void>;
  updatePortfolio(stats: Partial<PortfolioStats>): Promise<void>;
  setBalances(balances: AccountBalance[]): Promise<void>;
  setSystemHealth(health: Partial<BotState["systemHealth"]>): Promise<void>;
}

export class MemStorage implements IStorage {
  private state: BotState;

  constructor() {
    this.state = {
      config: { ...defaultBotConfig },
      isRunning: false,
      lastScanTime: null,
      candidates: [],
      activeTrades: [],
      closedTrades: [],
      portfolio: {
        totalBalanceUsd: 0,
        availableUsd: 0,
        lockedUsd: 0,
        totalPnlToday: 0,
        totalPnlPercent: 0,
        winRate: 0,
        tradesCount: 0,
        winsCount: 0,
        lossesCount: 0,
        avgWin: 0,
        avgLoss: 0,
        profitFactor: 0,
        maxDrawdown: 0,
      },
      balances: [],
      systemHealth: {
        krakenConnected: false,
        lastHeartbeat: 0,
        scannerActive: false,
        errors: [],
      },
    };
  }

  async getBotState(): Promise<BotState> {
    return { ...this.state };
  }

  async updateConfig(config: BotConfig): Promise<void> {
    this.state.config = { ...config };
  }

  async setRunning(running: boolean): Promise<void> {
    this.state.isRunning = running;
    this.state.systemHealth.scannerActive = running;
  }

  async setLastScanTime(time: number): Promise<void> {
    this.state.lastScanTime = time;
  }

  async setCandidates(candidates: CoinCandidate[]): Promise<void> {
    this.state.candidates = candidates;
  }

  async addTrade(trade: Trade): Promise<void> {
    this.state.activeTrades.push(trade);
    this.recalculatePortfolio();
  }

  async updateTrade(tradeId: string, updates: Partial<Trade>): Promise<void> {
    const index = this.state.activeTrades.findIndex(t => t.id === tradeId);
    if (index >= 0) {
      this.state.activeTrades[index] = { 
        ...this.state.activeTrades[index], 
        ...updates 
      };
    }
  }

  async closeTrade(tradeId: string, closePrice: number, reason: string, side: "BUY" | "SELL" = "BUY"): Promise<void> {
    const index = this.state.activeTrades.findIndex(t => t.id === tradeId);
    if (index >= 0) {
      const trade = this.state.activeTrades[index];
      const tradeSide = trade.side || side;
      
      let pnl: number;
      let pnlPercent: number;
      
      if (tradeSide === "BUY") {
        pnl = (closePrice - trade.entryPrice) * trade.quantity;
        pnlPercent = ((closePrice - trade.entryPrice) / trade.entryPrice) * 100;
      } else {
        pnl = (trade.entryPrice - closePrice) * trade.quantity;
        pnlPercent = ((trade.entryPrice - closePrice) / trade.entryPrice) * 100;
      }
      
      const closedTrade: Trade = {
        ...trade,
        currentPrice: closePrice,
        status: "CLOSED",
        closeTime: Date.now(),
        closeReason: reason,
        pnl,
        pnlPercent,
      };
      this.state.activeTrades.splice(index, 1);
      this.state.closedTrades.push(closedTrade);
      this.recalculatePortfolio();
    }
  }

  async updatePortfolio(stats: Partial<PortfolioStats>): Promise<void> {
    this.state.portfolio = { ...this.state.portfolio, ...stats };
  }

  async setBalances(balances: AccountBalance[]): Promise<void> {
    this.state.balances = balances;
    const usdBalance = balances.find(b => b.currency === "USD");
    if (usdBalance) {
      this.state.portfolio.totalBalanceUsd = usdBalance.total;
      this.state.portfolio.availableUsd = usdBalance.available;
      this.state.portfolio.lockedUsd = usdBalance.locked;
    }
  }

  async setSystemHealth(health: Partial<BotState["systemHealth"]>): Promise<void> {
    this.state.systemHealth = { ...this.state.systemHealth, ...health };
  }

  private recalculatePortfolio(): void {
    const closed = this.state.closedTrades;
    const wins = closed.filter(t => t.pnl > 0);
    const losses = closed.filter(t => t.pnl < 0);
    
    this.state.portfolio.tradesCount = closed.length;
    this.state.portfolio.winsCount = wins.length;
    this.state.portfolio.lossesCount = losses.length;
    this.state.portfolio.winRate = closed.length > 0 ? wins.length / closed.length : 0;
    
    this.state.portfolio.avgWin = wins.length > 0 
      ? wins.reduce((sum, t) => sum + t.pnl, 0) / wins.length 
      : 0;
    this.state.portfolio.avgLoss = losses.length > 0 
      ? Math.abs(losses.reduce((sum, t) => sum + t.pnl, 0) / losses.length)
      : 0;
    
    const totalWins = wins.reduce((sum, t) => sum + t.pnl, 0);
    const totalLosses = Math.abs(losses.reduce((sum, t) => sum + t.pnl, 0));
    this.state.portfolio.profitFactor = totalLosses > 0 ? totalWins / totalLosses : totalWins > 0 ? Infinity : 0;
    
    const todayStart = new Date();
    todayStart.setHours(0, 0, 0, 0);
    const todayTrades = closed.filter(t => t.closeTime && t.closeTime >= todayStart.getTime());
    this.state.portfolio.totalPnlToday = todayTrades.reduce((sum, t) => sum + t.pnl, 0);
  }
}

export const storage = new MemStorage();
