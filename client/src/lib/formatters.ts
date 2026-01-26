export function formatCurrency(value: number, decimals = 2): string {
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(value);
}

export function formatPrice(price: number): string {
  if (price >= 1000) return formatCurrency(price, 2);
  if (price >= 1) return formatCurrency(price, 4);
  if (price >= 0.01) return formatCurrency(price, 6);
  return formatCurrency(price, 8);
}

export function formatPercent(value: number, decimals = 2): string {
  const sign = value >= 0 ? "+" : "";
  return `${sign}${value.toFixed(decimals)}%`;
}

export function formatNumber(value: number, decimals = 2): string {
  return new Intl.NumberFormat("en-US", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(value);
}

export function formatCompact(value: number): string {
  if (value >= 1_000_000_000) return `${(value / 1_000_000_000).toFixed(2)}B`;
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(2)}M`;
  if (value >= 1_000) return `${(value / 1_000).toFixed(2)}K`;
  return value.toFixed(2);
}

export function formatTime(timestamp: number): string {
  return new Date(timestamp).toLocaleTimeString("en-US", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
}

export function formatDateTime(timestamp: number): string {
  return new Date(timestamp).toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

export function formatDuration(ms: number): string {
  const seconds = Math.floor(ms / 1000);
  const minutes = Math.floor(seconds / 60);
  const hours = Math.floor(minutes / 60);
  const days = Math.floor(hours / 24);

  if (days > 0) return `${days}d ${hours % 24}h`;
  if (hours > 0) return `${hours}h ${minutes % 60}m`;
  if (minutes > 0) return `${minutes}m ${seconds % 60}s`;
  return `${seconds}s`;
}

export function getSignalColor(signal: string): string {
  switch (signal) {
    case "PREBREAKOUT":
      return "text-amber-500";
    case "BREAKOUT":
      return "text-emerald-500";
    case "SCALP":
      return "text-cyan-500";
    case "DAYTRADE":
      return "text-blue-500";
    case "SWING":
      return "text-purple-500";
    default:
      return "text-muted-foreground";
  }
}

export function getSignalBadgeVariant(signal: string): "default" | "secondary" | "destructive" | "outline" {
  switch (signal) {
    case "PREBREAKOUT":
    case "BREAKOUT":
      return "default";
    case "SCALP":
    case "DAYTRADE":
      return "secondary";
    default:
      return "outline";
  }
}
