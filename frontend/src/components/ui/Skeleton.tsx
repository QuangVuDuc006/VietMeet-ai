import type { CSSProperties, HTMLAttributes } from "react";

export interface SkeletonProps extends HTMLAttributes<HTMLSpanElement> {
  width?: CSSProperties["width"];
  height?: CSSProperties["height"];
}

export function Skeleton({
  width = "100%",
  height = "1rem",
  className,
  style,
  ...props
}: SkeletonProps) {
  const classes = ["ui-skeleton", className].filter(Boolean).join(" ");

  return (
    <span
      {...props}
      className={classes}
      aria-hidden="true"
      style={{ ...style, width, height }}
    />
  );
}

