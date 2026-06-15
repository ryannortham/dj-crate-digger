import React, { useEffect, useState } from "react";
import { useParams, Link } from "react-router-dom";
import { ArrowLeft } from "lucide-react";
import { Button } from "@/components/ui/button";
import { TrackCard, TrackItem } from "@/components/ui/track-card";
import { Badge } from "@/components/ui/badge";

export function ReportDetailView() {
  const { id } = useParams();
  const [report, setReport] = useState<any>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetch(`http://localhost:8000/api/v1/reports/${id}`)
      .then((res) => res.json())
      .then((data) => {
        setReport(data);
        setLoading(false);
      })
      .catch((err) => {
        console.error("Error fetching report:", err);
        setLoading(false);
      });
  }, [id]);

  if (loading) {
    return <div className="p-8 text-center text-muted-foreground">Loading snapshot...</div>;
  }

  if (!report) {
    return <div className="p-8 text-center text-destructive">Report not found.</div>;
  }

  const tracks: TrackItem[] = report.payload?.rows || [];

  return (
    <div className="p-8 max-w-5xl mx-auto space-y-6">
      <div className="flex items-center gap-4 pb-4 border-b border-border">
        <Button variant="ghost" size="icon" asChild>
            <Link to="/history"><ArrowLeft className="h-5 w-5" /></Link>
        </Button>
        <div>
          <h1 className="text-3xl font-semibold tracking-tight">{report.title}</h1>
          <div className="flex items-center gap-3 mt-1">
            <p className="text-sm text-muted-foreground">{new Date(report.generated_at).toLocaleString()}</p>
            <Badge variant="outline">{report.report_type}</Badge>
            <Badge variant="secondary">{tracks.length} Tracks</Badge>
          </div>
        </div>
      </div>

      <div className="grid gap-6">
        {tracks.length === 0 ? (
            <div className="text-center p-8 text-muted-foreground border border-border rounded-lg border-dashed">
                No tracks were saved in this snapshot.
            </div>
        ) : (
            tracks.map((item, index) => (
            <TrackCard 
                key={item.id || index} 
                item={item} 
                index={index} 
                readOnly={true} 
            />
            ))
        )}
      </div>
    </div>
  );
}
