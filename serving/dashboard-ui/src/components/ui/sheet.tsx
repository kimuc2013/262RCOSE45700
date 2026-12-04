import * as React from "react";
import * as SheetPrimitive from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import { cn } from "../../lib/utils";
export const Sheet = SheetPrimitive.Root;
export const SheetTitle = SheetPrimitive.Title;
export const SheetDescription = SheetPrimitive.Description;
export function SheetContent({
  className,
  children,
  ...props
}: React.ComponentProps<typeof SheetPrimitive.Content>) {
  return (
    <SheetPrimitive.Portal>
      <SheetPrimitive.Overlay className="request-overlay" />
      <SheetPrimitive.Content
        data-slot="sheet-content"
        className={cn(
          "request-sheet border-border bg-background text-foreground",
          className,
        )}
        {...props}
      >
        {children}
        <SheetPrimitive.Close
          className="request-sheet-close"
          aria-label="상세 닫기"
        >
          <X className="size-4" />
        </SheetPrimitive.Close>
      </SheetPrimitive.Content>
    </SheetPrimitive.Portal>
  );
}
