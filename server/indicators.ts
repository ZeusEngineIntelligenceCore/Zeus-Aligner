import type { Candle, Indicators } from "@shared/schema";

export function calculateIndicators(candles: Candle[]): Indicators {
  if (candles.length < 26) {
    return {
      rsi: null,
      macdLine: null,
      macdSignal: null,
      macdHist: null,
      ema9: null,
      ema20: null,
      ema50: null,
      bbUpper: null,
      bbMiddle: null,
      bbLower: null,
      bbWidth: null,
      atr: null,
      volumeRatio: null,
    };
  }

  const closes = candles.map(c => c.close);
  const highs = candles.map(c => c.high);
  const lows = candles.map(c => c.low);
  const volumes = candles.map(c => c.volume);

  return {
    rsi: calculateRSI(closes, 14),
    ...calculateMACD(closes),
    ema9: calculateEMA(closes, 9),
    ema20: calculateEMA(closes, 20),
    ema50: calculateEMA(closes, 50),
    ...calculateBollingerBands(closes, 20, 2),
    atr: calculateATR(highs, lows, closes, 14),
    volumeRatio: calculateVolumeRatio(volumes),
  };
}

function calculateRSI(closes: number[], period: number = 14): number | null {
  if (closes.length < period + 1) return null;

  let gains = 0;
  let losses = 0;

  for (let i = 1; i <= period; i++) {
    const change = closes[closes.length - i] - closes[closes.length - i - 1];
    if (change > 0) gains += change;
    else losses -= change;
  }

  const avgGain = gains / period;
  const avgLoss = losses / period;

  if (avgLoss === 0) return 100;
  const rs = avgGain / avgLoss;
  return 100 - (100 / (1 + rs));
}

function calculateEMA(values: number[], period: number): number | null {
  if (values.length < period) return null;

  const k = 2 / (period + 1);
  let ema = values.slice(0, period).reduce((a, b) => a + b, 0) / period;

  for (let i = period; i < values.length; i++) {
    ema = values[i] * k + ema * (1 - k);
  }

  return ema;
}

function calculateMACD(closes: number[]): { macdLine: number | null; macdSignal: number | null; macdHist: number | null } {
  const ema12 = calculateEMASeries(closes, 12);
  const ema26 = calculateEMASeries(closes, 26);

  if (!ema12.length || !ema26.length) {
    return { macdLine: null, macdSignal: null, macdHist: null };
  }

  const macdLine: number[] = [];
  for (let i = 0; i < Math.min(ema12.length, ema26.length); i++) {
    macdLine.push(ema12[ema12.length - 1 - i] - ema26[ema26.length - 1 - i]);
  }
  macdLine.reverse();

  const signalLine = calculateEMASeries(macdLine, 9);

  if (macdLine.length === 0 || signalLine.length === 0) {
    return { macdLine: null, macdSignal: null, macdHist: null };
  }

  const lastMACD = macdLine[macdLine.length - 1];
  const lastSignal = signalLine[signalLine.length - 1];

  return {
    macdLine: lastMACD,
    macdSignal: lastSignal,
    macdHist: lastMACD - lastSignal,
  };
}

function calculateEMASeries(values: number[], period: number): number[] {
  if (values.length < period) return [];

  const k = 2 / (period + 1);
  const ema: number[] = [];
  let currentEMA = values.slice(0, period).reduce((a, b) => a + b, 0) / period;
  ema.push(currentEMA);

  for (let i = period; i < values.length; i++) {
    currentEMA = values[i] * k + currentEMA * (1 - k);
    ema.push(currentEMA);
  }

  return ema;
}

function calculateBollingerBands(closes: number[], period: number = 20, stdDev: number = 2): {
  bbUpper: number | null;
  bbMiddle: number | null;
  bbLower: number | null;
  bbWidth: number | null;
} {
  if (closes.length < period) {
    return { bbUpper: null, bbMiddle: null, bbLower: null, bbWidth: null };
  }

  const recentCloses = closes.slice(-period);
  const sma = recentCloses.reduce((a, b) => a + b, 0) / period;
  const variance = recentCloses.reduce((sum, val) => sum + Math.pow(val - sma, 2), 0) / period;
  const std = Math.sqrt(variance);

  const upper = sma + stdDev * std;
  const lower = sma - stdDev * std;
  const width = sma > 0 ? (upper - lower) / sma : 0;

  return {
    bbUpper: upper,
    bbMiddle: sma,
    bbLower: lower,
    bbWidth: width,
  };
}

function calculateATR(highs: number[], lows: number[], closes: number[], period: number = 14): number | null {
  if (highs.length < period + 1) return null;

  const trueRanges: number[] = [];
  for (let i = 1; i < highs.length; i++) {
    const tr = Math.max(
      highs[i] - lows[i],
      Math.abs(highs[i] - closes[i - 1]),
      Math.abs(lows[i] - closes[i - 1])
    );
    trueRanges.push(tr);
  }

  if (trueRanges.length < period) return null;
  return trueRanges.slice(-period).reduce((a, b) => a + b, 0) / period;
}

function calculateVolumeRatio(volumes: number[]): number | null {
  if (volumes.length < 20) return null;

  const avgVolume = volumes.slice(-20).reduce((a, b) => a + b, 0) / 20;
  const currentVolume = volumes[volumes.length - 1];

  return avgVolume > 0 ? currentVolume / avgVolume : null;
}

export function calculateEMACompression(closes: number[]): number {
  if (closes.length < 30) return 1;

  const ema9 = calculateEMASeries(closes, 9);
  const ema20 = calculateEMASeries(closes, 20);

  if (ema9.length < 15 || ema20.length < 15) return 1;

  let totalDiff = 0;
  const count = 15;
  for (let i = 0; i < count; i++) {
    const e9 = ema9[ema9.length - 1 - i];
    const e20 = ema20[ema20.length - 1 - i];
    const price = closes[closes.length - 1 - i];
    if (price > 0) {
      totalDiff += Math.abs(e9 - e20) / price;
    }
  }

  return totalDiff / count;
}

export function calculateGoldcoinScore(candles: Candle[]): { score: number; details: Record<string, number> } {
  if (candles.length < 40) return { score: 0, details: {} };

  const closes = candles.map(c => c.close);
  const highs = candles.map(c => c.high);
  const lows = candles.map(c => c.low);
  const volumes = candles.map(c => c.volume);

  const rsi = calculateRSI(closes, 14) || 50;
  const compression = calculateEMACompression(closes);
  const { macdHist, macdLine, macdSignal } = calculateMACD(closes);

  const recentVolumes = volumes.slice(-30);
  const avgVol = recentVolumes.reduce((a, b) => a + b, 0) / recentVolumes.length;
  const volVariance = recentVolumes.reduce((sum, v) => sum + Math.pow(v - avgVol, 2), 0) / recentVolumes.length;
  const volCV = avgVol > 0 ? Math.sqrt(volVariance) / avgVol : 1;

  const rsiCoil = 1 - Math.abs(rsi - 50) / 50;
  const compScore = Math.max(0, Math.min(1, (0.20 - compression) / 0.20));
  const flatScore = Math.max(0, Math.min(1, (0.5 - volCV) / 0.5));

  let momentum = 0;
  if (macdHist !== null && macdLine !== null && macdSignal !== null) {
    if (macdHist > 0 && Math.abs(macdLine) < Math.abs(closes[closes.length - 1]) * 0.001) {
      momentum = Math.min(1, 0.5 + macdHist * 15);
    } else if (macdHist > 0) {
      momentum = Math.min(1, macdHist * 10);
    }
  }

  const recentRange = highs.slice(-20).map((h, i) => h - lows.slice(-20)[i]);
  const avgRange = recentRange.reduce((a, b) => a + b, 0) / recentRange.length;
  const currentRange = highs[highs.length - 1] - lows[lows.length - 1];
  const rangeContraction = avgRange > 0 ? Math.max(0, Math.min(1, (avgRange - currentRange) / avgRange)) : 0;

  const recentCloses = closes.slice(-10);
  const maxClose = Math.max(...recentCloses);
  const minClose = Math.min(...recentCloses);
  const priceRange = maxClose > 0 ? (maxClose - minClose) / maxClose : 0;
  const tightRange = Math.max(0, Math.min(1, (0.03 - priceRange) / 0.03));

  const score = 0.25 * rsiCoil + 0.25 * compScore + 0.15 * flatScore + 
                0.10 * momentum + 0.15 * rangeContraction + 0.10 * tightRange;

  return {
    score: Math.max(0, Math.min(1, score)),
    details: { rsiCoil, compScore, flatScore, momentum, rangeContraction, tightRange },
  };
}

export function calculateSurgeScore(candles: Candle[], direction: "bullish" | "bearish" = "bullish"): { score: number; details: Record<string, number> } {
  if (candles.length < 40) return { score: 0, details: {} };

  const closes = candles.map(c => c.close);
  const highs = candles.map(c => c.high);
  const lows = candles.map(c => c.low);
  const volumes = candles.map(c => c.volume);

  const recentHighs = highs.slice(-24);
  const recentLows = lows.slice(-24);
  const recentHigh = Math.max(...recentHighs);
  const recentLow = Math.min(...recentLows);
  const currentClose = closes[closes.length - 1];
  const prevClose = closes[closes.length - 2];

  let breakout = 0;
  if (direction === "bullish") {
    if (currentClose > recentHigh * 0.998) breakout = 1;
    else if (currentClose > prevClose && currentClose > recentHigh * 0.99) breakout = 0.7;
  } else {
    if (currentClose < recentLow * 1.002) breakout = 1;
    else if (currentClose < prevClose && currentClose < recentLow * 1.01) breakout = 0.7;
  }

  const recentVols = volumes.slice(-24);
  const sortedVols = [...recentVols].sort((a, b) => a - b);
  const medianVol = sortedVols[Math.floor(sortedVols.length / 2)];
  const currentVol = volumes[volumes.length - 1];
  const vSpike = medianVol > 0 ? Math.min(1, (currentVol / medianVol - 1) / 1.5) : 0;

  const { macdHist } = calculateMACD(closes);
  const macdHistSeries = calculateMACDHistSeries(closes);
  let macdMomentum = 0;
  if (macdHistSeries.length >= 3) {
    const h1 = macdHistSeries[macdHistSeries.length - 1];
    const h2 = macdHistSeries[macdHistSeries.length - 2];
    const h3 = macdHistSeries[macdHistSeries.length - 3];
    if (direction === "bullish") {
      if (h1 > h2 && h2 > h3 && h1 > 0) macdMomentum = 1;
      else if (h1 > h2 && h1 > 0) macdMomentum = 0.6;
    } else {
      if (h1 < h2 && h2 < h3 && h1 < 0) macdMomentum = 1;
      else if (h1 < h2 && h1 < 0) macdMomentum = 0.6;
    }
  }

  const compression = calculateEMACompression(closes);
  const squeeze = Math.max(0, Math.min(1, (0.15 - compression) / 0.15));

  const rsi = calculateRSI(closes, 14) || 50;
  let rsiConfirm = 0;
  if (direction === "bullish" && rsi > 50 && rsi < 75) rsiConfirm = (rsi - 50) / 25;
  else if (direction === "bearish" && rsi < 50 && rsi > 25) rsiConfirm = (50 - rsi) / 25;

  const score = 0.35 * breakout + 0.25 * vSpike + 0.20 * macdMomentum + 0.10 * squeeze + 0.10 * rsiConfirm;

  return {
    score: Math.max(0, Math.min(1, score)),
    details: { breakout, vSpike, macdMomentum, squeeze, rsiConfirm },
  };
}

function calculateMACDHistSeries(closes: number[]): number[] {
  const ema12 = calculateEMASeries(closes, 12);
  const ema26 = calculateEMASeries(closes, 26);

  if (ema12.length === 0 || ema26.length === 0) return [];

  const minLen = Math.min(ema12.length, ema26.length);
  const macdLine: number[] = [];
  for (let i = 0; i < minLen; i++) {
    macdLine.push(ema12[ema12.length - minLen + i] - ema26[ema26.length - minLen + i]);
  }

  const signalLine = calculateEMASeries(macdLine, 9);
  const histSeries: number[] = [];

  for (let i = 0; i < Math.min(macdLine.length, signalLine.length); i++) {
    histSeries.push(macdLine[macdLine.length - Math.min(macdLine.length, signalLine.length) + i] - signalLine[i]);
  }

  return histSeries;
}

export function calculatePrebreakoutScore(candles: Candle[], direction: "bullish" | "bearish" = "bullish"): number {
  const { score: gcScore } = calculateGoldcoinScore(candles);
  const { score: surgeScore } = calculateSurgeScore(candles, direction);
  return (gcScore * 0.6 + surgeScore * 0.4);
}

export function calculateBearishScore(candles: Candle[]): { score: number; details: Record<string, number> } {
  if (candles.length < 40) return { score: 0, details: {} };

  const closes = candles.map(c => c.close);
  const highs = candles.map(c => c.high);
  const lows = candles.map(c => c.low);
  const volumes = candles.map(c => c.volume);

  const rsi = calculateRSI(closes, 14) || 50;
  const { macdHist, macdLine } = calculateMACD(closes);

  const overbought = rsi > 70 ? Math.min(1, (rsi - 70) / 15) : 0;

  const ema9 = calculateEMA(closes, 9);
  const ema20 = calculateEMA(closes, 20);
  const ema50 = calculateEMA(closes, 50);
  let emaBearish = 0;
  if (ema9 !== null && ema20 !== null && ema50 !== null) {
    if (ema9 < ema20 && ema20 < ema50) emaBearish = 1;
    else if (ema9 < ema20) emaBearish = 0.5;
  }

  let macdBearish = 0;
  if (macdHist !== null && macdLine !== null) {
    if (macdHist < 0 && macdLine < 0) macdBearish = 1;
    else if (macdHist < 0) macdBearish = 0.6;
  }

  const { score: bearishSurge } = calculateSurgeScore(candles, "bearish");

  const currentVol = volumes[volumes.length - 1];
  const avgVol = volumes.slice(-20).reduce((a, b) => a + b, 0) / 20;
  const volSpike = avgVol > 0 ? Math.min(1, (currentVol / avgVol - 1) / 1.5) : 0;

  const score = 0.25 * overbought + 0.20 * emaBearish + 0.20 * macdBearish + 0.25 * bearishSurge + 0.10 * volSpike;

  return {
    score: Math.max(0, Math.min(1, score)),
    details: { overbought, emaBearish, macdBearish, bearishSurge, volSpike },
  };
}

export function calculateLadderTargets(entryPrice: number, atr: number | null, side: "BUY" | "SELL" = "BUY", multipliers: number[] = [1.0, 1.5, 2.0, 2.5, 3.0]): number[] {
  if (atr === null || atr <= 0) {
    const defaultMult = side === "BUY" ? [1.02, 1.04, 1.06, 1.08, 1.10] : [0.98, 0.96, 0.94, 0.92, 0.90];
    return defaultMult.map(m => entryPrice * m);
  }
  if (side === "BUY") {
    return multipliers.map(m => entryPrice + atr * m);
  } else {
    return multipliers.map(m => entryPrice - atr * m);
  }
}

export function calculateStopLoss(entryPrice: number, atr: number | null, multiplier: number = 2, side: "BUY" | "SELL" = "BUY"): number {
  if (atr === null || atr <= 0) {
    return side === "BUY" ? entryPrice * 0.95 : entryPrice * 1.05;
  }
  return side === "BUY" ? entryPrice - atr * multiplier : entryPrice + atr * multiplier;
}

export type SignalTypeValue = "PREBREAKOUT" | "BREAKOUT" | "BREAKDOWN" | "SCALP" | "DAYTRADE" | "SWING" | null;

export interface SignalResult {
  type: SignalTypeValue;
  side: "BUY" | "SELL";
  confidence: number;
  reason: string;
}

export function detectSignalType(candles: Candle[], indicators: Indicators): SignalResult {
  const bullishPrebreakout = calculatePrebreakoutScore(candles, "bullish");
  const { score: bullishSurge } = calculateSurgeScore(candles, "bullish");
  const { score: bearishScore } = calculateBearishScore(candles);
  const { score: bearishSurge } = calculateSurgeScore(candles, "bearish");

  if (bearishScore >= 0.75 && bearishSurge >= 0.6) {
    return { type: "BREAKDOWN", side: "SELL", confidence: bearishScore, reason: "Strong bearish breakdown" };
  }

  if (bearishScore >= 0.7 && bullishPrebreakout < 0.5) {
    return { type: "SCALP", side: "SELL", confidence: bearishScore, reason: "Bearish reversal scalp" };
  }

  if (bullishPrebreakout >= 0.7 && bullishSurge < 0.5) {
    return { type: "PREBREAKOUT", side: "BUY", confidence: bullishPrebreakout, reason: "Pre-breakout coil" };
  }

  if (bullishSurge >= 0.7) {
    return { type: "BREAKOUT", side: "BUY", confidence: bullishSurge, reason: "Bullish breakout" };
  }

  if (indicators.rsi !== null && indicators.macdHist !== null) {
    if (indicators.rsi < 30 && indicators.macdHist > 0) {
      return { type: "SCALP", side: "BUY", confidence: 0.7, reason: "Oversold bounce" };
    }
    if (indicators.rsi > 70 && indicators.macdHist < 0) {
      return { type: "SCALP", side: "SELL", confidence: 0.7, reason: "Overbought reversal" };
    }
  }

  if (indicators.ema9 !== null && indicators.ema20 !== null && indicators.ema50 !== null) {
    if (indicators.ema9 > indicators.ema20 && indicators.ema20 > indicators.ema50) {
      return { type: "DAYTRADE", side: "BUY", confidence: 0.65, reason: "EMA bullish alignment" };
    }
    if (indicators.ema9 < indicators.ema20 && indicators.ema20 < indicators.ema50) {
      return { type: "DAYTRADE", side: "SELL", confidence: 0.65, reason: "EMA bearish alignment" };
    }
  }

  return { type: null, side: "BUY", confidence: 0, reason: "" };
}

export interface MultiTimeframeData {
  m1: Candle[];
  m5: Candle[];
  m15: Candle[];
  h1: Candle[];
  h4: Candle[];
  d1: Candle[];
}

export function calculateMultiTimeframeScore(mtf: MultiTimeframeData): number {
  let score = 0;
  let factors = 0;

  const timeframes: { candles: Candle[]; weight: number }[] = [
    { candles: mtf.m5, weight: 0.10 },
    { candles: mtf.m15, weight: 0.15 },
    { candles: mtf.h1, weight: 0.25 },
    { candles: mtf.h4, weight: 0.25 },
    { candles: mtf.d1, weight: 0.25 },
  ];

  for (const { candles, weight } of timeframes) {
    if (candles.length < 26) continue;

    const closes = candles.map(c => c.close);
    const indicators = calculateIndicators(candles);

    let tfScore = 0;
    let tfFactors = 0;

    if (indicators.rsi !== null) {
      if (indicators.rsi < 30) tfScore += 0.8;
      else if (indicators.rsi < 40) tfScore += 0.6;
      else if (indicators.rsi > 70) tfScore -= 0.5;
      else if (indicators.rsi >= 50 && indicators.rsi <= 65) tfScore += 0.4;
      tfFactors++;
    }

    if (indicators.macdHist !== null) {
      if (indicators.macdHist > 0) tfScore += 0.6;
      else if (indicators.macdHist < 0) tfScore -= 0.3;
      tfFactors++;
    }

    if (indicators.ema9 !== null && indicators.ema20 !== null && indicators.ema50 !== null) {
      if (indicators.ema9 > indicators.ema20 && indicators.ema20 > indicators.ema50) {
        tfScore += 0.8;
      } else if (indicators.ema9 < indicators.ema20 && indicators.ema20 < indicators.ema50) {
        tfScore -= 0.5;
      } else if (indicators.ema9 > indicators.ema20) {
        tfScore += 0.3;
      }
      tfFactors++;
    }

    if (indicators.volumeRatio !== null) {
      if (indicators.volumeRatio > 1.5) tfScore += 0.5;
      else if (indicators.volumeRatio > 1.0) tfScore += 0.2;
      tfFactors++;
    }

    if (indicators.bbWidth !== null && indicators.bbUpper !== null && indicators.bbLower !== null) {
      const lastClose = closes[closes.length - 1];
      const bbPosition = (lastClose - indicators.bbLower) / (indicators.bbUpper - indicators.bbLower);
      
      if (indicators.bbWidth < 0.04) {
        tfScore += 0.6;
      }
      if (bbPosition < 0.2) {
        tfScore += 0.4;
      } else if (bbPosition > 0.8) {
        tfScore -= 0.3;
      }
      tfFactors++;
    }

    if (tfFactors > 0) {
      const normalizedTfScore = Math.max(0, Math.min(1, (tfScore / tfFactors + 1) / 2));
      score += normalizedTfScore * weight;
      factors += weight;
    }
  }

  return factors > 0 ? score / factors : 0.5;
}

export function calculateAdvancedScore(candles: Candle[]): { score: number; signals: string[] } {
  if (candles.length < 100) return { score: 0, signals: [] };

  const signals: string[] = [];
  let score = 0;

  const closes = candles.map(c => c.close);
  const volumes = candles.map(c => c.volume);
  const highs = candles.map(c => c.high);
  const lows = candles.map(c => c.low);

  const rsi = calculateRSI(closes, 14) || 50;
  const { macdLine, macdSignal, macdHist } = calculateMACD(closes);

  const ema8 = calculateEMA(closes, 8);
  const ema21 = calculateEMA(closes, 21);
  const ema55 = calculateEMA(closes, 55);
  const ema200 = calculateEMA(closes, 200);

  if (ema8 && ema21 && ema55) {
    if (ema8 > ema21 && ema21 > ema55) {
      score += 0.15;
      signals.push("EMA_BULLISH_STACK");
    }
    if (ema8 < ema21 && ema21 < ema55) {
      score -= 0.10;
      signals.push("EMA_BEARISH_STACK");
    }
  }

  if (ema200 && closes[closes.length - 1] > ema200) {
    score += 0.10;
    signals.push("ABOVE_200EMA");
  }

  const recentVols = volumes.slice(-30);
  const avgVol = recentVols.reduce((a, b) => a + b, 0) / recentVols.length;
  const currentVol = volumes[volumes.length - 1];
  if (currentVol > avgVol * 2.0) {
    score += 0.12;
    signals.push("VOLUME_SPIKE");
  }

  const atr14 = calculateATR(highs, lows, closes, 14);
  const atr50 = calculateATR(highs.slice(-50), lows.slice(-50), closes.slice(-50), 14);
  if (atr14 && atr50 && atr14 < atr50 * 0.7) {
    score += 0.15;
    signals.push("VOLATILITY_CONTRACTION");
  }

  if (rsi >= 40 && rsi <= 60 && macdHist !== null && Math.abs(macdHist) < closes[closes.length - 1] * 0.001) {
    score += 0.20;
    signals.push("COIL_PATTERN");
  }

  const compression = calculateEMACompression(closes);
  if (compression < 0.008) {
    score += 0.18;
    signals.push("TIGHT_COMPRESSION");
  }

  const recentHighs = highs.slice(-20);
  const recentLows = lows.slice(-20);
  const resistance = Math.max(...recentHighs);
  const support = Math.min(...recentLows);
  const currentClose = closes[closes.length - 1];
  
  if (currentClose > resistance * 0.995) {
    score += 0.15;
    signals.push("NEAR_RESISTANCE_BREAKOUT");
  }
  if (currentClose < support * 1.005) {
    score += 0.10;
    signals.push("NEAR_SUPPORT_BOUNCE");
  }

  const recentCloses = closes.slice(-5);
  const momentum = recentCloses.every((c, i) => i === 0 || c >= recentCloses[i - 1]);
  if (momentum && macdHist !== null && macdHist > 0) {
    score += 0.10;
    signals.push("MOMENTUM_BUILDING");
  }

  return {
    score: Math.max(0, Math.min(1, score)),
    signals,
  };
}
