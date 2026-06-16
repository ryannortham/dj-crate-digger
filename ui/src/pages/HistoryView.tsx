import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ChevronRight } from "lucide-react";
import { Card, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";

import { PageHeader, PageHeaderTitle, PageHeaderDescription } from "@/components/ui/page-header";


export function HistoryView() {
  const [reports, setReports] = useState<any[]>([]);

  useEffect(() => {
    fetch("http://localhost:8000/api/v1/reports")
      .then((res) => res.json())
      .then((data) => setReports(data));
  }, []);

  return (
    <div className="space-y-6 pb-24">
      <PageHeader>
        <div>
          <PageHeaderTitle>History</PageHeaderTitle>
          <PageHeaderDescription>Past dig snapshots.</PageHeaderDescription>
        </div>
      </PageHeader>
      <div className="px-8 max-w-5xl mx-auto">

      <div className="grid gap-4">
         {reports.length === 0 ? (
             <div className="text-center p-8 text-muted-foreground border border-border rounded-lg border-dashed">
                 No reports generated yet.
             </div>
         ) : (
             reports.map((r) => (
                 <Link key={r.id} to={`/history/${r.id}`} className="block group">
                     <Card className="border-border group-hover:border-primary/50 group-hover:bg-primary/5 transition-all cursor-pointer">
                         <CardHeader className="flex flex-row items-center justify-between p-6">
                             <div>
                                 <CardTitle className="mb-1 group-hover:text-primary transition-colors">{r.title}</CardTitle>
                                 <div className="flex items-center gap-2">
                                    <CardDescription>{new Date(r.generated_at).toLocaleString()}</CardDescription>
                                    <Badge variant="outline" className="font-normal">{r.report_type}</Badge>
                                 </div>
                             </div>
                             <ChevronRight className="h-6 w-6 text-muted-foreground group-hover:text-primary transition-colors" />
                         </CardHeader>
                     </Card>
                 </Link>
             ))
         )}
      </div>
    </div>
    </div>
  );
}
