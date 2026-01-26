import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { StatusIndicator } from "./status-indicator";
import type { BotConfig, TradeMode } from "@shared/schema";
import { Play, Pause, Settings, Shield, Zap } from "lucide-react";
import { cn } from "@/lib/utils";

interface BotControlsProps {
  config: BotConfig;
  isRunning: boolean;
  isConnected: boolean;
  lastScanTime: number | null;
  onToggleBot: () => void;
  onModeChange: (mode: TradeMode) => void;
  onOpenSettings: () => void;
}

export function BotControls({
  config,
  isRunning,
  isConnected,
  lastScanTime,
  onToggleBot,
  onModeChange,
  onOpenSettings,
}: BotControlsProps) {
  const getLastScanLabel = () => {
    if (!lastScanTime) return "Never";
    const seconds = Math.floor((Date.now() - lastScanTime) / 1000);
    if (seconds < 60) return `${seconds}s ago`;
    return `${Math.floor(seconds / 60)}m ago`;
  };

  return (
    <Card className="overflow-visible" data-testid="bot-controls">
      <CardHeader className="p-4 pb-2 flex-row items-center justify-between gap-2">
        <CardTitle className="text-base font-bold flex items-center gap-2">
          <Zap className="h-4 w-4 text-primary" />
          Zeus Trading Bot
        </CardTitle>
        <div className="flex items-center gap-2">
          <StatusIndicator
            status={isConnected ? (isRunning ? "scanning" : "online") : "offline"}
            label={isConnected ? (isRunning ? "Scanning" : "Ready") : "Disconnected"}
          />
        </div>
      </CardHeader>
      <CardContent className="p-4 pt-2 space-y-4">
        <div className="flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <Button
              size="lg"
              variant={isRunning ? "destructive" : "default"}
              onClick={onToggleBot}
              disabled={!isConnected}
              className="gap-2"
              data-testid="toggle-bot-button"
            >
              {isRunning ? (
                <>
                  <Pause className="h-4 w-4" />
                  Stop Bot
                </>
              ) : (
                <>
                  <Play className="h-4 w-4" />
                  Start Bot
                </>
              )}
            </Button>
            <Button
              size="icon"
              variant="outline"
              onClick={onOpenSettings}
              data-testid="settings-button"
            >
              <Settings className="h-4 w-4" />
            </Button>
          </div>
          
          <div className="flex items-center gap-2">
            <Badge
              variant={config.mode === "PAPER" ? "secondary" : "default"}
              className={cn(
                "cursor-pointer transition-all",
                config.mode === "PAPER" && "bg-amber-500/15 text-amber-500 border-amber-500/30"
              )}
              onClick={() => onModeChange("PAPER")}
              data-testid="paper-mode-badge"
            >
              <Shield className="h-3 w-3 mr-1" />
              PAPER
            </Badge>
            <Switch
              checked={config.mode === "LIVE"}
              onCheckedChange={(checked) => onModeChange(checked ? "LIVE" : "PAPER")}
              data-testid="mode-switch"
            />
            <Badge
              variant={config.mode === "LIVE" ? "default" : "secondary"}
              className={cn(
                "cursor-pointer transition-all",
                config.mode === "LIVE" && "bg-emerald-500"
              )}
              onClick={() => onModeChange("LIVE")}
              data-testid="live-mode-badge"
            >
              <Zap className="h-3 w-3 mr-1" />
              LIVE
            </Badge>
          </div>
        </div>

        <div className="grid grid-cols-4 gap-3 text-center">
          <div className="p-2 rounded-lg bg-muted/30">
            <p className="text-xs text-muted-foreground">Per Trade</p>
            <p className="font-mono text-sm font-medium">${config.usdPerTrade}</p>
          </div>
          <div className="p-2 rounded-lg bg-muted/30">
            <p className="text-xs text-muted-foreground">Max Open</p>
            <p className="font-mono text-sm font-medium">{config.maxOpenTrades}</p>
          </div>
          <div className="p-2 rounded-lg bg-muted/30">
            <p className="text-xs text-muted-foreground">Scan Interval</p>
            <p className="font-mono text-sm font-medium">{config.scanIntervalSec}s</p>
          </div>
          <div className="p-2 rounded-lg bg-muted/30">
            <p className="text-xs text-muted-foreground">Last Scan</p>
            <p className="font-mono text-sm font-medium">{getLastScanLabel()}</p>
          </div>
        </div>

        <div className="flex flex-wrap gap-2">
          {config.enablePrebreakout && (
            <Badge variant="outline" className="text-xs">Pre-Breakout</Badge>
          )}
          {config.enableScalping && (
            <Badge variant="outline" className="text-xs">Scalping</Badge>
          )}
          {config.enableDayTrade && (
            <Badge variant="outline" className="text-xs">Day Trade</Badge>
          )}
          {config.enableSwing && (
            <Badge variant="outline" className="text-xs">Swing</Badge>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
