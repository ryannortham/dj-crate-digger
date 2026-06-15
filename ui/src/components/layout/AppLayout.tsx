import React from "react";
import { Link, Outlet, useLocation } from "react-router-dom";
import { ListMusic, History, Settings, Play } from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";

export function AppLayout() {
  const location = useLocation();

  const navigation = [
    { name: "Live Queue", href: "/", icon: ListMusic },
    { name: "History", href: "/history", icon: History },
    { name: "Tuning & Config", href: "/config", icon: Settings },
  ];

  return (
    <div className="flex h-screen overflow-hidden bg-background">
      {/* Sidebar */}
      <div className="w-64 border-r border-border bg-card flex flex-col">
        <div className="h-16 flex items-center px-6 border-b border-border">
          <h1 className="text-lg font-semibold tracking-tight text-primary">Crate Digger</h1>
        </div>
        <div className="p-4 border-b border-border">
            <Button className="w-full justify-start font-bold shadow-sm" variant="default">
                <Play className="mr-2 h-4 w-4 fill-current" /> Start Dig
            </Button>
        </div>
        <div className="flex-1 overflow-y-auto py-4">
          <nav className="space-y-1 px-3">
            {navigation.map((item) => {
              const isActive = location.pathname === item.href;
              return (
                <Link
                  key={item.name}
                  to={item.href}
                  className={cn(
                    "flex items-center px-3 py-2 text-sm font-medium rounded-md group relative",
                    isActive
                      ? "bg-primary/10 text-primary"
                      : "text-muted-foreground hover:bg-accent hover:text-accent-foreground"
                  )}
                >
                  {isActive && (
                    <div className="absolute left-0 top-1 bottom-1 w-1 bg-primary rounded-r-md"></div>
                  )}
                  <item.icon
                    className={cn(
                      "mr-3 flex-shrink-0 h-5 w-5",
                      isActive ? "text-primary" : "text-muted-foreground group-hover:text-accent-foreground"
                    )}
                    aria-hidden="true"
                  />
                  {item.name}
                </Link>
              );
            })}
          </nav>
        </div>
      </div>

      {/* Main content */}
      <div className="flex-1 flex flex-col overflow-hidden">
        <main className="flex-1 overflow-y-auto">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
