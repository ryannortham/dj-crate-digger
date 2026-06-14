import React, { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";

interface Entity {
  id: number;
  name: string;
  role: string;
  net_feedback: number;
}

export function ConfigView() {
  const [config, setConfig] = useState<any>(null);
  const [entities, setEntities] = useState<Entity[]>([]);

  useEffect(() => {
    fetch("http://localhost:8000/api/v1/config")
      .then((res) => res.json())
      .then((data) => setConfig(data));
      
    fetch("http://localhost:8000/api/v1/entities")
      .then((res) => res.json())
      .then((data) => setEntities(data));
  }, []);

  if (!config) return <div className="p-8">Loading config...</div>;

  const rules = config.curation?.rules || {};

  return (
    <div className="p-8 max-w-5xl mx-auto space-y-6">
      <div className="pb-4 border-b border-border">
        <h1 className="text-3xl font-bold tracking-tight">Tuning & Config</h1>
        <p className="text-muted-foreground">Adjust Rule Engine weights and view entity trust scores.</p>
      </div>

      <div className="grid md:grid-cols-2 gap-6">
        <Card className="border-border">
          <CardHeader>
            <CardTitle>Global Weights</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
             <div>
                <label className="text-sm font-semibold uppercase text-muted-foreground">Producer Weight (%)</label>
                <div className="text-lg">{rules.producer_weight}</div>
             </div>
             <div>
                <label className="text-sm font-semibold uppercase text-muted-foreground">Selector Weight (%)</label>
                <div className="text-lg">{rules.selector_weight}</div>
             </div>
             <div>
                <label className="text-sm font-semibold uppercase text-muted-foreground">Set Count Weight (%)</label>
                <div className="text-lg">{rules.set_count_weight}</div>
             </div>
             <p className="text-xs text-muted-foreground mt-4">
                (Updating configuration via UI is partially implemented. Edit config.yaml directly to persist changes for now.)
             </p>
          </CardContent>
        </Card>

        <Card className="border-border">
          <CardHeader>
            <CardTitle>Entity Trust Scores</CardTitle>
          </CardHeader>
          <CardContent>
            <div className="max-h-[400px] overflow-y-auto">
              <table className="w-full text-sm text-left">
                <thead className="bg-[#121212] sticky top-0">
                  <tr>
                    <th className="px-4 py-2 uppercase text-xs text-muted-foreground">Name</th>
                    <th className="px-4 py-2 uppercase text-xs text-muted-foreground">Role</th>
                    <th className="px-4 py-2 uppercase text-xs text-muted-foreground text-right">Net Feedback</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {entities.slice(0, 100).map((e) => (
                    <tr key={e.id} className="hover:bg-accent/50">
                      <td className="px-4 py-2 font-medium">{e.name}</td>
                      <td className="px-4 py-2"><Badge variant="outline">{e.role}</Badge></td>
                      <td className="px-4 py-2 text-right">
                         <span className={e.net_feedback > 0 ? "text-primary" : e.net_feedback < 0 ? "text-destructive" : ""}>
                            {e.net_feedback > 0 ? "+" : ""}{e.net_feedback}
                         </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
