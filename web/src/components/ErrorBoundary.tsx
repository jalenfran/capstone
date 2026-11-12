import { AlertCircle } from "lucide-react";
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
      <div className="flex h-dvh overflow-y-auto bg-bg">
        <div className="m-auto flex max-w-md gap-3 p-8">
          <AlertCircle className="mt-1 h-5 w-5 shrink-0 text-alert" aria-hidden />
          <div>
            <h1 className="font-serif text-[1.75rem] font-medium leading-tight text-balance text-text">
              The interface hit an unexpected error
            </h1>
            <p className="mt-3 text-base leading-relaxed text-muted">
              Your data is fine — this is a rendering fault. Reloading usually clears it.
            </p>
            <pre className="tabular mt-4 max-h-40 overflow-auto rounded-md border border-line bg-surface p-3 text-[13px] leading-relaxed text-muted">
              {this.state.error.message}
            </pre>
            <Button variant="primary" className="mt-5" onClick={() => window.location.reload()}>
              Reload
            </Button>
          </div>
        </div>
      </div>
    );
  }
}
