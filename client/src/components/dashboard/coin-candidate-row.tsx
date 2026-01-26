import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ScoreBar } from "./score-bar";
import { formatPrice, formatPercent, formatCompact } from "@/lib/formatters";
import type { CoinCandidate } from "@shared/schema";
import { TrendingUp, TrendingDown, Target, Zap, AlertTriangle, Play } from "lucide-react";
import { cn } from "@/lib/utils";

interface CoinCandidateRowProps {
  candidate: CoinCandidate;
  onTrade?: (candidate: CoinCandidate) => void;
  isTrading?: boolean;
}

export function CoinCandidateRow({ candidate, onTrade, isTrading }: CoinCandidateRowProps) {
  const isPositive = candidate.change24h >= 0;
  
  const getSignalBadge = () => {
    if (!candidate.signalType) return null;
    
    const config: Record<string, { icon: React.ReactNode; color: string }> = {
      PREBREAKOUT: { icon: <Target className="h-3 w-3" />, color: "bg-amber-500/15 text-amber-500 border-amber-500/30" },
      BREAKOUT: { icon: <Zap className="h-3 w-3" />, color: "bg-emerald-500/15 text-emerald-500 border-emerald-500/30" },
      SCALP: { icon: <TrendingUp className="h-3 w-3" />, color: "bg-cyan-500/15 text-cyan-500 border-cyan-500/30" },
      DAYTRADE: { icon: <TrendingUp className="h-3 w-3" />, color: "bg-blue-500/15 text-blue-500 border-blue-500/30" },
      SWING: { icon: <TrendingUp className="h-3 w-3" />, color: "bg-purple-500/15 text-purple-500 border-purple-500/30" },
    };
    
    const { icon, color } = config[candidate.signalType] || { icon: null, color: "" };
    
    return (
      <Badge variant="outline" className={cn("gap-1 border", color)}>
        {icon}
        {candidate.signalType}
      </Badge>
    );
  };

  return (
    <div
      className="grid grid-cols-12 gap-3 items-center p-3 rounded-lg hover-elevate border border-transparent hover:border-border/50 transition-colors"
      data-testid={`candidate-row-${candidate.pair}`}
    >
      <div className="col-span-3 flex items-center gap-3">
        <div className="flex flex-col min-w-0">
          <div className="flex items-center gap-2">
            <span className="font-bold text-sm" data-testid={`candidate-pair-${candidate.pair}`}>
              {candidate.base}
            </span>
            <span className="text-xs text-muted-foreground">/USD</span>
          </div>
          {getSignalBadge()}
        </div>
      </div>
      
      <div className="col-span-2 text-right">
        <p className="font-mono text-sm font-medium" data-testid={`candidate-price-${candidate.pair}`}>
          {formatPrice(candidate.price)}
        </p>
        <p
          className={cn(
            "text-xs font-medium flex items-center justify-end gap-0.5",
            isPositive ? "text-[hsl(var(--profit))]" : "text-[hsl(var(--loss))]"
          )}
        >
          {isPositive ? <TrendingUp className="h-3 w-3" /> : <TrendingDown className="h-3 w-3" />}
          {formatPercent(candidate.change24h)}
        </p>
      </div>
      
      <div className="col-span-2 text-right">
        <p className="text-xs text-muted-foreground">Vol 24h</p>
        <p className="font-mono text-sm">${formatCompact(candidate.volumeUsd)}</p>
      </div>
      
      <div className="col-span-2">
        <ScoreBar
          value={candidate.prebreakoutScore}
          label="Breakout"
          size="sm"
          variant="gradient"
        />
        <div className="mt-1">
          <ScoreBar
            value={candidate.confidence}
            label="Confidence"
            size="sm"
          />
        </div>
      </div>
      
      <div className="col-span-2 text-right">
        {candidate.ladderTargets.length > 0 && (
          <div className="text-xs">
            <span className="text-muted-foreground">TP1: </span>
            <span className="font-mono text-[hsl(var(--profit))]">
              {formatPrice(candidate.ladderTargets[0])}
            </span>
          </div>
        )}
        {candidate.stopLoss && (
          <div className="text-xs">
            <span className="text-muted-foreground">SL: </span>
            <span className="font-mono text-[hsl(var(--loss))]">
              {formatPrice(candidate.stopLoss)}
            </span>
          </div>
        )}
      </div>
      
      <div className="col-span-1 flex justify-end">
        <Button
          size="sm"
          variant="ghost"
          className="h-8 w-8 p-0"
          onClick={() => onTrade?.(candidate)}
          disabled={isTrading || candidate.confidence < 0.5}
          data-testid={`trade-button-${candidate.pair}`}
        >
          <Play className="h-4 w-4" />
        </Button>
      </div>
    </div>
  );
}
