import { useState, useCallback } from "react";
import { useQuery, useMutation } from "@tanstack/react-query";
import { queryClient, apiRequest } from "@/lib/queryClient";
import { useWebSocket } from "@/hooks/use-websocket";
import { useTheme } from "@/components/theme-provider";
import { useToast } from "@/hooks/use-toast";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Skeleton } from "@/components/ui/skeleton";

import { StatsCard } from "@/components/dashboard/stats-card";
import { StatusIndicator } from "@/components/dashboard/status-indicator";
import { BotControls } from "@/components/dashboard/bot-controls";
import { CoinCandidateRow } from "@/components/dashboard/coin-candidate-row";
import { ActiveTradeCard } from "@/components/dashboard/active-trade-card";
import { TradeHistoryTable } from "@/components/dashboard/trade-history-table";
import { SettingsDialog } from "@/components/dashboard/settings-dialog";

import { formatCurrency, formatPercent, formatCompact } from "@/lib/formatters";
import type { BotState, BotConfig, CoinCandidate, Trade, TradeMode } from "@shared/schema";
import { defaultBotConfig } from "@shared/schema";

import {
  Sun,
  Moon,
  Wallet,
  TrendingUp,
  Activity,
  Target,
  DollarSign,
  BarChart3,
  Zap,
  RefreshCw,
  Shield,
  Coins,
  AlertTriangle,
  Clock,
  Gauge,
} from "lucide-react";

export default function Dashboard() {
  const { theme, toggleTheme } = useTheme();
  const { toast } = useToast();
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [localState, setLocalState] = useState<Partial<BotState>>({});

  const handleWsMessage = useCallback((data: any) => {
    if (data.type === "state") {
      setLocalState(data.payload);
    } else if (data.type === "trade_update") {
      toast({
        title: data.payload.title,
        description: data.payload.message,
      });
    } else if (data.type === "error") {
      toast({
        title: "Error",
        description: data.payload.message,
        variant: "destructive",
      });
    }
  }, [toast]);

  const { isConnected, send } = useWebSocket("/ws", handleWsMessage);

  const { data: botState, isLoading } = useQuery<BotState>({
    queryKey: ["/api/bot/state"],
    refetchInterval: isConnected ? false : 5000,
  });

  const state = {
    ...botState,
    ...localState,
    config: localState.config || botState?.config || defaultBotConfig,
    candidates: localState.candidates || botState?.candidates || [],
    activeTrades: localState.activeTrades || botState?.activeTrades || [],
    closedTrades: localState.closedTrades || botState?.closedTrades || [],
    portfolio: localState.portfolio || botState?.portfolio || {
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
    isRunning: localState.isRunning ?? botState?.isRunning ?? false,
    lastScanTime: localState.lastScanTime ?? botState?.lastScanTime ?? null,
    systemHealth: localState.systemHealth || botState?.systemHealth || {
      krakenConnected: false,
      lastHeartbeat: 0,
      scannerActive: false,
      errors: [],
    },
    balances: localState.balances || botState?.balances || [],
  };

  const toggleBotMutation = useMutation({
    mutationFn: async () => {
      return apiRequest("POST", "/api/bot/toggle");
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["/api/bot/state"] });
    },
    onError: (error: Error) => {
      toast({
        title: "Failed to toggle bot",
        description: error.message,
        variant: "destructive",
      });
    },
  });

  const updateConfigMutation = useMutation({
    mutationFn: async (config: BotConfig) => {
      return apiRequest("POST", "/api/bot/config", config);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["/api/bot/state"] });
      toast({ title: "Settings saved" });
    },
    onError: (error: Error) => {
      toast({
        title: "Failed to save settings",
        description: error.message,
        variant: "destructive",
      });
    },
  });

  const changeModeToMutation = useMutation({
    mutationFn: async (mode: TradeMode) => {
      return apiRequest("POST", "/api/bot/mode", { mode });
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["/api/bot/state"] });
    },
  });

  const closeTradesMutation = useMutation({
    mutationFn: async (tradeId: string) => {
      return apiRequest("POST", `/api/trades/${tradeId}/close`);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["/api/bot/state"] });
      toast({ title: "Trade closed" });
    },
  });

  const manualTradeMutation = useMutation({
    mutationFn: async (candidate: CoinCandidate) => {
      return apiRequest("POST", "/api/trades/manual", { pair: candidate.pair });
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["/api/bot/state"] });
      toast({ title: "Trade opened" });
    },
    onError: (error: Error) => {
      toast({
        title: "Failed to open trade",
        description: error.message,
        variant: "destructive",
      });
    },
  });

  const forceRefreshMutation = useMutation({
    mutationFn: async () => {
      return apiRequest("POST", "/api/bot/scan");
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["/api/bot/state"] });
      toast({ title: "Scan triggered" });
    },
  });

  if (isLoading) {
    return (
      <div className="min-h-screen bg-background p-4 space-y-4" data-testid="dashboard-loading">
        <div className="grid grid-cols-4 gap-4">
          {[1, 2, 3, 4].map((i) => (
            <Skeleton key={i} className="h-24 rounded-xl" />
          ))}
        </div>
        <div className="grid grid-cols-3 gap-4">
          <Skeleton className="col-span-2 h-96 rounded-xl" />
          <Skeleton className="h-96 rounded-xl" />
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-background" data-testid="dashboard">
      <header className="sticky top-0 z-50 border-b bg-background/80 backdrop-blur-md">
        <div className="flex items-center justify-between px-6 py-3 gap-4">
          <div className="flex items-center gap-3">
            <Zap className="h-6 w-6 text-primary" />
            <h1 className="text-xl font-bold tracking-tight">Zeus Trading Bot</h1>
            <StatusIndicator
              status={state.systemHealth.krakenConnected ? "online" : "offline"}
              label={state.systemHealth.krakenConnected ? "Kraken" : "Disconnected"}
            />
          </div>
          <div className="flex items-center gap-2">
            <Button
              size="icon"
              variant="ghost"
              onClick={() => forceRefreshMutation.mutate()}
              disabled={forceRefreshMutation.isPending}
              data-testid="refresh-button"
            >
              <RefreshCw className={`h-4 w-4 ${forceRefreshMutation.isPending ? 'animate-spin' : ''}`} />
            </Button>
            <Button
              size="icon"
              variant="ghost"
              onClick={toggleTheme}
              data-testid="theme-toggle"
            >
              {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </Button>
          </div>
        </div>
      </header>

      <main className="p-6 space-y-6 max-w-[1600px] mx-auto">
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
          <StatsCard
            title="Portfolio Value"
            value={formatCurrency(state.portfolio.totalBalanceUsd)}
            trend={state.portfolio.totalPnlPercent}
            icon={<Wallet className="h-5 w-5" />}
          />
          <StatsCard
            title="Today's P&L"
            value={formatCurrency(state.portfolio.totalPnlToday)}
            trend={state.portfolio.totalPnlPercent}
            icon={<DollarSign className="h-5 w-5" />}
          />
          <StatsCard
            title="Win Rate"
            value={formatPercent(state.portfolio.winRate * 100).replace("+", "")}
            subtitle={`${state.portfolio.winsCount}W / ${state.portfolio.lossesCount}L`}
            icon={<TrendingUp className="h-5 w-5" />}
          />
          <StatsCard
            title="Active Trades"
            value={state.activeTrades.length.toString()}
            subtitle={`of ${state.config.maxOpenTrades} max`}
            icon={<Activity className="h-5 w-5" />}
          />
        </div>

        <BotControls
          config={state.config}
          isRunning={state.isRunning}
          isConnected={state.systemHealth.krakenConnected}
          lastScanTime={state.lastScanTime}
          onToggleBot={() => toggleBotMutation.mutate()}
          onModeChange={(mode) => changeModeToMutation.mutate(mode)}
          onOpenSettings={() => setSettingsOpen(true)}
        />

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="lg:col-span-2 space-y-4">
            <Card className="overflow-visible" data-testid="scanner-candidates">
              <CardHeader className="p-4 pb-2 flex-row items-center justify-between gap-2">
                <CardTitle className="text-base font-bold flex items-center gap-2">
                  <Target className="h-4 w-4" />
                  Market Scanner
                  <span className="text-xs text-muted-foreground font-normal">
                    ({state.candidates.length} candidates)
                  </span>
                </CardTitle>
              </CardHeader>
              <CardContent className="p-4 pt-2">
                {state.candidates.length === 0 ? (
                  <div className="flex flex-col items-center justify-center py-12 text-muted-foreground">
                    <BarChart3 className="h-10 w-10 mb-3 opacity-50" />
                    <p className="text-sm">No candidates detected</p>
                    <p className="text-xs mt-1">Start the bot to scan for opportunities</p>
                  </div>
                ) : (
                  <ScrollArea className="h-[400px]">
                    <div className="space-y-1">
                      {state.candidates.map((candidate) => (
                        <CoinCandidateRow
                          key={candidate.pair}
                          candidate={candidate}
                          onTrade={(c) => manualTradeMutation.mutate(c)}
                          isTrading={manualTradeMutation.isPending}
                        />
                      ))}
                    </div>
                  </ScrollArea>
                )}
              </CardContent>
            </Card>

            <TradeHistoryTable trades={state.closedTrades.slice().reverse().slice(0, 20)} />
          </div>

          <div className="space-y-4">
            <Card className="overflow-visible" data-testid="active-trades">
              <CardHeader className="p-4 pb-2">
                <CardTitle className="text-base font-bold flex items-center gap-2">
                  <Activity className="h-4 w-4" />
                  Active Trades
                  <span className="text-xs text-muted-foreground font-normal">
                    ({state.activeTrades.length})
                  </span>
                </CardTitle>
              </CardHeader>
              <CardContent className="p-4 pt-2">
                {state.activeTrades.length === 0 ? (
                  <div className="flex flex-col items-center justify-center py-8 text-muted-foreground">
                    <Activity className="h-8 w-8 mb-2 opacity-50" />
                    <p className="text-sm">No active trades</p>
                  </div>
                ) : (
                  <ScrollArea className="h-[500px]">
                    <div className="space-y-3">
                      {state.activeTrades.map((trade) => (
                        <ActiveTradeCard
                          key={trade.id}
                          trade={trade}
                          onClose={(t) => closeTradesMutation.mutate(t.id)}
                        />
                      ))}
                    </div>
                  </ScrollArea>
                )}
              </CardContent>
            </Card>

            <Card className="overflow-visible" data-testid="quick-stats">
              <CardHeader className="p-4 pb-2">
                <CardTitle className="text-base font-bold flex items-center gap-2">
                  <BarChart3 className="h-4 w-4" />
                  Performance
                </CardTitle>
              </CardHeader>
              <CardContent className="p-4 pt-2 space-y-3">
                <div className="grid grid-cols-2 gap-3">
                  <div className="p-3 rounded-lg bg-muted/30">
                    <p className="text-xs text-muted-foreground">Avg Win</p>
                    <p className="font-mono text-sm font-medium text-[hsl(var(--profit))]">
                      {formatCurrency(state.portfolio.avgWin)}
                    </p>
                  </div>
                  <div className="p-3 rounded-lg bg-muted/30">
                    <p className="text-xs text-muted-foreground">Avg Loss</p>
                    <p className="font-mono text-sm font-medium text-[hsl(var(--loss))]">
                      {formatCurrency(state.portfolio.avgLoss)}
                    </p>
                  </div>
                  <div className="p-3 rounded-lg bg-muted/30">
                    <p className="text-xs text-muted-foreground">Profit Factor</p>
                    <p className="font-mono text-sm font-medium">
                      {state.portfolio.profitFactor.toFixed(2)}
                    </p>
                  </div>
                  <div className="p-3 rounded-lg bg-muted/30">
                    <p className="text-xs text-muted-foreground">Max Drawdown</p>
                    <p className="font-mono text-sm font-medium text-[hsl(var(--loss))]">
                      {formatPercent(-state.portfolio.maxDrawdown)}
                    </p>
                  </div>
                </div>
                <div className="p-3 rounded-lg bg-muted/30">
                  <p className="text-xs text-muted-foreground">Total Trades</p>
                  <p className="font-mono text-lg font-bold">
                    {state.portfolio.tradesCount}
                  </p>
                </div>
              </CardContent>
            </Card>

            <Card className="overflow-visible" data-testid="risk-metrics">
              <CardHeader className="p-4 pb-2">
                <CardTitle className="text-base font-bold flex items-center gap-2">
                  <Shield className="h-4 w-4" />
                  Risk Controls
                </CardTitle>
              </CardHeader>
              <CardContent className="p-4 pt-2 space-y-3">
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="text-xs text-muted-foreground">Daily Loss Limit</span>
                    <span className="font-mono text-sm">${state.config.maxDailyLoss}</span>
                  </div>
                  <div className="h-2 rounded-full bg-muted/50 overflow-hidden">
                    <div 
                      className="h-full bg-gradient-to-r from-emerald-500 to-amber-500"
                      style={{ 
                        width: `${Math.min(100, (Math.abs(state.portfolio.totalPnlToday) / state.config.maxDailyLoss) * 100)}%` 
                      }}
                    />
                  </div>
                  <div className="flex items-center justify-between text-xs">
                    <span className={state.portfolio.totalPnlToday < 0 ? "text-[hsl(var(--loss))]" : "text-[hsl(var(--profit))]"}>
                      {formatCurrency(state.portfolio.totalPnlToday)}
                    </span>
                    <span className="text-muted-foreground">
                      {((Math.abs(state.portfolio.totalPnlToday) / state.config.maxDailyLoss) * 100).toFixed(0)}% used
                    </span>
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-2 pt-2">
                  <div className="p-2 rounded-lg bg-muted/30 flex items-center gap-2">
                    <Gauge className="h-4 w-4 text-muted-foreground" />
                    <div>
                      <p className="text-xs text-muted-foreground">Per Trade</p>
                      <p className="font-mono text-sm font-medium">${state.config.usdPerTrade}</p>
                    </div>
                  </div>
                  <div className="p-2 rounded-lg bg-muted/30 flex items-center gap-2">
                    <Target className="h-4 w-4 text-muted-foreground" />
                    <div>
                      <p className="text-xs text-muted-foreground">Min Confidence</p>
                      <p className="font-mono text-sm font-medium">{(state.config.minConfidence * 100).toFixed(0)}%</p>
                    </div>
                  </div>
                </div>
              </CardContent>
            </Card>

            {state.balances && state.balances.filter(b => b.total > 0).length > 0 && (
              <Card className="overflow-visible" data-testid="holdings">
                <CardHeader className="p-4 pb-2">
                  <CardTitle className="text-base font-bold flex items-center gap-2">
                    <Coins className="h-4 w-4" />
                    Holdings
                  </CardTitle>
                </CardHeader>
                <CardContent className="p-4 pt-2">
                  <ScrollArea className="h-[200px]">
                    <div className="space-y-2">
                      {state.balances
                        .filter(b => b.total > 0)
                        .sort((a, b) => {
                          if (a.currency === "USD") return -1;
                          if (b.currency === "USD") return 1;
                          return b.total - a.total;
                        })
                        .slice(0, 15)
                        .map((balance) => (
                          <div 
                            key={balance.currency} 
                            className="flex items-center justify-between py-1.5 border-b border-border/30 last:border-0"
                          >
                            <span className="font-medium text-sm">{balance.currency}</span>
                            <span className="font-mono text-sm text-muted-foreground">
                              {balance.total < 0.0001 
                                ? balance.total.toExponential(2) 
                                : balance.total.toLocaleString(undefined, { maximumFractionDigits: 4 })}
                            </span>
                          </div>
                        ))}
                    </div>
                  </ScrollArea>
                </CardContent>
              </Card>
            )}
          </div>
        </div>
      </main>

      <SettingsDialog
        open={settingsOpen}
        onOpenChange={setSettingsOpen}
        config={state.config}
        onSave={(config) => updateConfigMutation.mutate(config)}
      />
    </div>
  );
}
