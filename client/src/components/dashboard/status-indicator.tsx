import { cn } from "@/lib/utils";

interface StatusIndicatorProps {
  status: "online" | "offline" | "warning" | "scanning";
  label?: string;
  pulse?: boolean;
  className?: string;
}

export function StatusIndicator({ status, label, pulse = true, className }: StatusIndicatorProps) {
  const getStatusColor = () => {
    switch (status) {
      case "online":
        return "bg-emerald-500";
      case "offline":
        return "bg-red-500";
      case "warning":
        return "bg-amber-500";
      case "scanning":
        return "bg-cyan-500";
      default:
        return "bg-gray-500";
    }
  };

  return (
    <div className={cn("flex items-center gap-2", className)} data-testid={`status-indicator-${status}`}>
      <span className="relative flex h-2.5 w-2.5">
        {pulse && (status === "online" || status === "scanning") && (
          <span
            className={cn(
              "absolute inline-flex h-full w-full rounded-full opacity-75 animate-ping",
              getStatusColor()
            )}
          />
        )}
        <span
          className={cn(
            "relative inline-flex rounded-full h-2.5 w-2.5",
            getStatusColor()
          )}
        />
      </span>
      {label && <span className="text-xs text-muted-foreground">{label}</span>}
    </div>
  );
}
