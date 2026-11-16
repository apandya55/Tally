import * as React from 'react';

import { cn } from '../../lib/utils';

const Input = React.forwardRef<HTMLInputElement, React.ComponentProps<'input'>>(
  ({ className, type, ...props }, ref) => (
    <input
      ref={ref}
      type={type}
      className={cn('flex min-h-11 min-w-0 w-full rounded-[var(--control-radius)] border border-input bg-card px-3 py-2 text-base file:mr-2 file:border-0 file:bg-transparent file:text-sm file:font-semibold placeholder:text-muted-foreground disabled:cursor-not-allowed disabled:opacity-60', className)}
      {...props}
    />
  ),
);
Input.displayName = 'Input';

export { Input };
