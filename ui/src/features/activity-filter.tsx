import { useState } from "react";
import { Check, PlusCircle } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";

export interface ActivityFilterOption {
  value: string;
  label: string;
  description?: string;
}

export function ActivityFilter({
  label,
  value,
  options,
  onChange,
  allowCustom = false,
  unavailable = false,
}: {
  label: string;
  value: string;
  options: ActivityFilterOption[];
  onChange: (value: string) => void;
  allowCustom?: boolean;
  unavailable?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const selected = options.find((option) => option.value === value);
  const selectedLabel = selected?.label || value;
  const allLabel =
    label === "Status" ? "All statuses" : `All ${label.toLowerCase()}s`;
  const term = search.trim().toLocaleLowerCase();
  const matches = options.filter((option) =>
    `${option.label} ${option.value}`.toLocaleLowerCase().includes(term),
  );
  function choose(next: string) {
    onChange(next);
    setOpen(false);
    setSearch("");
  }
  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) setSearch("");
      }}
    >
      <PopoverTrigger asChild>
        <Button
          variant="outline"
          size="sm"
          className="max-w-full border-dashed"
          aria-label={`Filter ${label.toLowerCase()}: ${selectedLabel || "All"}`}
        >
          <PlusCircle />
          {label}
          {value && (
            <Badge
              variant="secondary"
              className="ml-1 max-w-40 truncate rounded-sm px-1 font-normal"
            >
              {selectedLabel}
            </Badge>
          )}
        </Button>
      </PopoverTrigger>
      <PopoverContent
        align="start"
        className="w-72 max-w-[calc(100vw-2rem)] p-0"
        aria-label={`${label} filter`}
      >
        <Command shouldFilter={false}>
          <CommandInput
            aria-label={`Search ${label.toLowerCase()}`}
            placeholder={`Search ${label.toLowerCase()}…`}
            value={search}
            maxLength={128}
            onValueChange={setSearch}
          />
          <CommandList>
            {unavailable && (
              <p className="px-3 py-2 text-xs text-muted-foreground">
                Integration list unavailable. Recorded names and exact-name
                search are still available.
              </p>
            )}
            <CommandEmpty>No matches.</CommandEmpty>
            <CommandGroup>
              {!term && (
                <CommandItem value="all" onSelect={() => choose("")}>
                  <Check className={value ? "opacity-0" : "opacity-100"} />
                  {allLabel}
                </CommandItem>
              )}
              {matches.map((option) => (
                <CommandItem
                  key={option.value}
                  value={option.value}
                  onSelect={() =>
                    choose(option.value === value ? "" : option.value)
                  }
                >
                  <Check
                    className={
                      option.value === value ? "opacity-100" : "opacity-0"
                    }
                  />
                  <span className="min-w-0">
                    <span className="block truncate">{option.label}</span>
                    {option.description && (
                      <span className="block truncate text-xs text-muted-foreground">
                        {option.description}
                      </span>
                    )}
                  </span>
                </CommandItem>
              ))}
              {allowCustom &&
                term &&
                !options.some(
                  (option) => option.value.toLocaleLowerCase() === term,
                ) && (
                  <CommandItem
                    value={search.trim()}
                    onSelect={() => choose(search.trim())}
                  >
                    Use exact name “{search.trim()}”
                  </CommandItem>
                )}
            </CommandGroup>
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  );
}
