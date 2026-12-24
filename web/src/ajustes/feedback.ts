export type Feedback = { nivel: 'success' | 'warning' | 'error' | 'info'; texto: string } | null;

export const COLOR_FEEDBACK = { success: 'green', warning: 'yellow', error: 'red', info: 'blue' } as const;
