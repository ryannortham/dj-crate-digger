import { AudioLines, ChevronDown, RotateCcw } from "lucide-react";
import { Component, type ErrorInfo, type ReactNode } from "react";
import { Button } from "./ui/button";

type Props = {
  children: ReactNode;
  scope?: string;
  resetKey?: string | number;
};
type State = { error: Error | null; componentStack: string };

export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null, componentStack: "" };

  static getDerivedStateFromError(error: unknown): State {
    return {
      error: error instanceof Error ? error : new Error(String(error)),
      componentStack: "",
    };
  }

  componentDidCatch(_error: Error, info: ErrorInfo) {
    this.setState({ componentStack: info.componentStack || "" });
  }

  componentDidUpdate(previous: Props) {
    if (this.state.error && previous.resetKey !== this.props.resetKey)
      this.retry();
  }

  retry = () => this.setState({ error: null, componentStack: "" });

  render() {
    const { error, componentStack } = this.state;
    if (!error) return this.props.children;
    const { scope } = this.props;
    const Heading = scope ? "h2" : "h1";
    return (
      <div
        className={scope ? "error-recovery" : "app-error"}
        role={scope ? undefined : "main"}
      >
        <section className="error-recovery-content" aria-label="Error recovery">
          {!scope && (
            <a
              href="?view=dig"
              className="error-brand"
              aria-label="Crate Digger"
            >
              <AudioLines className="size-6 text-primary" aria-hidden="true" />
              <span>Crate Digger</span>
            </a>
          )}
          <div role="alert" className="space-y-2">
            <Heading className="text-xl font-semibold tracking-tight">
              {scope
                ? `Couldn’t display ${scope}`
                : "Couldn’t open Crate Digger"}
            </Heading>
            <p className="text-sm text-muted-foreground">
              {scope
                ? "Try this section again, or use the navigation to continue elsewhere."
                : "The app encountered an unexpected error. Reload to try again."}
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            {scope && (
              <Button variant="outline" onClick={this.retry}>
                <RotateCcw aria-hidden="true" />
                Try again
              </Button>
            )}
            <Button
              variant={scope ? "ghost" : "default"}
              onClick={() => location.reload()}
            >
              Reload app
            </Button>
          </div>
          <details className="error-details group">
            <summary className="flex cursor-pointer items-center gap-2 rounded-sm text-sm text-muted-foreground hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ring">
              <ChevronDown
                className="size-4 transition-transform duration-(--motion-content) group-open:rotate-180 motion-reduce:transition-none"
                aria-hidden="true"
              />
              Technical details
            </summary>
            <pre className="error-details-log">
              {error.stack || `${error.name}: ${error.message}`}
              {componentStack ? `\n\nComponent trace${componentStack}` : ""}
            </pre>
          </details>
        </section>
      </div>
    );
  }
}
