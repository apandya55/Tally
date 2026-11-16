import * as React from 'react';
import { Slot } from '@radix-ui/react-slot';
import { cva, type VariantProps } from 'class-variance-authority';

import { cn } from '../../lib/utils';

const buttonVariants = cva(
  'control inline-flex min-h-11 items-center justify-center gap-2 rounded-[var(--control-radius)] border border-transparent text-sm font-semibold disabled:cursor-not-allowed disabled:opacity-60 [&_svg]:pointer-events-none',
  {
    variants: {
    variant: {
        default: 'control-primary bg-primary text-primary-foreground',
        secondary: 'control-outline bg-secondary text-secondary-foreground',
        outline: 'control-outline border-input bg-card text-foreground',
        ghost: 'control-ghost',
        destructive: 'control-destructive bg-destructive text-destructive-foreground',
      },
      size: {
        default: 'px-4 py-2',
        sm: 'px-3 py-2',
        lg: 'min-h-12 px-5 py-2',
        icon: 'h-11 w-11',
      },
    },
    defaultVariants: { variant: 'default', size: 'default' },
  },
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  asChild?: boolean;
}

const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild = false, ...props }, ref) => {
    const Comp = asChild ? Slot : 'button';
    return <Comp className={cn(buttonVariants({ variant, size, className }))} ref={ref} {...props} />;
  },
);
Button.displayName = 'Button';

export { Button, buttonVariants };
