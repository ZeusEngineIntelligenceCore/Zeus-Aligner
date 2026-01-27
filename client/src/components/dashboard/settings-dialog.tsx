import { useState, useEffect } from "react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Slider } from "@/components/ui/slider";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import type { BotConfig } from "@shared/schema";
import { Settings, DollarSign, Target, Shield } from "lucide-react";

interface SettingsDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  config: BotConfig;
  onSave: (config: BotConfig) => void;
}

export function SettingsDialog({ open, onOpenChange, config, onSave }: SettingsDialogProps) {
  const [localConfig, setLocalConfig] = useState<BotConfig>(config);

  useEffect(() => {
    setLocalConfig(config);
  }, [config, open]);

  const handleSave = () => {
    onSave(localConfig);
    onOpenChange(false);
  };

  const updateConfig = <K extends keyof BotConfig>(key: K, value: BotConfig[K]) => {
    setLocalConfig((prev) => ({ ...prev, [key]: value }));
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg" data-testid="settings-dialog">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Settings className="h-5 w-5" />
            Bot Settings
          </DialogTitle>
          <DialogDescription>
            Configure your trading bot parameters
          </DialogDescription>
        </DialogHeader>

        <Tabs defaultValue="trading" className="mt-4">
          <TabsList className="grid w-full grid-cols-3">
            <TabsTrigger value="trading" className="gap-1">
              <DollarSign className="h-3 w-3" />
              Trading
            </TabsTrigger>
            <TabsTrigger value="signals" className="gap-1">
              <Target className="h-3 w-3" />
              Signals
            </TabsTrigger>
            <TabsTrigger value="risk" className="gap-1">
              <Shield className="h-3 w-3" />
              Risk
            </TabsTrigger>
          </TabsList>

          <TabsContent value="trading" className="space-y-4 mt-4">
            <div className="space-y-2">
              <Label htmlFor="usdPerTrade">USD per Trade</Label>
              <Input
                id="usdPerTrade"
                type="number"
                min={10}
                max={10000}
                value={localConfig.usdPerTrade}
                onChange={(e) => updateConfig("usdPerTrade", Number(e.target.value))}
                data-testid="input-usd-per-trade"
              />
            </div>

            <div className="space-y-2">
              <Label htmlFor="maxOpenTrades">Max Open Trades</Label>
              <Input
                id="maxOpenTrades"
                type="number"
                min={1}
                max={20}
                value={localConfig.maxOpenTrades}
                onChange={(e) => updateConfig("maxOpenTrades", Number(e.target.value))}
                data-testid="input-max-open-trades"
              />
            </div>

            <div className="space-y-2">
              <Label htmlFor="scanInterval">Scan Interval (seconds)</Label>
              <Input
                id="scanInterval"
                type="number"
                min={10}
                max={300}
                value={localConfig.scanIntervalSec}
                onChange={(e) => updateConfig("scanIntervalSec", Number(e.target.value))}
                data-testid="input-scan-interval"
              />
            </div>
          </TabsContent>

          <TabsContent value="signals" className="space-y-4 mt-4">
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <Label htmlFor="enablePrebreakout">Pre-Breakout Detection</Label>
                <Switch
                  id="enablePrebreakout"
                  checked={localConfig.enablePrebreakout}
                  onCheckedChange={(checked) => updateConfig("enablePrebreakout", checked)}
                  data-testid="switch-prebreakout"
                />
              </div>
              <div className="flex items-center justify-between">
                <Label htmlFor="enableBreakdown">Breakdown (Short) Signals</Label>
                <Switch
                  id="enableBreakdown"
                  checked={localConfig.enableBreakdown}
                  onCheckedChange={(checked) => updateConfig("enableBreakdown", checked)}
                  data-testid="switch-breakdown"
                />
              </div>
              <div className="flex items-center justify-between">
                <Label htmlFor="enableScalping">Scalping Mode</Label>
                <Switch
                  id="enableScalping"
                  checked={localConfig.enableScalping}
                  onCheckedChange={(checked) => updateConfig("enableScalping", checked)}
                  data-testid="switch-scalping"
                />
              </div>
              <div className="flex items-center justify-between">
                <Label htmlFor="enableDayTrade">Day Trading</Label>
                <Switch
                  id="enableDayTrade"
                  checked={localConfig.enableDayTrade}
                  onCheckedChange={(checked) => updateConfig("enableDayTrade", checked)}
                  data-testid="switch-daytrade"
                />
              </div>
              <div className="flex items-center justify-between">
                <Label htmlFor="enableSwing">Swing Trading</Label>
                <Switch
                  id="enableSwing"
                  checked={localConfig.enableSwing}
                  onCheckedChange={(checked) => updateConfig("enableSwing", checked)}
                  data-testid="switch-swing"
                />
              </div>
            </div>

            <div className="space-y-2">
              <Label>Min Confidence: {(localConfig.minConfidence * 100).toFixed(0)}%</Label>
              <Slider
                value={[localConfig.minConfidence]}
                onValueChange={([v]) => updateConfig("minConfidence", v)}
                min={0}
                max={1}
                step={0.05}
                data-testid="slider-min-confidence"
              />
            </div>

            <div className="space-y-2">
              <Label htmlFor="minVolume">Min 24h Volume (USD)</Label>
              <Input
                id="minVolume"
                type="number"
                min={0}
                value={localConfig.minVolume24hUsd}
                onChange={(e) => updateConfig("minVolume24hUsd", Number(e.target.value))}
                data-testid="input-min-volume"
              />
            </div>
          </TabsContent>

          <TabsContent value="risk" className="space-y-4 mt-4">
            <div className="space-y-2">
              <Label htmlFor="maxDailyLoss">Max Daily Loss (USD)</Label>
              <Input
                id="maxDailyLoss"
                type="number"
                min={0}
                value={localConfig.maxDailyLoss}
                onChange={(e) => updateConfig("maxDailyLoss", Number(e.target.value))}
                data-testid="input-max-daily-loss"
              />
            </div>

            <div className="space-y-2">
              <Label htmlFor="maxSpread">Max Spread (%)</Label>
              <Input
                id="maxSpread"
                type="number"
                min={0}
                max={5}
                step={0.1}
                value={localConfig.maxSpreadPercent}
                onChange={(e) => updateConfig("maxSpreadPercent", Number(e.target.value))}
                data-testid="input-max-spread"
              />
            </div>

            <div className="space-y-2">
              <Label>ATR Stop Multiplier: {localConfig.atrStopMultiplier.toFixed(1)}x</Label>
              <Slider
                value={[localConfig.atrStopMultiplier]}
                onValueChange={([v]) => updateConfig("atrStopMultiplier", v)}
                min={0.5}
                max={5}
                step={0.1}
                data-testid="slider-atr-stop"
              />
            </div>

            <div className="space-y-2">
              <Label>ATR Target Multiplier: {localConfig.atrTargetMultiplier.toFixed(1)}x</Label>
              <Slider
                value={[localConfig.atrTargetMultiplier]}
                onValueChange={([v]) => updateConfig("atrTargetMultiplier", v)}
                min={0.5}
                max={10}
                step={0.1}
                data-testid="slider-atr-target"
              />
            </div>
          </TabsContent>
        </Tabs>

        <DialogFooter className="mt-6">
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={handleSave} data-testid="save-settings-button">
            Save Settings
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
