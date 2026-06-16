import React, { useState } from "react"
import { Plus, X } from "lucide-react"
import { Button } from "./button"
import { Input } from "./input"
import { Badge } from "./badge"

interface StringListEditorProps {
  items: string[]
  onChange: (items: string[]) => void
  placeholder?: string
}

export function StringListEditor({ items, onChange, placeholder = "Add item..." }: StringListEditorProps) {
  const [value, setValue] = useState("")

  const handleAdd = (e?: React.FormEvent) => {
    e?.preventDefault()
    const trimmed = value.trim()
    if (trimmed && !items.includes(trimmed)) {
      onChange([...items, trimmed])
      setValue("")
    }
  }

  const handleRemove = (itemToRemove: string) => {
    onChange(items.filter((item) => item !== itemToRemove))
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        {items.map((item) => (
          <Badge key={item} variant="secondary" className="pl-3 pr-1 py-1 text-sm flex items-center gap-1">
            {item}
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className="h-4 w-4 ml-1 hover:bg-transparent hover:text-destructive rounded-full"
              onClick={() => handleRemove(item)}
            >
              <X className="h-3 w-3" />
            </Button>
          </Badge>
        ))}
        {items.length === 0 && <span className="text-sm text-muted-foreground">No items added.</span>}
      </div>
      <form onSubmit={handleAdd} className="flex gap-2">
        <Input
          value={value}
          onChange={(e) => setValue(e.target.value)}
          placeholder={placeholder}
          className="max-w-xs"
        />
        <Button type="submit" variant="secondary" size="sm" disabled={!value.trim()}>
          <Plus className="h-4 w-4 mr-1" /> Add
        </Button>
      </form>
    </div>
  )
}
