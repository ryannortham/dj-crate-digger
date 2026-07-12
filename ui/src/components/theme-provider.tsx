import React, { createContext, useContext, useEffect, useState } from "react"

export type BaseColor = "slate" | "gray" | "zinc" | "neutral" | "stone"
export type AccentColor = "monochrome" | "red" | "orange" | "amber" | "yellow" | "lime" | "green" | "emerald" | "teal" | "cyan" | "sky" | "blue" | "indigo" | "violet" | "purple" | "fuchsia" | "pink" | "rose"

type ThemeProviderProps = {
  children: React.ReactNode
  defaultBaseColor?: BaseColor
  defaultAccentColor?: AccentColor
  storageKeyBaseColor?: string
  storageKeyAccentColor?: string
}

type ThemeProviderState = {
  baseColor: BaseColor
  setBaseColor: (base: BaseColor) => void
  accentColor: AccentColor
  setAccentColor: (accent: AccentColor) => void
}

const initialState: ThemeProviderState = {
  baseColor: "slate",
  setBaseColor: () => null,
  accentColor: "cyan",
  setAccentColor: () => null,
}

const ThemeProviderContext = createContext<ThemeProviderState>(initialState)

export function ThemeProvider({
  children,
  defaultBaseColor = "slate",
  defaultAccentColor = "cyan",
  storageKeyBaseColor = "crate-digger-base-color",
  storageKeyAccentColor = "crate-digger-accent-color",
  ...props
}: ThemeProviderProps) {
  const [baseColor, setBaseColor] = useState<BaseColor>(
    () => (localStorage.getItem(storageKeyBaseColor) as BaseColor) || defaultBaseColor
  )

  const [accentColor, setAccentColor] = useState<AccentColor>(
    () => (localStorage.getItem(storageKeyAccentColor) as AccentColor) || defaultAccentColor
  )

  useEffect(() => {
    const root = window.document.documentElement
    
    // Remove all previous base and accent classes safely
    const classesToRemove = Array.from(root.classList).filter(
      (cls) => cls.startsWith("base-") || cls.startsWith("accent-")
    )
    if (classesToRemove.length > 0) {
      root.classList.remove(...classesToRemove)
    }

    root.classList.add(`base-${baseColor}`)
    root.classList.add(`accent-${accentColor}`)
  }, [baseColor, accentColor])

  const value = {
    baseColor,
    setBaseColor: (newBase: BaseColor) => {
      localStorage.setItem(storageKeyBaseColor, newBase)
      setBaseColor(newBase)
    },
    accentColor,
    setAccentColor: (newAccent: AccentColor) => {
      localStorage.setItem(storageKeyAccentColor, newAccent)
      setAccentColor(newAccent)
    },
  }

  return (
    <ThemeProviderContext.Provider {...props} value={value}>
      {children}
    </ThemeProviderContext.Provider>
  )
}

// eslint-disable-next-line react-refresh/only-export-components
export const useTheme = () => {
  const context = useContext(ThemeProviderContext)
  if (context === undefined)
    throw new Error("useTheme must be used within a ThemeProvider")
  return context
}
