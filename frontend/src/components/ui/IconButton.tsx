import {
  forwardRef,
  type ButtonHTMLAttributes,
  type ReactNode,
} from "react";

export type IconButtonVariant = "secondary" | "ghost" | "danger";

export interface IconButtonProps
  extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, "aria-label" | "children"> {
  label: string;
  variant?: IconButtonVariant;
  children: ReactNode;
}

export const IconButton = forwardRef<HTMLButtonElement, IconButtonProps>(
  function IconButton(
    {
      label,
      variant = "ghost",
      className,
      type = "button",
      children,
      ...props
    },
    ref,
  ) {
    const classes = [
      "ui-icon-button",
      `ui-icon-button--${variant}`,
      className,
    ]
      .filter(Boolean)
      .join(" ");

    return (
      <button
        {...props}
        ref={ref}
        type={type}
        className={classes}
        aria-label={label}
      >
        {children}
      </button>
    );
  },
);

