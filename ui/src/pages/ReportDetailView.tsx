import React, { useEffect, useState, useMemo } from "react";
import { useParams, Link } from "react-router-dom";
import { ArrowLeft, Copy } from "lucide-react";
import { Button } from "@/components/ui/button";
import { TrackCard, TrackItem } from "@/components/ui/track-card";
import { Badge } from "@/components/ui/badge";

import { PageHeader, PageHeaderTitle, PageHeaderDescription, PageHeaderGroup, PageHeaderBack } from "@/components/ui/page-header";
import { StatPill } from "@/components/ui/stat-pill";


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

  const copyTidalUrls = () => {
    if (!report?.payload?.rows) return;
    const urls = report.payload.rows
      .map((item: any) => item.tidal_url)
      .filter((url: any): url is string => !!url);
    
    if (urls.length > 0) {
      navigator.clipboard.writeText(urls.join("\n"));
      alert(`Copied ${urls.length} Tidal URLs to clipboard!`);
    } else {
        alert("No valid Tidal URLs found in report.");
    }
  };

  const { added, disliked, unreviewed } = useMemo(() => {
      let a = 0, d = 0, u = 0;
      const rows = report?.payload?.rows || [];
      rows.forEach((q: any) => {
          if (q.decision === "approved" || q.decision === 1) a++;
          else if (q.decision === "rejected" || q.decision === -1 || q.decision === 0) d++;
          else u++;
      });
      return { added: a, disliked: d, unreviewed: u };
  }, [report]);

  const formattedDate = useMemo(() => {
      if (!report?.generated_at) return "";
      const d = new Date(report.generated_at);
      const pad = (n: number) => n.toString().padStart(2, '0');
      return `${pad(d.getDate())}/${pad(d.getMonth() + 1)}/${d.getFullYear()} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }, [report]);

  if (loading) {
    return <div className="p-8 text-center text-muted-foreground">Loading snapshot...</div>;
  }

  if (!report) {
    return <div className="p-8 text-center text-destructive">Report not found.</div>;
  }

  const tracks: TrackItem[] = report.payload?.rows || [];

  return (
    <div className="max-w-5xl mx-auto space-y-6 pb-24">
      {/* Sticky Header */}
      <PageHeader>
        <PageHeaderBack>
            <Button variant="ghost" size="icon" className="shrink-0" asChild>
                <Link to="/history"><ArrowLeft className="h-5 w-5" /></Link>
            </Button>
            <div>
              <PageHeaderTitle>{report.title}</PageHeaderTitle>
              {formattedDate && <PageHeaderDescription>{formattedDate}</PageHeaderDescription>}
            </div>
        </PageHeaderBack>
        
        <PageHeaderGroup>
          <div className="flex items-center gap-2 flex-wrap">
            <StatPill variant="save" label="Added to crate" value={added} />
            <StatPill variant="down" label="Disliked" value={disliked} />
            <StatPill variant="muted" label="Unreviewed" value={unreviewed} />
          </div>
          <Button onClick={copyTidalUrls} variant="secondary" className="shrink-0">
            <Copy className="mr-2 h-4 w-4" /> Copy URLs
          </Button>
        </PageHeaderGroup>
      </PageHeader>

      <div className="px-8 grid gap-3">
        {tracks.length === 0 ? (
            <div className="text-center p-8 text-muted-foreground border border-border rounded-lg border-dashed">
                No tracks were saved in this snapshot.
            </div>
        ) : (
            tracks.map((item, index) => {
                // Determine the decision value to pass to the readOnly TrackCard
                let dec: number | undefined = undefined;
                if (item.decision === "approved" || item.decision === 1) dec = 1;
                if (item.decision === "rejected" || item.decision === -1 || item.decision === 0) dec = -1;
                
                return (
                    <div key={item.id || index}>
                        <TrackCard 
                            item={item} 
                            index={index} 
                            readOnly={true} 
                            decision={dec}
                        />
                    </div>
                );
            })
        )}
      </div>
    </div>
  );
}
