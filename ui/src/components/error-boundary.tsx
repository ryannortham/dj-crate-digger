import { Component, type ReactNode } from "react";
import { Button } from "./ui/button";

export class ErrorBoundary extends Component<
  { children: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? (
      <main className="mx-auto max-w-lg space-y-5 py-16" role="alert">
        <h1>Couldn’t display this page</h1>
        <p>Reload to reconnect to your library.</p>
        <Button variant="outline" onClick={() => location.reload()}>
          Reload app
        </Button>
      </main>
    ) : (
      this.props.children
    );
  }
}
