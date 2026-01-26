import { Card, CardContent } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import { TrendingUp, TrendingDown, Minus } from "lucide-react";

interface StatsCardProps {
  title: string;
  value: string;
  subtitle?: string;
  trend?: number;
  icon?: React.ReactNode;
  className?: string;
}

export function StatsCard({ title, value, subtitle, trend, icon, className }: StatsCardProps) {
  const getTrendIcon = () => {
    if (trend === undefined || trend === 0) return <Minus className="h-3 w-3" />;
    return trend > 0 ? <TrendingUp className="h-3 w-3" /> : <TrendingDown className="h-3 w-3" />;
  };

  const getTrendColor = () => {
    if (trend === undefined || trend === 0) return "text-muted-foreground";
    return trend > 0 ? "text-[hsl(var(--profit))]" : "text-[hsl(var(--loss))]";
  };

  return (
    <Card className={cn("overflow-visible", className)} data-testid={`stats-card-${title.toLowerCase().replace(/\s/g, "-")}`}>
      <CardContent className="p-4">
        <div className="flex items-start justify-between gap-2">
          <div className="flex-1 min-w-0">
            <p className="text-xs text-muted-foreground uppercase tracking-wide truncate">{title}</p>
            <p className="text-xl font-bold mt-1 truncate" data-testid={`stats-value-${title.toLowerCase().replace(/\s/g, "-")}`}>{value}</p>
            {(subtitle || trend !== undefined) && (
              <div className="flex items-center gap-1.5 mt-1">
                {trend !== undefined && (
                  <span className={cn("flex items-center gap-0.5 text-xs font-medium", getTrendColor())}>
                    {getTrendIcon()}
                    {Math.abs(trend).toFixed(2)}%
                  </span>
                )}
                {subtitle && (
                  <span className="text-xs text-muted-foreground truncate">{subtitle}</span>
                )}
              </div>
            )}
          </div>
          {icon && (
            <div className="flex-shrink-0 p-2 rounded-lg bg-primary/10 text-primary">
              {icon}
            </div>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
