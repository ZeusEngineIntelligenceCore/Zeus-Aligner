import type { Express } from "express";
import { createServer, type Server } from "http";
import { WebSocketServer, WebSocket } from "ws";
import { storage } from "./storage";
import { KrakenAPI } from "./kraken";
import { MarketScanner } from "./scanner";
import { TradingEngine } from "./trader";
import { telegram } from "./telegram";
import { BotConfigSchema, TradeModeSchema } from "@shared/schema";

const KRAKEN_API_KEY = process.env.KRAKEN_API_KEY || "";
const KRAKEN_API_SECRET = process.env.KRAKEN_API_SECRET || "";
const SESSION_SECRET = process.env.SESSION_SECRET || process.env.VITE_SESSION_TOKEN || "";

let kraken: KrakenAPI | null = null;
let scanner: MarketScanner | null = null;
let trader: TradingEngine | null = null;
let wsClients: Set<WebSocket> = new Set();

function broadcastState(state: any) {
  const message = JSON.stringify({ type: "state", payload: state });
  wsClients.forEach((client) => {
    if (client.readyState === WebSocket.OPEN) {
      client.send(message);
    }
  });
}

async function initializeKraken(): Promise<boolean> {
  if (!KRAKEN_API_KEY || !KRAKEN_API_SECRET) {
    console.log("Kraken API credentials not configured");
    await storage.setSystemHealth({ krakenConnected: false });
    return false;
  }

  kraken = new KrakenAPI(KRAKEN_API_KEY, KRAKEN_API_SECRET);
  const connected = await kraken.testConnection();

  if (connected) {
    console.log("Connected to Kraken API");
    scanner = new MarketScanner(kraken);
    trader = new TradingEngine(kraken);
    
    const balances = await kraken.getBalance();
    await storage.setBalances(balances);
    await storage.setSystemHealth({ 
      krakenConnected: true, 
      lastHeartbeat: Date.now() 
    });

    return true;
  } else {
    console.log("Failed to connect to Kraken API");
    await storage.setSystemHealth({ krakenConnected: false });
    return false;
  }
}

function requireAuth(req: any, res: any, next: any) {
  if (!SESSION_SECRET) {
    return next();
  }
  
  const authHeader = req.headers.authorization;
  if (authHeader === `Bearer ${SESSION_SECRET}`) {
    return next();
  }
  
  const sessionToken = req.headers["x-session-token"];
  if (sessionToken === SESSION_SECRET) {
    return next();
  }
  
  if (process.env.VITE_SESSION_TOKEN && sessionToken === process.env.VITE_SESSION_TOKEN) {
    return next();
  }
  
  return res.status(401).json({ error: "Unauthorized" });
}

export async function registerRoutes(
  httpServer: Server,
  app: Express
): Promise<Server> {
  const wss = new WebSocketServer({ server: httpServer, path: "/ws" });

  wss.on("connection", async (ws) => {
    wsClients.add(ws);
    console.log("WebSocket client connected");

    const state = await storage.getBotState();
    ws.send(JSON.stringify({ type: "state", payload: state }));

    ws.on("close", () => {
      wsClients.delete(ws);
      console.log("WebSocket client disconnected");
    });
  });

  initializeKraken().then(async (connected) => {
    if (connected) {
      const state = await storage.getBotState();
      if (state.config.enabled) {
        console.log("Auto-starting bot on load...");
        if (scanner) {
          await scanner.start();
        }
        if (trader) {
          await trader.start();
        }
        await storage.setRunning(true);
        console.log("Bot auto-started successfully");
        telegram.notifyBotStarted();
      }
      
      setInterval(async () => {
        const state = await storage.getBotState();
        broadcastState(state);
        
        if (kraken) {
          const balances = await kraken.getBalance();
          await storage.setBalances(balances);
          await storage.setSystemHealth({ lastHeartbeat: Date.now() });
        }
        
        if (trader && state.isRunning && state.config.enabled) {
          await trader.autoTrade();
        }
      }, 5000);
    }
  });

  app.get("/api/bot/state", async (req, res) => {
    try {
      const state = await storage.getBotState();
      res.json(state);
    } catch (error) {
      res.status(500).json({ error: "Failed to get bot state" });
    }
  });

  app.post("/api/bot/toggle", requireAuth, async (req, res) => {
    try {
      const state = await storage.getBotState();
      const newRunning = !state.isRunning;

      if (newRunning) {
        if (scanner) {
          await scanner.start();
        }
        if (trader) {
          await trader.start();
        }
        telegram.notifyBotStarted();
      } else {
        if (scanner) {
          scanner.stop();
        }
        if (trader) {
          trader.stop();
        }
        telegram.notifyBotStopped();
      }

      await storage.setRunning(newRunning);
      const updatedState = await storage.getBotState();
      broadcastState(updatedState);
      res.json({ success: true, isRunning: newRunning });
    } catch (error) {
      res.status(500).json({ error: "Failed to toggle bot" });
    }
  });

  app.post("/api/bot/config", requireAuth, async (req, res) => {
    try {
      const parsed = BotConfigSchema.safeParse(req.body);
      if (!parsed.success) {
        return res.status(400).json({ error: parsed.error.message });
      }

      await storage.updateConfig(parsed.data);
      const state = await storage.getBotState();
      broadcastState(state);
      res.json({ success: true });
    } catch (error) {
      res.status(500).json({ error: "Failed to update config" });
    }
  });

  app.post("/api/bot/mode", requireAuth, async (req, res) => {
    try {
      const { mode } = req.body;
      const parsed = TradeModeSchema.safeParse(mode);
      if (!parsed.success) {
        return res.status(400).json({ error: "Invalid mode" });
      }

      const state = await storage.getBotState();
      await storage.updateConfig({ ...state.config, mode: parsed.data });
      const updatedState = await storage.getBotState();
      broadcastState(updatedState);
      res.json({ success: true, mode: parsed.data });
    } catch (error) {
      res.status(500).json({ error: "Failed to change mode" });
    }
  });

  app.post("/api/bot/scan", requireAuth, async (req, res) => {
    try {
      if (scanner) {
        const candidates = await scanner.runScan();
        const state = await storage.getBotState();
        broadcastState(state);
        res.json({ success: true, count: candidates.length });
      } else {
        res.status(400).json({ error: "Scanner not initialized" });
      }
    } catch (error) {
      res.status(500).json({ error: "Scan failed" });
    }
  });

  app.post("/api/trades/manual", requireAuth, async (req, res) => {
    try {
      const { pair } = req.body;
      if (!pair) {
        return res.status(400).json({ error: "Pair required" });
      }

      const state = await storage.getBotState();
      const candidate = state.candidates.find(c => c.pair === pair);
      if (!candidate) {
        return res.status(404).json({ error: "Candidate not found" });
      }

      if (trader) {
        const result = await trader.openTrade(candidate);
        if (result.trade) {
          const updatedState = await storage.getBotState();
          broadcastState(updatedState);
          res.json({ success: true, trade: result.trade });
        } else {
          res.status(400).json({ error: result.error || "Failed to open trade" });
        }
      } else {
        res.status(400).json({ error: "Trader not initialized" });
      }
    } catch (error) {
      res.status(500).json({ error: "Failed to open trade: " + (error instanceof Error ? error.message : "Unknown error") });
    }
  });

  app.post("/api/trades/:tradeId/close", requireAuth, async (req, res) => {
    try {
      const { tradeId } = req.params;
      
      if (trader) {
        const success = await trader.closeTrade(tradeId, "manual");
        if (success) {
          const state = await storage.getBotState();
          broadcastState(state);
          res.json({ success: true });
        } else {
          res.status(400).json({ error: "Failed to close trade" });
        }
      } else {
        res.status(400).json({ error: "Trader not initialized" });
      }
    } catch (error) {
      res.status(500).json({ error: "Failed to close trade" });
    }
  });

  return httpServer;
}
