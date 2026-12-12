/**
 * POCKET-R9b (D26): the spindle speed is the user's choice. There is no default,
 * no material-table value: a G-code request goes out only with a speed typed in.
 *
 * Returns the speed when the field holds a number above 0, otherwise null
 * (empty field, 0, negative, or not a number).
 */
export function validSpindleRpm(value: unknown): number | null {
  if (value === '' || value === null || value === undefined) return null
  const n = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(n) && n > 0 ? n : null
}

/** The message a screen shows when the field is empty or invalid. */
export const SPINDLE_RPM_REQUIRED = 'Enter a spindle speed (rpm). There is no default.'
