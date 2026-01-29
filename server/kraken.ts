import crypto from "crypto";
import type { AccountBalance, Candle, Indicators } from "@shared/schema";

const KRAKEN_API_URL = "https://api.kraken.com";
const USER_AGENT = "ZeusBot/1.0";

interface KrakenResponse<T = any> {
  error: string[];
  result?: T;
}

class RateLimiter {
  private tokens: number;
  private maxTokens: number;
  private refillRate: number;
  private lastRefill: number;
  private queue: Array<{ resolve: () => void; cost: number }> = [];
  private processing = false;

  constructor(maxTokens: number = 15, refillRate: number = 0.33) {
    this.maxTokens = maxTokens;
    this.tokens = maxTokens;
    this.refillRate = refillRate;
    this.lastRefill = Date.now();
  }

  private refill(): void {
    const now = Date.now();
    const elapsed = (now - this.lastRefill) / 1000;
    this.tokens = Math.min(this.maxTokens, this.tokens + elapsed * this.refillRate);
    this.lastRefill = now;
  }

  async acquire(cost: number = 1): Promise<void> {
    return new Promise((resolve) => {
      this.queue.push({ resolve, cost });
      this.processQueue();
    });
  }

  private async processQueue(): Promise<void> {
    if (this.processing) return;
    this.processing = true;

    while (this.queue.length > 0) {
      this.refill();
      const next = this.queue[0];

      if (this.tokens >= next.cost) {
        this.tokens -= next.cost;
        this.queue.shift();
        next.resolve();
      } else {
        const waitTime = Math.ceil((next.cost - this.tokens) / this.refillRate * 1000);
        await new Promise(r => setTimeout(r, Math.min(waitTime, 3000)));
      }
    }

    this.processing = false;
  }

  getAvailableTokens(): number {
    this.refill();
    return this.tokens;
  }
}

export class KrakenAPI {
  private apiKey: string;
  private apiSecret: string;
  private apiKeyValid: boolean = true;
  private lastKeyError: number = 0;
  private publicRateLimiter: RateLimiter;
  private privateRateLimiter: RateLimiter;
  private requestCount: number = 0;
  private lastRequestReset: number = Date.now();

  constructor(apiKey: string, apiSecret: string) {
    this.apiKey = apiKey;
    this.apiSecret = apiSecret;
    this.publicRateLimiter = new RateLimiter(15, 0.33);
    this.privateRateLimiter = new RateLimiter(20, 0.5);
  }

  getRequestStats(): { requestCount: number; publicTokens: number; privateTokens: number } {
    return {
      requestCount: this.requestCount,
      publicTokens: Math.floor(this.publicRateLimiter.getAvailableTokens()),
      privateTokens: Math.floor(this.privateRateLimiter.getAvailableTokens()),
    };
  }
  
  isApiKeyValid(): boolean {
    return this.apiKeyValid;
  }

  private sign(path: string, data: Record<string, any>): string {
    const nonce = Date.now().toString();
    data.nonce = nonce;
    const postData = new URLSearchParams(data).toString();
    const message = nonce + postData;
    const sha256 = crypto.createHash("sha256").update(message).digest();
    const secret = Buffer.from(this.apiSecret, "base64");
    const hmac = crypto.createHmac("sha512", secret);
    hmac.update(path);
    hmac.update(sha256);
    return hmac.digest("base64");
  }

  async publicGet<T>(endpoint: string, params?: Record<string, any>, cost: number = 1): Promise<T | null> {
    await this.publicRateLimiter.acquire(cost);
    this.requestCount++;
    
    try {
      const url = new URL(`/0/public/${endpoint}`, KRAKEN_API_URL);
      if (params) {
        Object.entries(params).forEach(([k, v]) => url.searchParams.append(k, String(v)));
      }
      const response = await fetch(url.toString(), {
        headers: { "User-Agent": USER_AGENT },
      });
      const data: KrakenResponse<T> = await response.json();
      if (data.error && data.error.length > 0) {
        if (data.error.some(e => e.includes("Rate limit"))) {
          console.warn("Kraken rate limit hit, backing off...");
          await new Promise(r => setTimeout(r, 5000));
        }
        console.error("Kraken API error:", data.error);
        return null;
      }
      return data.result || null;
    } catch (error) {
      console.error("Kraken public request failed:", error);
      return null;
    }
  }

  async privatePost<T>(endpoint: string, data: Record<string, any> = {}, cost: number = 1): Promise<T | null> {
    await this.privateRateLimiter.acquire(cost);
    this.requestCount++;
    
    try {
      const path = `/0/private/${endpoint}`;
      const signature = this.sign(path, data);
      const response = await fetch(`${KRAKEN_API_URL}${path}`, {
        method: "POST",
        headers: {
          "User-Agent": USER_AGENT,
          "API-Key": this.apiKey,
          "API-Sign": signature,
          "Content-Type": "application/x-www-form-urlencoded",
        },
        body: new URLSearchParams(data).toString(),
      });
      const result: KrakenResponse<T> = await response.json();
      if (result.error && result.error.length > 0) {
        if (result.error.some(e => e.includes("Rate limit"))) {
          console.warn("Kraken private rate limit hit, backing off...");
          await new Promise(r => setTimeout(r, 5000));
        }
        const isKeyError = result.error.some(e => e.includes("Invalid key") || e.includes("EAPI:Invalid"));
        if (isKeyError) {
          this.apiKeyValid = false;
          const now = Date.now();
          if (now - this.lastKeyError > 60000) {
            console.warn("Kraken API key is invalid - private API calls disabled. Check your API credentials.");
            this.lastKeyError = now;
          }
        } else {
          console.error("Kraken private API error:", result.error);
        }
        return null;
      }
      return result.result || null;
    } catch (error) {
      console.error("Kraken private request failed:", error);
      return null;
    }
  }

  async testConnection(): Promise<boolean> {
    const time = await this.publicGet<{ unixtime: number }>("Time");
    return time !== null;
  }

  async getBalance(): Promise<AccountBalance[]> {
    if (!this.apiKeyValid) return [];
    
    const result = await this.privatePost<Record<string, string>>("Balance");
    if (!result) return [];
    
    return Object.entries(result).map(([currency, amount]) => ({
      currency: this.normalizeAsset(currency),
      total: parseFloat(amount),
      available: parseFloat(amount),
      locked: 0,
    }));
  }

  async getAssetPairs(): Promise<Map<string, { base: string; quote: string; wsname: string; lotDecimals: number; pairDecimals: number; orderMin: number }>> {
    const result = await this.publicGet<Record<string, any>>("AssetPairs");
    const pairs = new Map();
    
    if (result) {
      for (const [key, info] of Object.entries(result)) {
        if (key.endsWith(".d")) continue;
        const wsname = info.wsname || "";
        const quote = wsname.split("/")[1] || "";
        if (quote !== "USD") continue;
        
        const base = this.normalizeAsset(info.base || wsname.split("/")[0] || "");
        if (this.isStablecoin(base)) continue;
        
        pairs.set(key, {
          base,
          quote: "USD",
          wsname,
          lotDecimals: info.lot_decimals || 8,
          pairDecimals: info.pair_decimals || 5,
          orderMin: parseFloat(info.ordermin || "0.0001"),
        });
      }
    }
    
    return pairs;
  }

  async getTicker(pairs: string[]): Promise<Map<string, { price: number; bid: number; ask: number; volume: number; change: number }>> {
    const result = await this.publicGet<Record<string, any>>("Ticker", { pair: pairs.join(",") });
    const tickers = new Map();
    
    if (result) {
      for (const [key, data] of Object.entries(result)) {
        const close = parseFloat(data.c?.[0] || "0");
        const open = parseFloat(data.o || "0");
        tickers.set(key, {
          price: close,
          bid: parseFloat(data.b?.[0] || "0"),
          ask: parseFloat(data.a?.[0] || "0"),
          volume: parseFloat(data.v?.[1] || "0"),
          change: open > 0 ? ((close - open) / open) * 100 : 0,
        });
      }
    }
    
    return tickers;
  }

  async getOHLC(pair: string, interval: number = 15): Promise<Candle[]> {
    const result = await this.publicGet<Record<string, any>>("OHLC", { pair, interval }, 2);
    if (!result) return [];
    
    const key = Object.keys(result).find(k => k !== "last");
    if (!key) return [];
    
    return result[key].map((row: any[]) => ({
      time: row[0] * 1000,
      open: parseFloat(row[1]),
      high: parseFloat(row[2]),
      low: parseFloat(row[3]),
      close: parseFloat(row[4]),
      volume: parseFloat(row[6]),
    }));
  }

  async getMultiTimeframeOHLC(pair: string): Promise<{
    m1: Candle[];
    m5: Candle[];
    m15: Candle[];
    h1: Candle[];
    h4: Candle[];
    d1: Candle[];
  }> {
    const [m1, m5, m15, h1, h4, d1] = await Promise.all([
      this.getOHLC(pair, 1),
      this.getOHLC(pair, 5),
      this.getOHLC(pair, 15),
      this.getOHLC(pair, 60),
      this.getOHLC(pair, 240),
      this.getOHLC(pair, 1440),
    ]);

    return { m1, m5, m15, h1, h4, d1 };
  }

  async placeOrder(params: {
    pair: string;
    type: "buy" | "sell";
    ordertype: "market" | "limit" | "stop-loss";
    volume: string;
    price?: string;
    validate?: boolean;
  }): Promise<{ txid: string[] } | null> {
    const data: Record<string, string> = {
      pair: params.pair,
      type: params.type,
      ordertype: params.ordertype,
      volume: params.volume,
    };
    if (params.price) data.price = params.price;
    if (params.validate) data.validate = "true";
    
    return this.privatePost<{ txid: string[] }>("AddOrder", data);
  }

  async cancelOrder(txid: string): Promise<boolean> {
    const result = await this.privatePost<{ count: number }>("CancelOrder", { txid });
    return result !== null && result.count > 0;
  }

  private normalizeAsset(asset: string): string {
    let norm = asset.toUpperCase();
    if (norm.startsWith("X") || norm.startsWith("Z")) {
      norm = norm.substring(1);
    }
    const aliases: Record<string, string> = { XBT: "BTC", XDG: "DOGE" };
    return aliases[norm] || norm;
  }

  private isStablecoin(asset: string): boolean {
    const stablecoins = new Set([
      "USD", "USDT", "USDC", "DAI", "TUSD", "GUSD", "BUSD", "PYUSD",
      "LUSD", "EURS", "EURQ", "EURP", "USDR", "USDS", "USDD", "USDP", "UST"
    ]);
    return stablecoins.has(asset.toUpperCase());
  }
}
