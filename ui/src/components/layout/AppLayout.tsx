import React, { useState } from "react";
import { Link, Outlet, useLocation } from "react-router-dom";
import { ListMusic, Settings, History, Pickaxe, Menu, PanelLeftOpen, PanelLeftClose, Play } from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";

export function AppLayout() {
  const location = useLocation();
  const [isCollapsed, setIsCollapsed] = useState(false);

  const navigation = [
    { name: "Recommendations", href: "/", icon: ListMusic },
    { name: "Reviewed", href: "/reviewed", icon: History },
    { name: "Start Dig", href: "/dig", icon: Pickaxe },
    { name: "Settings", href: "/config", icon: Settings },
  ];

  return (
    <div className="flex h-screen overflow-hidden bg-background">
      {/* Sidebar */}
      <div 
        className={cn(
            "border-r border-border bg-card flex flex-col transition-all duration-300",
            isCollapsed ? "w-16" : "w-64"
        )}
      >
        <div className={cn("h-16 flex items-center border-b border-border", isCollapsed ? "justify-center px-0" : "justify-between px-4")}>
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
        
        <div className={cn("border-b border-border", isCollapsed ? "p-2" : "p-4")}>
            <Button 
                className={cn("w-full", isCollapsed ? "justify-center px-0" : "justify-start")} 
                variant="default"
                title="Start Dig"
            >
                <Play className={cn("h-4 w-4 fill-current shrink-0", isCollapsed ? "" : "mr-2")} /> 
                {!isCollapsed && "Start Dig"}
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
      <div className="flex-1 flex flex-col overflow-hidden">
        <main className="flex-1 overflow-y-auto">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
