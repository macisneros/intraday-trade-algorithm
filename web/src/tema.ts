import { NumberInput, createTheme } from '@mantine/core';

export const tema = createTheme({
  primaryColor: 'yellow',
  fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif',
  components: {
    // «4,5» es 4.5, no 45. Los campos que separan los miles con coma (el capital) usan `MILES_CON_COMA`.
    NumberInput: NumberInput.extend({ defaultProps: { allowedDecimalSeparators: [',', '.'] } }),
  },
});

/** Para los campos con `thousandSeparator=","`: ahí la coma no puede ser también el decimal. */
export const MILES_CON_COMA = { thousandSeparator: ',', allowedDecimalSeparators: ['.'] };
