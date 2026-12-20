import { Component, type ErrorInfo, type ReactNode } from 'react';
import { Alert, Button, Stack, Text } from '@mantine/core';

interface Props {
  nombre?: string;
  children: ReactNode;
}

interface State {
  error: Error | null;
}

/**
 * Evita que un error inesperado en una pestaña deje toda la aplicación en blanco.
 */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error(`[ErrorBoundary:${this.props.nombre ?? 'app'}]`, error, info.componentStack);
  }

  render() {
    if (this.state.error) {
      return (
        <Alert color="red" variant="light" title={`Error al renderizar ${this.props.nombre ?? 'esta sección'}`}>
          <Stack gap="xs">
            <Text size="xs">{this.state.error.message || 'Error inesperado en la interfaz.'}</Text>
            <div>
              <Button size="xs" variant="light" color="red" onClick={() => this.setState({ error: null })}>
                Reintentar
              </Button>
            </div>
          </Stack>
        </Alert>
      );
    }
    return this.props.children;
  }
}
