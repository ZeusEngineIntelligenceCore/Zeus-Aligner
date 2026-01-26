import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { ScrollArea } from "@/components/ui/scroll-area";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { formatPrice, formatPercent, formatCurrency, formatDateTime } from "@/lib/formatters";
import type { Trade } from "@shared/schema";
import { History, TrendingUp, TrendingDown } from "lucide-react";
import { cn } from "@/lib/utils";

interface TradeHistoryTableProps {
  trades: Trade[];
  maxHeight?: string;
}

export function TradeHistoryTable({ trades, maxHeight = "300px" }: TradeHistoryTableProps) {
  if (trades.length === 0) {
    return (
      <Card className="overflow-visible" data-testid="trade-history-empty">
        <CardHeader className="p-4 pb-2">
          <CardTitle className="text-base font-bold flex items-center gap-2">
            <History className="h-4 w-4" />
            Trade History
          </CardTitle>
        </CardHeader>
        <CardContent className="p-4 pt-2">
          <div className="flex flex-col items-center justify-center py-8 text-muted-foreground">
            <History className="h-8 w-8 mb-2 opacity-50" />
            <p className="text-sm">No closed trades yet</p>
          </div>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card className="overflow-visible" data-testid="trade-history">
      <CardHeader className="p-4 pb-2">
        <CardTitle className="text-base font-bold flex items-center gap-2">
          <History className="h-4 w-4" />
          Trade History
          <Badge variant="secondary" className="ml-2">
            {trades.length}
          </Badge>
        </CardTitle>
      </CardHeader>
      <CardContent className="p-4 pt-2">
        <ScrollArea style={{ maxHeight }} className="rounded-md">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="w-24">Pair</TableHead>
                <TableHead>Signal</TableHead>
                <TableHead className="text-right">Entry</TableHead>
                <TableHead className="text-right">Exit</TableHead>
                <TableHead className="text-right">P&L</TableHead>
                <TableHead className="text-right">%</TableHead>
                <TableHead className="text-right">Closed</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {trades.map((trade) => {
                const isProfitable = trade.pnl >= 0;
                return (
                  <TableRow key={trade.id} data-testid={`history-row-${trade.id}`}>
                    <TableCell className="font-medium">{trade.base}</TableCell>
                    <TableCell>
                      <Badge variant="outline" className="text-xs">
                        {trade.signalType}
                      </Badge>
                    </TableCell>
                    <TableCell className="text-right font-mono text-xs">
                      {formatPrice(trade.entryPrice)}
                    </TableCell>
                    <TableCell className="text-right font-mono text-xs">
                      {formatPrice(trade.currentPrice)}
                    </TableCell>
                    <TableCell
                      className={cn(
                        "text-right font-mono text-xs font-medium",
                        isProfitable ? "text-[hsl(var(--profit))]" : "text-[hsl(var(--loss))]"
                      )}
                    >
                      <span className="flex items-center justify-end gap-1">
                        {isProfitable ? (
                          <TrendingUp className="h-3 w-3" />
                        ) : (
                          <TrendingDown className="h-3 w-3" />
                        )}
                        {formatCurrency(trade.pnl)}
                      </span>
                    </TableCell>
                    <TableCell
                      className={cn(
                        "text-right font-mono text-xs",
                        isProfitable ? "text-[hsl(var(--profit))]" : "text-[hsl(var(--loss))]"
                      )}
                    >
                      {formatPercent(trade.pnlPercent)}
                    </TableCell>
                    <TableCell className="text-right text-xs text-muted-foreground">
                      {trade.closeTime ? formatDateTime(trade.closeTime) : "-"}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </ScrollArea>
      </CardContent>
    </Card>
  );
}
