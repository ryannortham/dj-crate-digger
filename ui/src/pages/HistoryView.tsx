import React, { useEffect, useState } from "react";
import { Card, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";

export function HistoryView() {
  const [reports, setReports] = useState<any[]>([]);

  useEffect(() => {
    fetch("http://localhost:8000/api/v1/reports")
      .then((res) => res.json())
      .then((data) => setReports(data));
  }, []);

  return (
    <div className="p-8 max-w-5xl mx-auto space-y-6">
      <div className="pb-4 border-b border-border">
        <h1 className="text-3xl font-bold tracking-tight">Report History</h1>
        <p className="text-muted-foreground">Past dig snapshots.</p>
      </div>

      <div className="grid gap-4">
         {reports.map((r) => (
             <Card key={r.id} className="border-border hover:bg-accent/50 cursor-pointer transition-colors">
                 <CardHeader className="flex flex-row items-center justify-between">
                     <div>
                         <CardTitle className="text-xl">{r.title}</CardTitle>
                         <CardDescription>{new Date(r.generated_at).toLocaleString()}</CardDescription>
                     </div>
                     <Badge variant="outline">{r.report_type}</Badge>
                 </CardHeader>
             </Card>
         ))}
      </div>
    </div>
  );
}
