import type { CSSProperties } from "react";

import { SEAL_ICONS, type SealIconName } from "./sealIcons";

export function SealIcon({
  name,
  size = 16,
  className,
  style,
}: {
  name: SealIconName;
  size?: number;
  className?: string;
  style?: CSSProperties;
}) {
  return (
    <svg
      className={`seal-icon ${className ?? ""}`}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.5}
      strokeLinecap="square"
      strokeLinejoin="miter"
      aria-hidden="true"
      style={style}
      dangerouslySetInnerHTML={{ __html: SEAL_ICONS[name] }}
    />
  );
}
