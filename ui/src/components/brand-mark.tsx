import favicon from "@/assets/favicon.svg?no-inline";
import { useMobile } from "@/hooks/use-mobile";

/** One decorative mark at the trailing edge of a phone screen. */
export function ScreenBrandMark({
  desktopClassName,
}: {
  desktopClassName?: string;
}) {
  const className = useMobile()
    ? "brand-logo mobile-brand-mark text-primary"
    : desktopClassName;
  return className ? <BrandMark className={className} /> : null;
}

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
