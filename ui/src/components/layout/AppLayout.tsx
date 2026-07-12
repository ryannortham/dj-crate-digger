import React, { useState } from "react";
import { Link, Outlet, useLocation } from "react-router-dom";
import { ListMusic, Settings, History, Pickaxe, PanelLeftOpen, PanelLeftClose, SlidersHorizontal } from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";

export function AppLayout() {
  const location = useLocation();
  const [isCollapsed, setIsCollapsed] = useState(false);

  const navigation = [
    { name: "Start Dig", href: "/dig", icon: Pickaxe },
    { name: "Recommendations", href: "/", icon: ListMusic },
    { name: "Reviewed", href: "/reviewed", icon: History },
    { name: "Taste Lab", href: "/rankings", icon: SlidersHorizontal },
    { name: "Settings", href: "/config", icon: Settings },
  ];

  return (
    <div className="flex h-screen overflow-hidden bg-background">
      {/* Sidebar */}
      <div 
        className={cn(
            "bg-card flex flex-col transition-all duration-300 max-sm:hidden",
            isCollapsed ? "w-16" : "w-64"
        )}
      >
        <div className={cn("h-16 flex items-center", isCollapsed ? "justify-center px-0" : "justify-between px-4")}>
           {!isCollapsed && <h1 className="text-lg font-semibold tracking-tight text-primary truncate px-2">Crate Digger</h1>}
          <Button 
            variant="ghost" 
            size="icon" 
            onClick={() => setIsCollapsed(!isCollapsed)}
            className="text-muted-foreground hover:text-foreground h-8 w-8 shrink-0"
            title={isCollapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            {isCollapsed ? <PanelLeftOpen className="h-5 w-5" /> : <PanelLeftClose className="h-5 w-5" />}
          </Button>
        </div>
        
        <div className="flex-1 overflow-y-auto py-4 overflow-x-hidden">
          <nav className={cn("space-y-1", isCollapsed ? "px-2" : "px-3")}>
            {navigation.map((item) => {
              const isActive = location.pathname === item.href;
              return (
                <Link
                  key={item.name}
                  to={item.href}
                  title={isCollapsed ? item.name : undefined}
                  className={cn(
                    "flex items-center text-sm font-medium rounded-md group relative",
                       isCollapsed ? "justify-center py-3" : "px-3 py-2",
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
                      "flex-shrink-0 h-5 w-5",
                       isCollapsed ? "" : "mr-3",
                      isActive ? "text-primary" : "text-muted-foreground group-hover:text-accent-foreground"
                    )}
                    aria-hidden="true"
                  />
                   {!isCollapsed && <span className="truncate">{item.name}</span>}
                </Link>
              );
            })}
          </nav>
        </div>
      </div>

      {/* Main content */}
      <div className="min-w-0 flex-1 flex flex-col overflow-hidden">
        <main className="flex-1 overflow-y-auto max-sm:pb-16">
          <Outlet />
        </main>
      </div>
      <nav aria-label="Primary navigation" className="fixed inset-x-0 bottom-0 z-10 flex h-16 border-t border-border bg-card px-1 sm:hidden">
        {navigation.map((item) => {
          const isActive = location.pathname === item.href;
          return <Link key={item.name} to={item.href} className={cn("flex min-w-0 flex-1 flex-col items-center justify-center gap-1 text-[10px] font-medium", isActive ? "text-primary" : "text-muted-foreground")}>
            <item.icon className="size-5" aria-hidden="true" />
            <span className="truncate">{item.name === "Recommendations" ? "Queue" : item.name}</span>
          </Link>;
        })}
      </nav>
    </div>
  );
}
