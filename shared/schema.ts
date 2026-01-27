import { pgTable, text, varchar, real, integer, boolean, timestamp } from "drizzle-orm/pg-core";
import { createInsertSchema } from "drizzle-zod";
import { z } from "zod";

export const users = pgTable("users", {
  id: varchar("id").primaryKey(),
  username: text("username").notNull().unique(),
  password: text("password").notNull(),
});

export const insertUserSchema = createInsertSchema(users).pick({
  username: true,
  password: true,
});

export type InsertUser = z.infer<typeof insertUserSchema>;
export type User = typeof users.$inferSelect;

export const TradeModeSchema = z.enum(["PAPER", "LIVE"]);
export type TradeMode = z.infer<typeof TradeModeSchema>;

export const SignalTypeSchema = z.enum([
  "PREBREAKOUT",
  "BREAKOUT", 
  "BREAKDOWN",
  "SCALP",
  "DAYTRADE",
  "SWING"
]);
export type SignalType = z.infer<typeof SignalTypeSchema>;

export const OrderSideSchema = z.enum(["BUY", "SELL"]);
export type OrderSide = z.infer<typeof OrderSideSchema>;

export const TradeStatusSchema = z.enum([
  "PENDING",
  "OPEN",
  "PARTIAL",
  "CLOSED",
  "CANCELLED"
]);
export type TradeStatus = z.infer<typeof TradeStatusSchema>;

export const CandleSchema = z.object({
  time: z.number(),
  open: z.number(),
  high: z.number(),
  low: z.number(),
  close: z.number(),
  volume: z.number(),
});
export type Candle = z.infer<typeof CandleSchema>;

export const IndicatorsSchema = z.object({
  rsi: z.number().nullable(),
  macdLine: z.number().nullable(),
  macdSignal: z.number().nullable(),
  macdHist: z.number().nullable(),
  ema9: z.number().nullable(),
  ema20: z.number().nullable(),
  ema50: z.number().nullable(),
  bbUpper: z.number().nullable(),
  bbMiddle: z.number().nullable(),
  bbLower: z.number().nullable(),
  bbWidth: z.number().nullable(),
  atr: z.number().nullable(),
  volumeRatio: z.number().nullable(),
});
export type Indicators = z.infer<typeof IndicatorsSchema>;

export const CoinCandidateSchema = z.object({
  pair: z.string(),
  base: z.string(),
  quote: z.string(),
  price: z.number(),
  change24h: z.number(),
  volume24h: z.number(),
  volumeUsd: z.number(),
  bid: z.number(),
  ask: z.number(),
  spread: z.number(),
  indicators: IndicatorsSchema,
  goldcoinScore: z.number(),
  surgeScore: z.number(),
  prebreakoutScore: z.number(),
  signalType: SignalTypeSchema.nullable(),
  signalSide: OrderSideSchema.optional(),
  signalReason: z.string().optional(),
  scenarios: z.array(z.string()),
  ladderTargets: z.array(z.number()),
  stopLoss: z.number().nullable(),
  confidence: z.number(),
  lastUpdate: z.number(),
});
export type CoinCandidate = z.infer<typeof CoinCandidateSchema>;

export const TradeSchema = z.object({
  id: z.string(),
  pair: z.string(),
  base: z.string(),
  side: OrderSideSchema,
  signalType: SignalTypeSchema,
  entryPrice: z.number(),
  currentPrice: z.number(),
  quantity: z.number(),
  notional: z.number(),
  stopLoss: z.number(),
  targets: z.array(z.number()),
  targetsHit: z.array(z.boolean()),
  status: TradeStatusSchema,
  pnl: z.number(),
  pnlPercent: z.number(),
  openTime: z.number(),
  closeTime: z.number().nullable(),
  closeReason: z.string().nullable(),
});
export type Trade = z.infer<typeof TradeSchema>;

export const BotConfigSchema = z.object({
  mode: TradeModeSchema,
  enabled: z.boolean(),
  scanIntervalSec: z.number().min(10).max(300),
  usdPerTrade: z.number().min(10).max(10000),
  maxOpenTrades: z.number().min(1).max(20),
  maxDailyLoss: z.number().min(0),
  minConfidence: z.number().min(0).max(1),
  minVolume24hUsd: z.number().min(0),
  maxSpreadPercent: z.number().min(0).max(5),
  atrStopMultiplier: z.number().min(0.5).max(5),
  atrTargetMultiplier: z.number().min(0.5).max(10),
  enablePrebreakout: z.boolean(),
  enableBreakdown: z.boolean(),
  enableScalping: z.boolean(),
  enableDayTrade: z.boolean(),
  enableSwing: z.boolean(),
});
export type BotConfig = z.infer<typeof BotConfigSchema>;

export const AccountBalanceSchema = z.object({
  currency: z.string(),
  total: z.number(),
  available: z.number(),
  locked: z.number(),
});
export type AccountBalance = z.infer<typeof AccountBalanceSchema>;

export const PortfolioStatsSchema = z.object({
  totalBalanceUsd: z.number(),
  availableUsd: z.number(),
  lockedUsd: z.number(),
  totalPnlToday: z.number(),
  totalPnlPercent: z.number(),
  winRate: z.number(),
  tradesCount: z.number(),
  winsCount: z.number(),
  lossesCount: z.number(),
  avgWin: z.number(),
  avgLoss: z.number(),
  profitFactor: z.number(),
  maxDrawdown: z.number(),
});
export type PortfolioStats = z.infer<typeof PortfolioStatsSchema>;

export const BotStateSchema = z.object({
  config: BotConfigSchema,
  isRunning: z.boolean(),
  lastScanTime: z.number().nullable(),
  candidates: z.array(CoinCandidateSchema),
  activeTrades: z.array(TradeSchema),
  closedTrades: z.array(TradeSchema),
  portfolio: PortfolioStatsSchema,
  balances: z.array(AccountBalanceSchema),
  systemHealth: z.object({
    krakenConnected: z.boolean(),
    lastHeartbeat: z.number(),
    scannerActive: z.boolean(),
    errors: z.array(z.string()),
  }),
});
export type BotState = z.infer<typeof BotStateSchema>;

export const defaultBotConfig: BotConfig = {
  mode: "PAPER",
  enabled: false,
  scanIntervalSec: 30,
  usdPerTrade: 50,
  maxOpenTrades: 5,
  maxDailyLoss: 100,
  minConfidence: 0.65,
  minVolume24hUsd: 500000,
  maxSpreadPercent: 0.5,
  atrStopMultiplier: 2.0,
  atrTargetMultiplier: 2.5,
  enablePrebreakout: true,
  enableBreakdown: true,
  enableScalping: true,
  enableDayTrade: true,
  enableSwing: false,
};
