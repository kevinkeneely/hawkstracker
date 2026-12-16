/**
 * CustomDropdown — reusable styled dropdown replacing native <select>.
 *
 * Opened Dec 7, 2026 as post-launch-followups #14. Replaces 6 native
 * <select> elements across the site with a consistent styled dropdown
 * so the open-menu UI matches the Hawks Tracker look (fonts, colors,
 * hover) on every surface — desktop and mobile alike. Mobile is the
 * bigger win: native <select> triggers the iOS picker wheel; this
 * drops down as a styled menu.
 *
 * API mirrors a controlled <select>:
 *   value      — current selected option's value
 *   onChange   — (value) => ... when the user picks an option
 *   options    — [{ value, label }, ...]; include a first { value: '',
 *                label: '...' } entry for placeholder-mode pickers (like
 *                the "More" nav or the "+ add player" pickers that
 *                navigate on select and reset)
 *   placeholder — what to show when value is '' or doesn't match any option
 *   className  — applied to the trigger BUTTON so existing CSS selectors
 *                for .leader-select / .header-btn-season / etc. keep working
 *   ariaLabel  — for accessibility (same as native <select aria-label=...>)
 *   onClose    — optional, called when the menu closes (used by compare
 *                pickers that unmount themselves on close)
 *   autoFocus  — opens the menu on mount (used by the "+ add player" pickers)
 *   searchable — when true, renders a search <input> above the option list
 *                that filters options by case-insensitive substring match on
 *                label. Dec 16 2026 addition for the Compare-with dropdown
 *                (500+ league players). Search input autofocuses when the
 *                menu opens; typing filters live; Enter picks the first match.
 *                Placeholder entries (value === "") are never filtered out.
 *   disabled   — same as native
 *
 * Accessibility:
 *   - trigger button has aria-haspopup="listbox", aria-expanded, role="button"
 *   - listbox has role="listbox"; options have role="option" + aria-selected
 *   - keyboard: Enter/Space opens; Arrow keys navigate; Enter/Space picks;
 *     Escape closes; Tab closes and moves focus out (matches native <select>)
 *   - click-outside closes
 */
import { useEffect, useRef, useState, useCallback, useMemo } from 'react'

export default function CustomDropdown({
  value,
  onChange,
  options,
  placeholder = '',
  className = '',
  ariaLabel,
  onClose,
  autoFocus = false,
  disabled = false,
  searchable = false,
}) {
  const [open, setOpen] = useState(false)
  const [activeIdx, setActiveIdx] = useState(-1)
  const [query, setQuery] = useState('')  // searchable mode: current filter text
  const triggerRef = useRef(null)
  const listRef = useRef(null)
  const searchRef = useRef(null)  // searchable mode: search <input> ref for autofocus

  // Filtered option list — used only when searchable. Placeholder entries
  // (value === '') are never filtered out so the "Compare with…" prompt
  // stays visible. Case-insensitive substring match on label.
  const filteredOptions = useMemo(() => {
    if (!searchable || !query.trim()) return options
    const q = query.trim().toLowerCase()
    return options.filter((o) => o.value === '' || o.label.toLowerCase().includes(q))
  }, [options, query, searchable])

  // Pick the display label. Placeholder-mode (value === '' or unmatched)
  // shows the placeholder OR the first option whose value is '' (which
  // is how the "More" nav uses it today).
  const matched = options.find((o) => o.value === value)
  const placeholderOption = options.find((o) => o.value === '')
  const displayLabel = matched?.label
    || placeholderOption?.label
    || placeholder
    || ''

  const close = useCallback(() => {
    setOpen(false)
    setActiveIdx(-1)
    setQuery('')
    if (onClose) onClose()
  }, [onClose])

  const pick = useCallback((opt) => {
    close()
    // Fire onChange AFTER close so consumers can unmount us if they want
    // (ShotCompareAddPicker pattern: on pick → setPicking(false) unmounts)
    onChange(opt.value)
  }, [onChange, close])

  // Open on mount if autoFocus
  useEffect(() => {
    if (autoFocus && !disabled) setOpen(true)
  }, [autoFocus, disabled])

  // Autofocus the search input the moment the menu opens in searchable mode,
  // so the user can just type without an extra click. The ref is still
  // click-to-focus-able too, matching Kevin's Dec 16 request wording.
  useEffect(() => {
    if (open && searchable) {
      // setTimeout defers focus until after React paints the input element
      const t = setTimeout(() => searchRef.current?.focus(), 0)
      return () => clearTimeout(t)
    }
  }, [open, searchable])

  // Click-outside closes
  useEffect(() => {
    if (!open) return
    function handler(e) {
      if (triggerRef.current?.contains(e.target)) return
      if (listRef.current?.contains(e.target)) return
      close()
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [open, close])

  // Keyboard on the trigger
  function onTriggerKey(e) {
    if (disabled) return
    if (e.key === 'Enter' || e.key === ' ' || e.key === 'ArrowDown') {
      e.preventDefault()
      setOpen(true)
      // Pre-highlight the current value (or first option)
      const idx = Math.max(0, options.findIndex((o) => o.value === value))
      setActiveIdx(idx)
    } else if (e.key === 'Escape' && open) {
      e.preventDefault()
      close()
    }
  }

  // Keyboard on the listbox
  function onListKey(e) {
    if (e.key === 'Escape') { e.preventDefault(); close(); triggerRef.current?.focus() }
    else if (e.key === 'ArrowDown') { e.preventDefault(); setActiveIdx((i) => Math.min(filteredOptions.length - 1, i + 1)) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setActiveIdx((i) => Math.max(0, i - 1)) }
    else if (e.key === 'Home') { e.preventDefault(); setActiveIdx(0) }
    else if (e.key === 'End') { e.preventDefault(); setActiveIdx(filteredOptions.length - 1) }
    else if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault()
      if (activeIdx >= 0) pick(filteredOptions[activeIdx])
    } else if (e.key === 'Tab') {
      // Tab closes but doesn't prevent default — focus moves out naturally
      close()
    }
  }

  return (
    <div className="custom-dropdown">
      <button
        ref={triggerRef}
        type="button"
        className={`custom-dropdown-trigger ${className}`.trim()}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={ariaLabel}
        disabled={disabled}
        onClick={() => !disabled && setOpen((o) => !o)}
        onKeyDown={onTriggerKey}
      >
        <span className="custom-dropdown-label">{displayLabel}</span>
        <span className="custom-dropdown-chevron" aria-hidden="true">▾</span>
      </button>
      {open && (
        <div
          ref={listRef}
          className="custom-dropdown-menu"
        >
          {searchable && (
            <input
              ref={searchRef}
              type="text"
              className="custom-dropdown-search"
              placeholder="Search…"
              value={query}
              onChange={(e) => { setQuery(e.target.value); setActiveIdx(-1) }}
              onKeyDown={(e) => {
                if (e.key === 'Escape') { e.preventDefault(); close(); triggerRef.current?.focus() }
                else if (e.key === 'ArrowDown') {
                  e.preventDefault()
                  // Move focus into the listbox so arrow navigation works
                  listRef.current?.querySelector('ul')?.focus()
                  setActiveIdx(0)
                }
                else if (e.key === 'Enter') {
                  // Pick the first non-placeholder filtered match
                  e.preventDefault()
                  const first = filteredOptions.find((o) => o.value !== '')
                  if (first) pick(first)
                }
              }}
              aria-label="Filter options"
            />
          )}
          <ul
            role="listbox"
            tabIndex={-1}
            onKeyDown={onListKey}
            // When the menu first renders in non-searchable mode, focus it
            // so arrow keys work without the user having to click into it.
            // In searchable mode, the search input gets focus instead.
            autoFocus={!searchable}
          >
            {filteredOptions.length === 0 ? (
              <li className="custom-dropdown-empty" role="presentation">No matches.</li>
            ) : filteredOptions.map((opt, i) => (
              <li
                key={opt.value || `__placeholder__${i}`}
                role="option"
                aria-selected={opt.value === value}
                className={`custom-dropdown-option ${i === activeIdx ? 'active' : ''} ${opt.value === value ? 'selected' : ''}`.trim()}
                onMouseEnter={() => setActiveIdx(i)}
                onMouseDown={(e) => { e.preventDefault(); pick(opt) }}
              >
                {opt.label}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}
