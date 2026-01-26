import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { formatPrice, formatPercent, formatCurrency, formatDuration } from "@/lib/formatters";
import type { Trade } from "@shared/schema";
import { X, TrendingUp, TrendingDown, Target, Clock } from "lucide-react";
import { cn } from "@/lib/utils";

interface ActiveTradeCardProps {
  trade: Trade;
  onClose?: (trade: Trade) => void;
}

export function ActiveTradeCard({ trade, onClose }: ActiveTradeCardProps) {
  const isProfitable = trade.pnl >= 0;
  const elapsed = Date.now() - trade.openTime;
  const targetsHitCount = trade.targetsHit.filter(Boolean).length;
  const progress = (targetsHitCount / trade.targets.length) * 100;

  const getPnLColor = () => {
    if (trade.pnl === 0) return "text-muted-foreground";
    return isProfitable ? "text-[hsl(var(--profit))]" : "text-[hsl(var(--loss))]";
  };

  return (
    <Card className="overflow-visible" data-testid={`active-trade-${trade.id}`}>
      <CardHeader className="p-4 pb-2 flex-row items-start justify-between gap-2">
        <div className="flex items-center gap-2 flex-wrap">
          <CardTitle className="text-base font-bold">{trade.base}/USD</CardTitle>
          <Badge variant="outline" className="text-xs">
            {trade.signalType}
          </Badge>
          <Badge
            variant={trade.side === "BUY" ? "default" : "destructive"}
            className="text-xs"
          >
            {trade.side}
          </Badge>
        </div>
        <Button
          size="icon"
          variant="ghost"
          className="h-7 w-7 text-muted-foreground hover:text-destructive"
          onClick={() => onClose?.(trade)}
          data-testid={`close-trade-${trade.id}`}
        >
          <X className="h-4 w-4" />
        </Button>
      </CardHeader>
      <CardContent className="p-4 pt-2 space-y-3">
        <div className="grid grid-cols-2 gap-3">
          <div>
            <p className="text-xs text-muted-foreground">Entry</p>
            <p className="font-mono text-sm">{formatPrice(trade.entryPrice)}</p>
          </div>
          <div>
            <p className="text-xs text-muted-foreground">Current</p>
            <p className="font-mono text-sm">{formatPrice(trade.currentPrice)}</p>
          </div>
          <div>
            <p className="text-xs text-muted-foreground">Stop Loss</p>
            <p className="font-mono text-sm text-[hsl(var(--loss))]">
              {formatPrice(trade.stopLoss)}
            </p>
          </div>
          <div>
            <p className="text-xs text-muted-foreground">Notional</p>
            <p className="font-mono text-sm">{formatCurrency(trade.notional)}</p>
          </div>
        </div>

        <div className="flex items-center justify-between py-2 px-3 rounded-lg bg-muted/30">
          <div className="flex items-center gap-2">
            {isProfitable ? (
              <TrendingUp className={cn("h-4 w-4", getPnLColor())} />
            ) : (
              <TrendingDown className={cn("h-4 w-4", getPnLColor())} />
            )}
            <span className={cn("font-bold font-mono", getPnLColor())} data-testid={`trade-pnl-${trade.id}`}>
              {formatCurrency(trade.pnl)}
            </span>
          </div>
          <span className={cn("text-sm font-medium font-mono", getPnLColor())}>
            {formatPercent(trade.pnlPercent)}
          </span>
        </div>

        <div className="space-y-1.5">
          <div className="flex items-center justify-between text-xs">
            <span className="text-muted-foreground flex items-center gap-1">
              <Target className="h-3 w-3" />
              Targets
            </span>
            <span>{targetsHitCount}/{trade.targets.length}</span>
          </div>
          <Progress value={progress} className="h-1.5" />
          <div className="flex gap-1 flex-wrap">
            {trade.targets.map((target, i) => (
              <Badge
                key={i}
                variant={trade.targetsHit[i] ? "default" : "outline"}
                className={cn(
                  "text-[10px] font-mono",
                  trade.targetsHit[i] && "bg-[hsl(var(--profit))]"
                )}
              >
                TP{i + 1}: {formatPrice(target)}
              </Badge>
            ))}
          </div>
        </div>

        <div className="flex items-center gap-1 text-xs text-muted-foreground">
          <Clock className="h-3 w-3" />
          <span>{formatDuration(elapsed)}</span>
        </div>
      </CardContent>
    </Card>
  );
}
