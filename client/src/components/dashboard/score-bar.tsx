import { cn } from "@/lib/utils";

interface ScoreBarProps {
  value: number;
  max?: number;
  label?: string;
  showValue?: boolean;
  size?: "sm" | "md" | "lg";
  variant?: "default" | "gradient";
  className?: string;
}

export function ScoreBar({
  value,
  max = 1,
  label,
  showValue = true,
  size = "sm",
  variant = "default",
  className,
}: ScoreBarProps) {
  const percentage = Math.min(100, Math.max(0, (value / max) * 100));
  
  const getColor = () => {
    if (percentage >= 70) return "bg-emerald-500";
    if (percentage >= 50) return "bg-amber-500";
    return "bg-red-500";
  };

  const getGradient = () => {
    if (percentage >= 70) return "bg-gradient-to-r from-emerald-600 to-emerald-400";
    if (percentage >= 50) return "bg-gradient-to-r from-amber-600 to-amber-400";
    return "bg-gradient-to-r from-red-600 to-red-400";
  };

  const getHeight = () => {
    switch (size) {
      case "sm":
        return "h-1.5";
      case "md":
        return "h-2";
      case "lg":
        return "h-3";
    }
  };

  return (
    <div className={cn("w-full", className)}>
      {(label || showValue) && (
        <div className="flex items-center justify-between mb-1 gap-2">
          {label && <span className="text-xs text-muted-foreground">{label}</span>}
          {showValue && (
            <span className="text-xs font-medium tabular-nums">
              {(value * 100).toFixed(0)}%
            </span>
          )}
        </div>
      )}
      <div className={cn("w-full rounded-full bg-muted/50 overflow-hidden", getHeight())}>
        <div
          className={cn(
            "h-full rounded-full transition-all duration-500 ease-out",
            variant === "gradient" ? getGradient() : getColor()
          )}
          style={{ width: `${percentage}%` }}
        />
      </div>
    </div>
  );
}
