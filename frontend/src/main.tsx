import {StrictMode} from 'react';
import {createRoot} from 'react-dom/client';
import App from './App.tsx';
import { ErrorBoundary } from './components/ErrorBoundary';
// The app's fonts ship with it: one variable font file per character range covers every weight.
import '@fontsource-variable/inter';
import '@fontsource-variable/outfit';
import '@fontsource-variable/jetbrains-mono';
import './index.css';
import { applyTheme, savedTheme } from './data/themes';

// Before the first paint, so the page never flashes the default colours.
applyTheme(savedTheme());

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ErrorBoundary app>
      <App />
    </ErrorBoundary>
  </StrictMode>,
);
