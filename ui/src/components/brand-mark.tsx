import favicon from "@/assets/favicon.svg?no-inline";

export function BrandMark({ className }: { className: string }) {
  return (
    <svg
      aria-hidden="true"
      className={className}
      viewBox="0 0 20.913438 20.913438"
    >
      <use href={`${favicon}#mark`} />
    </svg>
  );
}
