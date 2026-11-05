type PreviewMode = "light" | "dark";

function PreviewPane({ mode }: { mode: PreviewMode }) {
  return (
    <span className="appearance-preview-pane" data-mode={mode}>
      <span className="preview-sidebar">
        <span className="preview-brand" />
        <span className="preview-navigation" />
        <span className="preview-navigation" />
        <span className="preview-navigation" />
      </span>
      <span className="preview-library">
        <span className="preview-heading" />
        {[0, 1, 2, 3].map((row) => (
          <span className="preview-track" key={row}>
            <span className="preview-cover" />
            <span className="preview-track-lines">
              <span />
              <span />
            </span>
            <span className="preview-review" />
          </span>
        ))}
      </span>
      <span className="preview-player">
        <span className="preview-artwork" />
        <span className="preview-heading" />
        <span className="preview-progress" />
        <span className="preview-play" />
      </span>
    </span>
  );
}

export function AppearancePreview({ mode }: { mode: PreviewMode | "system" }) {
  return (
    <span className="appearance-preview" data-mode={mode} aria-hidden="true">
      {(mode === "system" ? (["light", "dark"] as const) : [mode]).map(
        (pane) => (
          <PreviewPane key={pane} mode={pane} />
        ),
      )}
    </span>
  );
}
