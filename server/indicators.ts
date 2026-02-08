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
  const volumes = candles.map(c => c.volume);

  const rsi = calculateRSI(closes, 14) || 50;
  const compression = calculateEMACompression(closes);
  const { macdHist } = calculateMACD(closes);

  const recentVolumes = volumes.slice(-30);
  const avgVol = recentVolumes.reduce((a, b) => a + b, 0) / recentVolumes.length;
  const volVariance = recentVolumes.reduce((sum, v) => sum + Math.pow(v - avgVol, 2), 0) / recentVolumes.length;
  const volCV = avgVol > 0 ? Math.sqrt(volVariance) / avgVol : 1;

  const rsiCoil = 1 - Math.abs(rsi - 50) / 50;
  const compScore = Math.max(0, Math.min(1, (0.25 - compression) / 0.25));
  const flatScore = Math.max(0, Math.min(1, (0.6 - volCV) / 0.6));

  let momentum = 0;
  if (macdHist !== null) {
    momentum = macdHist > 0 ? Math.min(1, macdHist * 10) : 0;
  }

  const score = 0.35 * rsiCoil + 0.35 * compScore + 0.20 * flatScore + 0.10 * momentum;

  return {
    score: Math.max(0, Math.min(1, score)),
    details: { rsiCoil, compScore, flatScore, momentum },
  };
}

export function calculateSurgeScore(candles: Candle[]): { score: number; details: Record<string, number> } {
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

  const breakout = currentClose > recentHigh * 0.998 ? 1 : 0;

  const recentVols = volumes.slice(-24);
  const sortedVols = [...recentVols].sort((a, b) => a - b);
  const medianVol = sortedVols[Math.floor(sortedVols.length / 2)];
  const currentVol = volumes[volumes.length - 1];
  const vSpike = medianVol > 0 ? Math.min(2, currentVol / medianVol) / 2 : 0;

  const { macdHist } = calculateMACD(closes);
  const macdHistSeries = calculateMACDHistSeries(closes);
  let macdUp = 0;
  if (macdHistSeries.length >= 3) {
    const h1 = macdHistSeries[macdHistSeries.length - 1];
    const h2 = macdHistSeries[macdHistSeries.length - 2];
    const h3 = macdHistSeries[macdHistSeries.length - 3];
    if (h1 > h2 && h2 > h3) macdUp = 1;
  }

  const compression = calculateEMACompression(closes);
  const squeeze = Math.max(0, 0.5 - compression);

  const score = 0.45 * breakout + 0.25 * vSpike + 0.20 * macdUp + 0.10 * squeeze;

  return {
    score: Math.max(0, Math.min(1, score)),
    details: { breakout, vSpike, macdUp, squeeze },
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

export function calculatePrebreakoutScore(candles: Candle[]): number {
  const { score: gcScore } = calculateGoldcoinScore(candles);
  const { score: surgeScore } = calculateSurgeScore(candles);
  return (gcScore * 0.6 + surgeScore * 0.4);
}

export function calculateLadderTargets(entryPrice: number, atr: number | null, multipliers: number[] = [1.08, 1.15, 1.25, 1.40, 1.60]): number[] {
  if (atr === null || atr <= 0) {
    return multipliers.map(m => entryPrice * m);
  }
  return multipliers.map((m, i) => entryPrice + atr * (1 + i * 0.5));
}

export function calculateStopLoss(entryPrice: number, atr: number | null, multiplier: number = 2): number {
  if (atr === null || atr <= 0) {
    return entryPrice * 0.95;
  }
  return entryPrice - atr * multiplier;
}

export function detectSignalType(candles: Candle[], indicators: Indicators): string | null {
  const prebreakoutScore = calculatePrebreakoutScore(candles);
  const { score: surgeScore } = calculateSurgeScore(candles);

  if (prebreakoutScore >= 0.7 && surgeScore < 0.5) return "PREBREAKOUT";
  if (surgeScore >= 0.7) return "BREAKOUT";
  if (indicators.rsi !== null && indicators.rsi < 35 && indicators.macdHist !== null && indicators.macdHist > 0) return "SCALP";
  if (indicators.ema9 !== null && indicators.ema20 !== null && indicators.ema9 > indicators.ema20) return "DAYTRADE";
  
  return null;
}
