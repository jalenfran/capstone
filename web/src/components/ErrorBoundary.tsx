import { Component, type ErrorInfo, type ReactNode } from "react";
import { Button } from "@/components/ui/Button";

interface Props {
  children: ReactNode;
}
interface State {
  error: Error | null;
}

/** Catches render-time crashes so a bad answer payload cannot blank the app. */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("Unhandled UI error", error, info);
  }

  render() {
    if (!this.state.error) return this.props.children;

    return (
      <div className="flex h-dvh items-center justify-center bg-bg p-8">
        <div className="max-w-md">
          <p className="label-micro text-alert">Something broke</p>
          <h1 className="mt-3 text-[17px] font-semibold text-text">
            The interface hit an unexpected error
          </h1>
          <p className="mt-2 text-[13px] leading-relaxed text-muted">
            Your data is fine — this is a rendering fault. Reloading usually clears it.
          </p>
          <pre className="tabular mt-4 max-h-40 overflow-auto rounded-md border border-line bg-surface p-3 text-[11px] leading-relaxed text-subtle">
            {this.state.error.message}
          </pre>
          <Button variant="primary" className="mt-5" onClick={() => window.location.reload()}>
            Reload
          </Button>
        </div>
      </div>
    );
  }
}
