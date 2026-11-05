import { AudioLines } from "lucide-react";
import { Component, type ErrorInfo, type ReactNode } from "react";
import { Button } from "./ui/button";
import { ErrorDetails } from "./error-details";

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
    return (
      <div
        className={scope ? "error-recovery" : "app-error"}
        role={scope ? undefined : "main"}
      >
        <section className="error-recovery-content" aria-label="Error recovery">
          {!scope && (
            <h1>
              <a
                href="?view=dig"
                className="error-brand"
                aria-label="Crate Digger"
              >
                <AudioLines
                  className="size-6 text-primary"
                  aria-hidden="true"
                />
                <span>Crate Digger</span>
              </a>
            </h1>
          )}
          {scope && (
            <div role="alert">
              <h2 className="text-xl font-semibold tracking-tight">
                Something went wrong
              </h2>
            </div>
          )}
          <div>
            <Button onClick={() => location.reload()}>Reload</Button>
          </div>
          <ErrorDetails>
            {error.stack || `${error.name}: ${error.message}`}
            {componentStack ? `\n\nComponent trace${componentStack}` : ""}
          </ErrorDetails>
        </section>
      </div>
    );
  }
}
